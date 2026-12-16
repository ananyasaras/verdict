"""Local M3: submission pipeline against DynamoDB Local + ElasticMQ (real conditional writes/transactions, real SQS semantics).
Judge = FakeJudge here (the real judge is exercised in test_pipeline_real_judge.py)."""
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest
from verdict_svc import api
from verdict_svc.backends import FakeJudge
from verdict_svc.worker import Worker, drain_dlq

pytestmark = pytest.mark.local_aws
START = 1_800_000_000
PROBLEMS = {"A": {"tests": [{"input": "", "expected": ""}]}}


def submit(env, source="AC", user="u1", problem="A", minute=5, sid=None):
    return api.submit(env.store, env.queue, contest="c1", contest_start=START, user=user, problem=problem, lang="python",
                      source=source, submission_id=sid, now=START + minute * 60)


def run_until_idle(workers, env, timeout=40):
    """Run workers (threads) until the queue is fully drained."""
    stop = threading.Event()

    def loop(w):
        while not stop.is_set():
            w.run_once(wait_s=1)
    ts = [threading.Thread(target=loop, args=(w,)) for w in workers]
    [t.start() for t in ts]
    ok = env.wait_idle(timeout)
    stop.set(); [t.join(10) for t in ts]
    assert ok, "queue did not drain"


def mk_worker(env, backend, name="w", lease_s=60):
    return Worker(env.store, env.queue, backend, lambda p, b=None: PROBLEMS[p], lease_s=lease_s, name=name)


def standing(env, user="u1", problem="A"):
    return env.store.get_standing("c1", user, problem)


# ---------------------------------------------------------------------------------------------------------------------
def test_same_message_delivered_twice_gives_one_verdict_and_one_score_change(make_env):
    env = make_env()
    sid = submit(env, "AC", minute=7)["id"]
    env.queue.send(sid)                                  # the duplicate delivery SQS is allowed to make
    judge = FakeJudge()
    w = mk_worker(env, judge)
    run_until_idle([w], env)
    meta = env.store.get_meta(sid)
    assert meta["status"] == "DONE" and meta["verdict"] == "AC" and meta["attempt"] == 1
    assert judge.calls == [sid]                          # judged exactly once, not twice
    st = standing(env)
    assert st["ver"] == 1 and list(st["ledger"]) == [sid]    # one score change, one ledger entry
    assert (st["solved"], st["penalty"]) == (True, 7)
    assert w.stats["dup_done"] == 1 and w.stats["applied"] == 1


def test_two_workers_receive_the_same_submission_at_the_same_time(make_env):
    env = make_env(visibility_s=2)
    sid = submit(env, "AC")["id"]
    env.queue.send(sid)
    judge = FakeJudge(delay=0.8)                         # long enough that both workers hold a copy at once
    run_until_idle([mk_worker(env, judge, "a"), mk_worker(env, judge, "b")], env)
    assert judge.calls == [sid]                          # only the claim winner judged it
    assert env.store.get_meta(sid)["status"] == "DONE"
    assert standing(env)["ver"] == 1


def test_redelivery_after_completion_changes_nothing(make_env):
    env = make_env()
    sid = submit(env, "WA", minute=3)["id"]
    judge = FakeJudge()
    w = mk_worker(env, judge)
    run_until_idle([w], env)
    before_meta, before_st = env.store.get_meta(sid), standing(env)
    for _ in range(3):
        env.queue.send(sid)                              # replay long after the fact
    run_until_idle([w], env)
    assert env.store.get_meta(sid) == before_meta and standing(env) == before_st
    assert judge.calls == [sid]


def test_client_retry_with_same_submission_id_is_idempotent(make_env):
    env = make_env()
    r1, r2 = submit(env, "AC", sid="client-123"), submit(env, "AC", sid="client-123")
    assert (r1["created"], r2["created"]) == (True, False)
    with pytest.raises(api.BadRequest):
        submit(env, "AC", user="someone-else", sid="client-123")      # id collision with another user is rejected
    judge = FakeJudge()
    run_until_idle([mk_worker(env, judge)], env)
    assert judge.calls == ["client-123"] and standing(env)["ver"] == 1
    assert len(env.scan("SUB#")) == 2                    # one META + one SRC, not four


def test_worker_killed_mid_judge_is_retried_and_nothing_is_lost(make_env, tmp_path):
    env = make_env(visibility_s=3)
    prob = tmp_path / "p.json"; prob.write_text(json.dumps(PROBLEMS))
    base = [sys.executable, "-m", "verdict_svc.worker_main", "--ddb", env.urls["ddb"], "--sqs", env.urls["sqs"], "--table", env.table,
            "--queue-url", env.queue.url, "--problems", str(prob), "--lease", "3"]
    import verdict_svc
    penv = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(verdict_svc.__file__))}   # same code the test imports
    sid = submit(env, "AC", minute=9)["id"]
    victim = subprocess.Popen(base + ["--name", "victim", "--backend", "fake:delay=60"], env=penv, stdout=subprocess.PIPE, text=True)
    try:
        for _ in range(100):                             # wait until it has really claimed the submission and is "judging"
            if env.store.get_meta(sid)["status"] == "RUNNING":
                break
            time.sleep(0.1)
        assert env.store.get_meta(sid)["status"] == "RUNNING"
        victim.send_signal(signal.SIGKILL)               # no cleanup, no release(): a real crash
        victim.wait(10)
    finally:
        if victim.poll() is None:
            victim.kill()
    mid = env.store.get_meta(sid)
    assert mid["status"] == "RUNNING" and standing(env) is None       # not lost, not finished, no score change yet
    rescuer = subprocess.run(base + ["--name", "rescuer", "--backend", "fake:delay=0", "--idle-exit", "6"], env=penv,
                             capture_output=True, text=True, timeout=60)
    assert rescuer.returncode == 0, rescuer.stderr[-500:]
    done = env.store.get_meta(sid)
    assert done["status"] == "DONE" and done["verdict"] == "AC"
    assert done["attempt"] == 2                          # claimed twice: victim, then the rescuer after the lease expired
    st = standing(env)
    assert st["ver"] == 1 and (st["solved"], st["penalty"]) == (True, 9)
    assert env.wait_idle(15)


def test_slow_worker_that_lost_its_lease_cannot_overwrite_the_result(make_env):
    env = make_env(visibility_s=2)
    sid = submit(env, "XX", minute=4)["id"]
    gate = threading.Event()

    class Slow(FakeJudge):                               # worker A: stalls, then would answer WA
        def judge(self, event):
            self.calls.append(event["id"]); gate.wait(30)
            return {"verdict": "WA", "failed_test": 1, "time_ms": 1, "mem_kb": 1, "detail": "", "tainted": False}

    class Fast(FakeJudge):                               # worker B: answers AC
        def judge(self, event):
            self.calls.append(event["id"])
            return {"verdict": "AC", "failed_test": None, "time_ms": 1, "mem_kb": 1, "detail": "", "tainted": False}

    a, b = mk_worker(env, Slow(), "A", lease_s=1), mk_worker(env, Fast(), "B", lease_s=1)
    ta = threading.Thread(target=lambda: a.run_once(wait_s=2)); ta.start()
    for _ in range(50):
        if env.store.get_meta(sid)["status"] == "RUNNING":
            break
        time.sleep(0.1)
    time.sleep(2.5)                                      # A's lease (1 s) and the message's visibility (2 s) both expire
    run_until_idle([b], env)                             # B gets the redelivery, takes the lease over, finishes
    assert env.store.get_meta(sid)["verdict"] == "AC"
    gate.set(); ta.join(15)                              # A finally wakes up and tries to write WA
    assert a.stats["lost"] == 1 and a.stats["applied"] == 0
    meta = env.store.get_meta(sid)
    assert meta["verdict"] == "AC" and meta["attempt"] == 2
    st = standing(env)
    assert st["ver"] == 1 and st["solved"] is True       # A's WA never touched the score


def test_poison_message_goes_to_dlq_and_is_finished_as_IE_without_a_score_change(make_env):
    env = make_env(visibility_s=1, max_receives=3)
    sid = submit(env, "CRASH")["id"]
    w = mk_worker(env, FakeJudge())
    deadline = time.time() + 30
    while time.time() < deadline and env.dlq.depth()["visible"] == 0:
        w.run_once(wait_s=1)
    assert env.dlq.depth()["visible"] == 1, "message should have moved to the DLQ after 3 receives"
    assert w.stats["infra_error"] == 3
    assert drain_dlq(env.store, env.dlq) == 1
    meta = env.store.get_meta(sid)
    assert meta["status"] == "DONE" and meta["verdict"] == "IE"
    assert standing(env) is None                         # IE never scores


def test_transient_infrastructure_error_is_retried_to_success(make_env):
    env = make_env(visibility_s=1)
    sid = submit(env, "FLAKY1", minute=2)["id"]
    judge = FakeJudge()
    run_until_idle([mk_worker(env, judge)], env)
    assert judge.calls == [sid, sid]                     # failed once (environment crash), succeeded on retry
    assert env.store.get_meta(sid)["verdict"] == "AC" and standing(env)["ver"] == 1


def test_verdict_arrival_order_does_not_change_the_penalty(make_env):
    for first in ("AC-first", "WA-first"):
        env = make_env()
        wa = submit(env, "WA", minute=1)["id"]           # submitted first
        ac = submit(env, "AC", minute=2)["id"]           # submitted second
        for sid in ((ac, wa) if first == "AC-first" else (wa, ac)):
            st, _ = env.store.claim(sid, "t-" + sid, 60)
            assert st == "claimed"
        verdicts = {wa: "WA", ac: "AC"}
        order = (ac, wa) if first == "AC-first" else (wa, ac)
        for sid in order:                                # completes in the order under test
            assert env.store.complete(sid, "t-" + sid, {"verdict": verdicts[sid]}) == "applied"
        s = standing(env)
        assert (s["solved"], s["penalty"], s["wrong"]) == (True, 2 + 20, 1), first


def test_many_verdicts_for_one_user_problem_all_apply_exactly_once(make_env):
    env = make_env()
    ids = [submit(env, w, minute=m, sid=f"s{m:02d}")["id"] for m, w in enumerate(["WA", "WA", "TLE", "AC", "WA", "AC", "RE", "WA"], start=1)]
    judge = FakeJudge(delay=0.05)
    run_until_idle([mk_worker(env, judge, f"w{i}") for i in range(5)], env)    # 5 workers contend on ONE standings row
    st = standing(env)
    assert sorted(st["ledger"]) == sorted(ids) and st["ver"] == 8     # 8 distinct score changes, none lost, none twice
    assert (st["solved"], st["penalty"], st["wrong"]) == (True, 4 + 20 * 3, 3)
    assert sorted(judge.calls) == sorted(ids)


def test_a_failed_score_write_rolls_back_the_verdict(make_env, monkeypatch):
    """Atomicity: if the standings write loses an optimistic-lock race, the verdict must NOT have been recorded."""
    env = make_env()
    first = submit(env, "AC", minute=1, sid="s-first")["id"]
    second = submit(env, "WA", minute=2, sid="s-second")["id"]
    for sid in (first, second):
        assert env.store.claim(sid, "t-" + sid, 60)[0] == "claimed"
    assert env.store.complete(first, "t-" + first, {"verdict": "AC"}) == "applied"     # standings row now exists (ver 1)

    real_get, real_tx, observed = env.store.get_user_row, env.store.c.transact_write_items, []
    stale = real_get("c1", "u1")
    calls = {"n": 0}

    def stale_once(*a, **k):                              # first read returns an out-of-date row => our write will conflict
        calls["n"] += 1
        return {**stale, "ver": stale["ver"] - 1} if calls["n"] == 1 else real_get(*a, **k)

    def watch(**kw):
        try:
            return real_tx(**kw)
        except Exception:
            observed.append(env.store.get_meta(second)["status"])   # state RIGHT AFTER the failed transaction
            raise
    monkeypatch.setattr(env.store, "get_user_row", stale_once)
    monkeypatch.setattr(env.store.c, "transact_write_items", watch)
    assert env.store.complete(second, "t-" + second, {"verdict": "WA"}) == "applied"   # succeeds on the retry
    assert observed == ["RUNNING"]                         # the failed attempt left no verdict behind
    assert standing(env)["ver"] == 2
