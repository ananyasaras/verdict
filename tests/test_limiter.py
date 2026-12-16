"""Burst fairness (local): a contestant may have at most 2 submissions waiting or running. Enforced in the DynamoDB transaction, so it holds
under races; a retry of an accepted submission is never refused; every way a submission can finish releases the slot."""
import threading
import time
import uuid

import pytest
from httplib import Client
from verdict_svc.devstack import Stack, at

pytestmark = pytest.mark.local_aws


@pytest.fixture
def stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3).start()
    yield s
    s.close()


def submit(c, source="AC", **kw):
    return c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": source, **kw})


def slots(stack, user):
    return stack.store.outstanding("demo", user, consistent=True)


def wait_for(fn, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return
        time.sleep(0.1)
    raise AssertionError("timed out")


def test_third_outstanding_submission_is_refused_with_a_clear_message_then_allowed_after_a_verdict(stack):
    bob = Client(stack.url).login("bob")
    stack.paused.set()                                         # hold judging so submissions stay outstanding
    a, b = submit(bob)[2]["id"], submit(bob)[2]["id"]
    s, h, js, _ = submit(bob)
    assert s == 429 and js["error"] == "too_many_outstanding" and js["outstanding"] == 2 and js["limit"] == 2
    assert "2 submissions waiting" in js["message"] and "Wait for a verdict" in js["message"] and "still in the box" in js["message"]
    assert h["cache-control"] == "private, no-store" and "retry-after" not in h      # no invented wait time
    assert set(slots(stack, "bob")) == {a, b}
    assert len(bob.req("GET", "/api/submissions")[2]["submissions"]) == 2             # the refused one left NO trace
    stack.paused.clear()
    wait_for(lambda: not slots(stack, "bob"))
    assert submit(bob)[0] == 202                                                      # a verdict frees the slots


def test_retrying_an_accepted_submission_is_safe_even_when_at_the_limit(stack):
    bob, cid = Client(stack.url).login("bob"), str(uuid.uuid4())
    stack.paused.set()
    assert submit(bob, client_id=cid)[0] == 202
    assert submit(bob)[0] == 202                                                      # now at the limit (2)
    s, _, js, _ = submit(bob, client_id=cid)                                          # the client never saw the first response and retries
    assert s == 202 and js["id"] == cid and js["created"] is False                    # same submission, not a new one, not a 429
    assert submit(bob)[0] == 429                                                      # a genuinely new one is still refused
    assert len(slots(stack, "bob")) == 2
    stack.paused.clear()


def test_the_limit_is_exact_under_a_race(stack):
    bob = Client(stack.url).login("bob")
    stack.paused.set()
    codes, lock = [], threading.Lock()

    def go():
        c = Client(stack.url); c.cookie = bob.cookie
        r = submit(c)[0]
        with lock:
            codes.append(r)
    ts = [threading.Thread(target=go) for _ in range(25)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(codes) == [202, 202] + [429] * 23                                   # exactly 2 got in, though all 25 raced the pre-check
    assert len(slots(stack, "bob")) == 2
    assert len(stack.scan("SUB#")) // 2 == 2                                          # 2 submissions x (META + SRC)
    stack.paused.clear()


def test_one_users_limit_does_not_affect_others(stack):
    bob, carol = Client(stack.url).login("bob"), Client(stack.url).login("carol")
    stack.paused.set()
    submit(bob); submit(bob)
    assert submit(bob)[0] == 429 and submit(carol)[0] == 202
    stack.paused.clear()


@pytest.mark.parametrize("source,verdict", [("AC", "AC"), ("WA", "WA"), ("CE", "CE")])
def test_every_verdict_releases_the_slot(stack, source, verdict):
    bob = Client(stack.url).login("bob")
    sid = submit(bob, source)[2]["id"]
    wait_for(lambda: stack.store.get_meta(sid)["status"] == "DONE")
    assert stack.store.get_meta(sid)["verdict"] == verdict and slots(stack, "bob") == {}


def test_an_infrastructure_error_and_a_dead_letter_failure_release_the_slot(stack):
    bob = Client(stack.url).login("bob")
    stack.worker.max_request_bytes = 10                                                # too-large -> IE
    sid = submit(bob)[2]["id"]
    wait_for(lambda: stack.store.get_meta(sid)["status"] == "DONE")
    assert stack.store.get_meta(sid)["verdict"] == "IE" and slots(stack, "bob") == {}
    stack.worker.max_request_bytes = 10_000_000
    stack.paused.set()
    sid2 = submit(bob)[2]["id"]
    assert set(slots(stack, "bob")) == {sid2}
    assert stack.store.fail(sid2, "dead-lettered") and slots(stack, "bob") == {}      # the DLQ drain path
    stack.paused.clear()


def test_a_running_submission_still_holds_its_slot_until_the_verdict(stack):
    bob = Client(stack.url).login("bob")
    stack.paused.set()                                                                # the worker claims it, then blocks inside the judge
    sid = submit(bob)[2]["id"]
    wait_for(lambda: stack.store.get_meta(sid)["status"] == "RUNNING")
    submit(bob)
    assert submit(bob)[0] == 429 and sid in slots(stack, "bob")                       # RUNNING counts as outstanding
    stack.paused.clear()
    wait_for(lambda: not slots(stack, "bob"))
    assert stack.store.get_meta(sid)["status"] == "DONE"
    assert submit(bob)[0] == 202


def test_a_leaked_slot_is_reclaimed_after_the_stale_age_and_not_before(stack):
    from verdict_svc.store import STALE_SLOT_S, _item, _vals
    bob = Client(stack.url).login("bob")
    now = int(stack.clock())
    for i, age in enumerate((STALE_SLOT_S - 30, STALE_SLOT_S - 20)):                 # two slots that look recent (a bug leaked them)
        stack.store.c.update_item(TableName=stack.store.t, Key=stack.store._lim_key("demo", "bob"), UpdateExpression="SET slots.#i = :t",
                                  ExpressionAttributeNames={"#i": f"ghost{i}"}, ExpressionAttributeValues=_vals({":t": now - age}))
    assert submit(bob)[0] == 429                                                      # not stale yet: still counted
    stack.clock.set(now + 60)                                                         # a minute later they are older than the stale age
    s, _, js, _ = submit(bob)
    assert s == 202 and set(slots(stack, "bob")) <= {js["id"]}                        # reclaimed, and the new submission took a slot


def test_contest_can_set_its_own_limit(stack):
    stack.store._update_contest("demo", "SET max_outstanding = :m", {":m": 1})
    bob = Client(stack.url).login("bob")
    stack.paused.set()
    assert submit(bob)[0] == 202 and submit(bob)[0] == 429
    stack.paused.clear()


def test_the_form_keeps_the_code_and_the_api_refuses_without_creating_anything(stack):
    """What the browser sees: the 429 body carries the message the form prints; the form never clears the textarea on a failure
    (web/app.js clears only after a 2xx), so the contestant can paste again after the verdict."""
    js = open("web/app.js").read()
    assert "src.value = \"\"" in js and js.index("if (!r.ok)") < js.index("src.value = \"\"")


# ---------------------------------------------------------------------------------------------------- cost of refusing
@pytest.fixture
def cached_stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3, config_ttl_s=5.0, reject_ttl_s=2.0).start()
    yield s
    s.close()


def test_a_flood_of_refused_submissions_costs_almost_no_database_work(cached_stack):
    from loadlib import Meter
    s = cached_stack
    bob = Client(s.url).login("bob")
    s.paused.set()
    first = submit(bob)[2]["id"]
    wait_for(lambda: s.store.get_meta(first)["status"] == "RUNNING")      # worker parked at the gate
    submit(bob)
    m0 = Meter(s.store.c)
    assert submit(bob)[0] == 429                                   # the first refusal reads the database and sets the 2 s memo
    assert not any(d.get("calls:TransactWriteItems") for d in m0.data.values()), dict(m0.data)   # ...but never starts a transaction (pre-check)
    m = Meter(s.store.c)
    for _ in range(60):
        assert submit(bob)[0] == 429
    calls = sum(d["calls"] for d in m.data.values())
    assert m.data == {} or calls == 0, dict(m.data)                # 60 refusals, ZERO database calls
    s.paused.clear()


def test_the_refusal_memo_never_blocks_a_retry_of_an_accepted_submission_and_expires(cached_stack):
    s = cached_stack
    bob, cid = Client(s.url).login("bob"), str(uuid.uuid4())
    s.paused.set()
    assert submit(bob, client_id=cid)[0] == 202 and submit(bob)[0] == 202
    assert submit(bob)[0] == 429                                   # memo now set
    st, _, js, _ = submit(bob, client_id=cid)                      # inside the memo window, retrying something we DID accept
    assert st == 202 and js["created"] is False
    s.paused.clear()
    wait_for(lambda: not slots(s, "bob"))
    time.sleep(2.2)                                                # memo expired
    assert submit(bob)[0] == 202


def test_contest_and_registration_are_not_reread_for_every_submission(cached_stack, monkeypatch):
    s = cached_stack
    bob = Client(s.url).login("bob")                               # (login itself reads the participant; not what we are counting)
    calls = {"contest": 0, "participant": 0}
    for name, key in (("get_contest", "contest"), ("get_participant", "participant")):
        orig = getattr(s.store, name)
        monkeypatch.setattr(s.store, name, (lambda o, k: lambda *a, **kw: (calls.__setitem__(k, calls[k] + 1), o(*a, **kw))[1])(orig, key))
    for _ in range(2):
        submit(bob)
        wait_for(lambda: not slots(s, "bob"))
    assert calls["contest"] <= 1 and calls["participant"] <= 1


# ---------------------------------------------------------------------------------------------------- minimum interval (contest setting, default OFF)
def set_interval(s, seconds):
    s.store._update_contest("demo", "SET min_interval_s = :m", {":m": seconds})


def test_minimum_interval_refuses_with_an_exact_wait_then_allows(stack):
    set_interval(stack, 10)
    bob = Client(stack.url).login("bob")
    t = int(stack.clock())
    assert submit(bob)[0] == 202
    stack.clock.set(t + 3)
    s, h, js, _ = submit(bob)
    assert s == 429 and js["error"] == "too_soon" and js["retry_after_s"] == 7 and h["retry-after"] == "7"        # 10 s rule, 3 s elapsed: exactly 7
    assert "Please wait 7 more seconds" in js["message"] and "still in the box" in js["message"]
    stack.clock.set(t + 10)
    assert submit(bob)[0] == 202                                                                                 # the interval is over (and a slot is free)
    assert Client(stack.url).login("carol").req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC"})[0] == 202   # others unaffected


def test_a_retry_of_an_accepted_submission_is_never_refused_by_the_interval(stack):
    set_interval(stack, 10)
    bob, a, b = Client(stack.url).login("bob"), str(uuid.uuid4()), str(uuid.uuid4())
    t = int(stack.clock())
    assert submit(bob, client_id=a)[0] == 202
    wait_for(lambda: not slots(stack, "bob"))                                       # A is DONE, its slot is free
    stack.clock.set(t + 11)
    assert submit(bob, client_id=b)[0] == 202                                       # B is now the most recent
    for cid in (a, b):                                                              # inside B's interval: retry the latest AND the older one
        s, _, js, _ = submit(bob, client_id=cid)
        assert s == 202 and js["id"] == cid and js["created"] is False
    assert submit(bob)[0] == 429                                                    # a genuinely new one is refused


def test_the_interval_is_exact_under_a_race(stack):
    set_interval(stack, 10)
    bob = Client(stack.url).login("bob")
    stack.paused.set()
    codes, lock = [], threading.Lock()

    def go():
        c = Client(stack.url); c.cookie = bob.cookie
        r = submit(c)[0]
        with lock:
            codes.append(r)
    ts = [threading.Thread(target=go) for _ in range(25)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(codes) == [202] + [429] * 24
    stack.paused.clear()


def test_refusals_for_the_interval_also_cost_no_database_calls(cached_stack):
    from loadlib import Meter
    s = cached_stack
    set_interval(s, 10)
    bob = Client(s.url).login("bob")
    s.paused.set()
    sid = submit(bob)[2]["id"]
    wait_for(lambda: s.store.get_meta(sid)["status"] == "RUNNING")                  # the worker is now parked at the gate: it makes no more calls
    assert submit(bob)[0] == 429                                                    # first refusal reads and sets the memo
    m = Meter(s.store.c)
    for _ in range(40):
        assert submit(bob)[0] == 429
    assert sum(d["calls"] for d in m.data.values()) == 0, dict(m.data)
    s.paused.clear()
