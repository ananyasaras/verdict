"""The local throughput simulator: cost rules, admission, refill, and that botocore's real retry logic runs against it."""
import time
import uuid

import pytest
from botocore.exceptions import ClientError
from verdict_svc import store as storemod
from verdict_svc.store import _item
from verdict_svc.throttle_sim import ThrottleModel, item_size, write_units

pytestmark = pytest.mark.local_aws


def setup(emulators, attempts, **kw):
    c = storemod.make_client(emulators["ddb"], max_attempts=attempts)
    t = "t" + uuid.uuid4().hex[:8]
    storemod.create_table(c, t)
    m = ThrottleModel(c, **kw)
    m.enabled = True
    return c, t, m


def put(c, t, kb=0.1, n=0):          # kb=4.5 -> a 5-unit write
    c.put_item(TableName=t, Item=_item({"PK": f"k{n}-{uuid.uuid4().hex[:6]}", "SK": "x", "pad": "a" * int(kb * 1024)}))


def test_write_cost_rules():
    small, big = _item({"PK": "a", "SK": "b"}), _item({"PK": "a", "SK": "b", "pad": "x" * 5000})
    assert write_units("PutItem", {"Item": small}) == 1 and write_units("PutItem", {"Item": big}) == 5
    assert write_units("UpdateItem", {}) == 1 and write_units("DeleteItem", {}) == 1
    tx = {"TransactItems": [{"Put": {"Item": big}}, {"Put": {"Item": small}}, {"Update": {}}, {"Delete": {}}]}
    assert write_units("TransactWriteItems", tx) == 2 * (5 + 1 + 1 + 1)
    assert item_size(small) < 20


def test_disabled_model_changes_nothing(emulators):
    c, t, m = setup(emulators, 1, wcu=1)
    m.enabled = False
    for i in range(10):
        put(c, t)                                           # would be throttled if it were on
    assert not m.throttled


def test_refuses_with_the_real_error_name_once_the_bucket_is_empty_and_refills(emulators):
    c, t, m = setup(emulators, 1, wcu=25, depth_s=1.0)      # one attempt: see the raw refusal
    ok = 0
    with pytest.raises(ClientError) as e:
        for i in range(100):
            put(c, t, kb=4.5); ok += 1                      # 5 units each
    assert e.value.response["Error"]["Code"] == "ProvisionedThroughputExceededException"
    assert 5 <= ok <= 8                                     # one second of capacity (25 units = 5 writes), plus refill during the loop and one overspend
    time.sleep(1.5)
    put(c, t, kb=4.5)                                       # refilled


def test_a_single_request_may_overspend_then_everything_waits(emulators):
    c, t, m = setup(emulators, 1, wcu=25, depth_s=1.0)
    c.put_item(TableName=t, Item=_item({"PK": "big", "SK": "x", "pad": "a" * 40_000}))      # 40 units against a 25-unit bucket: admitted
    with pytest.raises(ClientError):
        put(c, t)                                                                           # balance is now negative: refused
    time.sleep(1.2)                                                                         # 25/s refill: -15 -> positive after ~0.6 s
    put(c, t)


def test_botocore_retries_throttled_attempts_with_backoff(emulators):
    c, t, m = setup(emulators, 10, wcu=5, depth_s=1.0)
    put(c, t, kb=4.5); put(c, t, kb=4.5)                    # 5 + 5 units against a 5-unit bucket: balance goes negative
    t0 = time.monotonic()
    put(c, t, kb=4.5)                                       # throttled, retried by botocore itself with backoff, succeeds once tokens refill (about 1 s)
    waited = time.monotonic() - t0
    assert sum(m.throttled.values()) >= 2 and 0.3 < waited < 6.0, (dict(m.throttled), waited)


def test_long_run_average_cannot_exceed_the_rate(emulators):
    c, t, m = setup(emulators, 10, wcu=20, depth_s=1.0)
    t0, done = time.monotonic(), 0
    while time.monotonic() - t0 < 4.0:
        try:
            put(c, t, kb=2.5); done += 1                    # 3 units each
        except ClientError:
            pass
    elapsed = time.monotonic() - t0
    units = done * 3
    assert units <= 20 * elapsed + 20 + 3                   # rate x time + one second of bucket + one overspend
    assert units >= 20 * elapsed * 0.5                      # and it does keep working, not locked out
