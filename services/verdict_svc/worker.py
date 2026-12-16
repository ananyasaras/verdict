"""The dispatcher's job, locally: take a message, claim the submission, judge it, record ONE verdict, acknowledge.

Rules that make duplicates and crashes safe:
  1. The message only says "look at submission X". It is never trusted as proof that X needs judging.
  2. claim() is a conditional write: only one worker can move PENDING -> RUNNING, or take over a RUNNING one whose lease expired.
  3. complete() is a conditional transaction on (status=RUNNING, lease_token=mine): verdict + score change commit together or not at all.
  4. The message is deleted only AFTER the submission is DONE (by us or by someone else). If we die first, SQS redelivers it
     when the visibility timeout ends, and the lease expiry lets another worker take over. The submission is never lost.
  5. visibility timeout >= lease: while we legitimately hold the lease the message can't be redelivered to someone who would
     only find it 'busy'.
"""
import logging
import time
import uuid

from .backends import JudgeInvocationError

log = logging.getLogger("worker")


class Worker:
    def __init__(self, store, queue, backend, load_problem, lease_s: float = 60.0, name: str = "w"):
        self.store, self.queue, self.backend, self.load_problem = store, queue, backend, load_problem
        self.lease_s, self.name = lease_s, name
        self.stats = {"claimed": 0, "applied": 0, "lost": 0, "dup_done": 0, "busy": 0, "infra_error": 0}

    def run_once(self, wait_s: int = 1) -> bool:
        msgs = self.queue.receive(wait_s)
        for m in msgs:
            self.process(m)
        return bool(msgs)

    def process(self, msg) -> str:
        import json
        sid = json.loads(msg["Body"])["submission_id"]
        token = f"{self.name}-{uuid.uuid4().hex[:8]}"
        state, meta = self.store.claim(sid, token, self.lease_s)
        if state == "done":                       # duplicate delivery of a finished submission: nothing to do
            self.stats["dup_done"] += 1
            self.queue.delete(msg)
            return "dup_done"
        if state in ("busy", "missing"):          # someone holds a live lease / write not visible: leave the message for later
            self.stats["busy"] += 1
            return state
        self.stats["claimed"] += 1
        try:
            source = self.store.get_source(sid)
            prob = self.load_problem(meta["problem"])
            event = {"id": sid, "lang": meta["lang"], "source": source, "tests": prob["tests"],
                     "limits": prob.get("limits", {}), "float_tol": prob.get("float_tol")}
            verdict = self.backend.judge(event)
        except JudgeInvocationError as e:         # infrastructure failure, not a verdict: give the submission back and retry
            self.stats["infra_error"] += 1
            log.warning("judge infra error for %s: %s", sid, e)
            self.store.release(sid, token)
            return "infra_error"                  # message NOT deleted -> redelivery after the visibility timeout
        result = self.store.complete(sid, token, verdict)
        self.stats["applied" if result == "applied" else "lost"] += 1
        self.queue.delete(msg)                    # done by us, or by whoever took over: either way this message is finished
        return result


def drain_dlq(store, dlq_queue) -> int:
    """Messages that exhausted their retries: finish the submission as IE so nobody waits forever. No score change."""
    import json
    n = 0
    while True:
        msgs = dlq_queue.receive(1)
        if not msgs:
            return n
        for m in msgs:
            store.fail(json.loads(m["Body"])["submission_id"], "judging failed repeatedly (retries exhausted)")
            dlq_queue.delete(m)
            n += 1
