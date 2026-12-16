"""LOCAL development stack: HTTP server + judge worker thread in one process, against DynamoDB Local + ElasticMQ.
Not a deployment artifact. Contest time is SIMULATED (set by hand) so the freeze scenario is repeatable."""
import ipaddress
import json
import collections
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import queueing, store as storemod
from .auth import Sessions
from .contest_config import COLLEGE_CONTEST
from .backends import ContainerJudge, FakeJudge
from .http_api import MAX_BODY, App
from .leaderboard import BoardCache
from .sweeper import Sweeper
from .problems import ProblemStore
from .worker import Worker

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DAY = 1_800_000_000 - (1_800_000_000 % 86400)
START, END = DAY + 9 * 3600, DAY + 12 * 3600


def at(h, m, s=0):
    return DAY + h * 3600 + m * 60 + s


class SimClock:
    """Contest time. Does NOT advance by itself: it moves only when someone sets it, so '11:29' stays 11:29."""
    def __init__(self, t, advancing=False):
        self.t, self._l, self.advancing, self._m0 = float(t), threading.Lock(), advancing, time.monotonic()

    def __call__(self):
        with self._l:
            return self.t + (time.monotonic() - self._m0 if self.advancing else 0.0)

    def set(self, t):
        with self._l:
            self.t, self._m0 = float(t), time.monotonic()


def build_bundle(workdir: str) -> tuple:
    """Pack the PUBLIC sample problem with the real packer and extract it like the Lambda layer would be."""
    z = os.path.join(workdir, "layer.zip")
    r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "pack_tests.py"), os.path.join(REPO, "examples", "problems"), z, "--allow-tracked"],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr)
    zipfile.ZipFile(z).extractall(os.path.join(workdir, "opt"))
    return os.path.join(workdir, "opt", "verdict", "tests"), r.stdout.split()[1].rstrip(":")


DEMO_USERS = [("alice", "Alice"), ("bob", "Bob"), ("carol", "Carol"), ("dave", "<img src=x onerror=alert(1)> Dave")]


def seed(store, bundle: str, contest_id: str = "demo", users=None, config=None) -> None:
    store.create_contest({"id": contest_id, "name": "Club Contest (local demo)", "start": START, "end": END, "freeze_min": 30,
                          "problems": [{"label": "A", "problem": "aplusb", "title": "A + B"}], "bundle": bundle, **(config or {})})
    for u, n in (users if users is not None else DEMO_USERS):
        store.register(contest_id, u, n)
    store.add_organizer(contest_id, "olga", "Olga (organizer)")


def seed_real(store, bundle: str, contest_id: str, hours: float, now: float, config=None) -> None:
    """The contest for normal (non-demo) local use: starts now, runs `hours`, REAL clock, no preset people (accounts come from sign-up)."""
    store.create_contest({"id": contest_id, "name": "Verdict practice contest", "start": int(now), "end": int(now + hours * 3600), "freeze_min": 30,
                          "problems": [{"label": "A", "problem": "aplusb", "title": "A + B"}], "bundle": bundle, **(config or {})})


def _is_loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _Handler(BaseHTTPRequestHandler):
    app = None
    protocol_version = "HTTP/1.1"

    def _do(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:                                         # refuse; read-and-discard (bounded, never stored) so the client can receive the 413
            left = min(n, 8 * 1024 * 1024)
            while left > 0:
                chunk = self.rfile.read(min(65536, left))
                if not chunk:
                    break
                left -= len(chunk)
            from .http_api import PRIVATE, SECURITY
            status, hdrs, body = 413, {**SECURITY, **PRIVATE, "Content-Type": "application/json"}, b'{"error":"body_too_large","message":"That request is too large."}'
            self.close_connection = True
        else:
            status, hdrs, body = self.app.handle(self.command, self.path, dict(self.headers), self.rfile.read(n) if n else b"")
        self.send_response(status)
        for k, v in hdrs.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = do_HEAD = _do

    def log_message(self, *a):
        pass


class _Gated:
    """Test hook: while `paused` is set, judging blocks BEFORE the judge runs, so the worker's completion time (judged_at) is read after the
    contest clock has been moved. (Pausing only the receive loop is not enough: a message may already be in flight.)"""
    def __init__(self, inner, paused, overhead_s=0.0):
        self.inner, self.paused, self.overhead_s = inner, paused, overhead_s

    def judge(self, event):
        while self.paused.is_set():
            time.sleep(0.05)
        r = self.inner.judge(event)
        if self.overhead_s:
            time.sleep(self.overhead_s)      # ASSUMED extra service time standing in for Lambda start/invoke overhead (not measured on Lambda)
        return r

    def close(self):
        if hasattr(self.inner, "close"):
            self.inner.close()


class Stack:
    def __init__(self, ddb_url, sqs_url, *, host="127.0.0.1", port=0, judge="container", dev=True, ttl_s=5.0, contest_id="demo", workers=1, config_ttl_s=0.0, reject_ttl_s=0.0, fake_delay=0.0, advancing_clock=False,
                 users=None, contest_config=None, ddb_max_attempts=None, judge_overhead_s=0.0,
                 visibility_s=30, lease_s=60, max_receives=5, worker_ddb_attempts=None,
                 table=None, demo=True, contest_hours=168.0, session_cache_s=0.0, sweep_s=0.0, invite_sha256=None):
        if not _is_loopback(host):
            raise SystemExit("refusing to bind the local dev stack (test identities, no passwords) to a non-loopback address")
        self.tmp = tempfile.TemporaryDirectory(prefix="verdict-dev-")
        self.demo = demo                          # demo/test mode: preset identities, no-password sign-in, simulated clock panel. OFF in normal use.
        self.clock = SimClock(at(10, 0), advancing=advancing_clock) if demo else time.time
        ddb, sqs = storemod.make_client(ddb_url, max_attempts=ddb_max_attempts), queueing.make_client(sqs_url)
        from .throttle_sim import ThrottleModel
        self.throttle = ThrottleModel(ddb)          # created OFF; a rehearsal switches it on after setup (.enabled = True)
        self.persistent = table is not None       # a named table lives in the database's own files and survives restarts
        table = table or "dev" + uuid.uuid4().hex[:8]
        try:
            storemod.create_table(ddb, table)
            fresh = True
        except ddb.exceptions.ResourceInUseException:
            fresh = False                         # the table (and everything in it) is already there from an earlier run
        self.store = storemod.Store(ddb, table)
        self.table = table
        if worker_ddb_attempts:                      # the dispatcher/judge side gets its OWN client (own retry budget) but shares the table, hence the same throttle bucket
            wc = storemod.make_client(ddb_url, max_attempts=worker_ddb_attempts)
            self.throttle.attach(wc)
            self.worker_store = storemod.Store(wc, table)
        else:
            self.worker_store = self.store
        qurl, dlq = queueing.create_queues(sqs, "dev" + uuid.uuid4().hex[:8], visibility_s, max_receives)
        self.queue, self.dlq = queueing.Queue(sqs, qurl), queueing.Queue(sqs, dlq)
        root, bundle = build_bundle(self.tmp.name)
        if self.store.get_contest(contest_id) is None:           # only the FIRST start of a persistent database seeds anything
            if demo:
                seed(self.store, bundle, contest_id, users=users, config=contest_config)
            else:
                seed_real(self.store, bundle, contest_id, contest_hours, time.time(), config=contest_config)
        self._stop, self.paused = threading.Event(), threading.Event()     # paused: test hook to hold judging while the contest clock moves
        problems = ProblemStore(root)
        self.judges = [_Gated(ContainerJudge() if judge == "container" else FakeJudge(delay=fake_delay), self.paused, judge_overhead_s) for _ in range(workers)]
        self.worker_errors = collections.Counter()
        self._last_sweep = time.monotonic()
        self.workers = [Worker(self.worker_store, self.queue, j, problems.load, lease_s=lease_s, clock=self.clock, name=f"w{i}") for i, j in enumerate(self.judges)]
        self.judge, self.worker = self.judges[0], self.workers[0]
        self.cache = BoardCache(self.store, contest_id, ttl_s=ttl_s, clock=time.monotonic, now=self.clock)   # TTL in real time, banner in contest time
        self.app = App(self.store, self.queue, self.cache, Sessions(self.store, cache_s=session_cache_s), contest_id=contest_id, clock=self.clock,
                       statements_dir=os.path.join(REPO, "examples", "statements"), web_dir=os.path.join(REPO, "web"), dev=dev and demo,
                       secure_cookie=False, on_dev_clock=(self.clock.set if demo else None), config_ttl_s=config_ttl_s, reject_ttl_s=reject_ttl_s, invite_sha256=invite_sha256)
        _Handler.app = self.app
        self.httpd = ThreadingHTTPServer((host, port), _Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://{host}:{self.httpd.server_address[1]}"
        self.sweeper = Sweeper(self.worker_store, self.queue, grace_s=10.0)
        if sweep_s:                               # after a restart the (in-memory) queue is empty: put unfinished submissions back on it
            self.sweeper.run_once(now=self.clock())
        self.sweep_s = sweep_s
        self._threads = [threading.Thread(target=self.httpd.serve_forever, daemon=True)] + [threading.Thread(target=self._work, args=(w,), daemon=True) for w in self.workers]

    def scan(self, prefix: str) -> list:
        """Test helper: every item whose partition key starts with prefix (full scan, emulator only)."""
        out, kw = [], {}
        while True:
            r = self.store.c.scan(TableName=self.store.t, **kw)
            out += [storemod._unitem(i) for i in r["Items"]]
            if "LastEvaluatedKey" not in r:
                return [i for i in out if i["PK"].startswith(prefix)]
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def _work(self, worker):
        from .worker import drain_dlq
        last_drain = 0.0
        while not self._stop.is_set():
            try:
                if time.monotonic() - last_drain > 5:        # the dead-letter drain (design: finish poisoned submissions as IE) runs on a timer here
                    last_drain = time.monotonic(); drain_dlq(self.worker_store, self.dlq)
                if self.sweep_s and worker is self.workers[0] and time.monotonic() - self._last_sweep > self.sweep_s:
                    self._last_sweep = time.monotonic(); self.sweeper.run_once(now=self.clock())
                worker.run_once(wait_s=1)
            except Exception as e:
                self.worker_errors[type(e).__name__ + (":" + e.response["Error"]["Code"] if hasattr(e, "response") else "")] += 1
                time.sleep(0.5)

    def start(self):
        [t.start() for t in self._threads]
        return self

    def close(self):
        self._stop.set()
        self.httpd.shutdown(); self.httpd.server_close()
        [t.join(10) for t in self._threads]
        for j in self.judges:
            j.close()
        self.tmp.cleanup()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--ddb", required=True); ap.add_argument("--sqs", required=True)
    ap.add_argument("--host", default="127.0.0.1"); ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--judge", choices=["container", "fake"], default="container")
    ap.add_argument("--demo", action="store_true", help="DEMO/TEST MODE: preset identities (Alice, Bob, Olga...) with no password and a simulated clock")
    ap.add_argument("--table", default=None, help="persistent table name (data survives restarts); default: throw-away table")
    ap.add_argument("--contest", default=None); ap.add_argument("--contest-hours", type=float, default=168.0)
    ap.add_argument("--state-file", default=None, help="write the emulator endpoints here so scripts/create_organizer.py can find them")
    a = ap.parse_args()
    cid = a.contest or ("demo" if a.demo else "club")
    s = Stack(a.ddb, a.sqs, host=a.host, port=a.port, judge=a.judge, config_ttl_s=5.0, reject_ttl_s=2.0, contest_config=COLLEGE_CONTEST, demo=a.demo, table=a.table,
              contest_id=cid, contest_hours=a.contest_hours, session_cache_s=5.0, sweep_s=30.0, advancing_clock=False).start()
    if a.state_file:
        with open(a.state_file, "w") as f:
            json.dump({"ddb": a.ddb, "sqs": a.sqs, "table": s.table, "contest": cid, "url": s.url}, f)
    print(f"\nVerdict (LOCAL, {'DEMO MODE: preset identities, simulated clock' if a.demo else 'real accounts, real clock'}) -> {s.url}\nCtrl-C to stop.\n", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        s.close()


if __name__ == "__main__":
    main()
