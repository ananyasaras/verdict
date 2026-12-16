#!/usr/bin/env python3
"""Print the rehearsal results as compact tables (reads docs/measurements/rehearsal_local.json). No network, no AWS."""
import json, sys
path = sys.argv[1] if len(sys.argv) > 1 else "docs/measurements/rehearsal_local.json"
d = json.load(open(path))
f = lambda s: "-" if not s or not s.get("n") else f'{s["median"]}/{s["p90"]}/{s["max"]}'
for name, r in d.items():
    inv = r["invariants"]; t = r["throttle"]
    print(f"\n=== {name}  (ok={inv['ok']}) config={ {k: v for k, v in r['config'].items() if k in ('throttle','api_attempts','worker_attempts','worker_retry_s')} }")
    print(f"{'phase':34} {'n':>3} {'>1 press':>8} {'click->id med/p90/max':>22} {'id->verdict':>18} {'page saw verdict':>18} {'click->verdict':>18}")
    for ph, v in r["timings"].items():
        print(f"{ph:34} {v['submissions']:>3} {v['clicks_needing_more_than_one_press']:>8} {f(v['click_to_confirmed_id_s']):>22} {f(v['confirmed_id_to_verdict_s']):>18} {f(v['confirmed_id_to_verdict_seen_by_page_s']):>18} {f(v['click_to_verdict_total_s']):>18}")
    print("  throttle:", {k: t[k] for k in ("peak_write_units_in_a_second", "seconds_write_saturated", "throttled_attempts_write", "throttled_attempts_read", "worker_exceptions_that_returned_the_message_to_the_queue", "judge_workers_stats")})
    print("  invariants:", {k: v for k, v in inv.items() if k not in ("board_diff_if_any",)})
    if inv["board_diff_if_any"]["final_vs_raw"] or inv["board_diff_if_any"]["frozen_vs_recomputed"]:
        print("  BOARD DIFF:", inv["board_diff_if_any"])
