import itertools
import random

import pytest
from verdict_svc.scoring import derive, verdict_class

START = 1_000_000


def L(*entries):
    return {sid: {"ts": START + m * 60 + s, "cls": c} for sid, m, s, c in entries}


def test_first_ac_penalty_counts_earlier_wrongs_only():
    led = L(("a", 3, 0, "WRONG"), ("b", 7, 0, "WRONG"), ("c", 12, 30, "AC"), ("d", 20, 0, "WRONG"))
    assert derive(led, START) == {"solved": True, "penalty": 12 + 40, "wrong": 2}


def test_unsolved_has_zero_penalty():
    assert derive(L(("a", 3, 0, "WRONG")), START) == {"solved": False, "penalty": 0, "wrong": 1}


def test_later_ac_ignored():
    led = L(("a", 5, 0, "AC"), ("b", 9, 0, "AC"), ("c", 8, 0, "WRONG"))
    assert derive(led, START) == {"solved": True, "penalty": 5, "wrong": 0}


def test_minutes_truncate_not_round():
    assert derive(L(("a", 4, 59, "AC")), START)["penalty"] == 4


def test_same_second_ties_break_by_submission_id():
    led = {"a": {"ts": START + 60, "cls": "WRONG"}, "b": {"ts": START + 60, "cls": "AC"}}
    assert derive(led, START) == {"solved": True, "penalty": 1 + 20, "wrong": 1}


def test_ce_and_ie_do_not_count():
    assert [verdict_class(v) for v in ("AC", "WA", "TLE", "MLE", "RE", "CE", "IE")] == \
           ["AC", "WRONG", "WRONG", "WRONG", "WRONG", None, None]


def naive_counter(arrivals):
    """The tempting implementation: update counters as each verdict arrives."""
    solved, wrong, penalty = False, 0, 0
    for sid, m, s, c in arrivals:
        if solved:
            continue
        if c == "AC":
            solved, penalty = True, m + 20 * wrong
        else:
            wrong += 1
    return {"solved": solved, "penalty": penalty, "wrong": wrong}


def test_ledger_is_order_independent_but_a_naive_counter_is_not():
    entries = [("s1", 2, 0, "WRONG"), ("s2", 5, 0, "WRONG"), ("s3", 9, 0, "AC"), ("s4", 11, 0, "WRONG")]
    want = {"solved": True, "penalty": 9 + 40, "wrong": 2}
    naive_results, ledger_results = set(), set()
    for perm in itertools.permutations(entries):
        naive_results.add(tuple(sorted(naive_counter(perm).items())))
        ledger = {}
        for sid, m, s, c in perm:               # verdicts arrive in this order, one at a time
            ledger[sid] = {"ts": START + m * 60 + s, "cls": c}
        ledger_results.add(tuple(sorted(derive(ledger, START).items())))
        assert derive(ledger, START) == want    # once all are in, the answer is the same
    assert len(naive_results) > 1               # the counter gives different penalties depending on arrival order
    assert len(ledger_results) == 1


def test_reapplying_the_same_submission_is_a_noop():
    led = L(("a", 3, 0, "WRONG"), ("c", 12, 0, "AC"))
    before = derive(led, START)
    led["c"] = {"ts": START + 12 * 60, "cls": "AC"}   # same key, same value: set semantics
    assert derive(led, START) == before


@pytest.mark.parametrize("seed", range(20))
def test_random_ledgers_never_crash_and_penalty_rule_holds(seed):
    rnd = random.Random(seed)
    led = {f"s{i}": {"ts": START + rnd.randint(0, 7200), "cls": rnd.choice(["AC", "WRONG", "WRONG"])} for i in range(rnd.randint(0, 12))}
    r = derive(led, START)
    acs = sorted((e["ts"], k) for k, e in led.items() if e["cls"] == "AC")
    assert r["solved"] == bool(acs)
    if acs:
        t, k = acs[0]
        wrongs = sum(1 for kk, e in led.items() if e["cls"] == "WRONG" and (e["ts"], kk) < (t, k))
        assert r["penalty"] == (t - START) // 60 + 20 * wrongs
