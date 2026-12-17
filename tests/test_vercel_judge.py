"""VercelSandboxJudge with a stand-in for the sandbox service (the real service was exercised separately; see docs/vercel/)."""
import json
import types

import pytest

from verdict_svc.backends import JudgeInvocationError, VercelSandboxJudge

EVENT = {"id": "s1", "lang": "python", "source": "print(1)", "tests": [{"input": "", "expected": "1\n"}], "limits": {}, "float_tol": None}


class FakeSandbox:
    def __init__(self, out=b"", code=0, boom=None):
        self.out, self.code, self.boom, self.calls, self.closed = out, code, boom, [], False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.closed = True

    def run_command(self, cmd, args=None, **kw):
        self.calls.append((cmd, args, kw))
        if self.boom:
            raise self.boom
        return types.SimpleNamespace(stdout=self.out, returncode=self.code)


def judge_with(sb):
    return VercelSandboxJudge("snap_x", create=lambda: sb).judge(EVENT)


def test_returns_the_last_json_line_and_always_cleans_up():
    sb = FakeSandbox(out=b'noise\n' + json.dumps({"verdict": "AC", "tainted": False}).encode() + b"\n")
    assert judge_with(sb)["verdict"] == "AC" and sb.closed
    assert json.loads(sb.calls[0][2]["input"])["id"] == "s1"                    # the request goes in by stdin, never on a command line
    assert "sudo -u judge" in sb.calls[1][1][1]                                  # the contestant's code never runs as the admin user


@pytest.mark.parametrize("sb", [FakeSandbox(out=b""), FakeSandbox(out=b"not json"), FakeSandbox(out=b'{"verdict":"AC","tainted":true}'),
                                FakeSandbox(out=b'{"verdict":"AC","tainted":false}', code=86), FakeSandbox(boom=RuntimeError("402 over quota"))])
def test_infrastructure_trouble_is_never_a_verdict(sb):
    with pytest.raises(JudgeInvocationError):
        judge_with(sb)
    assert sb.closed
