"""Recovers submissions that were saved but never (or no longer) have a queue message, without any client retry.

How it finds them: it Queries the `PEND` marker partition for markers older than the grace period. A marker exists exactly while a
submission is unfinished, so "overdue marker" == "this submission has been waiting longer than it should". No scan, no GSI.

What it does: re-sends the ordinary queue message. That is ALL. Judging, claiming and scoring stay in the worker and the conditional
writes, so a duplicate message (from this sweeper, from the API, from SQS) is always harmless. The sweeper's own guard is a
compare-and-swap on the marker, which keeps overlapping sweepers (or a sweeper racing a slow queue) from flooding the queue.

Back-off: a submission is re-sent when now >= max(submitted_at, requeued_at) + grace * (n + 1), n = times already re-sent. That also
covers a message that was lost AFTER a worker claimed it (worker died, message gone): the marker is still there, so it is re-sent.
"""
import time
from typing import Optional


class Sweeper:
    def __init__(self, store, queue, grace_s: float, max_items: int = 500):
        self.store, self.queue, self.grace_s, self.max_items = store, queue, grace_s, max_items

    def run_once(self, now: Optional[float] = None) -> dict:
        now = time.time() if now is None else now
        markers, rcu, truncated = self.store.overdue_markers(int(now - self.grace_s), self.max_items)
        stats = {"overdue": len(markers), "requeued": 0, "not_due": 0, "lost_race": 0, "rcu": rcu, "truncated": truncated}
        for m in markers:
            due_at = max(m["submitted_at"], m["requeued_at"]) + self.grace_s * (m["n"] + 1)
            if now < due_at:
                stats["not_due"] += 1
            elif self.store.mark_requeued(m, now):
                self.queue.send(m["id"])               # the same message the API would have sent
                stats["requeued"] += 1
            else:
                stats["lost_race"] += 1                # another sweeper won, or the verdict landed in between
        return stats
