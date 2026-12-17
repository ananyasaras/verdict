"""What a CONTESTANT may see about a submission: an explicit whitelist, never a pass-through of the stored record.

Hidden-test data never reaches the database (the worker stores only the verdict fields), but the whitelist is the second wall: even if a
future judge change put something sensitive into `detail`, it would not be shown unless the verdict is one where `detail` is the
contestant's own compiler output or exit status.

Decision (changes contestant-visible behaviour, flagged to the owner): the index of the failing test (`failed_test`) is NOT shown.
It helps reverse-engineer hidden tests one case at a time. Organizers get it via include_internal=True."""
VISIBLE_DETAIL_FOR = {"CE", "RE"}          # CE: the contestant's own compiler errors. RE: "exit code N" / "signal N".
MAX_DETAIL = 1500


def submission_view(meta: dict, include_internal: bool = False) -> dict:
    v = {"id": meta["id"], "problem": meta["problem"], "lang": meta["lang"], "status": meta["status"], "submitted_at": meta["submitted_at"]}
    if meta["status"] == "DONE":
        v["verdict"] = meta["verdict"]
        v["time_ms"] = meta.get("time_ms", 0)
        v["mem_kb"] = meta.get("mem_kb", 0)
        if meta.get("judged_at") is not None:
            v["judged_at"] = meta["judged_at"]           # the stored completion time: the contestant's timeline shows it, never an estimate
        if meta["verdict"] in VISIBLE_DETAIL_FOR and meta.get("detail"):
            v["detail"] = meta["detail"][:MAX_DETAIL]
    if include_internal:
        v.update({k: meta.get(k) for k in ("failed_test", "bundle", "attempt", "problem_ref", "user", "judged_at")})
        v["detail_full"] = meta.get("detail", "")
    return v
