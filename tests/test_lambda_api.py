import base64
import json

import pytest
from verdict_svc.lambda_api import make_handler, to_request, to_response

pytestmark = pytest.mark.local_aws


def ev(method, path, headers=None, body=None, cookies=None, b64=False):
    e = {"version": "2.0", "rawPath": path, "headers": headers or {}, "requestContext": {"http": {"method": method, "path": path}}}
    if cookies:
        e["cookies"] = cookies
    if body is not None:
        e["body"], e["isBase64Encoded"] = (base64.b64encode(body).decode() if b64 else body.decode()), b64
    return e


def test_event_translation_matches_the_documented_format():
    m, p, h, b = to_request(ev("POST", "/api/x", {"Content-Type": "application/json"}, b'{"a":1}', cookies=["vsess=abc", "z=1"], b64=True))
    assert (m, p, b) == ("POST", "/api/x", b'{"a":1}') and h["cookie"] == "vsess=abc; z=1" and h["content-type"] == "application/json"
    r = to_response(200, {"Set-Cookie": "vsess=1; HttpOnly", "Cache-Control": "private, no-store"}, b"hi")
    assert r["cookies"] == ["vsess=1; HttpOnly"] and "Set-Cookie" not in r["headers"] and base64.b64decode(r["body"]) == b"hi"


def test_the_same_app_serves_a_function_url_event(emulators):
    from verdict_svc.devstack import Stack
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake")        # not started: no socket, we call the handler directly
    try:
        h = make_handler(s.app)
        r = h(ev("GET", "/api/board"))
        assert r["statusCode"] == 200 and r["headers"]["Cache-Control"] == "public, max-age=2" and json.loads(base64.b64decode(r["body"]))["view"] == "public"
        login = h(ev("POST", "/api/dev/login", {"content-type": "application/json", "x-verdict": "1"}, b'{"user":"olga"}'))
        cookie = login["cookies"][0].split(";")[0]
        me = h(ev("GET", "/api/me", cookies=[cookie]))
        assert json.loads(base64.b64decode(me["body"]))["role"] == "organizer"
        assert h(ev("GET", "/api/admin/board"))["statusCode"] == 401
    finally:
        s.httpd.server_close(); s.tmp.cleanup()
