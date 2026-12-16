"""Burst fairness, LOCAL measurements + invariants. VERDICT_BURST_REPS=3 (default 1) and VERDICT_BURST_OUT=<path> for the full measurement."""
import json
import os

import pytest
from loadlib import run_scenario

pytestmark = [pytest.mark.docker, pytest.mark.local_aws, pytest.mark.slow]
REPS = int(os.environ.get("VERDICT_BURST_REPS", "1"))
OUT = os.environ.get("VERDICT_BURST_OUT", "build/burst_local.json")

SCENARIOS = {
    "A_60_ordinary_no_flood": dict(ordinary=60, flooder=False, limiter=True),
    "B_flood_NO_limiter": dict(ordinary=59, flooder=True, limiter=False),
    "C_flood_WITH_limiter": dict(ordinary=59, flooder=True, limiter=True),
    "E_flood_WITH_limiter_and_10s_interval": dict(ordinary=59, flooder=True, limiter=True, min_interval_s=10),
    # synthetic: every job takes 1.0 s (a guess at a Lambda-like service time, NOT measured on Lambda) to see a deeper queue and test the estimator
    "D_60_simultaneous_synthetic_1s_jobs": dict(ordinary=60, flooder=False, limiter=True, judge="fake", fake_delay=1.0, crowd_window_s=1.0),
}


def test_burst_scenarios(emulators):
    only = os.environ.get("VERDICT_BURST_ONLY")                     # comma-separated scenario names: run those and MERGE into the existing results file
    results = json.load(open(OUT)) if only and os.path.exists(OUT) else {}
    for name, kw in SCENARIOS.items():
        if only and name not in only.split(","):
            continue
        results[name] = [run_scenario(emulators, seed=100 + r, **kw) for r in range(REPS)]
        for r in results[name]:
            inv = r["invariants"]
            assert inv["all_done"] and not inv["lost"], (name, inv["lost"])                  # no accepted submission lost
            assert not inv["completed_more_than_once"], (name, inv["completed_more_than_once"])
            assert not inv["scored_twice_or_missed"] and inv["board_matches_recomputation"], (name, inv)
            assert inv["metas_in_db"] == inv["accepted"], (name, inv)                         # refused requests left no submission behind
            assert inv["other_statuses"] == 0 and inv["slots_left"] == {}, (name, inv)
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    json.dump(results, open(OUT, "w"), indent=1, default=str)
    for name, runs in results.items():
        for r in runs:
            print(f"\n{name}: wall {r['wall_s']} s | start {r['ordinary_wait_to_start_s']} | verdict {r['ordinary_time_to_verdict_s']} | flooder {r['flooder']}")
