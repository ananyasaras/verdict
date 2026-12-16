"""The A+B flow through the AWS entry points with the REAL sandboxed judge (the local Docker judge stands in for the judge Lambda behind a
Lambda-client-shaped adapter). Local only; slow. Real WA -> fix -> AC, a duplicate delivery of each, and the score."""
import time
import uuid

import pytest
from test_lambda_entry import Aws, FakeLambda
from verdict_svc.backends import ContainerJudge

pytestmark = [pytest.mark.local_aws, pytest.mark.slow]


def test_aplusb_wrong_then_accepted_through_api_and_dispatcher_entry_points(emulators, tmp_path):
    judge = ContainerJudge()
    try:
        a = Aws(emulators, tmp_path, judge_client=FakeLambda(fn=judge.judge))
        assert a.signup("real_ab")[0] == 200
        wrong = a.play("real_ab", "a, b = map(int, input().split())\nprint(a + b + 1)\n")
        r1 = a.records()
        assert a.disp({"Records": r1}, None) == {"batchItemFailures": []}
        assert a.disp({"Records": r1}, None) == {"batchItemFailures": []}                      # duplicate delivery
        v = a.verdict("real_ab", wrong)
        assert (v["status"], v["verdict"]) == ("DONE", "WA")
        s, js, _ = a.call("real_ab", "POST", "/api/submissions", {"label": "A", "lang": "python", "client_id": str(uuid.uuid4()),
                                                                  "source": "a, b = map(int, input().split())\nprint(a + b)\n"})
        assert s == 202
        r2 = a.records()
        assert a.disp({"Records": r2}, None) == {"batchItemFailures": []}
        assert a.disp({"Records": r2}, None) == {"batchItemFailures": []}
        assert a.verdict("real_ab", js["id"])["verdict"] == "AC"
        row = a.board()[0]
        assert (row["user"], row["solved"], row["penalty"]) == ("real_ab", 1, 20)
        s, src, _ = a.call("real_ab", "GET", f"/api/submissions/{wrong}/source")
        assert s == 200 and "+ 1" in src["source"]                                             # the first attempt is still readable by its owner
        assert len(a.lam.calls) == 2                                                           # two submissions, two judgings, despite four deliveries
    finally:
        judge.close()
