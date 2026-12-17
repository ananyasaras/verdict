"""PostgreSQL store (Neon Free for the Vercel deployment). Same public interface and the same guarantees as `store.Store` (DynamoDB):

  * every state change is conditional and atomic. DynamoDB used conditional writes and transactions; here each operation is one SQL transaction that
    locks the rows it changes with SELECT ... FOR UPDATE and re-checks the condition under the lock, so two workers can never both move a submission
    PENDING -> RUNNING, and the verdict + score change + slot release commit together or not at all;
  * duplicates are harmless: the ledger is keyed by submission id, so applying the same verdict twice changes nothing;
  * the sweeper's "marker" is just `status <> 'DONE'` on the submission row (an index on it replaces the hand-made PEND partition).

Lock order, to rule out deadlocks: submission row, then limiter row, then standings row. `create_submission` locks the limiter row and inserts a NEW
submission row that nobody else can lock yet.

Logging and errors: ids and outcomes only; never source code, never hidden tests. Connection strings come from the environment, never from the repo.
"""
import threading
import time
from typing import Optional, Tuple

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .scoring import derive, verdict_class
from .store import DEFAULT_MAX_OUTSTANDING, MAX_SOURCE_BYTES, STALE_SLOT_S, TooManyOutstanding, TooSoon  # noqa: F401  (re-exported: same exceptions)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (usr text PRIMARY KEY, pw_hash text NOT NULL, role text NOT NULL, created_at bigint NOT NULL,
                                     fails int NOT NULL DEFAULT 0, locked_until bigint);
CREATE TABLE IF NOT EXISTS sessions (key text PRIMARY KEY, usr text NOT NULL, role text NOT NULL, created bigint NOT NULL, expires bigint NOT NULL);
CREATE INDEX IF NOT EXISTS sessions_expires ON sessions (expires);
CREATE TABLE IF NOT EXISTS contests (id text PRIMARY KEY, doc jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS organizers (cid text NOT NULL, usr text NOT NULL, name text NOT NULL, PRIMARY KEY (cid, usr));
CREATE TABLE IF NOT EXISTS participants (cid text NOT NULL, usr text NOT NULL, name text NOT NULL, PRIMARY KEY (cid, usr));
CREATE TABLE IF NOT EXISTS submissions (id text PRIMARY KEY, contest text NOT NULL, usr text NOT NULL, submitted_at bigint NOT NULL, status text NOT NULL,
                                        meta jsonb NOT NULL, source text NOT NULL, n int NOT NULL DEFAULT 0, requeued_at bigint NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS submissions_by_user ON submissions (contest, usr, submitted_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS submissions_unfinished ON submissions (submitted_at, id) WHERE status <> 'DONE';
CREATE TABLE IF NOT EXISTS standings (contest text NOT NULL, usr text NOT NULL, row jsonb NOT NULL, ver int NOT NULL, PRIMARY KEY (contest, usr));
CREATE TABLE IF NOT EXISTS limiter (contest text NOT NULL, usr text NOT NULL, slots jsonb NOT NULL DEFAULT '{}'::jsonb, last_at bigint, last_id text,
                                    PRIMARY KEY (contest, usr));
"""

TABLES = ("accounts", "sessions", "contests", "organizers", "participants", "submissions", "standings", "limiter")


class PgStore:
    def __init__(self, dsn: str, connect_timeout: int = 10):
        self.dsn, self.connect_timeout = dsn, connect_timeout
        self._local = threading.local()

    # ---- connection handling ------------------------------------------------------------------------------------------------
    def _conn(self):
        c = getattr(self._local, "c", None)
        if c is None or c.closed:
            c = psycopg.connect(self.dsn, autocommit=True, row_factory=dict_row, connect_timeout=self.connect_timeout)
            self._local.c = c
        return c

    def close(self) -> None:
        c = getattr(self._local, "c", None)
        if c is not None and not c.closed:
            c.close()
        self._local.c = None

    def _run(self, fn, tx: bool = True):
        """Run fn(cursor) once, in a transaction, retrying ONCE on a dropped connection (every operation here is idempotent or conditional)."""
        for attempt in (0, 1):
            try:
                c = self._conn()
                with c.cursor() as cur:
                    if not tx:
                        return fn(cur)
                    with c.transaction():
                        return fn(cur)
            except (psycopg.OperationalError, psycopg.InterfaceError):
                self.close()
                if attempt:
                    raise

    def ensure_schema(self) -> None:
        self._run(lambda cur: cur.execute(SCHEMA))

    def drop_all(self) -> None:
        """Tests only."""
        self._run(lambda cur: cur.execute("DROP TABLE IF EXISTS " + ", ".join(TABLES) + " CASCADE"))

    # ---- reads -------------------------------------------------------------------------------------------------------
    def get_meta(self, sid: str, consistent: bool = True) -> Optional[dict]:
        def f(cur):
            cur.execute("SELECT meta FROM submissions WHERE id = %s", (sid,))
            r = cur.fetchone()
            return r["meta"] if r else None
        return self._run(f, tx=False)

    def get_source(self, sid: str) -> Optional[str]:
        def f(cur):
            cur.execute("SELECT source FROM submissions WHERE id = %s", (sid,))
            r = cur.fetchone()
            return r["source"] if r else None
        return self._run(f, tx=False)

    def get_user_row(self, contest: str, user: str) -> Optional[dict]:
        def f(cur):
            cur.execute("SELECT row, ver FROM standings WHERE contest = %s AND usr = %s", (contest, user))
            r = cur.fetchone()
            return {**r["row"], "ver": r["ver"]} if r else None
        return self._run(f, tx=False)

    def get_standing(self, contest: str, user: str, problem: str) -> Optional[dict]:
        row = self.get_user_row(contest, user)
        if not row or problem not in row["ledger"]:
            return None
        led = row["ledger"][problem]
        return {"ledger": led, **derive(led, int(row["contest_start"])), "ver": row["ver"]}

    def all_user_rows(self, contest: str, consistent: bool = False):
        def f(cur):
            cur.execute("SELECT row, ver FROM standings WHERE contest = %s ORDER BY usr", (contest,))
            return [{**r["row"], "ver": r["ver"]} for r in cur.fetchall()]
        return self._run(f, tx=False), 0.0

    def list_user_submissions(self, contest: str, user: str, limit: int = 20) -> list:
        def f(cur):
            cur.execute("SELECT meta FROM submissions WHERE contest = %s AND usr = %s ORDER BY submitted_at DESC, id DESC LIMIT %s", (contest, user, limit))
            return [r["meta"] for r in cur.fetchall()]
        return self._run(f, tx=False)

    # ---- accounts and sessions ---------------------------------------------------------------------------------------
    def create_account(self, user: str, pw_hash: str, role: str, now: float) -> bool:
        def f(cur):
            cur.execute("INSERT INTO accounts (usr, pw_hash, role, created_at) VALUES (%s, %s, %s, %s) ON CONFLICT (usr) DO NOTHING", (user, pw_hash, role, int(now)))
            return cur.rowcount == 1
        return self._run(f)

    def get_account(self, user: str) -> Optional[dict]:
        def f(cur):
            cur.execute("SELECT usr, pw_hash, role, created_at, fails, locked_until FROM accounts WHERE usr = %s", (user,))
            r = cur.fetchone()
            if not r:
                return None
            d = {"user": r["usr"], "pw_hash": r["pw_hash"], "role": r["role"], "created_at": r["created_at"], "fails": r["fails"]}
            if r["locked_until"] is not None:
                d["locked_until"] = r["locked_until"]
            return d
        return self._run(f, tx=False)

    def update_pw_hash(self, user: str, pw_hash: str) -> None:
        def f(cur):
            cur.execute("UPDATE accounts SET pw_hash = %s WHERE usr = %s", (pw_hash, user))
            if cur.rowcount != 1:
                raise KeyError(user)
        self._run(f)

    def login_failed(self, user: str, now: float, max_fails: int, lock_s: int) -> None:
        def f(cur):
            cur.execute("UPDATE accounts SET fails = fails + 1 WHERE usr = %s RETURNING fails", (user,))
            r = cur.fetchone()
            if r and r["fails"] >= max_fails:
                cur.execute("UPDATE accounts SET locked_until = %s, fails = 0 WHERE usr = %s", (int(now) + lock_s, user))
        self._run(f)

    def login_ok(self, user: str) -> None:
        self._run(lambda cur: cur.execute("UPDATE accounts SET fails = 0, locked_until = NULL WHERE usr = %s", (user,)))

    def put_session(self, key: str, user: str, role: str, created: float, expires: float) -> None:
        def f(cur):
            cur.execute("INSERT INTO sessions (key, usr, role, created, expires) VALUES (%s, %s, %s, %s, %s) "
                        "ON CONFLICT (key) DO UPDATE SET usr = EXCLUDED.usr, role = EXCLUDED.role, created = EXCLUDED.created, expires = EXCLUDED.expires",
                        (key, user, role, int(created), int(expires)))
            cur.execute("DELETE FROM sessions WHERE key IN (SELECT key FROM sessions WHERE expires < %s LIMIT 50)", (int(created) - 3600,))   # tidy as we go: keeps the free database small
        self._run(f)

    def get_session(self, key: str) -> Optional[dict]:
        def f(cur):
            cur.execute("SELECT usr, role, created, expires FROM sessions WHERE key = %s", (key,))
            r = cur.fetchone()
            return {"user": r["usr"], "role": r["role"], "created": r["created"], "expires": r["expires"]} if r else None
        return self._run(f, tx=False)

    def delete_session(self, key: str) -> None:
        self._run(lambda cur: cur.execute("DELETE FROM sessions WHERE key = %s", (key,)))

    # ---- organizers, contests, participants --------------------------------------------------------------------------
    def add_organizer(self, cid: str, user: str, name: str) -> None:
        self._run(lambda cur: cur.execute("INSERT INTO organizers (cid, usr, name) VALUES (%s, %s, %s) ON CONFLICT (cid, usr) DO UPDATE SET name = EXCLUDED.name", (cid, user, name)))

    def list_organizers(self, cid: str) -> list:
        def f(cur):
            cur.execute("SELECT usr, name FROM organizers WHERE cid = %s ORDER BY usr", (cid,))
            return [{"user": r["usr"], "name": r["name"]} for r in cur.fetchall()]
        return self._run(f, tx=False)

    def get_organizer(self, cid: str, user: str) -> Optional[dict]:
        def f(cur):
            cur.execute("SELECT usr, name FROM organizers WHERE cid = %s AND usr = %s", (cid, user))
            r = cur.fetchone()
            return {"user": r["usr"], "name": r["name"]} if r else None
        return self._run(f, tx=False)

    def create_contest(self, c: dict) -> bool:
        def f(cur):
            cur.execute("INSERT INTO contests (id, doc) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING", (c["id"], Jsonb(c)))
            return cur.rowcount == 1
        return self._run(f)

    def get_contest(self, cid: str) -> Optional[dict]:
        def f(cur):
            cur.execute("SELECT doc FROM contests WHERE id = %s", (cid,))
            r = cur.fetchone()
            return r["doc"] if r else None
        return self._run(f, tx=False)

    def _update_contest(self, cid: str, fields: dict) -> None:
        def f(cur):
            cur.execute("UPDATE contests SET doc = doc || %s WHERE id = %s", (Jsonb(fields), cid))
            if cur.rowcount != 1:
                raise KeyError(cid)
        self._run(f)

    def set_limits(self, cid: str, *, max_outstanding: Optional[int] = None, min_interval_s: Optional[int] = None) -> None:
        fields = {k: int(v) for k, v in (("max_outstanding", max_outstanding), ("min_interval_s", min_interval_s)) if v is not None}
        if fields:
            self._update_contest(cid, fields)

    def set_bundle(self, cid: str, bundle: str) -> None:
        self._update_contest(cid, {"bundle": bundle})

    def unfreeze(self, cid: str, now: Optional[float] = None) -> None:
        self._update_contest(cid, {"unfrozen_at": int(time.time() if now is None else now)})

    def register(self, cid: str, user: str, name: str) -> bool:
        def f(cur):
            cur.execute("INSERT INTO participants (cid, usr, name) VALUES (%s, %s, %s) ON CONFLICT (cid, usr) DO NOTHING", (cid, user, name))
            if cur.rowcount != 1:
                return False
            cur.execute("INSERT INTO limiter (contest, usr) VALUES (%s, %s) ON CONFLICT (contest, usr) DO NOTHING", (cid, user))
            return True
        return self._run(f)

    def get_participant(self, cid: str, user: str) -> Optional[dict]:
        def f(cur):
            cur.execute("SELECT usr, name FROM participants WHERE cid = %s AND usr = %s", (cid, user))
            r = cur.fetchone()
            return {"user": r["usr"], "name": r["name"]} if r else None
        return self._run(f, tx=False)

    def list_participants(self, cid: str):
        def f(cur):
            cur.execute("SELECT usr, name FROM participants WHERE cid = %s ORDER BY usr", (cid,))
            return [{"user": r["usr"], "name": r["name"]} for r in cur.fetchall()]
        return self._run(f, tx=False), 0.0

    # ---- limiter ---------------------------------------------------------------------------------------------------------
    def limiter_state(self, contest: str, user: str, consistent: bool = False) -> dict:
        def f(cur):
            cur.execute("SELECT slots, last_at, last_id FROM limiter WHERE contest = %s AND usr = %s", (contest, user))
            r = cur.fetchone()
            if not r:
                return {"slots": {}, "last_at": None, "last_id": None, "exists": False}
            return {"slots": r["slots"], "last_at": r["last_at"], "last_id": r["last_id"], "exists": True}
        return self._run(f, tx=False)

    def outstanding(self, contest: str, user: str, consistent: bool = False) -> dict:
        return self.limiter_state(contest, user, consistent)["slots"]

    # ---- submit ----------------------------------------------------------------------------------------------------------
    def create_submission(self, meta: dict, source: str, max_outstanding: Optional[int] = None, min_interval_s: int = 0) -> bool:
        """Atomically: duplicate check (BEFORE the limit, so a retry of an accepted submission is never refused), take one of the user's slots,
        insert the submission. False if the id exists. Raises TooManyOutstanding / TooSoon when refused (stale slots are reclaimed and that sticks)."""
        sid, contest, user, at = meta["id"], meta["contest"], meta["user"], int(meta["submitted_at"])
        m = {**meta, "status": "PENDING", "attempt": 0}
        if max_outstanding:
            m["slot"] = True

        class _Dup(Exception):
            pass

        def f(cur):
            cur.execute("SELECT 1 FROM submissions WHERE id = %s", (sid,))
            if cur.fetchone():
                return ("dup",)
            if max_outstanding:
                cur.execute("INSERT INTO limiter (contest, usr) VALUES (%s, %s) ON CONFLICT (contest, usr) DO NOTHING", (contest, user))
                cur.execute("SELECT slots, last_at, last_id FROM limiter WHERE contest = %s AND usr = %s FOR UPDATE", (contest, user))
                lim = cur.fetchone()
                slots, last_at, last_id, reclaimed = dict(lim["slots"]), lim["last_at"], lim["last_id"], False
                while True:
                    ok = len(slots) < int(max_outstanding) and (not min_interval_s or last_at is None or last_at <= at - int(min_interval_s))
                    if ok:
                        slots[sid] = at
                        cur.execute("UPDATE limiter SET slots = %s, last_at = %s, last_id = %s WHERE contest = %s AND usr = %s", (Jsonb(slots), at, sid, contest, user))
                        break
                    if not reclaimed:
                        stale = [s for s, ts in slots.items() if at - int(ts) > STALE_SLOT_S]
                        if stale:
                            for s in stale:
                                slots.pop(s)
                            reclaimed = True
                            cur.execute("UPDATE limiter SET slots = %s WHERE contest = %s AND usr = %s", (Jsonb(slots), contest, user))
                            continue
                    if len(slots) < int(max_outstanding) and min_interval_s and last_at is not None:
                        wait = last_at + int(min_interval_s) - at
                        if wait > 0:
                            return ("soon", wait, set(slots) | {last_id})
                    return ("full", len(slots), dict(slots))
            cur.execute("INSERT INTO submissions (id, contest, usr, submitted_at, status, meta, source) VALUES (%s, %s, %s, %s, 'PENDING', %s, %s) ON CONFLICT (id) DO NOTHING",
                        (sid, contest, user, at, Jsonb(m), source))
            if cur.rowcount != 1:
                raise _Dup()                                      # lost a race with an identical retry: roll the slot back too
            return ("ok",)

        try:
            out = self._run(f)
        except _Dup:
            return False
        if out[0] == "ok":
            return True
        if out[0] == "dup":
            return False
        if out[0] == "soon":
            raise TooSoon(out[1], out[2])
        raise TooManyOutstanding(out[1], int(max_outstanding), out[2])

    # ---- state machine ---------------------------------------------------------------------------------------------------
    def claim(self, sid: str, token: str, lease_s: float, now: Optional[float] = None) -> Tuple[str, Optional[dict]]:
        now = time.time() if now is None else now

        def f(cur):
            cur.execute("SELECT meta FROM submissions WHERE id = %s FOR UPDATE", (sid,))
            r = cur.fetchone()
            if not r:
                return "missing", None
            meta = r["meta"]
            if meta["status"] == "PENDING" or (meta["status"] == "RUNNING" and int(meta.get("lease_until", 0)) < int(now)):
                meta = {**meta, "status": "RUNNING", "lease_token": token, "lease_until": int(now + lease_s), "started_at": int(now), "attempt": int(meta.get("attempt", 0)) + 1}
                cur.execute("UPDATE submissions SET status = 'RUNNING', meta = %s WHERE id = %s", (Jsonb(meta), sid))
                return "claimed", meta
            return ("done" if meta["status"] == "DONE" else "busy"), meta
        return self._run(f)

    def release(self, sid: str, token: str) -> bool:
        def f(cur):
            cur.execute("SELECT meta FROM submissions WHERE id = %s FOR UPDATE", (sid,))
            r = cur.fetchone()
            if not r or r["meta"]["status"] != "RUNNING" or r["meta"].get("lease_token") != token:
                return False
            meta = {k: v for k, v in r["meta"].items() if k not in ("lease_token", "lease_until")}
            meta["status"] = "PENDING"
            cur.execute("UPDATE submissions SET status = 'PENDING', meta = %s WHERE id = %s", (Jsonb(meta), sid))
            return True
        return self._run(f)

    def _release_slot(self, cur, meta: dict) -> None:
        cur.execute("SELECT slots FROM limiter WHERE contest = %s AND usr = %s FOR UPDATE", (meta["contest"], meta["user"]))
        r = cur.fetchone()
        if r and meta["id"] in r["slots"]:
            slots = {k: v for k, v in r["slots"].items() if k != meta["id"]}
            cur.execute("UPDATE limiter SET slots = %s WHERE contest = %s AND usr = %s", (Jsonb(slots), meta["contest"], meta["user"]))

    def complete(self, sid: str, token: str, verdict: dict, now: Optional[float] = None, max_tries: int = 20) -> str:
        """RUNNING(token) -> DONE with the verdict, the slot release AND the score change in ONE transaction. 'applied' | 'lost'."""
        now = int(time.time() if now is None else now)

        def f(cur):
            cur.execute("SELECT meta FROM submissions WHERE id = %s FOR UPDATE", (sid,))
            r = cur.fetchone()
            if not r or r["meta"]["status"] != "RUNNING" or r["meta"].get("lease_token") != token:
                return "lost"
            meta = {k: v for k, v in r["meta"].items() if k not in ("lease_token", "lease_until")}
            meta.update(status="DONE", verdict=verdict["verdict"], failed_test=verdict.get("failed_test") or 0, time_ms=int(verdict.get("time_ms", 0)),
                        mem_kb=int(verdict.get("mem_kb", 0)), detail=str(verdict.get("detail", ""))[:500], judged_at=now)
            cur.execute("UPDATE submissions SET status = 'DONE', meta = %s WHERE id = %s", (Jsonb(meta), sid))
            if meta.get("slot"):
                self._release_slot(cur, meta)
            cls = verdict_class(verdict["verdict"])
            if cls is not None:
                cur.execute("INSERT INTO standings (contest, usr, row, ver) VALUES (%s, %s, %s, 0) ON CONFLICT (contest, usr) DO NOTHING",
                            (meta["contest"], meta["user"], Jsonb({"contest": meta["contest"], "user": meta["user"], "contest_start": int(meta["contest_start"]), "ledger": {}})))
                cur.execute("SELECT row, ver FROM standings WHERE contest = %s AND usr = %s FOR UPDATE", (meta["contest"], meta["user"]))
                cur_row = cur.fetchone()
                row = cur_row["row"]
                row["ledger"].setdefault(meta["problem"], {})[sid] = {"ts": int(meta["submitted_at"]), "ms": int(meta.get("submitted_ms", 0)), "cls": cls}   # keyed by id: re-applying is a no-op
                cur.execute("UPDATE standings SET row = %s, ver = %s WHERE contest = %s AND usr = %s", (Jsonb(row), cur_row["ver"] + 1, meta["contest"], meta["user"]))
            return "applied"
        return self._run(f)

    def fail(self, sid: str, reason: str, now: Optional[float] = None) -> bool:
        """Retries exhausted: finish with IE so nobody waits forever. No score change."""
        now = int(time.time() if now is None else now)

        def f(cur):
            cur.execute("SELECT meta FROM submissions WHERE id = %s FOR UPDATE", (sid,))
            r = cur.fetchone()
            if not r or r["meta"]["status"] == "DONE":
                return False
            meta = {k: v for k, v in r["meta"].items() if k not in ("lease_token", "lease_until")}
            meta.update(status="DONE", verdict="IE", detail=reason[:500], judged_at=now)
            cur.execute("UPDATE submissions SET status = 'DONE', meta = %s WHERE id = %s", (Jsonb(meta), sid))
            if meta.get("slot"):
                self._release_slot(cur, meta)
            return True
        return self._run(f)

    # ---- sweeper support -------------------------------------------------------------------------------------------------
    def overdue_markers(self, cutoff: int, max_items: int = 500):
        def f(cur):
            cur.execute("SELECT id, submitted_at, requeued_at, n FROM submissions WHERE status <> 'DONE' AND submitted_at <= %s ORDER BY submitted_at, id LIMIT %s",
                        (int(cutoff), max_items + 1))
            return cur.fetchall()
        rows = self._run(f, tx=False)
        truncated = len(rows) > max_items
        return [{"PK": "PEND", "SK": f"{r['submitted_at']:012d}#{r['id']}", "id": r["id"], "submitted_at": r["submitted_at"], "requeued_at": r["requeued_at"], "n": r["n"]}
                for r in rows[:max_items]], 0.0, truncated

    def mark_requeued(self, marker: dict, now: float) -> bool:
        """Compare-and-swap on the retry counter: of two sweepers racing on one submission exactly one wins. Fails if the verdict landed meanwhile."""
        def f(cur):
            cur.execute("UPDATE submissions SET n = n + 1, requeued_at = %s WHERE id = %s AND status <> 'DONE' AND n = %s", (int(now), marker["id"], marker["n"]))
            return cur.rowcount == 1
        return self._run(f)

    def requeue_count(self, sid: str) -> int:
        """How many times the sweeper has re-sent this submission (a cap on it turns 'never judgeable' into a final IE)."""
        def f(cur):
            cur.execute("SELECT n FROM submissions WHERE id = %s", (sid,))
            r = cur.fetchone()
            return r["n"] if r else 0
        return self._run(f, tx=False)
