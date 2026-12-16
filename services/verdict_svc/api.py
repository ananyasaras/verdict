"""What the `api` Lambda will do on POST /submit (runs locally here against DynamoDB Local + ElasticMQ)."""
import time
import uuid
from typing import Optional

from .store import DEFAULT_MAX_OUTSTANDING, MAX_SOURCE_BYTES, STALE_SLOT_S, TooManyOutstanding, TooSoon  # noqa: F401

LANGS = {"python", "cpp"}


class BadRequest(Exception):
    pass


def submit(store, queue, *, contest: str, contest_start: int, user: str, problem: str, lang: str, source: str,
           submission_id: Optional[str] = None, now: Optional[float] = None,
           bundle: Optional[str] = None, problem_ref: Optional[str] = None,
           max_outstanding: Optional[int] = None, min_interval_s: int = 0) -> dict:
    """Idempotent on `submission_id` (the client generates it, so a retry after a timeout can't create a second submission).
    Order: durable write first, THEN enqueue. If the enqueue fails the client retries with the same id; the write is a no-op
    and the message is sent again. A duplicate message is harmless (the worker's claim is conditional)."""
    if lang not in LANGS:
        raise BadRequest("unsupported language")
    if not source or len(source.encode()) > MAX_SOURCE_BYTES:
        raise BadRequest("source empty or larger than 64 KB")
    sid = submission_id or str(uuid.uuid4())
    meta = {"id": sid, "contest": contest, "contest_start": int(contest_start), "user": user, "problem": problem, "lang": lang,
            "submitted_at": int(time.time() if now is None else now)}
    meta["submitted_ms"] = int((time.time() if now is None else now) * 1000)      # sub-second order: two attempts in one second must still score in the order they were made
    if bundle:
        meta["bundle"] = bundle                       # PINNED: retries judge against this exact test bundle
    if problem_ref:
        meta["problem_ref"] = problem_ref             # which problem's tests (the ledger/board key is `problem`, the contest label)
    if max_outstanding:
        # Cheap pre-check so a flood is refused by a 0.5 RCU read instead of a failed multi-item transaction. Advisory only: the
        # transaction enforces it. The user's own accepted submission (still outstanding, or the most recent one) is never refused: a retry is safe.
        def live(d):   # leaked slots older than STALE_SLOT_S do not count here; the transaction reclaims them
            return {k: v for k, v in d.items() if meta["submitted_at"] - int(v) <= STALE_SLOT_S}

        def refusal(st):
            slots = live(st["slots"])
            if sid in slots or sid == st["last_id"]:
                return None
            if len(slots) >= max_outstanding:
                return TooManyOutstanding(len(slots), max_outstanding, slots)
            if min_interval_s and st["last_at"] is not None and meta["submitted_at"] - st["last_at"] < min_interval_s:
                return TooSoon(st["last_at"] + min_interval_s - meta["submitted_at"], set(slots) | {st["last_id"]})
            return None
        if refusal(store.limiter_state(contest, user)):
            confirmed = refusal(store.limiter_state(contest, user, consistent=True))       # confirm before refusing a human
            if confirmed:
                if submission_id is not None:                      # an explicit id may be a retry of something we already accepted earlier
                    ex = store.get_meta(sid)
                    if ex and (ex["user"], ex["problem"]) == (user, problem):
                        return {"id": sid, "created": False}
                raise confirmed
    created = store.create_submission(meta, source, max_outstanding=max_outstanding, min_interval_s=min_interval_s)
    if not created:
        existing = store.get_meta(sid)
        if existing is None or (existing["user"], existing["problem"]) != (user, problem):
            raise BadRequest("submission id already used by another submission")
    queue.send(sid)
    return {"id": sid, "created": created}
