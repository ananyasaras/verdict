"""What the `api` Lambda will do on POST /submit (runs locally here against DynamoDB Local + ElasticMQ)."""
import time
import uuid
from typing import Optional

from .store import MAX_SOURCE_BYTES

LANGS = {"python", "cpp"}


class BadRequest(Exception):
    pass


def submit(store, queue, *, contest: str, contest_start: int, user: str, problem: str, lang: str, source: str,
           submission_id: Optional[str] = None, now: Optional[float] = None,
           bundle: Optional[str] = None, problem_ref: Optional[str] = None) -> dict:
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
    if bundle:
        meta["bundle"] = bundle                       # PINNED: retries judge against this exact test bundle
    if problem_ref:
        meta["problem_ref"] = problem_ref             # which problem's tests (the ledger/board key is `problem`, the contest label)
    created = store.create_submission(meta, source)
    if not created:
        existing = store.get_meta(sid)
        if existing is None or (existing["user"], existing["problem"]) != (user, problem):
            raise BadRequest("submission id already used by another submission")
    queue.send(sid)
    return {"id": sid, "created": created}
