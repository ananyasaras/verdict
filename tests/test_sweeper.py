"""Sweeper: recover submissions that were saved but never enqueued, with NO client retry. Local emulators only (no AWS)."""
import os
import signal
import subprocess
import sys
import threading
import time

import pytest
import verdict_svc
from verdict_svc import api
from verdict_svc.backends import FakeJudge
from verdict_svc.sweeper import Sweeper
from verdict_svc.worker import Worker

pytestmark = pytest.mark.local_aws
PROBLEMS = {"A": {"tests": [{"input": "", "expected": ""}]}}
CODE_ROOT = os.path.dirname(os.path.dirname(verdict_svc.__file__))

# The API process: writes the submission, then dies (SIGKILL) at the moment it would send the queue message.
DYING_API = """
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from verdict_svc import api, store as st
class DyingQueue:
    def send(self, sid):
        os.kill(os.getpid(), signal.SIGKILL)
s = st.Store(st.make_client(sys.argv[2]), sys.argv[3])
api.submit(s, DyingQueue(), contest="c1", contest_start=int(sys.argv[4]), user=sys.argv[5], problem="A", lang="python",
           source=sys.argv[6], submission_id=sys.argv[7])
"""


def stranded(env, sid, source="AC", user="u1", age_s=0, contest_start=None):
    """Run the API in a real process that is killed after the DB write and before the enqueue. Nobody retries."""
    start = contest_start or int(time.time()) - 600
    p = subprocess.run([sys.executable, "-c", DYING_API, CODE_ROOT, env.urls["ddb"], env.table, str(start), user, source, sid],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == -signal.SIGKILL, (p.returncode, p.stderr[-300:])
    return start


def mk_worker(env, backend, name="w", lease_s=60):
    return Worker(env.store, env.queue, backend, lambda p, b=None: PROBLEMS[p], lease_s=lease_s, name=name)


def drain(env, workers, timeout=30):
    stop = threading.Event()

    def loop(w):
        while not stop.is_set():
            w.run_once(wait_s=1)
    ts = [threading.Thread(target=loop, args=(w,)) for w in workers]
    [t.start() for t in ts]
    ok = env.wait_idle(timeout)
    stop.set(); [t.join(10) for t in ts]
    assert ok


def markers(env):
    return env.scan("PEND")


def standing(env, user="u1"):
    return env.store.get_standing("c1", user, "A")


# ---------------------------------------------------------------------------------------------------------------------
def test_acceptance_api_dies_before_enqueue_and_nobody_retries(make_env):
    env = make_env(visibility_s=3)
    start = stranded(env, "stranded-1", "AC")
    meta = env.store.get_meta("stranded-1")
    assert meta["status"] == "PENDING"                                   # saved...
    assert env.queue.depth() == {"visible": 0, "in_flight": 0}           # ...but no message exists anywhere
    assert len(markers(env)) == 1 and standing(env) is None

    sweeper = Sweeper(env.store, env.queue, grace_s=2)
    s0 = sweeper.run_once()                                              # inside the grace period: leave it alone
    assert (s0["overdue"], s0["requeued"]) == (0, 0) and env.queue.depth()["visible"] == 0
    time.sleep(2.3)
    s1 = sweeper.run_once()
    assert (s1["overdue"], s1["requeued"]) == (1, 1)
    assert env.queue.depth()["visible"] == 1

    judge = FakeJudge()
    drain(env, [mk_worker(env, judge)])
    m = env.store.get_meta("stranded-1")
    assert m["status"] == "DONE" and m["verdict"] == "AC" and m["attempt"] == 1
    assert judge.calls == ["stranded-1"]                                 # one verdict
    st = standing(env)
    assert st["ver"] == 1 and list(st["ledger"]) == ["stranded-1"] and st["solved"]   # one score update
    assert 0 <= st["penalty"] <= 11                                      # minutes since contest start: ~10 (clock-dependent), not asserted exactly
    assert markers(env) == []                                            # nothing left to sweep
    assert sweeper.run_once()["overdue"] == 0


def test_late_original_message_after_recovery_changes_nothing(make_env):
    env = make_env(visibility_s=3)
    stranded(env, "stranded-2", "AC")
    sweeper = Sweeper(env.store, env.queue, grace_s=1)
    time.sleep(1.3); assert sweeper.run_once()["requeued"] == 1
    judge = FakeJudge()
    w = mk_worker(env, judge)
    drain(env, [w])
    before_meta, before_st = env.store.get_meta("stranded-2"), standing(env)
    assert before_meta["status"] == "DONE"
    env.queue.send("stranded-2")                                         # the ORIGINAL message finally shows up (e.g. delayed send)
    env.queue.send("stranded-2")
    drain(env, [w])
    assert env.store.get_meta("stranded-2") == before_meta and standing(env) == before_st
    assert judge.calls == ["stranded-2"] and w.stats["dup_done"] >= 2
    assert markers(env) == []


def test_original_message_arriving_while_recovery_is_running_is_busy_not_a_second_judge(make_env):
    env = make_env(visibility_s=2)
    stranded(env, "stranded-3", "AC")
    time.sleep(1.2)
    assert Sweeper(env.store, env.queue, grace_s=1).run_once()["requeued"] == 1
    gate = threading.Event()
    judge = FakeJudge(gate=gate)
    a = mk_worker(env, judge, "A", lease_s=60)
    t = threading.Thread(target=lambda: a.run_once(wait_s=2)); t.start()
    for _ in range(50):
        if env.store.get_meta("stranded-3")["status"] == "RUNNING":
            break
        time.sleep(0.1)
    env.queue.send("stranded-3")                                         # late original arrives mid-judge
    b = mk_worker(env, FakeJudge(), "B")
    b.run_once(wait_s=2)
    assert b.stats["busy"] == 1 and b.stats["claimed"] == 0              # leaves it alone
    gate.set(); t.join(15)
    drain(env, [b])
    assert env.store.get_meta("stranded-3")["attempt"] == 1 and standing(env)["ver"] == 1


def test_two_sweepers_running_at_the_same_time_requeue_each_submission_once(make_env, monkeypatch):
    env = make_env(visibility_s=5)
    ids = [f"ov-{i}" for i in range(5)]
    for sid in ids:
        env.store.create_submission({"id": sid, "contest": "c1", "contest_start": int(time.time()) - 600, "user": f"u{sid[-1]}",
                                     "problem": "A", "lang": "python", "submitted_at": int(time.time()) - 30}, "AC")
    assert env.queue.depth() == {"visible": 0, "in_flight": 0}           # none were ever enqueued
    s1, s2 = (Sweeper(env.store, env.queue, grace_s=5) for _ in range(2))
    barrier = threading.Barrier(2)
    real = env.store.overdue_markers

    def read_then_wait(*a, **k):                                         # force overlap: both read the SAME overdue set before either acts
        r = real(*a, **k); barrier.wait(10); return r
    monkeypatch.setattr(env.store, "overdue_markers", read_then_wait)
    res = []
    ts = [threading.Thread(target=lambda s=s: res.append(s.run_once())) for s in (s1, s2)]
    [t.start() for t in ts]; [t.join(20) for t in ts]
    assert [r["overdue"] for r in res] == [5, 5]                         # both saw all five
    assert sum(r["requeued"] for r in res) == 5                          # but each was re-sent by exactly one of them
    assert sum(r["lost_race"] for r in res) == 5
    d = env.queue.depth()
    assert d["visible"] + d["in_flight"] == 5                            # 5 messages, not 10
    monkeypatch.undo()
    judge = FakeJudge()
    drain(env, [mk_worker(env, judge, "a"), mk_worker(env, judge, "b")])
    assert sorted(judge.calls) == sorted(ids)
    assert [env.store.get_meta(i)["verdict"] for i in ids] == ["AC"] * 5
    assert sum(env.store.get_standing("c1", f"u{i[-1]}", "A")["ver"] for i in ids) == 5
    assert markers(env) == []


def test_non_scoring_submission_is_recovered_with_no_score_change(make_env):
    env = make_env(visibility_s=3)
    stranded(env, "stranded-ce", "CE")
    time.sleep(1.2); assert Sweeper(env.store, env.queue, grace_s=1).run_once()["requeued"] == 1
    drain(env, [mk_worker(env, FakeJudge())])
    assert env.store.get_meta("stranded-ce")["verdict"] == "CE" and standing(env) is None and markers(env) == []


def test_message_lost_after_a_worker_claimed_it_is_also_recovered(make_env):
    env = make_env(visibility_s=1)
    env.store.create_submission({"id": "lost-msg", "contest": "c1", "contest_start": int(time.time()) - 600, "user": "u1",
                                 "problem": "A", "lang": "python", "submitted_at": int(time.time())}, "AC")
    env.queue.send("lost-msg")
    assert env.store.claim("lost-msg", "dead-worker", 1)[0] == "claimed"  # a worker claimed it, then died
    for m in env.queue.receive(1):                                        # and the message was lost (deleted)
        env.queue.delete(m)
    time.sleep(2.2)                                                       # lease (1 s) expired; grace (2 s) passed
    assert Sweeper(env.store, env.queue, grace_s=2).run_once()["requeued"] == 1
    drain(env, [mk_worker(env, FakeJudge())])
    m = env.store.get_meta("lost-msg")
    assert m["verdict"] == "AC" and m["attempt"] == 2 and standing(env)["ver"] == 1 and markers(env) == []


def test_backoff_does_not_flood_the_queue(make_env):
    env = make_env(visibility_s=60)
    env.store.create_submission({"id": "slow", "contest": "c1", "contest_start": 0, "user": "u1", "problem": "A", "lang": "python",
                                 "submitted_at": 1_000}, "AC")
    sw = Sweeper(env.store, env.queue, grace_s=10)
    assert sw.run_once(now=1_011)["requeued"] == 1                        # n=0 -> due at 1_010
    assert sw.run_once(now=1_012)["requeued"] == 0                        # same minute: skipped by the CAS'd requeued_at
    assert sw.run_once(now=1_025)["requeued"] == 0                        # n=1 -> next due at 1_011 + 20 = 1_031
    assert sw.run_once(now=1_032)["requeued"] == 1
    assert sw.run_once(now=1_040)["requeued"] == 0                        # n=2 -> next due at 1_032 + 30
    d = env.queue.depth(); assert d["visible"] + d["in_flight"] == 2


def test_sweeper_read_cost_vs_a_table_scan(make_env):
    """Capacity units as REPORTED BY DynamoDB Local (same sizing rules as AWS, but not an AWS measurement)."""
    env = make_env()
    big = "x" * 5000
    for i in range(300):                                                  # a table with 300 finished-looking submissions of 5 KB sources
        env.store.create_submission({"id": f"fin-{i}", "contest": "c1", "contest_start": 0, "user": f"u{i % 50}", "problem": "A",
                                     "lang": "python", "submitted_at": 1_000 + i}, big)
        st, _ = env.store.claim(f"fin-{i}", "t", 60); assert st == "claimed"
        assert env.store.complete(f"fin-{i}", "t", {"verdict": "CE"}) == "applied"     # deletes its marker
    assert markers(env) == []
    quiet = Sweeper(env.store, env.queue, grace_s=10).run_once(now=10_000)
    for i in range(20):                                                   # 20 genuinely stuck ones
        env.store.create_submission({"id": f"stuck-{i}", "contest": "c1", "contest_start": 0, "user": "u1", "problem": "A",
                                     "lang": "python", "submitted_at": 2_000 + i}, big)
    busy = Sweeper(env.store, env.queue, grace_s=10).run_once(now=10_000)
    scan_rcu, kw = 0.0, {}
    while True:
        r = env.ddb.scan(TableName=env.table, ConsistentRead=True, ReturnConsumedCapacity="TOTAL", **kw)
        scan_rcu += r["ConsumedCapacity"]["CapacityUnits"]
        if "LastEvaluatedKey" not in r:
            break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    print(f"\n[DynamoDB Local reported] sweep with nothing overdue: {quiet['rcu']} RCU | sweep with 20 overdue: {busy['rcu']} RCU "
          f"| full table scan (consistent): {scan_rcu:.0f} RCU")
    assert quiet["rcu"] <= 1.0 and busy["rcu"] <= 2.0 and busy["requeued"] == 20
    assert scan_rcu > 100 * busy["rcu"]
