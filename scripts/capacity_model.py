#!/usr/bin/env python3
"""PROJECTED DynamoDB usage on AWS. Pure arithmetic, no AWS call, nothing measured on AWS.
Inputs are (1) the documented capacity rules as I recall them (UNVERIFIED against current AWS docs here), (2) the database operations each step performs,
counted from the code and cross-checked against the local call counts in docs/measurements/burst_local.json (DynamoDB LOCAL call counts; its capacity
numbers for transactional WRITES do not follow the rules, so only its call counts and its READ numbers are used).
Rules used: write 1 WCU per KB of item (rounded up), transactional write x2; read 1 RCU per 4 KB strongly consistent, 0.5 eventually consistent."""
import json
import math
import sys

PROVISIONED_WCU = PROVISIONED_RCU = 25
BURST_BANK_S = 300            # recollection: unused capacity can be banked for up to 5 minutes. UNVERIFIED, and not guaranteed to be available.


def per_submission(src_kb: float, wait_s: float):
    """Capacity one accepted submission uses, by step."""
    kb = lambda x: math.ceil(x)
    submit_w = 2 * (kb(1) + kb(src_kb) + kb(1) + kb(1) + kb(1))          # transaction: META, SRC, PEND marker, USUB entry, LIM slot
    claim_w = 1
    complete_w = 2 * (kb(1) + kb(1) + kb(1) + kb(1))                      # META update, marker delete, LIM slot release, standings row
    submit_r = 0.5                                                        # limiter pre-check, eventually consistent (contest/registration cached)
    worker_r = math.ceil(src_kb / 4) + 1 + 1                              # get_source, get_meta, get_user_row (all strongly consistent)
    polls = min(wait_s, 10) / 2 + max(wait_s - 10, 0) / 5 + 1             # the page's schedule: every 2 s for 10 s, then every 5 s
    poll_r = 0.5 * polls                                                  # eventually consistent single-item read
    return {"WCU": submit_w + claim_w + complete_w, "RCU_judging": submit_r + worker_r, "RCU_polling": round(poll_r, 1), "polls": round(polls, 1),
            "WCU_parts": {"submit": submit_w, "claim": claim_w, "complete": complete_w}}


def main():
    out = {"rules": __doc__.strip().splitlines()[-1], "assumptions": ["source 2 KB (typical) and 5 KB (conservative)", "standings row <= 4 KB",
           "peak submission rate = 3 x average (my assumption)", "burst capacity NOT counted unless stated"], "per_submission": {}, "sustained": {}, "burst_60": {}, "sizing": {}}
    for src in (2, 5):
        ps = per_submission(src, wait_s=3)
        out["per_submission"][f"src_{src}KB"] = ps
        out["sustained"][f"src_{src}KB"] = {"max_submissions_per_s_by_writes": round(PROVISIONED_WCU / ps["WCU"], 2),
                                            "max_per_s_by_reads_ignoring_board": round((PROVISIONED_RCU - 3) / (ps["RCU_judging"] + ps["RCU_polling"]), 2)}
        n = 60
        out["burst_60"][f"src_{src}KB"] = {"WCU_needed": n * ps["WCU"], "seconds_to_write_at_25WCU": round(n * ps["WCU"] / PROVISIONED_WCU, 1),
                                           "RCU_needed": round(n * (ps["RCU_judging"] + ps["RCU_polling"]), 0),
                                           "seconds_to_read_at_25RCU": round(n * (ps["RCU_judging"] + ps["RCU_polling"]) / PROVISIONED_RCU, 1),
                                           "fits_in_banked_burst_if_table_was_idle": n * ps["WCU"] <= BURST_BANK_S * PROVISIONED_WCU}
    cap = out["sustained"]["src_5KB"]["max_submissions_per_s_by_writes"]
    for per_person_every_min in (2, 5, 10):
        r = 1 / per_person_every_min
        out["sizing"][f"1_submission_per_person_every_{per_person_every_min}_min"] = {
            "max_contestants_peak_3x_src5KB": int(cap * 60 / (3 * r)),
            "max_contestants_peak_3x_src2KB": int(out["sustained"]["src_2KB"]["max_submissions_per_s_by_writes"] * 60 / (3 * r))}
    # board and refusals (reads)
    out["board_refresh_RCU_per_env"] = {"per_refresh_60_users": 4.5, "max_refresh_rate_per_env_per_s": 0.2, "RCU_per_s_per_env": 0.9,
                                        "how": "get_contest 1 + participants query ~1 + user rows query ~2.5 (eventually consistent), at most once per 5 s per warm environment"}
    out["refused_submission_RCU"] = {"first_refusal_per_user_per_2s_per_env": 1.5, "repeats_within_2s_in_same_env": 0.0,
                                     "how": "0.5 eventual pre-check + 1 consistent confirm; then an in-process 2 s memo refuses with no database call"}
    json.dump(out, open(sys.argv[1] if len(sys.argv) > 1 else "docs/measurements/capacity_projection.json", "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
