"""Independent recomputation of the standings from RAW submission records (never from the ledger rows the board is built from)."""


def independent_standings(env, contest, *, public, now):
    """Recompute the board from RAW SUBMISSION records only (not the ledger rows), with a deliberately naive loop."""
    freeze_start = contest["end"] - contest["freeze_min"] * 60
    subs = [m for m in env.scan("SUB#") if m["SK"] == "META" and m["status"] == "DONE"]
    users = {m["user"] for m in subs}
    table = {}
    for u in users:
        solved, pen = 0, 0
        for p in {m["problem"] for m in subs}:
            mine = sorted((m for m in subs if m["user"] == u and m["problem"] == p
                           and not (public and m["submitted_at"] >= freeze_start)), key=lambda m: (m["submitted_at"], m["id"]))
            wrong = 0
            for m in mine:
                if m["verdict"] == "AC":
                    solved += 1
                    pen += (m["submitted_at"] - contest["start"]) // 60 + 20 * wrong
                    break
                if m["verdict"] in ("WA", "TLE", "MLE", "RE"):
                    wrong += 1
        table[u] = (solved, pen)
    return table


def board_table(board):
    return {r["user"]: (r["solved"], r["penalty"]) for r in board["rows"] if r["solved"] or r["problems"]}
