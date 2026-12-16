"""The AWS entry points (`api_handler`, `dispatcher_handler`) driven with real Function URL / SQS event shapes against the LOCAL emulators
(DynamoDB Local, ElasticMQ) and a stand-in for the Lambda client. Nothing here touches AWS. The judge itself is faked in this file (verdict =
first word of the source); the real sandbox through the same entry points is tests/test_lambda_entry_real.py (slow)."""
import base64
import io
import json
import threading
import time
import uuid

import pytest
from verdict_svc import bootstrap, devstack, queueing, store as st
from verdict_svc.backends import FakeJudge, JudgeInvocationError, LambdaJudge
from verdict_svc.lambda_entry import Config, build_api, build_dispatcher

pytestmark = pytest.mark.local_aws
CODE = "correct horse battery staple 9"
INVITE_HASH = __import__("hashlib").sha256(CODE.encode()).hexdigest()
PW = "a long passphrase 42"


class FakeLambda:
    """What boto3's lambda client returns for a synchronous invoke."""
    def __init__(self, fn=None, error=None, function_error=None):
        self.fn, self.error, self.function_error, self.calls = fn or FakeJudge().judge, error, function_error, []

    def invoke(self, FunctionName, InvocationType, Payload):
        self.calls.append((FunctionName, InvocationType))
        if self.error:
            raise self.error
        if self.function_error:
            return {"StatusCode": 200, "FunctionError": self.function_error, "Payload": io.BytesIO(b'{"errorMessage":"Runtime exited with error: exit status 86"}')}
        return {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(self.fn(json.loads(Payload))).encode())}


class Aws:
    """The deployed shape, minus AWS: one table, one queue + DLQ, a tests layer, an API handler and a dispatcher handler."""
    def __init__(self, emulators, tmp, invite=True, judge_client=None, min_interval_s=0):
        ddb, sqs = st.make_client(emulators["ddb"]), queueing.make_client(emulators["sqs"])
        self.table = "t" + uuid.uuid4().hex[:10]
        st.create_table(ddb, self.table)
        self.store = st.Store(ddb, self.table)
        qurl, dlq = queueing.create_queues(sqs, "q" + uuid.uuid4().hex[:10], 30, 5)
        self.queue, self.dlq = queueing.Queue(sqs, qurl), queueing.Queue(sqs, dlq)
        root, bundle = devstack.build_bundle(str(tmp))
        assert bootstrap.seed_contest(self.store, contest_id="club", bundle=bundle, hours=3, config={"min_interval_s": min_interval_s})
        assert not bootstrap.seed_contest(self.store, contest_id="club", bundle=bundle)            # idempotent: a second run changes nothing
        self.cfg = Config(table=self.table, queue_url=qurl, contest="club", invite_sha256=INVITE_HASH if invite else None, judge_function="verdict-judge", tests_root=root,
                          session_cache_s=0.0, sweep_grace_s=3600)
        self.lam = judge_client or FakeLambda()
        self.api = build_api(self.cfg, self.store, self.queue, board_ttl_s=0.0)
        self.disp = build_dispatcher(self.cfg, self.store, self.queue, judge=LambdaJudge("verdict-judge", client=self.lam))
        self.cookies = {}

    # ---- Function URL events (payload format 2.0) ----
    def call(self, who, method, path, body=None):
        ev = {"version": "2.0", "rawPath": path, "requestContext": {"http": {"method": method, "path": path, "sourceIp": "203.0.113.9"}},
              "headers": {"x-verdict": "1", "content-type": "application/json"}, "isBase64Encoded": False}
        if who in self.cookies:
            ev["cookies"] = [f"vsess={self.cookies[who]}"]
        if body is not None:
            ev["body"] = json.dumps(body)
        r = self.api(ev, None)
        for c in r.get("cookies", []):
            if c.startswith("vsess="):
                self.cookies[who] = c.split(";")[0].split("=", 1)[1]
        raw = base64.b64decode(r["body"]) if r.get("isBase64Encoded") else r["body"].encode()
        return r["statusCode"], (json.loads(raw) if raw[:1] in (b"{", b"[") else raw), r

    def signup(self, who, invite=CODE):
        return self.call(who, "POST", "/api/register", {"username": who, "password": PW, **({"invite": invite} if invite is not None else {})})

    def play(self, who, source):
        assert self.call(who, "POST", "/api/enter", {})[0] == 200
        s, js, _ = self.call(who, "POST", "/api/submissions", {"label": "A", "lang": "python", "source": source, "client_id": str(uuid.uuid4())})
        assert s == 202, js
        return js["id"]

    def records(self, n=1):
        """What the SQS event source mapping hands the dispatcher: one record per received message."""
        out = []
        for _ in range(n):
            for m in self.queue.receive(1):
                out.append({"messageId": m["MessageId"], "receiptHandle": m["ReceiptHandle"], "body": m["Body"], "eventSourceARN": "arn:aws:sqs:ap-south-1:111111111111:verdict-jobs"})
        return out

    def verdict(self, who, sid):
        s, js, _ = self.call(who, "GET", f"/api/submissions/{sid}")
        return js

    def board(self):
        return self.call("anon", "GET", "/api/board")[1]["rows"]


@pytest.fixture
def aws(emulators, tmp_path):
    return Aws(emulators, tmp_path)


def test_the_complete_flow_through_the_entry_points_and_a_duplicate_delivery_scores_once(aws):
    s, contest, _ = aws.call("anon", "GET", "/api/contest")
    assert s == 200 and contest["invite_required"] is True and contest["demo"] is False
    assert aws.signup("ananya_x")[0] == 200
    sid = aws.play("ananya_x", "AC first word decides")
    assert aws.verdict("ananya_x", sid)["status"] != "DONE"                       # queued, not judged yet
    recs = aws.records()
    assert len(recs) == 1 and json.loads(recs[0]["body"]) == {"submission_id": sid}
    assert aws.disp({"Records": recs}, None) == {"batchItemFailures": []}          # the mapping would now delete the message
    v = aws.verdict("ananya_x", sid)
    assert v["status"] == "DONE" and v["verdict"] == "AC"
    row = aws.board()[0]
    assert (row["user"], row["solved"], row["penalty"]) == ("ananya_x", 1, 0)
    assert aws.lam.calls == [("verdict-judge", "RequestResponse")]
    # the SAME record delivered again (SQS is at-least-once), once, then four at the same instant: still ONE verdict and ONE score
    assert aws.disp({"Records": recs}, None) == {"batchItemFailures": []}
    out = []
    ts = [threading.Thread(target=lambda: out.append(aws.disp({"Records": recs}, None))) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert all(o == {"batchItemFailures": []} for o in out)
    assert len(aws.lam.calls) == 1                                                  # a finished submission is never judged again
    row = aws.board()[0]
    assert (row["solved"], row["penalty"]) == (1, 0)
    assert aws.verdict("ananya_x", sid)["verdict"] == "AC"


def test_a_wrong_answer_then_a_fix_scores_the_penalty_once_even_with_duplicate_deliveries(aws):
    aws.signup("bea_x")
    first = aws.play("bea_x", "WA first")
    r1 = aws.records(); aws.disp({"Records": r1}, None); aws.disp({"Records": r1}, None)
    assert aws.verdict("bea_x", first)["verdict"] == "WA" and aws.board() == [] or aws.board()[0]["solved"] == 0
    s, js, _ = aws.call("bea_x", "POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC fixed", "client_id": str(uuid.uuid4())})
    assert s == 202
    r2 = aws.records(); aws.disp({"Records": r2}, None); aws.disp({"Records": r2}, None)
    row = aws.board()[0]
    assert row["solved"] == 1 and row["penalty"] == 20 and row["problems"]["A"]["tries"] == 2        # one wrong try = 20 penalty, counted once


def test_invite_gate_signup_only_and_login_is_not_gated(aws):
    assert aws.signup("no_code", invite=None)[:2] == (403, {"error": "invite_required", "message": "Sign-up needs the invite code from the organizer."})
    assert aws.signup("no_code", invite="wrong")[0] == 403
    assert aws.signup("no_code", invite="")[0] == 403
    assert aws.call("no_code", "POST", "/api/login", {"username": "no_code", "password": PW})[0] == 401          # no account was created by the refusals
    assert aws.signup("with_code")[0] == 200
    aws.cookies.clear()
    assert aws.call("with_code", "POST", "/api/login", {"username": "with_code", "password": PW})[0] == 200      # sign-in needs no code
    assert aws.call("with_code", "GET", "/api/me")[1]["role"] == "contestant"                                   # and an invite never grants a role
    for _ in range(10):
        aws.signup("guess", invite="x")
    s, js, _ = aws.signup("guess", invite=CODE)
    assert s == 429 and js["error"] == "invite_locked"                                                           # guessing is throttled (per warm environment)


def test_open_signup_when_no_invite_is_configured(emulators, tmp_path):
    a = Aws(emulators, tmp_path, invite=False)
    assert a.call("anon", "GET", "/api/contest")[1]["invite_required"] is False
    assert a.signup("anyone", invite=None)[0] == 200


def test_an_infrastructure_failure_keeps_the_message_and_a_retry_succeeds_without_double_scoring(emulators, tmp_path):
    a = Aws(emulators, tmp_path, judge_client=FakeLambda(error=RuntimeError("TooManyRequestsException")))
    a.signup("retry_x"); sid = a.play("retry_x", "AC ok")
    recs = a.records()
    out = a.disp({"Records": recs}, None)
    assert out == {"batchItemFailures": [{"itemIdentifier": recs[0]["messageId"]}]}                           # reported, so SQS keeps the message
    assert a.verdict("retry_x", sid)["status"] != "DONE"                                                      # not an IE, not a verdict
    for bad in (FakeLambda(function_error="Unhandled"),):                                                      # environment crash / exit 86 / timeout
        a.disp.worker.backend = LambdaJudge("verdict-judge", client=bad)
        assert a.disp({"Records": recs}, None)["batchItemFailures"]
    a.disp.worker.backend = LambdaJudge("verdict-judge", client=FakeLambda())                                  # Lambda is healthy again: the redelivery
    assert a.disp({"Records": recs}, None) == {"batchItemFailures": []}
    assert a.verdict("retry_x", sid)["verdict"] == "AC" and a.board()[0]["solved"] == 1


def test_lambda_judge_maps_every_infrastructure_failure_to_a_retryable_error():
    ev = {"id": "x", "lang": "python", "source": "AC", "tests": [], "limits": {}, "float_tol": None}
    assert LambdaJudge("f", client=FakeLambda()).judge(ev)["verdict"] == "AC"
    for client in (FakeLambda(error=OSError("net")), FakeLambda(function_error="Unhandled"), FakeLambda(fn=lambda e: {"tainted": True, "verdict": "AC"}),
                   FakeLambda(fn=lambda e: {"no": "verdict"}), FakeLambda(fn=lambda e: [1])):
        with pytest.raises(JudgeInvocationError):
            LambdaJudge("f", client=client).judge(ev)


def test_dead_letter_record_finishes_the_submission_as_internal_error_without_a_score(aws):
    aws.signup("dlq_x"); sid = aws.play("dlq_x", "AC never judged")
    recs = aws.records()
    recs[0]["eventSourceARN"] = "arn:aws:sqs:ap-south-1:111111111111:verdict-jobs-dlq"
    assert aws.disp({"Records": recs}, None) == {"batchItemFailures": []}
    v = aws.verdict("dlq_x", sid)
    assert v["status"] == "DONE" and v["verdict"] == "IE" and (aws.board() == [] or aws.board()[0]["solved"] == 0)


def test_a_garbled_record_is_reported_not_swallowed_and_not_fatal(aws):
    out = aws.disp({"Records": [{"messageId": "m1", "body": "not json", "eventSourceARN": "arn:aws:sqs:x:1:verdict-jobs"}]}, None)
    assert out == {"batchItemFailures": [{"itemIdentifier": "m1"}]}


def test_the_sweeper_requeues_a_submission_whose_message_was_lost_and_at_most_once_a_minute(emulators, tmp_path):
    a = Aws(emulators, tmp_path)
    a.cfg.sweep_grace_s = 0.0
    api = build_api(a.cfg, a.store, a.queue, board_ttl_s=0.0)
    a.api = api
    a.signup("lost_x"); sid = a.play("lost_x", "AC message lost")
    for m in a.queue.receive(1):                                           # the message vanishes (simulated: received and deleted without judging)
        a.queue.delete(m)
    assert a.queue.depth() == {"visible": 0, "in_flight": 0}
    r = api.sweep.sweeper.run_once(now=time.time() + 5)                    # the API handler runs this itself, at most once per minute per environment
    assert r["requeued"] == 1
    again = a.records()
    assert json.loads(again[0]["body"])["submission_id"] == sid
    assert api.sweep.maybe() is None                                       # the handler already swept on its first request: nothing again within a minute
    api.sweep._next = 0.0
    assert api.sweep.maybe() is not None and api.sweep.maybe() is None     # a minute later it runs once, then waits again


def test_config_refuses_missing_or_unsafe_settings():
    with pytest.raises(RuntimeError, match="missing environment"):
        Config.from_env({})
    base = {"VERDICT_TABLE": "t", "VERDICT_QUEUE_URL": "u", "VERDICT_CONTEST": "c"}
    assert Config.from_env(base).tests_root == "/opt/verdict/tests"
    with pytest.raises(RuntimeError, match="loopback"):
        Config.from_env({**base, "VERDICT_DDB_ENDPOINT": "http://example.com:8000"})
    with pytest.raises(RuntimeError, match="64 hex"):
        Config.from_env({**base, "VERDICT_INVITE_SHA256": "abc"})


def test_bootstrap_script_seeds_a_local_table_and_an_organizer_can_sign_in(emulators, tmp_path):
    import subprocess, sys, os
    table = "boot" + uuid.uuid4().hex[:8]
    st.create_table(st.make_client(emulators["ddb"]), table)
    z = tmp_path / "layer.zip"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, os.path.join(root, "scripts", "pack_tests.py"), os.path.join(root, "examples", "problems"), str(z), "--allow-tracked"], check=True, capture_output=True)
    cmd = [sys.executable, os.path.join(root, "scripts", "bootstrap_contest.py"), "--endpoint", emulators["ddb"], "--table", table, "--contest", "boot", "--tests-zip", str(z), "--organizer", "olga_b"]
    r = subprocess.run(cmd, input=f"{PW}\n{PW}\n", capture_output=True, text=True, env={**os.environ, "PYTHONPATH": ""})
    assert r.returncode == 0 and "created: contest 'boot'" in r.stdout, (r.stdout, r.stderr)
    r2 = subprocess.run(cmd, input=f"{PW}\n{PW}\n", capture_output=True, text=True)
    assert "already existed (unchanged)" in r2.stdout and "already taken" in r2.stdout                      # idempotent, never overwrites an account
    store = st.Store(st.make_client(emulators["ddb"]), table)
    assert store.get_contest("boot")["min_interval_s"] == 10 and store.get_account("olga_b")["role"] == "organizer"
    bad = subprocess.run(cmd[:2] + ["--endpoint", "http://example.com:8000"] + cmd[4:], input="", capture_output=True, text=True)
    assert bad.returncode != 0 and "loopback" in bad.stderr
