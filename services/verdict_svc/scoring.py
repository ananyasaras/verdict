"""ICPC scoring for ONE (user, problem), derived from a ledger of judged submissions.

Why a ledger instead of counters: verdicts finish in any order (parallel judges, retries). Counting "wrong attempts before the
first AC" with `wrong += 1` per verdict is order-dependent: if the AC verdict lands before an earlier-submitted WA, the WA would be
ignored. Deriving the result from the *set* of judged submissions, ordered by SUBMISSION time (whole seconds, then milliseconds, then id), gives the same answer for every
completion order, and re-applying the same submission is a no-op (the ledger is keyed by submission id).

Rules: only the first AC counts; later submissions are ignored. WA/TLE/MLE/RE before it cost 20 minutes each.
Compile errors (CE) and internal errors (IE) never count. Penalty = whole minutes from contest start to the AC submission + 20 * wrong.
"""
from typing import Dict, Optional

PENALTY_PER_WRONG_MIN = 20
WRONG_VERDICTS = {"WA", "TLE", "MLE", "RE"}


def verdict_class(verdict: str) -> Optional[str]:
    """'AC', 'WRONG', or None (does not affect the score)."""
    if verdict == "AC":
        return "AC"
    if verdict in WRONG_VERDICTS:
        return "WRONG"
    return None


def derive(ledger: Dict[str, dict], contest_start: int) -> dict:
    """ledger: {submission_id: {"ts": epoch_seconds, "cls": "AC"|"WRONG"}} -> {"solved", "penalty", "wrong"}"""
    wrong = 0
    for sid, e in sorted(ledger.items(), key=lambda kv: (kv[1]["ts"], kv[1].get("ms", 0), kv[0])):
        if e["cls"] == "AC":
            minutes = max(0, (e["ts"] - contest_start) // 60)
            return {"solved": True, "penalty": minutes + PENALTY_PER_WRONG_MIN * wrong, "wrong": wrong}
        wrong += 1
    return {"solved": False, "penalty": 0, "wrong": wrong}
