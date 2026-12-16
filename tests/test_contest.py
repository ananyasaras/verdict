"""M4 (local): contest model, test-bundle pinning, request-size enforcement, hidden-content leaks, scoreboard freeze, cached leaderboard.
DynamoDB Local + ElasticMQ + (where stated) the real sandboxed judge in Docker. Nothing here touches AWS."""
import json
import os
import subprocess
import threading

import pytest
from bundlelib import build_bundles, write_problem
from verdict_svc import api, contest_api, wire
from verdict_svc.backends import ContainerJudge, FakeJudge, JudgeInvocationError
from verdict_svc.leaderboard import BoardCache, build_board
from verdict_svc.problems import ProblemStore
from verdict_svc.scoring import PENALTY_PER_WRONG_MIN
from verdict_svc.views import submission_view
from verdict_svc.worker import Worker

pytestmark = pytest.mark.local_aws

# A contest that ENDS AT 12:00. Times are seconds from midnight of an arbitrary day; only the differences matter.
DAY = 1_800_000_000 - (1_800_000_000 % 86400)


def at(h, m, s=0):
    return DAY + h * 3600 + m * 60 + s


START, END = at(9, 0), at(12, 0)
FREEZE_START = at(11, 30)

AC_PY = "import sys\na, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"
WA_PY = "print(0)\n"


def make_contest(env, bundle, freeze_min=30, users=("alice", "bob", "carol")):
    assert env.store.create_contest({"id": "c1", "name": "Club Contest", "start": START, "end": END, "freeze_min": freeze_min,
                                     "problems": [{"label": "A", "problem": "aplusb"}], "bundle": bundle})
    for u in users:
        assert env.store.register("c1", u, u.title())


def submit(env, user, source, when, sid=None, label="A"):
    return contest_api.submit(env.store, env.queue, contest_id="c1", user=user, label=label, lang="python", source=source,
                              submission_id=sid, now=when)["id"]


def drain(env, worker, timeout=60):
    import time
    end = time.time() + timeout
    while time.time() < end:
        if not worker.run_once(wait_s=1) and env.wait_idle(3):
            return
    raise AssertionError("did not drain")


def independent_standings(env, contest, *, public, now):
    """Recompute the board from RAW SUBMISSION records only (not the ledger rows), with a deliberately naive loop."""
    freeze_start = contest["end"] - contest["freeze_min"] * 60
    subs = [m for m in env.scan("SUB#") if m["SK"] == "META" and m["status"] == "DONE"]
    users = {m["user"] for m in subs}
    table = {}
    for u in users:
        solved, pen = 0, 0
        for p in {m["problem"] for m in subs}:
            mine = sorted((m for m in subs if m["user"] == u and m["problem"] == p
                           and not (public and m["submitted_at"] >= freeze_start)), key=lambda m: (m["submitted_at"], m["id"]))
            wrong = 0
            for m in mine:
                if m["verdict"] == "AC":
                    solved += 1
                    pen += (m["submitted_at"] - contest["start"]) // 60 + 20 * wrong
                    break
                if m["verdict"] in ("WA", "TLE", "MLE", "RE"):
                    wrong += 1
        table[u] = (solved, pen)
    return table


def board_table(board):
    return {r["user"]: (r["solved"], r["penalty"]) for r in board["rows"] if r["solved"] or r["problems"]}


@pytest.fixture(scope="module")
def sample_bundle(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("bundle")
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root, ids = build_bundles(tmp, [os.path.join(repo, "examples", "problems")])
    return root, ids[0]


# ===================================================================================================================
# THE BOUNDARY EXAMPLE (contest ends 12:00, freeze 11:30), real sandboxed judge, real bundle, real queue and database
# ===================================================================================================================
def test_freeze_boundary_end_to_end(make_env, sample_bundle):
    root, bundle = sample_bundle
    env = make_env(visibility_s=30)
    make_contest(env, bundle)
    problems = ProblemStore(root)
    clock = {"t": at(9, 0)}
    judge = ContainerJudge()
    worker = Worker(env.store, env.queue, judge, problems.load, lease_s=60, clock=lambda: clock["t"])
    cache_clock = {"t": at(9, 0)}
    public = BoardCache(env.store, "c1", ttl_s=5, clock=lambda: cache_clock["t"])
    try:
        # --- before the freeze ---------------------------------------------------------------------------------
        submit(env, "carol", AC_PY, at(9, 30)); clock["t"] = at(9, 31); drain(env, worker)
        submit(env, "alice", WA_PY, at(10, 0)); clock["t"] = at(10, 1); drain(env, worker)           # alice: one wrong try first
        # --- THE EXAMPLE: submitted 11:29, judged 11:31 --------------------------------------------------------
        sid_1129 = submit(env, "alice", AC_PY, at(11, 29))
        clock["t"] = at(11, 31); drain(env, worker)                                                   # judged AFTER the freeze began
        assert env.store.get_meta(sid_1129)["verdict"] == "AC" and env.store.get_meta(sid_1129)["judged_at"] == at(11, 31)
        cache_clock["t"] = at(11, 31)
        b = public.get("public")
        alice = next(r for r in b["rows"] if r["user"] == "alice")
        assert b["frozen"] is True
        assert alice["solved"] == 1 and alice["penalty"] == 149 + PENALTY_PER_WRONG_MIN      # counts publicly once judged
        # --- submitted 11:31 (inside the freeze) ---------------------------------------------------------------
        sid_1131 = submit(env, "bob", AC_PY, at(11, 31)); clock["t"] = at(11, 32); drain(env, worker)
        assert env.store.get_meta(sid_1131)["verdict"] == "AC"
        full = public.get("full", admin=True)
        assert board_table(full)["bob"] == (1, 151)                                                  # organizers see it...
        hidden_for = []
        for t in (at(11, 32), at(11, 40), at(11, 59, 59), at(12, 5)):                                # ...the public never does
            cache_clock["t"] = t
            public.invalidate()                                                                      # force a cache refresh each time
            pb = public.get("public")
            bob = next(r for r in pb["rows"] if r["user"] == "bob")
            assert bob["solved"] == 0 and bob["penalty"] == 0 and bob["problems"] == {}, (t, bob)  # not even a "tried" marker
            assert pb["frozen"] is True
            hidden_for.append(t)
        assert len(hidden_for) == 4
        refreshes = public.refreshes
        public.get("public"); public.get("public")
        assert public.refreshes == refreshes                                                         # cache served those two, no database read
        # nothing in the public payload even names the hidden submission
        assert sid_1131 not in json.dumps(pb) and "11:31" not in json.dumps(pb)
        # --- unfreeze ------------------------------------------------------------------------------------------
        env.store.unfreeze("c1", now=at(12, 10)); cache_clock["t"] = at(12, 10)
        public.invalidate()
        final = public.get("public")
        assert final["frozen"] is False
        contest = env.store.get_contest("c1")
        recomputed = independent_standings(env, contest, public=False, now=at(12, 10))
        assert board_table(final) == recomputed == {"carol": (1, 30), "alice": (1, 169), "bob": (1, 151)}
        assert [r["user"] for r in final["rows"]] == ["carol", "bob", "alice"]                       # ranked by solved, then penalty
        assert board_table(final) == board_table(public.get("full", admin=True))
        # and, before unfreeze, the public board matched the naive recomputation WITH the freeze filter
        assert independent_standings(env, contest, public=True, now=at(11, 32)) == {"carol": (1, 30), "alice": (1, 169), "bob": (0, 0)}
    finally:
        judge.close()


# ===================================================================================================================
# Freeze rule, exact seconds (pure function over ledger rows)
# ===================================================================================================================
def _contest(**kw):
    return {"id": "c1", "start": START, "end": END, "freeze_min": 30, "problems": [{"label": "A", "problem": "aplusb"}], **kw}


def _row(user, entries):
    return {"user": user, "contest_start": START, "ledger": {"A": {f"s{i}": {"ts": ts, "cls": cls} for i, (ts, cls) in enumerate(entries)}}}


@pytest.mark.parametrize("ts,counts", [(at(11, 29, 59), True), (at(11, 30, 0), False), (at(11, 30, 1), False), (at(11, 59, 59), False)])
def test_freeze_cutoff_is_on_submission_time_to_the_second(ts, counts):
    parts = [{"user": "u", "name": "U"}]
    for now in (at(11, 31), at(13, 0)):                              # the clock at COMPUTE time must not matter while frozen
        b = build_board(_contest(), parts, [_row("u", [(ts, "AC")])], now=now, public=True)
        assert b["rows"][0]["solved"] == (1 if counts else 0)
    assert build_board(_contest(), parts, [_row("u", [(ts, "AC")])], now=at(11, 31), public=False)["rows"][0]["solved"] == 1


def test_clock_skew_at_compute_time_cannot_leak_a_post_freeze_submission():
    """The board is rendered by a different machine than the one that stamped the submission. If its clock is 2 s behind and says
    11:29:58 while a stored submission says 11:30:01, the submission is STILL hidden: only the stored submission time decides."""
    parts = [{"user": "u", "name": "U"}]
    b = build_board(_contest(), parts, [_row("u", [(at(11, 30, 1), "AC")])], now=at(11, 29, 58), public=True)
    assert b["rows"][0]["solved"] == 0
    assert b["frozen"] is False                                      # the banner follows the clock; the filter does not


def test_wrong_tries_inside_the_freeze_do_not_leak_through_penalty_or_tries():
    parts = [{"user": "u", "name": "U"}]
    rows = [_row("u", [(at(10, 0), "WRONG"), (at(11, 0), "AC"), (at(11, 40), "WRONG")])]
    pub = build_board(_contest(), parts, rows, now=at(11, 45), public=True)["rows"][0]
    assert pub["problems"]["A"] == {"solved": True, "tries": 2, "minute": 120} and pub["penalty"] == 140
    rows = [_row("u", [(at(10, 0), "WRONG"), (at(11, 35), "WRONG"), (at(11, 40), "AC")])]
    pub = build_board(_contest(), parts, rows, now=at(11, 45), public=True)["rows"][0]
    assert pub["problems"]["A"] == {"solved": False, "tries": 1} and pub["solved"] == 0       # the 11:35 try and the 11:40 AC are invisible


def test_after_unfreeze_public_equals_full_and_ranks_ties_together():
    parts = [{"user": u, "name": u} for u in "abc"]
    rows = [_row("a", [(at(10, 0), "AC")]), _row("b", [(at(10, 0), "AC")]), _row("c", [(at(11, 45), "AC")])]
    frozen = build_board(_contest(), parts, rows, now=at(11, 50), public=True)
    assert [r["solved"] for r in frozen["rows"]] == [1, 1, 0]
    done = build_board(_contest(unfrozen_at=at(12, 5)), parts, rows, now=at(12, 6), public=True)
    assert done == {**build_board(_contest(), parts, rows, now=at(12, 6), public=False), "view": "public", "frozen": False}
    assert [(r["user"], r["rank"]) for r in done["rows"]] == [("a", 1), ("b", 1), ("c", 3)]       # tie shares a rank, next rank skips


# ===================================================================================================================
# Cache: staleness is bounded and documented; the full board is never served as the public one
# ===================================================================================================================
def test_cache_serves_within_ttl_then_refreshes_and_is_single_flight(make_env, sample_bundle):
    _, bundle = sample_bundle
    env = make_env(); make_contest(env, bundle)
    t = {"v": at(10, 0)}
    cache = BoardCache(env.store, "c1", ttl_s=5, clock=lambda: t["v"])
    first = cache.get("public")
    assert cache.get("public") is first and cache.refreshes == 1
    t["v"] += 4.9
    assert cache.get("public") is first                              # still inside the TTL
    t["v"] += 0.2
    assert cache.get("public") is not first and cache.refreshes == 2    # 5.1 s later: refreshed
    # 30 simultaneous requests right after expiry cause ONE database read, not 30
    t["v"] += 10
    before = cache.refreshes
    ths = [threading.Thread(target=cache.get, args=("public",)) for _ in range(30)]
    [x.start() for x in ths]; [x.join() for x in ths]
    assert cache.refreshes == before + 1


def test_full_board_is_admin_only_and_cached_separately(make_env, sample_bundle):
    _, bundle = sample_bundle
    env = make_env(); make_contest(env, bundle)
    cache = BoardCache(env.store, "c1")
    with pytest.raises(PermissionError):
        cache.get("full")
    with pytest.raises(ValueError):
        cache.get("everything")
    assert cache.get("public")["view"] == "public" and cache.get("full", admin=True)["view"] == "full"


def test_leaderboard_read_cost_for_100_users_is_logged(make_env, sample_bundle):
    _, bundle = sample_bundle
    users = [f"user{i:03d}" for i in range(100)]
    env = make_env(); make_contest(env, bundle, users=users)
    for i, u in enumerate(users):
        env.store.c.put_item(TableName=env.table, Item=__import__("verdict_svc.store", fromlist=["_item"])._item(
            {"PK": "STAND#c1", "SK": f"U#{u}", "contest": "c1", "user": u, "contest_start": START, "ver": 1,
             "ledger": {"A": {f"s{i}": {"ts": at(10, i % 60), "cls": "AC"}}}}))
    cache = BoardCache(env.store, "c1")
    b = cache.get("public")
    assert len(b["rows"]) == 100
    print(f"\nLOCAL DynamoDB Local: public-board refresh for 100 users consumed {cache.rcu} RCU (eventually consistent reads)")
    assert cache.rcu < 20                                           # one refresh of 100 users is far below 25 RCU/s... and it runs <= once per TTL


# ===================================================================================================================
# Check 1: each submission is PINNED to a test-bundle version
# ===================================================================================================================
class Recorder(FakeJudge):
    """Judge stand-in that grades by the tests it is GIVEN: AC iff the program's first word equals test 1's expected output."""
    def __init__(self, fail_first=False):
        super().__init__()
        self.seen, self.fail_first = [], fail_first

    def judge(self, event):
        self.seen.append((event["id"], event["tests"][0]["expected"].strip()))
        if self.fail_first and len(self.seen) == 1:
            raise JudgeInvocationError("worker died mid-judge")
        ok = event["source"].split()[0] == event["tests"][0]["expected"].strip()
        return {"verdict": "AC" if ok else "WA", "failed_test": None if ok else 1, "time_ms": 1, "mem_kb": 1, "detail": "", "tainted": False}


@pytest.fixture
def two_bundles(tmp_path):
    v1 = write_problem(tmp_path / "v1", "aplusb", [("1 2\n", "3\n")])
    v2 = write_problem(tmp_path / "v2", "aplusb", [("1 2\n", "4\n")])          # the organizer "corrected" the expected answer
    root, (b1, b2) = build_bundles(tmp_path, [v1, v2])
    return ProblemStore(root), b1, b2


def test_retry_after_a_bundle_change_uses_the_tests_the_submission_was_pinned_to(make_env, two_bundles):
    store, b1, b2 = two_bundles
    env = make_env(visibility_s=2)
    make_contest(env, b1)
    sid = submit(env, "alice", "3", at(10, 0))                    # pinned to b1 (expects "3")
    assert env.store.get_meta(sid)["bundle"] == b1
    rec = Recorder(fail_first=True)                               # first attempt dies mid-judge...
    w = Worker(env.store, env.queue, rec, store.load, lease_s=60, clock=lambda: at(10, 1))
    w.run_once(wait_s=1)
    assert env.store.get_meta(sid)["status"] == "PENDING"
    env.store.set_bundle("c1", b2)                                # ...and the operator publishes a new bundle meanwhile
    sid2 = submit(env, "bob", "4", at(10, 2))                     # NEW submissions pin to b2
    assert env.store.get_meta(sid2)["bundle"] == b2
    drain(env, w)
    assert [e for i, e in rec.seen if i == sid] == ["3", "3"]     # both attempts of the first submission saw b1's tests
    assert [e for i, e in rec.seen if i == sid2] == ["4"]
    assert env.store.get_meta(sid)["verdict"] == "AC" and env.store.get_meta(sid2)["verdict"] == "AC"


def test_sweeper_requeue_keeps_the_pin(make_env, two_bundles):
    from verdict_svc.sweeper import Sweeper
    store, b1, b2 = two_bundles
    env = make_env(visibility_s=2)
    make_contest(env, b1)
    sid = submit(env, "alice", "3", at(10, 0))
    env.queue.receive(1)                                          # message "lost": taken and never acknowledged
    env.store.set_bundle("c1", b2)
    Sweeper(env.store, env.queue, grace_s=0).run_once(at(10, 30))
    rec = Recorder()
    drain(env, Worker(env.store, env.queue, rec, store.load, clock=lambda: at(10, 31)))
    assert (sid, "3") in rec.seen and env.store.get_meta(sid)["verdict"] == "AC"


def test_a_pinned_bundle_that_is_missing_is_an_infrastructure_error_not_a_verdict(make_env, two_bundles):
    store, b1, _ = two_bundles
    env = make_env(visibility_s=1, max_receives=2)
    make_contest(env, "0123456789abcdef")                         # a bundle id the dispatcher does not carry
    sid = submit(env, "alice", "3", at(10, 0))
    w = Worker(env.store, env.queue, Recorder(), store.load, lease_s=60, clock=lambda: at(10, 1))
    import time
    for _ in range(6):
        w.run_once(wait_s=1); time.sleep(0.3)
    assert w.stats["infra_error"] >= 1
    m = env.store.get_meta(sid)
    assert m["status"] == "PENDING" and "verdict" not in m        # never turned into WA/IE by the worker: the contestant is not blamed
    assert env.store.get_user_row("c1", "alice") is None          # no score change


def test_contest_requires_a_bundle_registration_and_the_window(make_env, two_bundles):
    _, b1, _ = two_bundles
    env = make_env()
    make_contest(env, b1)
    for who, when, label, msg in [("alice", at(8, 59), "A", "not started"), ("alice", at(12, 0), "A", "ended"),
                                  ("mallory", at(10, 0), "A", "not registered"), ("alice", at(10, 0), "Z", "no such problem")]:
        with pytest.raises(api.BadRequest, match=msg):
            submit(env, who, "x", when, label=label)
    assert submit(env, "alice", "x", at(11, 59, 59))                # the last second is still inside


# ===================================================================================================================
# Check 2: the limit is enforced on the ACTUAL serialized request
# ===================================================================================================================
def _event_size(env_store, sid, problems, meta):
    p = problems.load(meta["problem_ref"], meta["bundle"])
    return len(wire.serialize_request({"id": sid, "lang": meta["lang"], "source": env_store.get_source(sid), "tests": p["tests"],
                                       "limits": p["limits"], "float_tol": p["float_tol"]}))


def test_request_size_is_measured_on_the_serialized_bytes_including_escaping(make_env, two_bundles):
    store, b1, _ = two_bundles
    env = make_env(); make_contest(env, b1)
    ascii_src, ctrl_src = "a" * 1000, "\x01" * 1000                # same character count, 6x the serialized size
    sid_a, sid_c = submit(env, "alice", ascii_src, at(10, 0)), submit(env, "bob", ctrl_src, at(10, 0))
    sa, sc = (_event_size(env.store, s, store, env.store.get_meta(s)) for s in (sid_a, sid_c))
    assert sc - sa == 1000 * 5                                       # \u0001 is 6 bytes, 'a' is 1
    # a limit that sits exactly between them: the ASCII one fits, the control-character one does not, though len(source) is equal
    w = Worker(env.store, env.queue, Recorder(), store.load, max_request_bytes=sa, clock=lambda: at(10, 1))
    drain(env, w)
    assert env.store.get_meta(sid_a)["status"] == "DONE" and env.store.get_meta(sid_c)["status"] == "DONE"
    assert env.store.get_meta(sid_c)["verdict"] == "IE" and "request too large" in env.store.get_meta(sid_c)["detail"]
    assert env.store.get_meta(sid_a)["verdict"] != "IE"
    assert w.stats["too_large"] == 1 and (sid_c not in [i for i, _ in w.backend.seen])       # the judge was never invoked for it


def test_exactly_at_the_limit_passes_and_one_byte_over_fails(make_env, two_bundles):
    store, b1, _ = two_bundles
    env = make_env(); make_contest(env, b1)
    sid = submit(env, "alice", "3 " + "x" * 100, at(10, 0))
    size = _event_size(env.store, sid, store, env.store.get_meta(sid))
    for limit, want_ie in ((size, False), (size - 1, True)):
        e = make_env(); make_contest(e, b1)
        s = submit(e, "alice", "3 " + "x" * 100, at(10, 0))
        drain(e, Worker(e.store, e.queue, Recorder(), store.load, max_request_bytes=limit, clock=lambda: at(10, 1)))
        assert (e.store.get_meta(s)["verdict"] == "IE") is want_ie, (limit, size)


def test_too_large_submission_is_ie_scores_nothing_and_is_not_retried_forever(make_env, two_bundles):
    store, b1, _ = two_bundles
    env = make_env(visibility_s=1, max_receives=5); make_contest(env, b1)
    sid = submit(env, "alice", "3", at(10, 0))
    w = Worker(env.store, env.queue, Recorder(), store.load, max_request_bytes=10, clock=lambda: at(10, 1))
    drain(env, w)
    m = env.store.get_meta(sid)
    assert m["status"] == "DONE" and m["verdict"] == "IE" and m["attempt"] == 1 and w.stats["too_large"] == 1
    assert env.store.get_user_row("c1", "alice") is None
    assert env.wait_idle(5)                                          # message deleted: nothing left to redeliver
    assert w.stats["dup_done"] == 0                                  # ...so no redelivery ever reached a worker


def test_worst_case_real_request_fits_for_every_packed_problem(tmp_path):
    """The pack-time budget is a PROMISE that no 64 KB source can overflow. Build the real worst case and measure the real bytes."""
    near = write_problem(tmp_path / "src", "big", [('"' * 1_000_000, "x\n")])
    root, (b,) = build_bundles(tmp_path, [near])
    p = ProblemStore(root).load("big", b)
    worst_src = "\x01" * wire.MAX_SOURCE_BYTES                       # the most expensive 64 KB the API accepts
    n = len(wire.serialize_request({"id": "x" * 36, "lang": "python", "source": worst_src, "tests": p["tests"],
                                    "limits": p["limits"], "float_tol": p["float_tol"]}))
    assert n <= wire.MAX_REQUEST_BYTES < wire.LAMBDA_SYNC_LIMIT
    print(f"\nworst-case request {n} bytes of {wire.LAMBDA_SYNC_LIMIT} (Lambda limit as documented)")


# ===================================================================================================================
# Check 3: expected answers out of reach of contestant code; hidden contents out of contestant-visible output
# ===================================================================================================================
CANARY_IN = "INCANARY-8d2f\n"
CANARY_OUT = "OUTCANARY-41ab\n"


@pytest.fixture(scope="module")
def canary_bundle(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("canary")
    src = write_problem(tmp / "src", "canary", [(CANARY_IN, CANARY_OUT)])
    root, (b,) = build_bundles(tmp, [src])
    return root, b


LEAKY = {
    "wa_prints_input": ("import sys\nprint(sys.stdin.read())\n", "WA"),
    "re_echoes_input_to_stderr": ("import sys\nsys.stderr.write(sys.stdin.read())\nsys.exit(3)\n", "RE"),
    "re_traceback_with_input": ("import sys\nraise RuntimeError(sys.stdin.read())\n", "RE"),
    "cpp_include_stdin_at_compile_time": ("#include </dev/stdin>\nint main(){}\n", "WA"),   # compile step has no tests: empty include
    "ce_syntax": ("def (:\n", "CE"),
}


@pytest.mark.docker
@pytest.mark.parametrize("name", list(LEAKY))
def test_no_hidden_test_content_reaches_anything_a_contestant_can_see(make_env, canary_bundle, name):
    root, bundle = canary_bundle
    src, expect = LEAKY[name]
    lang = "cpp" if name.startswith("cpp_") else "python"
    env = make_env()
    env.store.create_contest({"id": "c1", "name": "x", "start": START, "end": END, "freeze_min": 30,
                              "problems": [{"label": "A", "problem": "canary"}], "bundle": bundle})
    env.store.register("c1", "alice", "Alice")
    sid = contest_api.submit(env.store, env.queue, contest_id="c1", user="alice", label="A", lang=lang, source=src, now=at(10, 0))["id"]
    judge = ContainerJudge()
    try:
        drain(env, Worker(env.store, env.queue, judge, ProblemStore(root).load, clock=lambda: at(10, 1)))
    finally:
        judge.close()
    meta = env.store.get_meta(sid)
    assert meta["status"] == "DONE" and meta["verdict"] == expect, meta     # the attack ran and ended the way we expected
    view = json.dumps(submission_view(meta))
    for needle in ("INCANARY", "OUTCANARY", CANARY_IN.strip(), CANARY_OUT.strip()):
        assert needle not in view, f"{name}: contestant view leaked {needle}"
    pub = json.dumps(BoardCache(env.store, "c1").get("public"))
    for needle in ("INCANARY", "OUTCANARY"):
        assert needle not in pub
    # and what the database stores about the verdict is also free of hidden test contents (defence in depth for the admin view)
    stored = json.dumps({k: v for k, v in meta.items()})
    for needle in ("OUTCANARY",):
        assert needle not in stored


def test_view_is_a_whitelist_and_hides_failed_test_index_and_internals():
    meta = {"id": "s1", "problem": "A", "lang": "python", "status": "DONE", "verdict": "WA", "failed_test": 7, "bundle": "b" * 16,
            "submitted_at": 5, "time_ms": 10, "mem_kb": 20, "detail": "SECRET expected 42", "user": "alice", "attempt": 2,
            "lease_token": "tok", "problem_ref": "aplusb"}
    v = submission_view(meta)
    assert set(v) == {"id", "problem", "lang", "status", "submitted_at", "verdict", "time_ms", "mem_kb"}      # WA shows no detail, no test index
    assert "failed_test" in submission_view(meta, include_internal=True) and "lease_token" not in submission_view(meta, include_internal=True)
    assert submission_view({**meta, "verdict": "CE", "detail": "x.py:1: error"})["detail"] == "x.py:1: error"
    assert submission_view({**meta, "verdict": "IE", "detail": "tainted environment: /tmp/x"}).get("detail") is None
    assert "verdict" not in submission_view({**meta, "status": "RUNNING"})
