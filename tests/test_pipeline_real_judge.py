"""Local M3 exit check: real sandboxed judge (Docker, --network none) behind the real queue/DB semantics (ElasticMQ + DynamoDB Local).
Everything here is LOCAL: no AWS account, no Lambda, no real SQS/DynamoDB. Timings from this file are local-Docker numbers only."""
import json
import os
import random
import signal
import subprocess
import sys
import time

import pytest
import verdict_svc
from verdict_svc import api
from verdict_svc.backends import ContainerJudge
from verdict_svc.scoring import derive, verdict_class
from verdict_svc.worker import Worker

pytestmark = [pytest.mark.local_aws, pytest.mark.docker]
START = 1_800_000_000
APLUSB = {"tests": [{"input": "1 2\n", "expected": "3\n"}, {"input": "-5 5\r\n", "expected": "0\n"}],
          "limits": {"cpu_s": 1, "mem_mb": 256, "compile_cpu_s": 10}}
PROBLEMS = {"A": APLUSB, "B": APLUSB}
SRC = {
    ("python", "AC"): "a,b=map(int,input().split());print(a+b)",
    ("python", "WA"): "a,b=map(int,input().split());print(a+b+1)",
    ("python", "RE"): "raise SystemExit(3)",
    ("python", "CE"): "def f(:\n",
    ("cpp", "AC"): "#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<'\\n';}",
}
KINDS = [("python", "AC"), ("python", "WA"), ("python", "RE"), ("python", "CE"), ("cpp", "AC")]


def submit(env, user, problem, kind, minute, sid):
    lang, _ = kind
    return api.submit(env.store, env.queue, contest="c1", contest_start=START, user=user, problem=problem, lang=lang,
                      source=SRC[kind], submission_id=sid, now=START + minute * 60 + random.randint(0, 59))


def test_end_to_end_with_the_real_judge(make_env):
    env = make_env(visibility_s=20)
    ids = {k: submit(env, "u1", "A", k, m, f"e2e-{k[0]}-{k[1]}")["id"] for m, k in enumerate(KINDS, start=1)}
    backend = ContainerJudge()
    try:
        w = Worker(env.store, env.queue, backend, lambda p, b=None: PROBLEMS[p], lease_s=30)
        t0 = time.time()
        while not env.wait_idle(1) or env.queue.depth()["visible"]:
            w.run_once(wait_s=1)
            if time.time() - t0 > 90:
                pytest.fail("did not finish")
    finally:
        backend.close()
    got = {k: env.store.get_meta(i)["verdict"] for k, i in ids.items()}
    assert got == {k: k[1] for k in KINDS}
    st = env.store.get_standing("c1", "u1", "A")
    # u1/A: py AC (min 1), py WA (min 2), py RE (min 3), py CE (min 4), cpp AC (min 5): first AC is the earliest by submission time
    assert st["solved"] and st["ver"] == 4 and len(st["ledger"]) == 4      # CE is not scored
    assert st["wrong"] == 0 and st["penalty"] == 1


@pytest.mark.slow
def test_200_scripted_submissions_give_exactly_200_verdicts_and_no_duplicates(make_env, tmp_path):
    rnd = random.Random(7)
    env = make_env(visibility_s=12)
    prob = tmp_path / "p.json"; prob.write_text(json.dumps(PROBLEMS))
    code_root = os.path.dirname(os.path.dirname(verdict_svc.__file__))
    base = [sys.executable, "-m", "verdict_svc.worker_main", "--ddb", env.urls["ddb"], "--sqs", env.urls["sqs"], "--table", env.table,
            "--queue-url", env.queue.url, "--problems", str(prob), "--backend", "container", "--lease", "10"]
    penv = {**os.environ, "PYTHONPATH": code_root}

    expected = {}                                     # submission id -> intended verdict
    for i in range(200):
        kind = KINDS[i % 5]
        sid = f"load-{i:03d}"
        submit(env, f"user{i % 20:02d}", "AB"[(i // 20) % 2], kind, minute=1 + i % 90, sid=sid)
        expected[sid] = kind[1]
    for sid in rnd.sample(sorted(expected), 60):      # SQS-style duplicate deliveries
        env.queue.send(sid)
    assert env.queue.depth()["visible"] + env.queue.depth()["in_flight"] == 260

    t0 = time.time()
    procs = [subprocess.Popen(base + ["--name", f"p{i}"], env=penv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for i in range(3)]
    killed = None
    try:
        deadline = time.time() + 420
        while time.time() < deadline:
            metas = [m for m in env.scan("SUB#") if m["SK"] == "META"]
            done = sum(1 for m in metas if m["status"] == "DONE")
            if killed is None and done >= 60:         # a worker dies mid-run, with no cleanup
                running = [m for m in metas if m["status"] == "RUNNING"]
                procs[0].send_signal(signal.SIGKILL); procs[0].wait(10)
                killed = {"at_done": done, "running_at_kill": len(running)}
                procs.append(subprocess.Popen(base + ["--name", "replacement"], env=penv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
            if done == 200:
                break
            time.sleep(2)
        elapsed = time.time() - t0
        assert done == 200, f"only {done}/200 finished; killed={killed}"
        # duplicates of finished submissions are still in the queue: workers must stay alive to acknowledge them
        assert env.wait_idle(90), "queue not drained (duplicates should all be acknowledged by the workers)"
    finally:
        for p in procs:
            if p.poll() is None:
                p.send_signal(signal.SIGKILL)
        for p in procs:
            p.wait(15)
    assert env.dlq.depth() == {"visible": 0, "in_flight": 0}
    assert env.scan("PEND") == []                      # invariant: no unfinished-markers left once every submission is DONE

    metas = {m["id"]: m for m in env.scan("SUB#") if m["SK"] == "META"}
    assert len(metas) == 200 and all(m["status"] == "DONE" for m in metas.values())
    assert {sid: m["verdict"] for sid, m in metas.items()} == expected          # 200 verdicts, each the right one
    assert sum(m["attempt"] for m in metas.values()) >= 200
    # independent recomputation of the scoreboard from the raw submission records
    want = {}
    for sid, m in metas.items():
        cls = verdict_class(m["verdict"])
        if cls:
            want.setdefault((m["user"], m["problem"]), {})[sid] = {"ts": m["submitted_at"], "ms": m.get("submitted_ms", 0), "cls": cls}
    rows = {r["user"]: r for r in env.scan("STAND#")}                          # ONE row per user
    got = {(u, p): led for u, r in rows.items() for p, led in r["ledger"].items()}
    assert got == want                                                          # same ledgers as recomputed from raw submissions
    scored = sum(len(v) for v in want.values())
    assert scored == 160
    assert sum(len(l) for l in got.values()) == 160                             # no submission scored twice, none missed
    assert sum(r["ver"] for r in rows.values()) == 160                          # exactly one score change per scoring verdict
    for (u, p), led in want.items():
        st = env.store.get_standing("c1", u, p)
        d = derive(led, START)
        assert (st["solved"], st["penalty"], st["wrong"]) == (d["solved"], d["penalty"], d["wrong"])
    redelivered = sum(1 for m in metas.values() if m["attempt"] > 1)
    print(f"\nLOCAL Docker run: 200 submissions + 60 duplicate messages, 3 worker processes, 1 kill -9 ({killed}), "
          f"{elapsed:.0f}s wall, {redelivered} submissions needed >1 claim")


def test_two_attempts_in_the_same_second_score_in_the_order_they_were_made_whatever_their_ids():
    from verdict_svc.scoring import derive
    for wrong_id, right_id in (("zzz", "aaa"), ("aaa", "zzz")):                   # ids must not decide the order
        led = {wrong_id: {"ts": 1000, "ms": 1000_100, "cls": "WRONG"}, right_id: {"ts": 1000, "ms": 1000_900, "cls": "AC"}}
        assert derive(led, 1000) == {"solved": True, "penalty": 20, "wrong": 1}
