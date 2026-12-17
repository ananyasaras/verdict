"""The PostgreSQL store (the Vercel deployment's database) against a REAL local Postgres in Docker (127.0.0.1 only, throw-away, no cost).
It must keep every guarantee of the DynamoDB store: one claim wins, a verdict and its score commit together, a duplicate can never score twice,
the limiter and the sweeper's compare-and-swap hold under concurrency."""
import json
import os
import subprocess
import threading
import time
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
from verdict_svc.pgstore import PgStore, TooManyOutstanding, TooSoon  # noqa: E402

IMAGE = "postgres:16-alpine"


@pytest.fixture(scope="session")
def pg_dsn():
    cid = subprocess.check_output(["docker", "run", "-d", "--rm", "-e", "POSTGRES_PASSWORD=test", "-p", "127.0.0.1::5432", IMAGE], text=True).strip()
    try:
        port = subprocess.check_output(["docker", "port", cid, "5432"], text=True).splitlines()[0].rsplit(":", 1)[1]
        dsn = f"postgresql://postgres:test@127.0.0.1:{port}/postgres"
        for _ in range(120):
            try:
                psycopg.connect(dsn, connect_timeout=2).close()
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("postgres did not start")
        yield dsn
    finally:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True)


@pytest.fixture
def st(pg_dsn):
    s = PgStore(pg_dsn)
    s.drop_all(); s.ensure_schema()
    yield s
    s.close()


T0 = 1_800_000_000


def meta(sid=None, user="ada", at=T0, contest="c1", problem="A", lang="python"):
    return {"id": sid or str(uuid.uuid4()), "contest": contest, "user": user, "problem": problem, "lang": lang, "submitted_at": at, "submitted_ms": at * 1000,
            "contest_start": T0 - 600, "bundle": "b1"}


AC, WA = {"verdict": "AC", "time_ms": 5, "mem_kb": 100}, {"verdict": "WA", "failed_test": 2, "time_ms": 5, "mem_kb": 100}


def test_accounts_sessions_and_lockout(st):
    assert st.create_account("ada", "h1", "contestant", T0) is True
    assert st.create_account("ada", "h2", "contestant", T0) is False               # two sign-ups with one name: exactly one wins
    a = st.get_account("ada")
    assert a["pw_hash"] == "h1" and a["role"] == "contestant" and a["fails"] == 0 and "locked_until" not in a
    for _ in range(3):
        st.login_failed("ada", T0, 3, 900)
    a = st.get_account("ada"); assert a["locked_until"] == T0 + 900 and a["fails"] == 0
    st.login_ok("ada"); assert "locked_until" not in st.get_account("ada")
    st.update_pw_hash("ada", "h9"); assert st.get_account("ada")["pw_hash"] == "h9"
    assert st.get_account("nobody") is None
    st.put_session("k", "ada", "contestant", T0, T0 + 100)
    assert st.get_session("k") == {"user": "ada", "role": "contestant", "created": T0, "expires": T0 + 100}
    st.delete_session("k"); assert st.get_session("k") is None


def test_contest_and_participants(st):
    c = {"id": "c1", "name": "N", "start": 1, "end": 2, "problems": [{"label": "A", "problem": "aplusb"}], "bundle": "b1"}
    assert st.create_contest(c) is True and st.create_contest(c) is False
    st.set_limits("c1", max_outstanding=3, min_interval_s=7); st.set_bundle("c1", "b2"); st.unfreeze("c1", 55)
    g = st.get_contest("c1"); assert (g["max_outstanding"], g["min_interval_s"], g["bundle"], g["unfrozen_at"], g["name"]) == (3, 7, "b2", 55, "N")
    assert st.register("c1", "bob", "bob") is True and st.register("c1", "bob", "bob") is False and st.register("c1", "ada", "ada")
    assert [p["user"] for p in st.list_participants("c1")[0]] == ["ada", "bob"] and st.get_participant("c1", "bob")["name"] == "bob"
    st.add_organizer("c1", "root", "Root"); assert st.get_organizer("c1", "root")["name"] == "Root" and len(st.list_organizers("c1")) == 1
    with pytest.raises(KeyError):
        st.set_bundle("nope", "x")


def test_submit_is_idempotent_and_slots_are_taken_and_released(st):
    m1, m2, m3 = meta(at=T0), meta(at=T0 + 1), meta(at=T0 + 2)
    assert st.create_submission(m1, "print(1)", max_outstanding=2) is True
    assert st.create_submission(m1, "print(1)", max_outstanding=2) is False         # a retry of an accepted submission is never refused, even at the limit
    assert st.create_submission(m2, "print(2)", max_outstanding=2) is True
    with pytest.raises(TooManyOutstanding) as e:
        st.create_submission(m3, "print(3)", max_outstanding=2)
    assert e.value.count == 2 and set(e.value.slots) == {m1["id"], m2["id"]}
    assert st.get_meta(m3["id"]) is None and st.get_source(m3["id"]) is None        # a refused submission leaves nothing behind
    assert st.get_source(m1["id"]) == "print(1)" and st.get_meta(m1["id"])["status"] == "PENDING"
    state, _ = st.claim(m1["id"], "t1", 60, now=T0); assert state == "claimed"
    assert st.complete(m1["id"], "t1", AC, now=T0 + 3) == "applied"                  # the verdict releases the slot in the same transaction
    assert list(st.outstanding("c1", "ada")) == [m2["id"]]
    assert st.create_submission(m3, "print(3)", max_outstanding=2) is True


def test_minimum_interval_gives_an_exact_wait_and_stale_slots_are_reclaimed(st):
    a, b = meta(at=T0), meta(at=T0 + 4)
    assert st.create_submission(a, "x", max_outstanding=5, min_interval_s=10)
    with pytest.raises(TooSoon) as e:
        st.create_submission(b, "x", max_outstanding=5, min_interval_s=10)
    assert e.value.wait_s == 6 and a["id"] in e.value.ids
    assert st.create_submission(meta(at=T0 + 10), "x", max_outstanding=5, min_interval_s=10)
    # a leaked slot (its worker vanished) older than STALE_SLOT_S is reclaimed when the user is otherwise at the limit
    s2 = PgStore(st.dsn); s2.drop_all(); s2.ensure_schema()
    old = meta(user="cy", at=T0)
    assert s2.create_submission(old, "x", max_outstanding=1)
    fresh = meta(user="cy", at=T0 + 700)
    assert s2.create_submission(fresh, "x", max_outstanding=1) is True
    assert list(s2.outstanding("c1", "cy")) == [fresh["id"]]
    s2.close()


def test_claim_lease_takeover_and_stale_token(st):
    m = meta(); st.create_submission(m, "x")
    assert st.claim(m["id"], "t1", 60, now=T0)[0] == "claimed"
    assert st.claim(m["id"], "t2", 60, now=T0 + 30)[0] == "busy"                      # live lease: nobody else judges it
    s, got = st.claim(m["id"], "t2", 60, now=T0 + 61); assert s == "claimed" and got["attempt"] == 2   # lease expired: taken over
    assert st.complete(m["id"], "t1", AC, now=T0 + 62) == "lost"                      # the old worker's late answer is ignored
    assert st.complete(m["id"], "t2", WA, now=T0 + 62) == "applied"
    assert st.claim(m["id"], "t3", 60, now=T0 + 99)[0] == "done"
    assert st.claim("missing", "t", 60)[0] == "missing"
    r = st.get_meta(m["id"]); assert (r["status"], r["verdict"], r["failed_test"]) == ("DONE", "WA", 2) and "lease_token" not in r


def test_release_puts_it_back_only_for_the_holder(st):
    m = meta(); st.create_submission(m, "x"); st.claim(m["id"], "t1", 60, now=T0)
    assert st.release(m["id"], "other") is False and st.release(m["id"], "t1") is True and st.get_meta(m["id"])["status"] == "PENDING"
    assert st.claim(m["id"], "t2", 60, now=T0 + 1)[0] == "claimed"


def test_score_is_applied_once_wrong_then_correct_and_duplicates_change_nothing(st):
    w, a = meta(at=T0 + 60), meta(at=T0 + 120)
    for m in (w, a):
        st.create_submission(m, "x")
    st.claim(w["id"], "tw", 60, now=T0 + 61); assert st.complete(w["id"], "tw", WA, now=T0 + 62) == "applied"
    st.claim(a["id"], "ta", 60, now=T0 + 121); assert st.complete(a["id"], "ta", AC, now=T0 + 122) == "applied"
    for _ in range(3):                                                                  # duplicate deliveries of the finished submission
        assert st.claim(a["id"], "tz", 60)[0] == "done"
        assert st.complete(a["id"], "ta", AC) == "lost"
    row = st.get_user_row("c1", "ada")
    assert row["ver"] == 2 and set(row["ledger"]["A"]) == {w["id"], a["id"]}
    from verdict_svc.scoring import derive
    s = st.get_standing("c1", "ada", "A"); want = derive(row["ledger"]["A"], T0 - 600)
    assert s["solved"] and s["wrong"] == 1 and s["penalty"] == want["penalty"] and s["penalty"] >= 20      # first Accepted minute plus 20 for the earlier wrong try
    rows, _ = st.all_user_rows("c1"); assert len(rows) == 1 and rows[0]["user"] == "ada"
    assert [x["id"] for x in st.list_user_submissions("c1", "ada")] == [a["id"], w["id"]]           # newest first


def test_compile_error_and_internal_error_do_not_touch_the_score(st):
    m = meta(); st.create_submission(m, "x", max_outstanding=2); st.claim(m["id"], "t", 60, now=T0)
    assert st.complete(m["id"], "t", {"verdict": "CE", "detail": "x"}, now=T0 + 1) == "applied"
    assert st.get_user_row("c1", "ada") is None                                      # a compile error never creates a score row
    n = meta(at=T0 + 5); st.create_submission(n, "x", max_outstanding=2)
    assert st.fail(n["id"], "retries exhausted", now=T0 + 9) is True and st.fail(n["id"], "again") is False and st.fail("missing", "x") is False
    r = st.get_meta(n["id"]); assert r["verdict"] == "IE" and r["status"] == "DONE" and st.outstanding("c1", "ada") == {}


def test_only_one_of_many_concurrent_claims_wins(st):
    m = meta(); st.create_submission(m, "x")
    out, errs = [], []
    stores = [PgStore(st.dsn) for _ in range(10)]

    def go(i):
        try:
            out.append(stores[i].claim(m["id"], f"t{i}", 60, now=T0)[0])
        except Exception as e:  # pragma: no cover
            errs.append(e)
    ts = [threading.Thread(target=go, args=(i,)) for i in range(10)]
    [t.start() for t in ts]; [t.join() for t in ts]
    [s.close() for s in stores]
    assert not errs and out.count("claimed") == 1 and out.count("busy") == 9


def test_concurrent_verdicts_for_one_user_all_land_in_the_ledger(st):
    ms = [meta(at=T0 + 60 * (i + 1)) for i in range(6)]
    for m in ms:
        st.create_submission(m, "x")
    stores = [PgStore(st.dsn) for _ in ms]
    errs = []

    def go(i):
        try:
            s = stores[i]; assert s.claim(ms[i]["id"], f"t{i}", 60, now=T0 + 400)[0] == "claimed"
            assert s.complete(ms[i]["id"], f"t{i}", WA if i < 5 else AC, now=T0 + 401) == "applied"
        except Exception as e:
            errs.append(repr(e))
    ts = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    [s.close() for s in stores]
    row = st.get_user_row("c1", "ada")
    assert not errs and row["ver"] == 6 and len(row["ledger"]["A"]) == 6           # no lost update


def test_two_sweepers_racing_on_one_submission_send_exactly_one_message(st):
    m = meta(at=T0); st.create_submission(m, "x")
    marks, _, trunc = st.overdue_markers(T0 + 100); assert [x["id"] for x in marks] == [m["id"]] and not trunc and marks[0]["n"] == 0
    assert st.overdue_markers(T0 - 1)[0] == []
    wins, stores = [], [PgStore(st.dsn) for _ in range(8)]
    ts = [threading.Thread(target=lambda s=s: wins.append(s.mark_requeued(marks[0], T0 + 100))) for s in stores]
    [t.start() for t in ts]; [t.join() for t in ts]
    [s.close() for s in stores]
    assert wins.count(True) == 1
    st.claim(m["id"], "t", 60, now=T0 + 101); st.complete(m["id"], "t", AC, now=T0 + 102)
    assert st.overdue_markers(T0 + 500)[0] == [] and st.mark_requeued(marks[0], T0 + 200) is False     # a finished submission has no marker
