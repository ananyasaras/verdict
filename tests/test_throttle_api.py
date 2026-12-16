"""What the API does when (simulated) DynamoDB throughput runs out: a clear 503 that tells the student to press Submit again, nothing half-written,
and a retry with the same client_id that produces exactly one submission. LOCAL simulation (see throttle_sim.py), not AWS."""
import threading
import time
import uuid

import pytest
from httplib import Client
from verdict_svc.devstack import Stack
from verdict_svc.http_api import BUSY_MESSAGE

pytestmark = pytest.mark.local_aws


@pytest.fixture
def stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3, config_ttl_s=0.0, reject_ttl_s=2.0, ddb_max_attempts=2, advancing_clock=True,
              contest_config={"max_outstanding": 2, "min_interval_s": 10}).start()
    s.throttle.enabled = True
    yield s
    s.close()


def starve(s):
    s.throttle.tokens["w"] = -10_000.0               # the write bucket is empty for a long while

def refill(s):
    s.throttle.tokens["w"] = s.throttle.rate["w"] * s.throttle.depth


def metas(s, user=None):
    return [m for m in s.scan("SUB#") if m["SK"] == "META" and (user is None or m["user"] == user)]


def test_throttled_first_click_gets_busy_503_nothing_is_stored_and_the_retry_is_one_submission(stack):
    s = stack; c = Client(s.url).login("alice")
    cid = str(uuid.uuid4())
    body = {"label": "A", "lang": "python", "source": "AC", "client_id": cid}
    starve(s)
    st, h, js, _ = c.req("POST", "/api/submissions", body)
    assert st == 503 and js["error"] == "busy" and js["message"] == BUSY_MESSAGE and h["retry-after"] == "2"
    assert "Your code is still in the box" in js["message"] and "will not be counted twice" in js["message"]
    assert h["cache-control"].startswith("private") and "traceback" not in str(js).lower()
    refill(s)
    assert metas(s) == []                                              # the refused click left nothing behind
    assert not s.store.outstanding("demo", "alice", consistent=True)  # and holds no slot
    st, _, js, _ = c.req("POST", "/api/submissions", body)             # the student presses Submit again: same client_id
    assert st == 202 and js["created"] is True
    st, _, js2, _ = c.req("POST", "/api/submissions", body)            # and again (impatient)
    assert st == 202 and js2["id"] == js["id"] and js2["created"] is False
    time.sleep(1.5)
    assert len(metas(s)) == 1 and not s.store.outstanding("demo", "alice", consistent=True)


def test_lost_confirmation_retry_inside_the_10s_interval_is_not_refused_and_not_duplicated(stack):
    s = stack; c = Client(s.url).login("alice")
    body = {"label": "A", "lang": "python", "source": "AC", "client_id": str(uuid.uuid4())}
    st, _, first, _ = c.req("POST", "/api/submissions", body)          # the server accepted; imagine the answer never reached the browser
    assert st == 202
    st, _, again, _ = c.req("POST", "/api/submissions", body)          # the page retries one second later, well inside min_interval_s=10
    assert st == 202 and again["id"] == first["id"] and again["created"] is False
    other = {"label": "A", "lang": "python", "source": "AC", "client_id": str(uuid.uuid4())}
    st, _, js, _ = c.req("POST", "/api/submissions", other)            # a genuinely NEW submission inside the interval is still refused
    assert st == 429 and js["error"] == "too_soon"
    assert len(metas(s, "alice")) == 1


def test_double_click_sends_two_requests_with_one_id_and_makes_one_submission(stack):
    s = stack; c = Client(s.url).login("alice")
    body = {"label": "A", "lang": "python", "source": "AC", "client_id": str(uuid.uuid4())}
    out = []
    ts = [threading.Thread(target=lambda: out.append(c.req("POST", "/api/submissions", body))) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert {o[0] for o in out} <= {202, 503}                            # some copies may be told "busy" by the (simulated) throttle: that is allowed
    ok = [o[2] for o in out if o[0] == 202]
    assert len({j["id"] for j in ok}) <= 1 and sum(1 for j in ok if j["created"]) <= 1
    for _ in range(10):                                                 # the page's retry, same client_id, until it is confirmed
        st, _, js, _ = c.req("POST", "/api/submissions", body)
        if st == 202:
            break
        time.sleep(1.0)
    assert st == 202 and (not ok or js["id"] == ok[0]["id"])
    time.sleep(1.5)
    assert len(metas(s, "alice")) == 1 and not s.store.outstanding("demo", "alice", consistent=True)


def test_a_poll_that_is_throttled_is_a_clean_503_and_the_next_poll_works(stack):
    s = stack; c = Client(s.url).login("alice")
    st, _, js, _ = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC"})
    assert st == 202
    time.sleep(1.0)
    s.throttle.tokens["r"] = -10_000.0
    st, _, js2, _ = c.req("GET", f"/api/submissions/{js['id']}")
    assert st == 503 and js2["error"] == "busy"
    s.throttle.tokens["r"] = 25.0
    st, _, js3, _ = c.req("GET", f"/api/submissions/{js['id']}")
    assert st == 200 and js3["id"] == js["id"]
