"""Runs INSIDE public.ecr.aws/lambda/python:3.12 (the same image family Lambda uses), with the real api.zip / dispatcher.zip contents and the tests
layer mounted where Lambda puts them. Talks to the host's LOCAL emulators. Prints one JSON object. Not a test by itself: tests/test_lambda_image.py runs it."""
import base64, json, os, sys, uuid

out = {"python": sys.version.split()[0], "task_root": os.environ.get("LAMBDA_TASK_ROOT")}
which = sys.argv[1]
sys.path.insert(0, os.environ["LAMBDA_TASK_ROOT"])
if which == "dispatcher":
    try:
        import argon2          # noqa: F401
        out["argon2_in_dispatcher"] = True
    except ImportError:
        out["argon2_in_dispatcher"] = False
    import io
    from verdict_svc import lambda_entry as le
    from verdict_svc.backends import FakeJudge, LambdaJudge

    class Lam:
        def invoke(self, FunctionName, InvocationType, Payload):
            return {"Payload": io.BytesIO(json.dumps(FakeJudge().judge(json.loads(Payload))).encode())}
    cfg = le.Config.from_env()
    h = le.build_dispatcher(cfg, judge=LambdaJudge(cfg.judge_function, client=Lam()))            # real store/queue clients (boto3 from the runtime), real tests layer at /opt
    rec = json.loads(os.environ["RECORD"])
    out["first"] = h({"Records": [rec]}, None)
    out["duplicate"] = h({"Records": [rec]}, None)
    out["tests_layer_bundles"] = h.worker.load_problem("aplusb", json.loads(rec["body"]).get("bundle") or os.environ["BUNDLE"])["tests"][0].keys().__len__()
else:
    from argon2 import PasswordHasher
    from verdict_svc.auth import hash_password, verify_password
    h0 = hash_password("a long passphrase 42")
    out["argon2_hash_prefix"] = h0[:9]
    out["argon2_verify"] = verify_password(h0, "a long passphrase 42")[0]
    from verdict_svc import lambda_entry as le

    def call(method, path, body=None, cookie=None):
        ev = {"version": "2.0", "rawPath": path, "requestContext": {"http": {"method": method, "path": path}}, "headers": {"x-verdict": "1", "content-type": "application/json"}, "isBase64Encoded": False}
        if cookie: ev["cookies"] = [f"vsess={cookie}"]
        if body is not None: ev["body"] = json.dumps(body)
        r = le.api_handler(ev, None)
        ck = [c for c in r.get("cookies", []) if c.startswith("vsess=")]
        raw = base64.b64decode(r["body"])
        return r["statusCode"], (json.loads(raw) if raw[:1] in (b"{", b"[") else raw), (ck[0].split(";")[0].split("=", 1)[1] if ck else None), r
    s, c, _, r = call("GET", "/api/contest"); out["contest"] = [s, c["invite_required"]]
    s, _, _, r = call("GET", "/"); out["index_status"] = s; out["csp"] = r["headers"].get("Content-Security-Policy", "")[:20]
    out["bad_invite"] = call("POST", "/api/register", {"username": "img_user", "password": "a long passphrase 42", "invite": "nope"})[0]
    s, _, ck, r = call("POST", "/api/register", {"username": "img_user", "password": "a long passphrase 42", "invite": os.environ["INVITE"]})
    out["register"] = s; out["register_detail"] = None if s == 200 else _
    out["cookie_flags"] = [f for f in ("HttpOnly", "Secure", "SameSite=Strict") if f in (r.get("cookies") or [""])[0]]
    out["enter"] = call("POST", "/api/enter", {}, ck)[0]
    s, js, _, _ = call("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC from the lambda image", "client_id": str(uuid.uuid4())}, ck)
    out["submit"] = s; out["submission_id"] = js.get("id")
print("RESULT " + json.dumps(out))
