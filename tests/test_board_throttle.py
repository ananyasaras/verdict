"""The leaderboard cache when DynamoDB refuses reads for lack of throughput: keep serving the last good board (bounded age), stop hammering the
table (one try per retry window), forget stale boards on invalidate (unfreeze). Pure unit tests with a stub store (no emulator needed)."""
import pytest
from botocore.exceptions import ClientError
from verdict_svc.leaderboard import BoardCache

pytestmark = pytest.mark.unit if False else []


def throttle():
    return ClientError({"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "x"}}, "Query")


class Store:
    def __init__(self):
        self.calls, self.fail = 0, None
        self.contest = {"id": "c", "start": 1000, "end": 20000, "freeze_min": 30, "problems": [{"label": "A", "problem": "a", "title": "A"}]}

    def get_contest(self, cid):
        self.calls += 1
        if self.fail:
            raise self.fail
        return self.contest

    def list_participants(self, cid):
        return [{"user": "u1", "name": "U1"}], 0.5

    def all_user_rows(self, cid):
        return [], 0.5


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def cache(store, clk, **kw):
    return BoardCache(store, "c", ttl_s=5.0, clock=clk, now=lambda: 5000.0, retry_s=2.0, max_stale_s=60.0, **kw)


def test_serves_the_last_good_board_and_tries_once_per_retry_window():
    st, clk = Store(), Clock(); c = cache(st, clk)
    good = c.get("public")
    st.fail = throttle(); st.calls = 0
    clk.t += 6                                              # TTL over: a refresh is due, and it is refused
    for _ in range(50):                                     # 50 viewers polling in the same moment
        assert c.get("public") is good                      # the old board, not an error
    assert st.calls == 1                                    # ONE attempt, not 50
    clk.t += 1; [c.get("public") for _ in range(50)]
    assert st.calls == 1                                    # still inside the 2 s window
    clk.t += 1.5; c.get("public")
    assert st.calls == 2                                    # next window: one more try
    assert c.stale_served >= 100 and c.refresh_throttled == 2


def test_recovers_as_soon_as_the_table_answers():
    st, clk = Store(), Clock(); c = cache(st, clk)
    c.get("public"); st.fail = throttle(); clk.t += 6; c.get("public")
    st.fail = None; clk.t += 3
    fresh = c.get("public")
    assert c.refreshes == 2 and fresh is c.get("public")


def test_cold_start_with_nothing_to_serve_raises_the_throttle_error_and_does_not_hammer():
    st, clk = Store(), Clock(); st.fail = throttle(); c = cache(st, clk)
    for _ in range(20):
        with pytest.raises(ClientError):
            c.get("public")
    assert st.calls == 1


def test_stale_board_is_not_served_forever():
    st, clk = Store(), Clock(); c = cache(st, clk)
    c.get("public"); st.fail = throttle()
    clk.t += 30; c.get("public")                            # 30 s old: still acceptable
    clk.t += 40                                             # 70 s old: too old to show as current
    with pytest.raises(ClientError):
        c.get("public")


def test_invalidate_forgets_stale_boards_so_an_unfreeze_never_serves_the_frozen_one():
    st, clk = Store(), Clock(); c = cache(st, clk)
    c.get("public"); st.fail = throttle(); clk.t += 6
    c.invalidate()                                          # what the unfreeze does
    with pytest.raises(ClientError):
        c.get("public")                                     # an error, not the old (frozen) board


def test_other_errors_are_never_hidden_or_remembered():
    st, clk = Store(), Clock(); c = cache(st, clk)
    c.get("public"); st.fail = ValueError("boom"); clk.t += 6
    with pytest.raises(ValueError):
        c.get("public")
    st.fail = None
    assert c.get("public") is not None                      # no negative caching for real bugs


def test_each_view_has_its_own_stale_entry():
    st, clk = Store(), Clock(); c = cache(st, clk)
    pub = c.get("public"); st.fail = throttle(); clk.t += 6
    with pytest.raises(ClientError):
        c.get("full", admin=True)                           # the organizer view was never cached: nothing to serve, and the public one is not substituted
    assert c.get("public") is pub
