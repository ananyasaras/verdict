"""M5 (local): HTTP handlers against the real local server (DynamoDB Local + ElasticMQ, FakeJudge for speed unless stated).
Roles, caching headers, CSRF, source limit, session forgery."""
import json
import time
import uuid

import pytest
from httplib import Client
from verdict_svc import api
from verdict_svc.auth import COOKIE, Sessions
from verdict_svc.devstack import END, START, Stack, at
from verdict_svc.http_api import App

pytestmark = pytest.mark.local_aws


@pytest.fixture
def stack(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3).start()
    yield s
    s.close()


def wait_done(c, sid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        s, _, js, _ = c.req("GET", f"/api/submissions/{sid}")
        if s == 200 and js["status"] == "DONE":
            return js
        time.sleep(0.2)
    raise AssertionError("not judged")


def submit(c, source="AC", **kw):
    return c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": source, **kw})


# ---------------------------------------------------------------------------------------------------- roles
def test_anonymous_gets_401_contestant_403_organizer_cannot_submit(stack):
    anon, alice, olga = Client(stack.url), Client(stack.url).login("alice"), Client(stack.url).login("olga")
    for m, p, body in [("GET", "/api/me", None), ("GET", "/api/submissions", None), ("POST", "/api/submissions", {}), ("GET", "/api/admin/board", None),
                       ("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})]:
        assert anon.req(m, p, body)[0] == 401, (m, p)
    assert alice.req("GET", "/api/admin/board")[0] == 403
    assert alice.req("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})[0] == 403
    assert olga.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC"})[0] == 403
    assert olga.req("GET", "/api/submissions")[0] == 403
    assert olga.req("GET", "/api/admin/board")[0] == 200


def test_bobs_verdict_is_private_to_bob_and_the_organizer(stack):
    bob, carol, olga, anon = (Client(stack.url).login("bob"), Client(stack.url).login("carol"), Client(stack.url).login("olga"), Client(stack.url))
    s, _, js, _ = submit(bob, "WA")
    assert s == 202
    sid = js["id"]
    own = wait_done(bob, sid)
    assert own["verdict"] == "WA" and "source" not in own and "failed_test" not in own and "bundle" not in own
    cs, _, cjs, craw = carol.req("GET", f"/api/submissions/{sid}")
    ms, _, mjs, mraw = carol.req("GET", f"/api/submissions/{uuid.uuid4()}")
    assert cs == 404 and ms == 404 and craw == mraw                  # "not yours" is byte-identical to "does not exist"
    assert anon.req("GET", f"/api/submissions/{sid}")[0] == 401
    ojs = olga.req("GET", f"/api/submissions/{sid}")[2]
    assert ojs["verdict"] == "WA" and ojs["failed_test"] == 1 and ojs["user"] == "bob"      # organizer gets the internal view
    assert [x["id"] for x in carol.req("GET", "/api/submissions")[2]["submissions"]] == []   # and Carol's list never includes Bob's
    assert [x["id"] for x in bob.req("GET", "/api/submissions")[2]["submissions"]] == [sid]


def test_own_verdict_stays_visible_to_the_contestant_during_the_freeze(stack):
    stack.clock.set(at(11, 31))
    bob = Client(stack.url).login("bob")
    sid = submit(bob, "AC")[2]["id"]
    assert wait_done(bob, sid)["verdict"] == "AC"                 # decision 3: contestants keep seeing their own results while the board is frozen
    assert all(r["solved"] == 0 for r in Client(stack.url).req("GET", "/api/board")[2]["rows"])


# ---------------------------------------------------------------------------------------------------- unfreeze
def test_unfreeze_is_organizer_only_explicit_after_the_end_and_idempotent(stack):
    olga, bob = Client(stack.url).login("olga"), Client(stack.url).login("bob")
    stack.clock.set(at(11, 40))
    assert olga.req("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})[0] == 409          # contest still running
    stack.clock.set(at(12, 1))
    assert olga.req("POST", "/api/admin/unfreeze", {})[0] == 400                               # no explicit confirmation
    assert olga.req("POST", "/api/admin/unfreeze", {"confirm": True})[0] == 400
    assert bob.req("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})[0] == 403
    assert Client(stack.url).req("GET", "/api/board")[2]["frozen"] is True
    s, _, js, _ = olga.req("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})
    assert s == 200 and js["already"] is False
    assert olga.req("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})[2]["already"] is True
    time.sleep(0.5)
    assert Client(stack.url).req("GET", "/api/board")[2]["frozen"] is False
    assert olga.req("GET", "/api/admin/board")[2]["public_state"]["unfrozen_at"] == at(12, 1)


# ---------------------------------------------------------------------------------------------------- caches
PRIVATE_ENDPOINTS = [("GET", "/api/me"), ("GET", "/api/submissions"), ("GET", "/api/admin/board"), ("POST", "/api/admin/unfreeze"), ("POST", "/api/logout")]


def test_private_responses_are_never_cacheable_and_public_ones_never_depend_on_the_user(stack):
    olga, bob = Client(stack.url).login("olga"), Client(stack.url).login("bob")
    sid = submit(bob, "AC")[2]["id"]
    wait_done(bob, sid)
    for who in (olga, bob):
        for m, p in PRIVATE_ENDPOINTS + [("GET", f"/api/submissions/{sid}")]:
            s, h, _, _ = who.req(m, p, {"confirm": "x"} if m == "POST" else None)
            assert h["cache-control"] == "private, no-store" and "cookie" in h["vary"].lower(), (m, p, s, h)
    olga, bob = Client(stack.url).login("olga"), Client(stack.url).login("bob")      # logout above really ended those sessions: sign in again
    # errors are private too (a cached 404/403 for someone else's request must never be replayed)
    for s_, who, p in [(401, Client(stack.url), "/api/me"), (404, olga, "/api/nope"), (403, bob, "/api/admin/board")]:
        s, h, _, _ = who.req("GET", p)
        assert s == s_ and h["cache-control"] == "private, no-store"
    # public: identical bytes for anonymous, contestant and organizer; no Set-Cookie; shared-cache allowed
    anon = Client(stack.url)
    for p in ("/api/board", "/api/contest", "/api/problems/A"):
        outs = [c.req("GET", p) for c in (anon, bob, olga)]
        assert {o[3] for o in outs} == {outs[0][3]}, p
        for s, h, _, _ in outs:
            assert s == 200 and h["cache-control"] == "public, max-age=2" and "set-cookie" not in h, (p, h)
    s, h, _, _ = anon.req("GET", "/api/dev/identities")
    assert h["cache-control"] == "private, no-store"


def test_organizer_data_never_appears_in_the_public_board(stack):
    olga = Client(stack.url).login("olga")
    pub = Client(stack.url).req("GET", "/api/board")[3].decode()
    assert "olga" not in pub.lower() and "organizer" not in pub.lower()
    assert olga.req("GET", "/api/admin/board")[2]["board"]["view"] == "full"


def test_every_response_carries_the_security_headers(stack):
    for p in ("/", "/app.js", "/api/board", "/api/me", "/nothing"):
        h = Client(stack.url).req("GET", p)[1]
        assert h["x-content-type-options"] == "nosniff" and "default-src 'self'" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"], p


# ---------------------------------------------------------------------------------------------------- CSRF + cookies
def test_state_changing_requests_need_the_custom_header_and_a_same_site_origin(stack):
    bob = Client(stack.url).login("bob")
    body = {"label": "A", "lang": "python", "source": "AC"}
    assert bob.req("POST", "/api/submissions", body, csrf=False)[0] == 403
    assert bob.req("POST", "/api/submissions", body, headers={"Origin": "https://evil.example"})[0] == 403
    assert bob.req("POST", "/api/submissions", body, headers={"Origin": stack.url})[0] == 202
    assert bob.req("POST", "/api/logout", {}, csrf=False)[0] == 403


def test_session_cookie_is_httponly_samesite_strict(stack):
    s, h, _, _ = Client(stack.url).req("POST", "/api/dev/login", {"user": "bob"})
    c = h["set-cookie"]
    assert c.startswith(COOKIE + "=") and "HttpOnly" in c and "SameSite=Strict" in c and "Path=/" in c
    assert "Secure" not in c                                     # loopback http only; the production app is created with secure_cookie=True


def test_forged_tampered_and_expired_cookies_are_rejected(stack):
    bob, tok = Client(stack.url).login("bob"), None
    good = bob.cookie.split("=", 1)[1]
    assert bob.req("GET", "/api/me")[0] == 200
    flipped = good[:-2] + ("AA" if not good.endswith("AA") else "BB")
    for bad in (flipped, "x.y", "", good[:-1], Sessions().issue("olga", "organizer", stack.clock())):   # last: well-formed token this server never issued
        c = Client(stack.url); c.cookie = f"{COOKIE}={bad}"
        assert c.req("GET", "/api/me")[0] == 401 and c.req("GET", "/api/admin/board")[0] == 401
    old = stack.app.sessions.issue("bob", "contestant", stack.clock() - 9 * 3600)
    c = Client(stack.url); c.cookie = f"{COOKIE}={old}"
    assert c.req("GET", "/api/me")[0] == 401                     # expired
    # a validly signed session for a person who is not in the contest is not accepted
    ghost = Client(stack.url); ghost.cookie = f"{COOKIE}={stack.app.sessions.issue('ghost', 'contestant', stack.clock())}"
    assert ghost.req("GET", "/api/me")[0] == 401
    # role comes from the signed cookie, not from anything the client can edit
    c = Client(stack.url); c.cookie = bob.cookie
    assert c.req("GET", "/api/admin/board", headers={"X-Role": "organizer"})[0] == 403


def test_dev_login_does_not_exist_unless_the_server_is_in_dev_mode(stack):
    prod = App(stack.store, stack.queue, stack.cache, Sessions(), contest_id="demo", clock=stack.clock, statements_dir=stack.app.statements_dir,
               web_dir=stack.app.web_dir, dev=False)
    for m, p in [("POST", "/api/dev/login"), ("GET", "/api/dev/identities"), ("POST", "/api/dev/clock")]:
        assert prod.handle(m, p, {"x-verdict": "1", "content-type": "application/json"}, b'{"user":"olga"}')[0] == 404


def test_the_dev_stack_refuses_a_non_loopback_address(emulators):
    with pytest.raises(SystemExit):
        Stack(emulators["ddb"], emulators["sqs"], host="0.0.0.0", judge="fake")


# ---------------------------------------------------------------------------------------------------- limits
def test_source_limit_is_enforced_by_the_api_with_a_clear_message(stack):
    bob = Client(stack.url).login("bob")
    limit = api.MAX_SOURCE_BYTES
    assert limit == 64 * 1024
    assert submit(bob, "AC" + " " * (limit - 2))[0] == 202                      # exactly 64 KB: accepted
    s, h, js, _ = submit(bob, "AC" + " " * (limit - 1))                          # one byte over
    assert s == 413 and js["error"] == "source_too_large" and js["size_bytes"] == limit + 1 and js["limit_bytes"] == limit
    assert "64 KB" in js["message"] and "Shorten" in js["message"]
    s, _, js, _ = submit(bob, "é" * (limit // 2 + 1))                            # 2 bytes per character: counted in BYTES, not characters
    assert s == 413
    assert submit(bob, "")[0] == 400 and submit(bob, "AC", lang="ruby")[0] == 400
    # the worst-case JSON escaping of an in-limit source (\u0001 x 64K = ~384 KB on the wire) must still be accepted
    assert submit(bob, "\x01" * limit)[0] == 202
    assert bob.req("POST", "/api/submissions", raw=b'{"source":"' + b"a" * (600 * 1024) + b'"}', headers={"Content-Type": "application/json"})[0] == 413


def test_double_submit_with_the_same_client_id_creates_one_submission(stack):
    bob, cid = Client(stack.url).login("bob"), str(uuid.uuid4())
    a, b = submit(bob, "AC", client_id=cid), submit(bob, "AC", client_id=cid)
    assert a[0] == b[0] == 202 and a[2]["id"] == b[2]["id"] == cid and (a[2]["created"], b[2]["created"]) == (True, False)
    wait_done(bob, cid)
    assert len(bob.req("GET", "/api/submissions")[2]["submissions"]) == 1
    assert submit(bob, "AC", client_id="not-a-uuid")[0] == 400


def test_a_valid_submission_over_the_internal_judge_limit_is_still_an_infrastructure_error(stack):
    """Decision kept: the contestant did nothing wrong, so: IE, no detail, no score, no penalty."""
    bob = Client(stack.url).login("bob")
    stack.worker.max_request_bytes = 10                                         # as if the hidden tests were too big for the request
    sid = submit(bob, "AC")[2]["id"]
    v = wait_done(bob, sid)
    assert v["verdict"] == "IE" and "detail" not in v and "too large" not in json.dumps(v)
    assert stack.store.get_user_row("demo", "bob") is None


def test_unhandled_errors_do_not_leak_internals(stack, monkeypatch):
    monkeypatch.setattr(stack.store, "get_contest", lambda *_: (_ for _ in ()).throw(RuntimeError("table secret-internal-name exploded")))
    s, h, js, raw = Client(stack.url).req("GET", "/api/contest")
    assert s == 500 and b"secret-internal-name" not in raw and h["cache-control"] == "private, no-store"


def test_contest_window_and_registration_are_enforced_through_the_api(stack):
    bob = Client(stack.url).login("bob")
    stack.clock.set(at(8, 0))
    s, _, js, _ = submit(bob, "AC"); assert s == 400 and "not started" in js["message"]
    stack.clock.set(at(12, 0))
    s, _, js, _ = submit(bob, "AC"); assert s == 400 and "ended" in js["message"]
