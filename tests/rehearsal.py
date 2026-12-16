"""LOCAL rehearsal of a 60-person contest: synchronized opening burst, a window of normal submissions, a burst just before the freeze, a burst during the
freeze, then the final unfreeze. EVERYTHING is local: DynamoDB Local + ElasticMQ + the real sandboxed judge in Docker on this machine, 60 simulated browsers
(Python threads making the same HTTP requests the page makes), DynamoDB throughput SIMULATED by verdict_svc.throttle_sim (25 RCU / 25 WCU, no banked burst).
Contest time is the dev stack's simulated clock, moved between phases; each phase's LOAD is real wall-clock time, so rates are honest but the 2.5-hour contest
is NOT replayed in real time (the quiet stretches between phases are skipped)."""
import collections
import json
import random
import statistics
import threading
import time
import uuid

from boardlib import board_table, independent_standings
from httplib import Client
from loadlib import UUID, pct, summarize
from verdict_svc.contest_config import COLLEGE_CONTEST
from verdict_svc.devstack import END, START, Stack

FREEZE = END - COLLEGE_CONTEST["freeze_min"] * 60
PY_AC = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"
PY_WA = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b + 1)\n"
PY_RE = "print(1 // 0)\n"
PY_TLE = "while True:\n    pass\n"
CPP_AC = "#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<std::endl;}\n"
MIX = [(0.55, "python", PY_AC, "AC"), (0.25, "python", PY_WA, "WA"), (0.05, "python", PY_RE, "RE"), (0.05, "python", PY_TLE, "TLE"), (0.10, "cpp", CPP_AC, "AC")]
LOST_WAIT_S = 5.0          # ASSUMED: how long a student stares at a spinner before concluding "no answer" and pressing Submit again (the page's own limit is 20 s)
RETRY_HUMAN_S = (2.0, 4.0) # ASSUMED: how long a student takes to read the "busy" message and press Submit again
MAX_TRIES = 12             # a student gives up after this many presses for one submission


def pick(rng):
    r, acc = rng.random(), 0.0
    for w, lang, src, kind in MIX:
        acc += w
        if r <= acc:
            return lang, src, kind
    return MIX[0][1:]


class Rehearsal:
    def __init__(self, emulators, *, throttle=True, workers=6, api_attempts=None, worker_attempts=10, seed=7, contestants=60, normal_window_s=150.0, normal_mean_gap_s=180.0,
                 burst_window_s=3.0, board_watchers=30, lost_per_burst=4, doubleclick_per_burst=3, label=""):
        self.cfg = dict(throttle=throttle, workers=workers, api_attempts=api_attempts or 10, worker_attempts=worker_attempts, seed=seed, contestants=contestants, normal_window_s=normal_window_s,
                        normal_mean_gap_s=normal_mean_gap_s, burst_window_s=burst_window_s, board_watchers=board_watchers, lost_per_burst=lost_per_burst,
                        doubleclick_per_burst=doubleclick_per_burst, label=label)
        self.users = [(f"p{i:02d}", f"Student {i:02d}") for i in range(contestants)]
        self.s = Stack(emulators["ddb"], emulators["sqs"], judge="container", workers=workers, ttl_s=5.0, config_ttl_s=5.0, reject_ttl_s=2.0, advancing_clock=True,
                       users=self.users, contest_config=COLLEGE_CONTEST, ddb_max_attempts=api_attempts, visibility_s=60, lease_s=60,
                       worker_ddb_attempts=worker_attempts).start()
        self.rng = random.Random(seed)
        self.clients = {u: Client(self.s.url).login(u) for u, _ in self.users}
        self.org = Client(self.s.url).login("olga")
        self.events = collections.defaultdict(dict)        # submission id -> {claim, done} (monotonic times, from the real store calls)
        self.applied, self.judged = collections.Counter(), collections.Counter()
        self.records = []                                  # one per student click-sequence
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.phases = []
        self._hook()
        self.t0 = time.monotonic()
        self.s.throttle.enabled = throttle
        self.s.throttle.t0 = self.t0
        self.s.throttle.last = time.monotonic()

    # ------------------------------------------------------------------------------------------------------ plumbing
    def _hook(self):
        s, ev = self.s, self.events
        th = s.throttle
        orig_handle = s.app.handle

        def handle(method, path, headers, body=b""):
            with th.tag(f"{method} {UUID.sub('<id>', path.split('?')[0])}"):
                return orig_handle(method, path, headers, body)
        s.app.handle = handle
        for w in s.workers:
            op = w.process
            w.process = (lambda op: lambda msg: _tagged(th, "worker", op, msg))(op)
        ws = s.worker_store
        oc, ocomp = ws.claim, ws.complete

        def claim(sid, token, lease_s, now=None):
            r = oc(sid, token, lease_s, now)
            if r[0] == "claimed":
                ev[sid].setdefault("claim", time.monotonic())
            return r

        def complete(sid, token, verdict, now=None, max_tries=20):
            r = ocomp(sid, token, verdict, now, max_tries)
            if r == "applied":
                ev[sid]["done"] = time.monotonic(); self.applied[sid] += 1
            return r
        ws.claim, ws.complete = claim, complete
        of = ws.fail

        def fail(sid, *a, **k):
            r = of(sid, *a, **k)
            ev[sid]["done"] = time.monotonic(); ev[sid]["failed"] = True
            return r
        ws.fail = fail
        for j in s.judges:
            inner = j.inner.judge
            j.inner.judge = (lambda inner: lambda event: (self.judged.update([event["id"]]), inner(event))[1])(inner)

    def now(self):
        return time.monotonic() - self.t0

    # ------------------------------------------------------------------------------------------------------ one student, one submission
    def student(self, user, phase, delay, plan="plain"):
        """What a person does: click, wait for a confirmation (the submission id), press again if told 'busy' or if nothing came back, then watch the page poll."""
        rng = random.Random(f"{self.cfg['seed']}-{user}-{phase}")
        time.sleep(delay)
        lang, src, kind = pick(rng)
        c, cid = self.clients[user], str(uuid.uuid4())
        body = {"label": "A", "lang": lang, "source": src, "client_id": cid}
        rec = {"user": user, "phase": phase, "plan": plan, "client_id": cid, "kind": kind, "_body": body, "t_click": self.now(), "tries": [], "confirmed": None, "sid": None}
        t_click = time.monotonic()
        for n in range(1, MAX_TRIES + 1):
            t = time.monotonic()
            if plan == "doubleclick" and n == 1:                                    # two presses at once, same id
                out = []
                ts = [threading.Thread(target=lambda: out.append(c.req("POST", "/api/submissions", body))) for _ in range(2)]
                [x.start() for x in ts]; [x.join() for x in ts]
                oks = [o for o in out if o[0] == 202]
                rec["double"] = [(o[0], (o[2] or {}).get("id"), (o[2] or {}).get("created")) for o in out]
                st, js = (202, oks[0][2]) if oks else (out[0][0], out[0][2])
            else:
                st, _, js, _ = c.req("POST", "/api/submissions", body)
                if plan == "lost" and "lost_sid" not in rec and st == 202:          # the FIRST time the server accepts it, the answer never reaches the page
                    rec["tries"].append({"n": n, "t": round(t - t_click, 2), "status": "LOST (server said 202, student never saw it)", "took_s": round(time.monotonic() - t, 2)})
                    rec["lost_sid"] = js["id"]
                    time.sleep(LOST_WAIT_S)
                    continue
            rec["tries"].append({"n": n, "t": round(t - t_click, 2), "status": st, "took_s": round(time.monotonic() - t, 2), "error": (js or {}).get("error")})
            if st == 202:
                rec["confirmed"] = time.monotonic() - t_click; rec["sid"] = js["id"]; rec["created_by_this_try"] = js["created"]
                break
            wait = max((js or {}).get("retry_after_s", 0), 0) if st in (429, 503) else 0
            time.sleep(max(wait, rng.uniform(*RETRY_HUMAN_S)))
        rec["click_to_confirmed_s"] = rec["confirmed"]
        if rec["sid"]:
            t_conf = time.monotonic()
            rec["t_conf"] = t_conf
            tick = 0                                                                # the page: own submission every 2 s for 10 s, then every 5 s
            while not self.stop.is_set():
                time.sleep(2.0 if time.monotonic() - t_conf < 10 else 5.0)
                st, _, sub, _ = c.req("GET", f"/api/submissions/{rec['sid']}")
                tick += 1
                rec["polls"] = tick
                if st == 200 and sub.get("status") == "DONE":
                    rec["seen_s"] = time.monotonic() - t_conf
                    rec["seen_verdict"] = sub["verdict"]
                    break
        with self.lock:
            self.records.append(rec)

    def board_watcher(self, user, until):
        c = self.clients[user]
        while not self.stop.is_set() and time.monotonic() < until:
            c.req("GET", "/api/board")
            time.sleep(2.0)

    # ------------------------------------------------------------------------------------------------------ phases
    def run_phase(self, name, clock_t, starts, plans=None, settle_s=240.0):
        s = self.s
        s.clock.set(clock_t)
        t_start = self.now()
        recs_before = len(self.records)
        threads = []
        for (user, delay), plan in zip(starts, plans or ["plain"] * len(starts)):
            threads.append(threading.Thread(target=self.student, args=(user, name, delay, plan)))
        until = time.monotonic() + (max(d for _, d in starts) if starts else 0) + settle_s
        for u, _ in self.users[: self.cfg["board_watchers"]]:
            t = threading.Thread(target=self.board_watcher, args=(u, until), daemon=True); t.start()
        [t.start() for t in threads]
        [t.join(settle_s + 60) for t in threads]
        sids = [r["sid"] for r in self.records[recs_before:] if r["sid"]]
        end = time.monotonic() + settle_s
        while time.monotonic() < end:
            with s.throttle.bypass():                                              # the harness's own reads are not load on the system under test
                if all(s.store.get_meta(i, consistent=True)["status"] == "DONE" for i in sids):
                    break
            time.sleep(1.0)
        self.phases.append({"name": name, "contest_clock": clock_t, "t_start": t_start, "t_end": self.now(), "students": len(starts)})

    def burst(self, name, clock_t):
        users = [u for u, _ in self.users]
        c = self.cfg
        order = users[:]; self.rng.shuffle(order)
        plans = ["plain"] * len(users)
        for i in range(c["lost_per_burst"]):
            plans[i] = "lost"
        for i in range(c["lost_per_burst"], c["lost_per_burst"] + c["doubleclick_per_burst"]):
            plans[i] = "doubleclick"
        starts = [(u, self.rng.uniform(0, c["burst_window_s"])) for u in order]
        self.run_phase(name, clock_t, starts, plans)

    def normal(self, name, clock_t):
        c, starts = self.cfg, []
        for u, _ in self.users:
            t = self.rng.expovariate(1 / c["normal_mean_gap_s"])
            while t < c["normal_window_s"]:
                starts.append((u, t)); t += max(20.0, self.rng.expovariate(1 / c["normal_mean_gap_s"]))   # a person waits for the verdict and thinks first
        self.run_phase(name, clock_t, sorted(starts, key=lambda x: x[1]), settle_s=120.0)

    def run(self):
        self.burst("1_opening_burst", START + 5)
        self.normal("2_normal", START + 3600)
        self.burst("3_closing_burst_before_freeze", FREEZE - 20)
        self.burst("4_burst_during_freeze", FREEZE + 120)
        return self.finish()

    # ------------------------------------------------------------------------------------------------------ end of contest + checks
    def finish(self):
        s = self.s
        self.stop.set()
        time.sleep(0.5)
        s.throttle.enabled = False                                                 # the checks below read the raw records; they are not part of the load
        contest = s.store.get_contest("demo")
        s.clock.set(END + 60)
        s.cache.invalidate()
        anyc = self.clients["p00"]
        st, _, before, _ = anyc.req("GET", "/api/board")
        public_frozen = {u: v for u, v in board_table(before).items() if v[0]}
        expect_frozen = {u: v for u, v in independent_standings(s, contest, public=True, now=s.clock()).items() if v[0]}
        st, _, js, _ = self.org.req("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})
        unfreeze_status = st
        s.cache.invalidate()
        st, _, after, _ = anyc.req("GET", "/api/board")
        public_after = {u: v for u, v in board_table(after).items() if v[0]}
        raw = {u: v for u, v in independent_standings(s, contest, public=False, now=s.clock()).items() if v[0]}
        metas = {m["id"]: m for m in s.scan("SUB#") if m["SK"] == "META"}
        confirmed = {r["sid"] for r in self.records if r["sid"]}
        client_ids = collections.Counter(r["client_id"] for r in self.records)
        by_cid = {r["client_id"]: r for r in self.records}
        unconfirmed = sorted(set(metas) - confirmed)
        unexplained = [i for i in unconfirmed if i not in by_cid or by_cid[i]["sid"]]
        one_more_press = {}
        for i in unconfirmed:                                                      # a student who gave up presses Submit once more (same client_id, load is over)
            r = by_cid.get(i)
            if r:
                st2, _, js2, _ = self.clients[r["user"]].req("POST", "/api/submissions", r["_body"])
                one_more_press[i] = (st2, js2.get("id") == i, js2.get("created"))
        stored_by_client_id = collections.Counter(m.get("client_id", m["id"]) for m in metas.values())
        rows = list(s.scan("STAND#"))
        scoring = sum(1 for m in metas.values() if m.get("verdict") in ("AC", "WA", "TLE", "MLE", "RE"))
        ledger = sum(len(l) for r in rows for l in r["ledger"].values())
        ie = [m["id"] for m in metas.values() if m.get("verdict") == "IE"]
        inv = {
            "click_sequences": len(self.records),
            "confirmed_to_students": len(confirmed),
            "gave_up_never_confirmed": sum(1 for r in self.records if not r["sid"]),
            "submissions_in_database": len(metas),
            "stored_but_student_never_confirmed": unconfirmed,
            "stored_but_never_confirmed_and_unexplained": unexplained,
            "one_more_press_after_giving_up_returns_the_same_submission": all(v == (202, True, False) for v in one_more_press.values()),
            "client_ids_with_more_than_one_submission": [k for k, v in stored_by_client_id.items() if v > 1],
            "retried_click_sequences": sum(1 for r in self.records if len(r["tries"]) > 1),
            "every_confirmed_submission_is_DONE": all(metas.get(i, {}).get("status") == "DONE" for i in confirmed),
            "not_done": [i for i in metas if metas[i]["status"] != "DONE"],
            "completed_more_than_once": [i for i in metas if self.applied[i] > 1],
            "internal_errors_IE": len(ie),
            "judge_calls": sum(self.judged.values()),
            "redelivered_judgements": sum(self.judged.values()) - len(metas),
            "ledger_entries": ledger, "scoring_verdicts": scoring, "ver_sum": sum(r["ver"] for r in rows),
            "slots_left": {u: s.store.outstanding("demo", u, consistent=True) for u, _ in self.users if s.store.outstanding("demo", u, consistent=True)},
            "unfreeze_http_status": unfreeze_status,
            "public_board_while_frozen_matches_freeze_time_recomputation": public_frozen == expect_frozen,
            "public_board_differs_from_final_while_frozen": public_frozen != raw,
            "final_board_matches_raw_records": public_after == raw,
            "final_board_rows": len(public_after),
            "lost_confirmations_that_happened": sum(1 for r in self.records if "lost_sid" in r),
            "lost_then_retry_returned_the_same_submission": all(r["sid"] == r["lost_sid"] and r["tries"][-1]["status"] == 202 and not r["created_by_this_try"] for r in self.records if "lost_sid" in r and r["sid"]),
            "lost_and_still_unconfirmed_after_12_presses": sum(1 for r in self.records if "lost_sid" in r and not r["sid"]),
            "doubleclicks_with_an_accepted_press": sum(1 for r in self.records if any(x[0] == 202 for x in r.get("double", []))),
            "doubleclicks_made_exactly_one_submission": all(len({x[1] for x in r["double"] if x[0] == 202}) == 1 and sum(1 for x in r["double"] if x[0] == 202 and x[2]) <= 1
                                                            for r in self.records if any(x[0] == 202 for x in r.get("double", []))),
            "board_diff_if_any": {"frozen_vs_recomputed": {u: [public_frozen.get(u), expect_frozen.get(u)] for u in set(public_frozen) | set(expect_frozen) if public_frozen.get(u) != expect_frozen.get(u)},
                                  "final_vs_raw": {u: [public_after.get(u), raw.get(u)] for u in set(public_after) | set(raw) if public_after.get(u) != raw.get(u)}},
        }
        inv["ok"] = bool(inv["every_confirmed_submission_is_DONE"] and not inv["stored_but_never_confirmed_and_unexplained"] and inv["one_more_press_after_giving_up_returns_the_same_submission"]
                         and not inv["client_ids_with_more_than_one_submission"] and inv["lost_then_retry_returned_the_same_submission"] and inv["doubleclicks_made_exactly_one_submission"]
                         and not inv["completed_more_than_once"] and inv["ledger_entries"] == inv["scoring_verdicts"] == inv["ver_sum"] and inv["final_board_matches_raw_records"]
                         and inv["public_board_while_frozen_matches_freeze_time_recomputation"] and not inv["slots_left"] and not inv["not_done"] and inv["unfreeze_http_status"] == 200)
        for r in self.records:
            r.pop("_body", None)
        return {"config": self.cfg, "phases": self.phases, "timings": self.timings(), "throttle": self.throttle_report(), "invariants": inv, "examples": self.examples(),
                "records": self.records}

    # ------------------------------------------------------------------------------------------------------ numbers
    def timings(self):
        out = {}
        for ph in [p["name"] for p in self.phases] + ["ALL"]:
            rs = [r for r in self.records if (ph == "ALL" or r["phase"] == ph)]
            conf = [r["click_to_confirmed_s"] for r in rs if r["sid"]]
            first = [r["tries"][0]["took_s"] for r in rs if r["tries"]]
            # A verdict can exist BEFORE the student learns the id (lost confirmation, double click): that waits 0 s after confirmation. Counted separately.
            v_done = [max(0.0, self.events[r["sid"]]["done"] - r["t_conf"]) for r in rs if r["sid"] and "done" in self.events[r["sid"]]]
            early = sum(1 for r in rs if r["sid"] and "done" in self.events[r["sid"]] and self.events[r["sid"]]["done"] < r["t_conf"])
            started = [max(0.0, self.events[r["sid"]]["claim"] - r["t_conf"]) for r in rs if r["sid"] and "claim" in self.events[r["sid"]]]
            seen = [r["seen_s"] for r in rs if "seen_s" in r]
            total = [self.events[r["sid"]]["done"] - (r["t_conf"] - r["click_to_confirmed_s"]) for r in rs if r["sid"] and "done" in self.events[r["sid"]]]
            out[ph] = {"submissions": len(rs), "clicks_needing_more_than_one_press": sum(1 for r in rs if len(r["tries"]) > 1),
                       "gave_up": sum(1 for r in rs if not r["sid"]), "verdict_already_existed_when_id_confirmed": early,
                       "first_press_response_s": summarize(first), "click_to_confirmed_id_s": summarize(conf),
                       "confirmed_id_to_judging_started_s": summarize(started), "confirmed_id_to_verdict_s": summarize(v_done),
                       "confirmed_id_to_verdict_seen_by_page_s": summarize(seen), "click_to_verdict_total_s": summarize(total),
                       "presses_per_click": summarize([float(len(r["tries"])) for r in rs]) if rs else {}}
        return out

    def throttle_report(self):
        th = self.s.throttle
        rep = th.summary()
        per_phase = {}
        for p in self.phases:
            a, b = int(p["t_start"]), int(p["t_end"]) + 1
            secs = [th.per_second[k] for k in range(a, b) if k in th.per_second]
            per_phase[p["name"]] = {"seconds": b - a, "write_units_admitted": round(sum(x["w"] for x in secs), 1), "read_units_admitted": round(sum(x["r"] for x in secs), 1),
                                    "peak_write_units_in_a_second": round(max((x["w"] for x in secs), default=0), 1),
                                    "seconds_write_saturated": sum(1 for x in secs if x["w"] >= 22.5), "throttled_attempts": sum(x["throttled"] for x in secs),
                                    "avg_write_units_per_second": round(sum(x["w"] for x in secs) / max(1, b - a), 1)}
        rep["per_phase"] = per_phase
        rep["worker_exceptions_that_returned_the_message_to_the_queue"] = dict(self.s.worker_errors)
        rep["board_cache"] = {"refreshes": self.s.cache.refreshes, "refresh_refused_by_throttle": self.s.cache.refresh_throttled, "stale_board_served": self.s.cache.stale_served}
        rep["judge_workers_stats"] = {k: sum(w.stats[k] for w in self.s.workers) for k in self.s.workers[0].stats}
        rep["note"] = "SIMULATED 25 RCU / 25 WCU, 1 s bucket, no banked burst; write cost by documented rules (UNVERIFIED on AWS); see services/verdict_svc/throttle_sim.py"
        return rep

    def examples(self):
        def tl(r):
            return {"user": r["user"], "phase": r["phase"], "plan": r["plan"], "kind": r["kind"], "presses": r["tries"], "click_to_confirmed_s": None if r["confirmed"] is None else round(r["confirmed"], 2),
                    "confirmed_to_verdict_s": (round(self.events[r["sid"]]["done"] - r["t_conf"], 2) if r["sid"] and "done" in self.events[r["sid"]] else None),
                    "page_saw_verdict_after_s": round(r["seen_s"], 2) if "seen_s" in r else None}
        thr = sorted((r for r in self.records if sum(1 for t in r["tries"] if t["status"] == 503) >= 1), key=lambda r: -(r["confirmed"] or 999))
        lost = [r for r in self.records if "lost_sid" in r]
        dbl = [r for r in self.records if r["plan"] == "doubleclick"]
        return {"throttled_first_click_slowest": [tl(r) for r in thr[:2]], "throttled_first_click_count": len(thr), "lost_confirmation": [tl(r) for r in lost[:2]],
                "doubleclick": [tl(r) for r in dbl[:1]]}

    def close(self):
        self.stop.set()
        self.s.close()


def _tagged(th, tag, fn, *a):
    with th.tag(tag):
        return fn(*a)
