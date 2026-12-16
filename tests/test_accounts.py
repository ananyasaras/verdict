"""Accounts, server-side sessions, entering the contest, and owner-only access to submitted code. LOCAL: DynamoDB Local + ElasticMQ, fake judge."""
import json
import time
import uuid

import pytest
from httplib import Client
from verdict_svc.auth import COOKIE, Sessions
from verdict_svc.devstack import Stack

pytestmark = pytest.mark.local_aws
PW = "correct horse battery"


@pytest.fixture
def normal(emulators):
    """NORMAL mode: no demo identities, no dev routes, real clock, a named (persistent-style) table."""
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3, demo=False, table="t" + uuid.uuid4().hex[:8], contest_id="club",
              contest_config={"max_outstanding": 2, "min_interval_s": 0}).start()
    yield s
    s.close()


@pytest.fixture
def demo(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.3).start()
    yield s
    s.close()


def signup(stack, name, pw=PW, **extra):
    c = Client(stack.url)
    st, h, js, _ = c.req("POST", "/api/register", {"username": name, "password": pw, **extra})
    if st == 200:
        c.cookie = h["set-cookie"].split(";")[0]
    return c, st, js


def post_sub(c, src="AC", **kw):
    return c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": src, **kw})


def wait_done(c, sid, t=20):
    end = time.time() + t
    while time.time() < end:
        js = c.req("GET", f"/api/submissions/{sid}")[2]
        if js and js.get("status") == "DONE":
            return js
        time.sleep(0.2)
    raise AssertionError("not judged")


# ------------------------------------------------------------------------------------------------------------ sign-up
def test_signup_creates_a_contestant_who_must_enter_before_submitting(normal):
    c, st, js = signup(normal, "ananya_1")
    assert st == 200 and js == {"user": "ananya_1", "role": "contestant"}
    me = c.req("GET", "/api/me")[2]
    assert me["role"] == "contestant" and me["entered"] is False
    st, _, js, _ = post_sub(c)
    assert st == 403 and js["error"] == "not_entered"                          # signed in is not the same as in the contest
    assert c.req("POST", "/api/enter", {})[0] == 200 and c.req("POST", "/api/enter", {})[0] == 200   # idempotent
    assert c.req("GET", "/api/me")[2]["entered"] is True
    assert post_sub(c)[0] == 202


def test_signup_can_never_make_an_organizer(normal):
    for extra in ({"role": "organizer"}, {"is_admin": True}, {"role": "organizer", "organizer": True}):
        c, st, js = signup(normal, "sneaky" + uuid.uuid4().hex[:4], **extra)
        assert st == 200 and js["role"] == "contestant"
        assert c.req("GET", "/api/me")[2]["role"] == "contestant"
        assert c.req("GET", "/api/admin/board")[0] == 403 and c.req("POST", "/api/admin/unfreeze", {"confirm": "unfreeze"})[0] == 403


@pytest.mark.parametrize("name,pw,why", [("ab", PW, "short name"), ("Has Space", PW, "space"), ("x" * 21, PW, "long name"), ("good_name", "short", "short password"),
                                         ("good_name", "x" * 129, "long password"), ("pass_word_1", "pass_word_1", "password equals username"), ("a;b", PW, "punctuation")])
def test_signup_validation(normal, name, pw, why):
    _, st, js = signup(normal, name, pw)
    assert st == 400 and js["error"] == "invalid_signup", why


def test_usernames_are_unique_case_insensitive_and_demo_names_are_reserved(demo):
    assert signup(demo, "carla_9")[1] == 200
    assert signup(demo, "CARLA_9")[1] == 409                                     # lower-cased: the same name
    for taken in ("alice", "olga"):                                              # preset demo identities
        assert signup(demo, taken)[1] == 409


def test_two_simultaneous_signups_for_one_name_only_one_wins(normal):
    import threading
    out = []
    ts = [threading.Thread(target=lambda: out.append(signup(normal, "racer_1")[1])) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(out) == [200] + [409] * 7


def test_signup_needs_the_csrf_header_and_a_same_origin(normal):
    c = Client(normal.url)
    assert c.req("POST", "/api/register", {"username": "csrf_x", "password": PW}, csrf=False)[0] == 403
    assert c.req("POST", "/api/register", {"username": "csrf_x", "password": PW}, headers={"Origin": "http://evil.example"})[0] == 403


# ------------------------------------------------------------------------------------------------------------ passwords
def test_passwords_are_stored_only_as_argon2id_hashes(normal):
    signup(normal, "hashme_1", "a very secret passphrase")
    dump = json.dumps(normal.scan(""), default=str)
    assert "a very secret passphrase" not in dump
    acct = normal.store.get_account("hashme_1")
    assert acct["pw_hash"].startswith("$argon2id$") and acct["role"] == "contestant"


def test_wrong_password_and_unknown_user_look_identical(normal):
    signup(normal, "real_user")
    a = Client(normal.url).req("POST", "/api/login", {"username": "real_user", "password": "wrong password"})
    b = Client(normal.url).req("POST", "/api/login", {"username": "nobody_here", "password": "wrong password"})
    assert a[0] == b[0] == 401 and a[2] == b[2] and "set-cookie" not in a[1] and "set-cookie" not in b[1]


def test_five_wrong_passwords_lock_the_account_then_it_unlocks(normal):
    signup(normal, "lockme_1")
    c = Client(normal.url)
    for _ in range(5):
        assert c.req("POST", "/api/login", {"username": "lockme_1", "password": "nope nope nope"})[0] == 401
    st, h, js, _ = c.req("POST", "/api/login", {"username": "lockme_1", "password": PW})     # even the RIGHT password is refused while locked
    assert st == 429 and js["error"] == "locked" and int(h["retry-after"]) > 0
    normal.store.c.update_item(TableName=normal.store.t, Key={"PK": {"S": "ACCT#lockme_1"}, "SK": {"S": "PROFILE"}},
                               UpdateExpression="SET locked_until = :t", ExpressionAttributeValues={":t": {"N": str(int(time.time()) - 1)}})   # time passes
    assert c.req("POST", "/api/login", {"username": "lockme_1", "password": PW})[0] == 200
    assert normal.store.get_account("lockme_1")["fails"] == 0


# ------------------------------------------------------------------------------------------------------------ sessions
def test_logout_invalidates_the_session_on_the_server(normal):
    c, _, _ = signup(normal, "leaver_1")
    stolen = c.cookie                                                                # what someone who copied the cookie would hold
    assert c.req("GET", "/api/me")[0] == 200
    st, h, _, _ = c.req("POST", "/api/logout", {})
    assert st == 200 and "Max-Age=0" in h["set-cookie"]
    thief = Client(normal.url); thief.cookie = stolen
    assert thief.req("GET", "/api/me")[0] == 401 and thief.req("GET", "/api/submissions")[0] == 401
    assert normal.store.get_session(__import__("hashlib").sha256(stolen.split("=", 1)[1].encode()).hexdigest()) is None


def test_each_sign_in_gets_a_new_token_and_the_database_holds_only_its_hash(normal):
    signup(normal, "tokens_1")
    a, b = Client(normal.url), Client(normal.url)
    ta = a.req("POST", "/api/login", {"username": "tokens_1", "password": PW})[1]["set-cookie"].split(";")[0]
    tb = b.req("POST", "/api/login", {"username": "tokens_1", "password": PW})[1]["set-cookie"].split(";")[0]
    assert ta != tb and ta.split("=")[1] not in json.dumps(normal.scan("SESS#"), default=str)
    a.req("POST", "/api/logout", {})
    b.cookie = tb
    assert b.req("GET", "/api/me")[0] == 200                                         # one device signing out does not sign out the other


def test_cookie_flags(normal):
    st, h, _, _ = Client(normal.url).req("POST", "/api/register", {"username": "flags_01", "password": PW})
    ck = h["set-cookie"]
    assert "HttpOnly" in ck and "SameSite=Strict" in ck and "Path=/" in ck and h["cache-control"] == "private, no-store"


def test_sessions_live_in_the_database_not_in_the_process(normal):
    c, _, _ = signup(normal, "durable_1")
    token = c.cookie.split("=", 1)[1]
    fresh_process = Sessions(normal.store)                                          # a brand-new object, as after a restart
    assert fresh_process.verify(token, time.time())["user"] == "durable_1"
    assert fresh_process.verify(token, time.time() + 9 * 3600) is None              # and it expires (8 h)


def test_a_revoked_session_is_forgotten_at_once_even_with_the_read_cache_on(normal):
    s = Sessions(normal.store, cache_s=30.0)
    t = s.issue("someone", "contestant", time.time())
    assert s.verify(t, time.time()) and s.verify(t, time.time())                    # second one is served from the cache
    s.revoke(t)
    assert s.verify(t, time.time()) is None


# ------------------------------------------------------------------------------------------------------------ demo vs normal mode
def test_normal_mode_has_no_demo_identities_and_no_dev_routes(normal):
    c = Client(normal.url)
    assert c.req("GET", "/api/contest")[2]["demo"] is False
    for m, p, body in [("GET", "/api/dev/identities", None), ("POST", "/api/dev/login", {"user": "olga"}), ("POST", "/api/dev/clock", {"t": 1})]:
        assert c.req(m, p, body)[0] == 404
    parts, _ = normal.store.list_participants("club")
    assert parts == [] and normal.store.list_organizers("club") == []
    assert "devpanel" in open("web/index.html").read()                              # the element exists but stays hidden without demo mode


def test_demo_mode_still_offers_the_preset_identities(demo):
    c = Client(demo.url)
    assert c.req("GET", "/api/contest")[2]["demo"] is True
    assert {i["user"] for i in c.req("GET", "/api/dev/identities")[2]["identities"]} >= {"alice", "bob", "carol", "olga"}


# ------------------------------------------------------------------------------------------------------------ viewing code
def test_owner_can_read_the_exact_code_and_language_of_each_attempt(normal):
    c, _, _ = signup(normal, "coder_01"); c.req("POST", "/api/enter", {})
    wrong, right = "print(1)  # + 1\n", "print(2)\n"
    a = post_sub(c, wrong)[2]["id"]; wait_done(c, a)
    b = post_sub(c, right, lang="python", client_id=str(uuid.uuid4()))[2]["id"]; wait_done(c, b)
    va, vb = c.req("GET", f"/api/submissions/{a}/source"), c.req("GET", f"/api/submissions/{b}/source")
    assert va[0] == 200 and va[2]["source"] == wrong and va[2]["lang"] == "python" and vb[2]["source"] == right and a != b
    assert va[1]["cache-control"] == "private, no-store"
    assert "failed_test" not in json.dumps(va[2])


def test_nobody_else_can_read_someone_elses_code(normal):
    owner, _, _ = signup(normal, "owner_01"); owner.req("POST", "/api/enter", {})
    sid = post_sub(owner, "secret solution")[2]["id"]; wait_done(owner, sid)
    other, _, _ = signup(normal, "other_01"); other.req("POST", "/api/enter", {})
    nobody = Client(normal.url)
    missing = other.req("GET", f"/api/submissions/{uuid.uuid4()}/source")
    for who in (other, nobody):
        st, _, js, raw = who.req("GET", f"/api/submissions/{sid}/source")
        assert st in (404, 401) and b"secret solution" not in raw
    st, _, js, raw = other.req("GET", f"/api/submissions/{sid}/source")
    assert (st, js) == (missing[0], missing[2])                                      # "not yours" and "does not exist" are the same answer
    assert other.req("GET", f"/api/submissions/{sid}")[0] == 404                      # the verdict endpoint too
    for bad in ("not-a-uuid", "..%2f..%2fetc", "x" * 200):
        assert other.req("GET", f"/api/submissions/{bad}/source")[0] == 404


def test_even_an_organizer_cannot_read_source_through_this_route(normal):
    owner, _, _ = signup(normal, "owner_02"); owner.req("POST", "/api/enter", {})
    sid = post_sub(owner, "mine")[2]["id"]
    normal.store.create_account("orga_01", __import__("verdict_svc.auth", fromlist=["x"]).hash_password(PW), "organizer", time.time()); normal.store.add_organizer("club", "orga_01", "orga_01")
    org = Client(normal.url)
    st, h, _, _ = org.req("POST", "/api/login", {"username": "orga_01", "password": PW})
    assert st == 200
    org.cookie = h["set-cookie"].split(";")[0]
    assert org.req("GET", "/api/admin/board")[0] == 200
    assert org.req("GET", f"/api/submissions/{sid}/source")[0] == 404


# ------------------------------------------------------------------------------------------------------------ retries and new attempts
def test_retry_with_the_same_id_recovers_the_same_submission_and_a_new_id_makes_a_new_attempt(normal):
    c, _, _ = signup(normal, "retry_01"); c.req("POST", "/api/enter", {})
    cid = str(uuid.uuid4())
    first = post_sub(c, "AC one", client_id=cid)[2]
    again = post_sub(c, "AC one", client_id=cid)[2]                                  # the confirmation was "lost": the page retries
    assert again == {"id": first["id"], "created": False}
    wait_done(c, first["id"])
    second = post_sub(c, "AC two", client_id=str(uuid.uuid4()))[2]                   # edited code, deliberate submit: new attempt
    assert second["created"] is True and second["id"] != first["id"]


# ------------------------------------------------------------------------------------------------------------ restart
def test_accounts_code_submissions_and_standings_survive_an_app_restart(emulators):
    table = "p" + uuid.uuid4().hex[:8]
    kw = dict(judge="fake", ttl_s=0.2, demo=False, table=table, contest_id="club", contest_config={"max_outstanding": 2, "min_interval_s": 0})
    s1 = Stack(emulators["ddb"], emulators["sqs"], **kw).start()
    try:
        c, _, _ = signup(s1, "phoenix_1"); c.req("POST", "/api/enter", {})
        sid = post_sub(c, "AC phoenix")[2]["id"]; wait_done(c, sid)
        s1.cache.invalidate()
        board1 = Client(s1.url).req("GET", "/api/board")[2]["rows"]
    finally:
        s1.close()
    s2 = Stack(emulators["ddb"], emulators["sqs"], **kw).start()                      # the app starts again on the same data
    try:
        d = Client(s2.url)
        st, h, _, _ = d.req("POST", "/api/login", {"username": "phoenix_1", "password": PW})
        assert st == 200
        d.cookie = h["set-cookie"].split(";")[0]
        assert d.req("GET", "/api/me")[2]["entered"] is True
        assert [x["id"] for x in d.req("GET", "/api/submissions")[2]["submissions"]] == [sid]
        assert d.req("GET", f"/api/submissions/{sid}/source")[2]["source"] == "AC phoenix"
        row = [r for r in Client(s2.url).req("GET", "/api/board")[2]["rows"] if r["user"] == "phoenix_1"][0]
        assert row["solved"] == 1 and row == [r for r in board1 if r["user"] == "phoenix_1"][0]
        assert s2.store.list_participants("club")[0][0]["user"] == "phoenix_1"       # nothing was re-seeded or wiped
    finally:
        s2.close()
