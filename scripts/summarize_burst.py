#!/usr/bin/env python3
"""Aggregate docs/measurements/burst_local.json (LOCAL measurements) across repetitions: pooled percentiles of ordinary contestants' waits."""
import json
import statistics
import sys

d = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "docs/measurements/burst_local.json"))


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


def line(xs):
    return f"n={len(xs):3d} min {min(xs):6.2f}  median {statistics.median(xs):6.2f}  p90 {pct(xs, .9):6.2f}  max {max(xs):6.2f}"


for name, runs in d.items():
    print(f"\n=== {name}  ({len(runs)} runs; {runs[0]['judge'] if 'judge' in runs[0] else ''}; workers={runs[0]['workers']}; limiter={runs[0]['limiter']}; min_interval_s={runs[0].get('min_interval_s', 0)})")
    st = [x for r in runs for x in r["_raw"]["start_wait"]]
    vd = [x for r in runs for x in r["_raw"]["verdict_wait"]]
    print("  wait until judging STARTS (s):", line(st))
    print("  wait until VERDICT recorded (s):", line(vd))
    print("  per-run medians of verdict wait:", [round(statistics.median(r["_raw"]["verdict_wait"]), 2) for r in runs])
    seen = [r["ordinary_verdict_seen_by_poll_s"]["median"] for r in runs]
    print("  verdict first SEEN by the page's polling, per-run medians (s):", seen)
    if runs[0]["flooder"]:
        print("  flooder per run: attempts", [r["flooder"]["attempts"] for r in runs], "accepted", [r["flooder"]["accepted"] for r in runs], "refused (429)", [r["flooder"]["rejected_429"] for r in runs])
    inv = [r["invariants"] for r in runs]
    print("  accepted", [i["accepted"] for i in inv], "| lost", sum(len(i["lost"]) for i in inv), "| completed >1x", sum(len(i["completed_more_than_once"]) for i in inv),
          "| scored twice/missed", sum(i["scored_twice_or_missed"] for i in inv), "| board==recomputed", all(i["board_matches_recomputation"] for i in inv),
          "| redelivered judgements", sum(i["redelivered_judgements"] for i in inv), "| slots left", sum(len(i["slots_left"]) for i in inv))
    for kind in ("learned", "oracle"):
        e = [r["estimator"][kind] for r in runs if r["estimator"] and r["estimator"][kind]]
        if e:
            print(f"  estimator ({kind} mean job time) vs actual start wait: median abs error per run", [x["median_abs_error_s"] for x in e],
                  "| p90", [x["p90_abs_error_s"] for x in e], "| share within 2 s", [x["share_within_2s"] for x in e], "| actual start-wait median", [x["actual_start_wait_median_s"] for x in e])
        else:
            print(f"  estimator ({kind}): not computable (no job had finished when the burst arrived)" if kind == "learned" else "")
    # per-submission database calls from the meter (accepted submissions only)
    acc = statistics.mean(i["accepted"] for i in inv)
    cap = {}
    for r in runs:
        for tag, m in r["capacity_local"].items():
            if tag == "untagged":
                continue
            c = cap.setdefault(tag, {})
            for k, v in m.items():
                c[k] = c.get(k, 0) + v
    print("  DynamoDB LOCAL calls and READ units per run (mean over runs; writes not shown, the emulator under-reports transactions):")
    for tag, m in sorted(cap.items(), key=lambda kv: -kv[1].get("rcu", 0)):
        n = len(runs)
        print(f"     {tag:34s} calls {m.get('calls', 0) / n:8.0f}   read units {m.get('rcu', 0) / n:8.0f}")
