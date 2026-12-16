"""Local load model for burst fairness. EVERYTHING here is LOCAL: DynamoDB Local, ElasticMQ, the real sandboxed judge in Docker containers on this
machine, simulated browsers that are Python threads making the same HTTP requests the page makes. Nothing is AWS."""
import collections
import contextlib
import random
import re
import statistics
import threading
import time

from boardlib import board_table, independent_standings
from httplib import Client
from verdict_svc.devstack import Stack

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
AC = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"
TLE = "while True:\n    pass\n"                  # a flooder's cheapest way to cost the judge about 1 CPU-second per submission
READS = {"GetItem", "Query", "Scan", "BatchGetItem"}
SUPPORTED = READS | {"PutItem", "UpdateItem", "DeleteItem", "TransactWriteItems"}


class Meter:
    """Counts DynamoDB calls and the capacity DynamoDB LOCAL reports for them, per tag (route or 'worker').
    Local capacity numbers are the emulator's accounting: not proof of what real DynamoDB would charge."""
    def __init__(self, client):
        self.lock, self.tl = threading.Lock(), threading.local()
        self.data = collections.defaultdict(lambda: collections.defaultdict(float))
        client.meta.events.register("provide-client-params.dynamodb", self._params)
        client.meta.events.register("after-call.dynamodb", self._after)

    def _params(self, params, model, **kw):
        if model.name in SUPPORTED:
            params.setdefault("ReturnConsumedCapacity", "TOTAL")

    def _after(self, parsed, model, **kw):
        cc = parsed.get("ConsumedCapacity")
        units = sum(x["CapacityUnits"] for x in cc) if isinstance(cc, list) else (cc or {}).get("CapacityUnits", 0.0)
        tag = getattr(self.tl, "tag", "untagged")
        with self.lock:
            d = self.data[tag]
            d["rcu" if model.name in READS else "wcu"] += units
            d["calls"] += 1
            d["calls:" + model.name] += 1

    @contextlib.contextmanager
    def tag(self, name):
        old = getattr(self.tl, "tag", None)
        self.tl.tag = name
        try:
            yield
        finally:
            self.tl.tag = old

    def reset(self):
        with self.lock:
            self.data.clear()


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else None


def summarize(xs):
    return {"n": len(xs), "min": round(min(xs), 2), "median": round(statistics.median(xs), 2), "p90": round(pct(xs, 0.9), 2), "max": round(max(xs), 2)} if xs else {"n": 0}


def run_scenario(emulators, *, ordinary, flooder, limiter, workers=4, seed=1, flood_max_accepted=100, flood_seconds=20.0, poll_s=2.0, crowd_window_s=3.0,
                 judge="container", fake_delay=0.0, min_interval_s=0):
    s = Stack(emulators["ddb"], emulators["sqs"], judge=judge, workers=workers, ttl_s=5.0, config_ttl_s=5.0, reject_ttl_s=2.0, fake_delay=fake_delay, advancing_clock=bool(min_interval_s)).start()
    ok_src, flood_src = (AC, TLE) if judge == "container" else ("AC", "TLE")
    try:
        s.store._update_contest("demo", "SET max_outstanding = :m, min_interval_s = :i", {":m": 2 if limiter else 0, ":i": min_interval_s})
        users = [f"p{i:02d}" for i in range(ordinary)]
        for u in users + (["flood"] if flooder else []):
            s.store.register("demo", u, u)
        clients = {u: Client(s.url).login(u) for u in users + (["flood"] if flooder else [])}

        meter = Meter(s.store.c)
        orig_handle = s.app.handle

        def handle(method, path, headers, body=b""):
            with meter.tag(f"{method} {UUID.sub('<id>', path.split('?')[0])}"):
                return orig_handle(method, path, headers, body)
        s.app.handle = handle
        for w in s.workers:
            op = w.process
            w.process = (lambda op: lambda msg: _in_tag(meter, "worker", op, msg))(op)
        ev, applied, judged = collections.defaultdict(dict), collections.Counter(), collections.Counter()
        orig_claim, orig_complete = s.store.claim, s.store.complete

        def claim(sid, token, lease_s, now=None):
            r = orig_claim(sid, token, lease_s, now)
            if r[0] == "claimed":
                ev[sid].setdefault("claim", time.monotonic())
            return r

        def complete(sid, token, verdict, now=None, max_tries=20):
            r = orig_complete(sid, token, verdict, now, max_tries)
            if r == "applied":
                ev[sid]["done"] = time.monotonic(); applied[sid] += 1
            return r
        s.store.claim, s.store.complete = claim, complete
        for j in s.judges:
            inner = j.inner.judge
            j.inner.judge = (lambda inner: lambda event: (judged.update([event["id"]]), inner(event))[1])(inner)
        meter.reset()

        rng = random.Random(seed)
        t0 = time.monotonic()
        res, lock, stop = {}, threading.Lock(), threading.Event()
        flood = {"accepted": [], "rejected": 0, "other": 0, "attempts": 0}

        def contestant(u, delay):
            time.sleep(delay)
            c = clients[u]
            t_sub = time.monotonic()
            st, _, js, _ = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": ok_src})
            r = {"user": u, "status": st, "t_sub": t_sub, "ack_s": time.monotonic() - t_sub}
            if st == 202:
                r["id"] = js["id"]; ev[js["id"]]["t_sub"] = t_sub
                tick = 0
                while not stop.is_set():                   # what the open page does: leaderboard every 2 s; own submission every 2 s for 10 s, then every ~5 s
                    time.sleep(poll_s)
                    tick += 1
                    c.req("GET", "/api/board")
                    if time.monotonic() - t_sub < 10 or tick % 3 == 0:
                        sub = c.req("GET", f"/api/submissions/{js['id']}")[2]
                        if sub and sub.get("status") == "DONE":
                            r["seen_s"] = time.monotonic() - t_sub
                            break
            with lock:
                res[u] = r

        def flood_thread(i):
            c = Client(s.url); c.cookie = clients["flood"].cookie
            while not stop.is_set() and time.monotonic() - t0 < flood_seconds:
                with lock:
                    if len(flood["accepted"]) >= flood_max_accepted:
                        return
                    flood["attempts"] += 1
                t_sub = time.monotonic()
                st, _, js, _ = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": flood_src})
                with lock:
                    if st == 202:
                        flood["accepted"].append(js["id"]); ev[js["id"]]["t_sub"] = t_sub
                    elif st == 429:
                        flood["rejected"] += 1
                    else:
                        flood["other"] += 1
                if st == 429:
                    time.sleep(0.05)

        threads = [threading.Thread(target=contestant, args=(u, 0.5 + rng.uniform(0, crowd_window_s))) for u in users]
        if flooder:
            threads += [threading.Thread(target=flood_thread, args=(i,)) for i in range(4)]
        [t.start() for t in threads]
        [t.join(180) for t in threads]
        accepted = [r["id"] for r in res.values() if r.get("id")] + flood["accepted"]
        end = time.time() + 180
        while time.time() < end and any(s.store.get_meta(i)["status"] != "DONE" for i in accepted):
            time.sleep(0.5)
        stop.set()
        wall = time.monotonic() - t0
        time.sleep(0.5)

        # ---------------- invariants -----------------
        metas = {m["id"]: m for m in s.scan("SUB#") if m["SK"] == "META"}
        inv = {"accepted": len(accepted), "metas_in_db": len(metas), "all_done": all(metas[i]["status"] == "DONE" for i in accepted),
               "lost": [i for i in accepted if i not in metas or metas[i]["status"] != "DONE"],
               "completed_more_than_once": [i for i in accepted if applied[i] != 1],
               "judge_calls": sum(judged.values()), "redelivered_judgements": sum(judged.values()) - len(accepted),
               "rejected_429": flood["rejected"] + sum(1 for r in res.values() if r["status"] == 429),
               "other_statuses": flood["other"] + sum(1 for r in res.values() if r["status"] not in (202, 429)),
               "slots_left": {u: s.store.outstanding("demo", u, consistent=True) for u in users + (["flood"] if flooder else []) if s.store.outstanding("demo", u, consistent=True)}}
        rows = [r for r in s.scan("STAND#")]
        scoring = sum(1 for m in metas.values() if m.get("verdict") in ("AC", "WA", "TLE", "MLE", "RE"))
        inv["ledger_entries"] = sum(len(l) for r in rows for l in r["ledger"].values())
        inv["scoring_verdicts"] = scoring
        inv["ver_sum"] = sum(r["ver"] for r in rows)
        contest = s.store.get_contest("demo")
        board = s.cache.get("full", admin=True) if (s.cache.invalidate() or True) else None
        mine = {u: v for u, v in board_table(board).items() if v[0]}
        theirs = {u: v for u, v in independent_standings(s, contest, public=False, now=s.clock()).items() if v[0]}
        inv["board_matches_recomputation"] = mine == theirs
        inv["scored_twice_or_missed"] = not (inv["ledger_entries"] == inv["scoring_verdicts"] == inv["ver_sum"])

        # ---------------- timings (ordinary contestants only) -----------------
        ords = [r for r in res.values() if r.get("id")]
        start_wait = [ev[r["id"]]["claim"] - r["t_sub"] for r in ords if "claim" in ev[r["id"]]]
        verdict_wait = [ev[r["id"]]["done"] - r["t_sub"] for r in ords if "done" in ev[r["id"]]]
        seen = [r["seen_s"] for r in ords if "seen_s" in r]
        flood_done = [ev[i]["done"] - ev[i]["t_sub"] for i in flood["accepted"] if "done" in ev[i]]
        out = {"wall_s": round(wall, 1), "ordinary": len(users), "workers": workers, "limiter": limiter, "min_interval_s": min_interval_s, "judge": judge if judge == "container" else f"FAKE judge, synthetic service time {fake_delay} s",
               "ordinary_wait_to_start_s": summarize(start_wait), "ordinary_time_to_verdict_s": summarize(verdict_wait),
               "ordinary_verdict_seen_by_poll_s": summarize(seen), "ordinary_submit_ack_s": summarize([r["ack_s"] for r in res.values() if r["status"] == 202]),
               "flooder": {"attempts": flood["attempts"], "accepted": len(flood["accepted"]), "rejected_429": flood["rejected"], "time_to_verdict_s": summarize(flood_done)} if flooder else None,
               "invariants": inv,
               "capacity_local": {k: {m: round(v, 1) for m, v in d.items()} for k, d in meter.data.items()},
               "estimator": estimator_eval(ev, workers),
               "_raw": {"start_wait": start_wait, "verdict_wait": verdict_wait}}
        return out
    finally:
        s.close()


def _in_tag(meter, tag, fn, *a):
    with meter.tag(tag):
        return fn(*a)


def estimator_eval(ev, workers):
    """Would 'jobs ahead x mean job time / workers' have predicted the wait to START judging? `ahead` is what a count of unfinished
    submissions submitted earlier could know at the moment each one arrived. Two variants for the mean job time:
      learned: the running mean of jobs that had FINISHED before this one arrived (what the system could know; undefined if none had)
      oracle:  the true mean job time over the whole run (what we would need to KNOW, e.g. from earlier real measurements)"""
    subs = sorted((v for v in ev.values() if "t_sub" in v and "claim" in v and "done" in v), key=lambda v: v["t_sub"])
    true_mean = statistics.mean(v["done"] - v["claim"] for v in subs) if subs else None
    learned, oracle = [], []
    for v in subs:
        t = v["t_sub"]
        ahead = sum(1 for o in subs if o["t_sub"] < t and o["claim"] > t)
        actual = v["claim"] - t
        oracle.append((ahead * true_mean / workers, actual))
        finished = [o["done"] - o["claim"] for o in subs if o["done"] < t]
        if finished:
            learned.append((ahead * statistics.mean(finished) / workers, actual))

    def stats(pairs):
        if not pairs:
            return None
        errs = [abs(p - a) for p, a in pairs]
        return {"n": len(pairs), "median_abs_error_s": round(statistics.median(errs), 2), "p90_abs_error_s": round(pct(errs, 0.9), 2),
                "share_within_2s": round(sum(1 for e in errs if e <= 2.0) / len(errs), 2),
                "actual_start_wait_median_s": round(statistics.median([a for _, a in pairs]), 2), "actual_start_wait_p90_s": round(pct([a for _, a in pairs], 0.9), 2)}
    return {"learned": stats(learned), "oracle": stats(oracle), "true_mean_job_s": round(true_mean, 3) if true_mean else None}
