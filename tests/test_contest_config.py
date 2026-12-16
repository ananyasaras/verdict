"""The college-contest configuration (max_outstanding=2, min_interval_s=10, freeze 30 min) is what a contest created from it gets, and it stays configurable."""
import time

import pytest
from httplib import Client
from verdict_svc.contest_config import COLLEGE_CONTEST
from verdict_svc.devstack import Stack

pytestmark = pytest.mark.local_aws


def test_college_configuration_values():
    assert COLLEGE_CONTEST == {"freeze_min": 30, "max_outstanding": 2, "min_interval_s": 10}


@pytest.fixture
def stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3, config_ttl_s=0.0, reject_ttl_s=0.0, advancing_clock=True, contest_config=COLLEGE_CONTEST).start()
    yield s
    s.close()


def post(c, src="AC"):
    return c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": src})


def test_the_stored_contest_carries_the_college_limits(stack):
    c = stack.store.get_contest("demo")
    assert (c["freeze_min"], c["max_outstanding"], c["min_interval_s"]) == (30, 2, 10)


def test_interval_is_enforced_then_configurable_without_a_deploy(stack):
    c = Client(stack.url).login("alice")
    assert post(c)[0] == 202
    st, h, js, _ = post(c)                                                # immediately again: inside 10 s
    assert st == 429 and js["error"] == "too_soon" and 1 <= js["retry_after_s"] <= 10 and "Retry-After" in {k.title() for k in h}
    stack.store.set_limits("demo", min_interval_s=0)                      # organizer turns the interval off (a database update, no deploy)
    assert post(c)[0] == 202
    stack.store.set_limits("demo", min_interval_s=30, max_outstanding=3)  # ...and on again, with a different value, and a different cap
    ct = stack.store.get_contest("demo")
    assert (ct["min_interval_s"], ct["max_outstanding"]) == (30, 3)
    bob = Client(stack.url).login("bob")
    assert post(bob)[0] == 202
    st, _, js, _ = post(bob)
    assert st == 429 and js["error"] == "too_soon" and js["retry_after_s"] > 10   # the new value is in force


def test_set_limits_changes_only_what_it_is_given(stack):
    stack.store.set_limits("demo", max_outstanding=5)
    c = stack.store.get_contest("demo")
    assert c["max_outstanding"] == 5 and c["min_interval_s"] == 10 and c["freeze_min"] == 30
