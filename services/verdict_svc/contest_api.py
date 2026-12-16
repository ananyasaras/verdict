"""Contest-aware submit: validates the contest window and participant, and PINS the submission to the contest's current test bundle."""
from typing import Optional

from . import api


def submit(store, queue, *, contest_id: str, user: str, label: str, lang: str, source: str,
           submission_id: Optional[str] = None, now: Optional[float] = None, contest: Optional[dict] = None,
           registered: Optional[bool] = None) -> dict:
    """`contest` / `registered` let the caller pass values it cached (a few seconds old); omitted, they are read from the database."""
    import time
    now = time.time() if now is None else now
    c = contest if contest is not None else store.get_contest(contest_id)
    if c is None:
        raise api.BadRequest("no such contest")
    if now < c["start"]:
        raise api.BadRequest("contest has not started")
    if now >= c["end"]:
        raise api.BadRequest("contest has ended")
    if not (registered if registered is not None else store.get_participant(contest_id, user) is not None):
        raise api.BadRequest("not registered for this contest")
    prob = next((p for p in c["problems"] if p["label"] == label), None)
    if prob is None:
        raise api.BadRequest("no such problem in this contest")
    if not c.get("bundle"):
        raise api.BadRequest("contest has no test bundle yet")
    return api.submit(store, queue, contest=contest_id, contest_start=c["start"], user=user, problem=label, lang=lang, source=source,
                      submission_id=submission_id, now=now, bundle=c["bundle"], problem_ref=prob["problem"],
                      max_outstanding=c.get("max_outstanding", api.DEFAULT_MAX_OUTSTANDING), min_interval_s=int(c.get("min_interval_s", 0)))
