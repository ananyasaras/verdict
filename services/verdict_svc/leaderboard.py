"""ICPC leaderboard with a scoreboard freeze, plus a cache.

FREEZE RULE (decided on SUBMISSION time, never judge time):
  freeze_start = end - freeze_min * 60.   Until the organizer unfreezes, the PUBLIC board counts only submissions with submitted_at < freeze_start.
  - submitted 11:29, judged 11:31 -> counts publicly as soon as it is judged (its submission time is before the freeze).
  - submitted 11:31 -> hidden from the public board no matter when it is judged or how often the cache refreshes.
  The filter does not depend on the clock at compute time, so a refresh racing the freeze moment cannot leak a post-freeze submission.
  The FULL board (organizers) applies no filter. After unfreeze the public board equals the full board.

STALENESS (the limit we chose): the public board can lag the database by up to  ttl_s (in-process cache, default 5 s)  + 2 s (CloudFront)
= about 7 s, plus DynamoDB eventual consistency (about 1 s). Why: each refresh reads every user's row, and the 25 RCU read budget is
shared with the judging path (see COSTS.md); a shorter TTL multiplies that cost by the number of warm environments.

Ranking: more solved first, then less penalty; equal on both share a rank (no last-solve tie-break)."""
import threading
import time
from typing import Callable, Optional

from .scoring import PENALTY_PER_WRONG_MIN, derive
from .store import is_throttle


def _problem_cell(entries: dict, contest_start: int) -> Optional[dict]:
    if not entries:
        return None
    d = derive(entries, contest_start)
    cell = {"solved": d["solved"], "tries": d["wrong"] + (1 if d["solved"] else 0)}
    if d["solved"]:
        cell["minute"] = d["penalty"] - PENALTY_PER_WRONG_MIN * d["wrong"]
    return cell


def build_board(contest: dict, participants: list, rows: list, *, now: float, public: bool) -> dict:
    freeze_start = contest["end"] - contest["freeze_min"] * 60
    unfrozen = bool(contest.get("unfrozen_at"))
    hide_after = public and not unfrozen
    by_user = {r["user"]: r for r in rows}
    names = {p["user"]: p["name"] for p in participants}
    out = []
    for user in sorted(set(names) | set(by_user)):
        ledger = (by_user.get(user) or {"ledger": {}})["ledger"]
        cells, solved, penalty = {}, 0, 0
        for pr in contest["problems"]:
            entries = ledger.get(pr["label"], {})
            if hide_after:
                entries = {sid: e for sid, e in entries.items() if e["ts"] < freeze_start}
            cell = _problem_cell(entries, contest["start"])
            if cell:
                cells[pr["label"]] = cell
                if cell["solved"]:
                    solved += 1
                    penalty += cell["minute"] + PENALTY_PER_WRONG_MIN * (cell["tries"] - 1)
        out.append({"user": user, "name": names.get(user, user), "solved": solved, "penalty": penalty, "problems": cells})
    out.sort(key=lambda r: (-r["solved"], r["penalty"], r["user"]))
    for r in out:
        r["rank"] = 1 + sum(1 for o in out if (o["solved"], -o["penalty"]) > (r["solved"], -r["penalty"]))
    return {"contest": contest["id"], "view": "public" if public else "full",
            "frozen": bool(public and now >= freeze_start and not unfrozen), "rows": out}


class BoardCache:
    """Per-process cache. Single-flight: concurrent requests during a refresh wait for ONE database read, not N."""

    def __init__(self, store, contest_id: str, ttl_s: float = 5.0, clock: Callable[[], float] = time.time,
                 now: Optional[Callable[[], float]] = None, retry_s: float = 2.0, max_stale_s: float = 60.0):
        """clock drives the TTL; now (default: clock) is the contest time shown in the `frozen` banner. They differ only in dev, where contest time is simulated."""
        self.store, self.cid, self.ttl_s, self.clock = store, contest_id, ttl_s, clock
        self.now = now or clock
        self._entries, self._lock = {}, threading.Lock()
        self.refreshes, self.rcu = 0, 0.0
        # When DynamoDB refuses the refresh for lack of throughput: keep serving the last good board (at most max_stale_s old) and do not try again
        # for retry_s. Without this every viewer's next poll repeats the whole refresh, which spends the read budget the judge also needs.
        self.retry_s, self.max_stale_s = retry_s, max_stale_s
        self._failed = {}                                   # view -> (retry not before, the throttle error)
        self.stale_served, self.refresh_throttled = 0, 0

    def invalidate(self) -> None:
        with self._lock:
            self._entries.clear()                           # also forgets stale boards: after an unfreeze nobody may be served the frozen one
            self._failed.clear()

    def get(self, view: str = "public", *, admin: bool = False) -> dict:
        if view not in ("public", "full"):
            raise ValueError(view)
        if view == "full" and not admin:
            raise PermissionError("the full board is for organizers only")      # never serve it by accident as the public one
        with self._lock:                                                          # held during refresh = single-flight
            e = self._entries.get(view)
            now = self.clock()
            if e is None or now - e[0] >= self.ttl_s:
                f = self._failed.get(view)
                if f and now < f[0]:                                              # refused a moment ago: no database call at all
                    return self._stale_or_raise(view, e, now, f[1])
                try:
                    contest = self.store.get_contest(self.cid)
                    parts, r1 = self.store.list_participants(self.cid)
                    rows, r2 = self.store.all_user_rows(self.cid)
                except Exception as err:
                    if not is_throttle(err):
                        raise
                    self.refresh_throttled += 1
                    self._failed[view] = (now + self.retry_s, err)
                    return self._stale_or_raise(view, e, now, err)
                self._failed.pop(view, None)
                self.refreshes += 1
                self.rcu += r1 + r2
                e = (now, build_board(contest, parts, rows, now=self.now(), public=(view == "public")))
                self._entries[view] = e
            return e[1]

    def _stale_or_raise(self, view, e, now, err):
        if e is not None and now - e[0] <= self.max_stale_s:
            self.stale_served += 1
            return e[1]
        raise err
