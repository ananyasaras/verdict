"""The Vercel entry (WSGI app + PostgreSQL + in-process job start) driven over real HTTP, with the stand-in judge for speed.
The whole visitor journey: register -> enter -> Wrong Answer -> fix -> Accepted -> reopen the first attempt -> leaderboard. Plus the failure paths
the hosted version must survive: duplicate submit, a judge that is down (sweeper turns it into IE, no score), a second worker racing the first."""
import threading
import time
import uuid
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest
from httplib import Client
from verdict_svc import vercel_entry
from verdict_svc.backends import FakeJudge
from verdict_svc.bootstrap import seed_contest
from verdict_svc.devstack import build_bundle
from verdict_svc.pgstore import PgStore

pytest.importorskip("psycopg")
from test_pgstore import pg_dsn  # noqa: E402,F401  (the throw-away Postgres fixture)


class Quiet(WSGIRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture
def site(pg_dsn, tmp_path):
    st = PgStore(pg_dsn); st.drop_all(); st.ensure_schema()
    root, bundle = build_bundle(str(tmp_path))
    seed_contest(st, contest_id="main", bundle=bundle, hours=3, start_in_s=-60)
    st.set_limits("main", min_interval_s=0)                       # the real contest's pacing rule is covered elsewhere; here we want fast turns
    judge = FakeJudge()
    wsgi = vercel_entry.build({"VERDICT_TESTS_ROOT": root, "VERDICT_CONTEST": "main", "VERDICT_ROOT": str(vercel_entry.os.path.abspath(vercel_entry.os.path.join(vercel_entry.os.path.dirname(vercel_entry.__file__), "..", "..")))},
                              store=st, backend=judge, queue_mode="thread")
    srv = make_server("127.0.0.1", 0, wsgi, handler_class=Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield type("S", (), {"url": f"http://127.0.0.1:{srv.server_port}", "store": st, "judge": judge, "wsgi": wsgi, "bundle": bundle})
    srv.shutdown(); st.close()


def wait_done(c, sid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        s, _, js, _ = c.req("GET", f"/api/submissions/{sid}")
        if s == 200 and js["status"] == "DONE":
            return js
        time.sleep(0.2)
    raise AssertionError("not judged")


def signup(url, name):
    c = Client(url)
    s, h, js, _ = c.req("POST", "/api/register", {"username": name, "password": "correct horse battery"})
    assert s == 200, js
    c.cookie = h["set-cookie"].split(";")[0]
    assert c.req("POST", "/api/enter", {})[0] == 200
    return c


def test_the_whole_visitor_journey(site):
    c = signup(site.url, "visitor1")
    s, _, me, _ = c.req("GET", "/api/me"); assert s == 200 and me["entered"]
    s, _, first, _ = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "WA first try"})
    assert s == 202
    assert wait_done(c, first["id"])["verdict"] == "WA"
    s, _, second, _ = c.req("POST", "/api/submissions", {"label": "A", "lang": "cpp", "source": "AC fixed"})
    assert s == 202 and wait_done(c, second["id"])["verdict"] == "AC"
    s, _, old, _ = c.req("GET", f"/api/submissions/{first['id']}/source")                      # reopen the first attempt
    assert s == 200 and old["source"] == "WA first try" and old["verdict"] == "WA"
    time.sleep(2.2)                                                                             # the public board caches for 2 s
    s, _, board, _ = Client(site.url).req("GET", "/api/board")                                   # a stranger sees the leaderboard
    row = next(r for r in board["rows"] if r["user"] == "visitor1") if "rows" in board else None
    assert row is not None and row["solved"] == 1
    assert Client(site.url).req("GET", f"/api/submissions/{first['id']}")[0] == 401              # and cannot open someone's attempt


def test_a_double_click_judges_once_and_scores_once(site):
    c = signup(site.url, "visitor2")
    cid = str(uuid.uuid4())
    a = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC x", "client_id": cid})
    b = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC x", "client_id": cid})
    assert a[0] == 202 and b[0] == 202 and a[2]["id"] == b[2]["id"] == cid
    wait_done(c, cid)
    # a second worker racing a finished submission does nothing
    import json
    assert site.wsgi.worker.process({"Body": json.dumps({"submission_id": cid}), "ReceiptHandle": None}) == "dup_done"
    assert site.judge.calls.count(cid) == 1
    assert site.store.get_user_row("main", "visitor2")["ver"] == 1


def test_a_dead_judge_ends_as_IE_without_a_score(site, monkeypatch):
    c = signup(site.url, "visitor3")
    monkeypatch.setattr(vercel_entry, "MAX_REQUEUES", 1)
    s, _, r, _ = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "CRASH"})
    assert s == 202
    sid, q = r["id"], site.wsgi.queue
    for i in range(1, 6):                                                                       # the sweeper re-sends; each attempt crashes
        time.sleep(0.4)
        marks, _, _ = site.store.overdue_markers(int(time.time()) + 10_000)
        m = next((x for x in marks if x["id"] == sid), None)
        if m is None:
            break
        if site.store.mark_requeued(m, time.time()):
            q.send(sid)
    js = wait_done(c, sid)
    assert js["verdict"] == "IE" and site.store.get_user_row("main", "visitor3") is None
