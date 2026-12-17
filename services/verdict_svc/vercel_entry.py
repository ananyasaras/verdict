"""Vercel entry: a WSGI `app` that serves the API from the same `App` the local server and the AWS code use, with PostgreSQL (Neon) for state
and Vercel Sandbox for judging. Adds NO scoring or state logic: judging goes through the same `Worker` (claim, lease, idempotent complete).

Job delivery without a queue service: the submission row IS the job (status PENDING). After it is saved, the request starts the worker:
  * on Vercel, in the background (`wait_until`, bounded by the function's max duration) so the response returns at once;
  * if that is not available, inline before answering (slower response, nothing lost).
Safety net: any request may run the sweeper (at most once a minute per instance): it re-sends submissions that have waited too long, and after
MAX_REQUEUES re-sends the submission is finished as IE (no score change) so nobody waits forever. A duplicate start is harmless (lease + claim).

Environment (secrets only ever come from the platform's environment, never from the repo):
  DATABASE_URL (required)  VERDICT_CONTEST (default 'main')  VERDICT_INVITE_SHA256  VERDICT_SANDBOX_SNAPSHOT (required unless VERDICT_JUDGE=fake)
  VERDICT_TESTS_ROOT  VERDICT_LEASE_S (150)  VERDICT_SWEEP_GRACE_S (45)
Logging: ids and outcomes only."""
import asyncio
from http import HTTPStatus
import json
import logging
import os
import threading
import time

log = logging.getLogger("verdict")
log.setLevel(logging.INFO)
MAX_REQUEUES = 4
SWEEP_EVERY_S = 60.0


class _NoAck:
    def delete(self, msg):
        pass


class InlineQueue:
    """`send(sid)` = 'start judging sid now'. There is no separate queue: the database row is the durable job."""

    def __init__(self, store, get_worker, mode="auto"):
        self.store, self.get_worker, self.mode = store, get_worker, mode
        self.sent = []

    def _run(self, sid):
        try:
            out = self.get_worker().process({"Body": json.dumps({"submission_id": sid}), "ReceiptHandle": None})
            log.info("submission outcome: %s", out)
        except Exception as e:                       # the row stays PENDING/RUNNING; the lease expires and the sweeper re-sends it
            log.warning("judging attempt failed: %s: %s", type(e).__name__, e)

    def send(self, sid: str) -> None:
        self.sent.append(sid)
        if hasattr(self.store, "requeue_count") and self.store.requeue_count(sid) > MAX_REQUEUES:
            self.store.fail(sid, "judging failed repeatedly (retries exhausted)")
            return
        if self.mode == "thread":
            threading.Thread(target=self._run, args=(sid,), daemon=True).start()
        elif self.mode == "vercel" or (self.mode == "auto" and os.environ.get("VERCEL")):
            from vercel.functions import wait_until
            wait_until(asyncio.to_thread(self._run, sid))
        else:
            self._run(sid)                           # inline: finishes before the response is sent

    def depth(self):
        return {"visible": 0, "in_flight": 0}


def build(env=None, store=None, backend=None, clock=time.time, queue_mode=None):
    from .auth import Sessions
    from .http_api import App
    from .leaderboard import BoardCache
    from .problems import ProblemStore
    from .sweeper import Sweeper
    from .worker import Worker
    e = os.environ if env is None else env
    root = e.get("VERDICT_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    contest = e.get("VERDICT_CONTEST", "main")
    if store is None:
        from .pgstore import PgStore
        if not e.get("DATABASE_URL"):
            raise RuntimeError("missing environment: DATABASE_URL")
        store = PgStore(e["DATABASE_URL"])
    if backend is None:
        from .backends import VercelSandboxJudge
        if not e.get("VERDICT_SANDBOX_SNAPSHOT"):
            raise RuntimeError("missing environment: VERDICT_SANDBOX_SNAPSHOT")
        backend = VercelSandboxJudge(e["VERDICT_SANDBOX_SNAPSHOT"])
    tests_root = e.get("VERDICT_TESTS_ROOT") or os.path.join(root, "tests_bundle")
    problems = ProblemStore(tests_root)
    if e.get("VERDICT_AUTO_SETUP", "1") == "1" and hasattr(store, "ensure_schema"):
        # Idempotent first-start setup (the database URL is a sensitive variable that cannot be pulled to a laptop, so the function does it itself):
        # tables if missing; the contest only if absent, pinned to the packed tests. An existing contest is never changed.
        from .bootstrap import seed_contest
        store.ensure_schema()
        bundles = sorted(d for d in os.listdir(tests_root) if len(d) == 16)
        if bundles and store.get_contest(contest) is None:
            seed_contest(store, contest_id=contest, bundle=bundles[-1], name="Verdict practice contest", hours=float(e.get("VERDICT_CONTEST_HOURS", 720)))
    worker = Worker(store, _NoAck(), backend, problems.load, lease_s=float(e.get("VERDICT_LEASE_S", 150)), name="vercel", clock=clock)
    queue = InlineQueue(store, lambda: worker, mode=queue_mode or e.get("VERDICT_QUEUE_MODE", "auto"))
    stmts = next(p for p in (os.path.join(root, "statements"), os.path.join(root, "examples", "statements")) if os.path.isdir(p))
    web = next(p for p in (os.path.join(root, "public"), os.path.join(root, "web")) if os.path.isdir(p))
    inv = e.get("VERDICT_INVITE_SHA256") or None
    app = App(store, queue, BoardCache(store, contest, ttl_s=2.0, clock=time.monotonic, now=clock), Sessions(store, cache_s=5.0), contest_id=contest, clock=clock,
              statements_dir=stmts, web_dir=web, dev=False, secure_cookie=True, config_ttl_s=5.0, reject_ttl_s=2.0, invite_sha256=inv)
    sweeper, state = Sweeper(store, queue, grace_s=float(e.get("VERDICT_SWEEP_GRACE_S", 45))), {"next": 0.0}
    lock = threading.Lock()

    def sweep_maybe():
        t = time.monotonic()
        with lock:
            if t < state["next"]:
                return
            state["next"] = t + SWEEP_EVERY_S
        try:
            sweeper.run_once()
        except Exception as ex:
            log.warning("sweep failed: %s: %s", type(ex).__name__, ex)

    def wsgi(environ, start_response):
        n = int(environ.get("CONTENT_LENGTH") or 0)
        body = environ["wsgi.input"].read(min(n, 1024 * 1024)) if n else b""
        headers = {k[5:].replace("_", "-").lower(): v for k, v in environ.items() if k.startswith("HTTP_")}
        if environ.get("CONTENT_TYPE"):
            headers["content-type"] = environ["CONTENT_TYPE"]
        status, hdrs, payload = app.handle(environ["REQUEST_METHOD"], environ.get("RAW_URI") or environ.get("PATH_INFO", "/") + (("?" + environ["QUERY_STRING"]) if environ.get("QUERY_STRING") else ""), headers, body)
        start_response(f"{status} {HTTPStatus(status).phrase}", [(k, v) for k, v in hdrs.items()] + [("Content-Length", str(len(payload)))])
        try:
            return [payload]
        finally:
            sweep_maybe()
    wsgi.app, wsgi.worker, wsgi.queue, wsgi.sweep = app, worker, queue, sweep_maybe
    return wsgi
