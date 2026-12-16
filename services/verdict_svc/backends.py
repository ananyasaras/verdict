"""Judge backends. `judge(event) -> verdict dict`; raises JudgeInvocationError when the *infrastructure* failed
(Lambda invoke error, environment crash, tainted environment -> exit 86). That is different from a verdict like RE/TLE."""
import threading
import time


class JudgeInvocationError(Exception):
    pass


class FakeJudge:
    """Deterministic stand-in for tests: verdict = first word of the source (AC/WA/TLE/CE...). Special words:
    CRASH -> infrastructure error every time; FLAKY1 -> infrastructure error on the 1st call only (per submission id).
    Records every call so tests can assert how many times judging really happened."""

    def __init__(self, delay: float = 0.0, gate: threading.Event = None):
        self.delay, self.gate = delay, gate
        self.calls = []
        self._lock = threading.Lock()

    def judge(self, event: dict) -> dict:
        with self._lock:
            self.calls.append(event["id"])
            n = self.calls.count(event["id"])
        if self.gate is not None:
            self.gate.wait(30)
        if self.delay:
            time.sleep(self.delay)
        word = event["source"].split()[0]
        if word == "CRASH" or (word == "FLAKY1" and n == 1):
            raise JudgeInvocationError("simulated environment crash")
        verdict = "AC" if word == "FLAKY1" else word
        return {"verdict": verdict, "failed_test": None if verdict == "AC" else 1, "time_ms": 5, "mem_kb": 1000, "detail": "", "tainted": False}


class ContainerJudge:
    """Real judge in the locked-down local container. If the container dies (e.g. tainted -> exit 86) we drop it,
    raise JudgeInvocationError, and the next call gets a FRESH container: the local analogue of Lambda discarding an environment."""

    def __init__(self):
        from . import container
        self._container = container
        self._w = None

    def judge(self, event: dict) -> dict:
        if self._w is None:
            self._w = self._container.Worker()
        try:
            r = self._w.judge(event, timeout=120)
        except Exception as e:
            self._w = None
            raise JudgeInvocationError(str(e))
        if r is None or r.get("tainted"):
            self._w.close(); self._w = None
            raise JudgeInvocationError("judge environment died or was tainted")
        return r

    def close(self):
        if self._w:
            self._w.close(); self._w = None


class LambdaJudge:
    """Invokes the judge Lambda synchronously (the dispatcher's backend on AWS). Same contract as ContainerJudge: returns a verdict dict, raises
    JudgeInvocationError when the INFRASTRUCTURE failed (throttled, timed out, environment crashed or tainted -> exit 86, unreadable answer).
    botocore's own retries are OFF (max_attempts=1): a blind retry could judge twice; the queue's redelivery and the state machine handle retries.
    `client` is injectable so tests can stand in for Lambda; nothing here is run against real Lambda yet."""

    def __init__(self, function_name: str, client=None, read_timeout_s: int = 45):
        self.function_name = function_name
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("lambda", config=Config(read_timeout=read_timeout_s, connect_timeout=5, retries={"max_attempts": 1, "mode": "standard"}))
        self.client = client

    def judge(self, event: dict) -> dict:
        from . import wire
        payload = wire.serialize_request(event)
        try:
            r = self.client.invoke(FunctionName=self.function_name, InvocationType="RequestResponse", Payload=payload)
            raw = r["Payload"].read()
        except Exception as e:                                      # throttling, timeout, network, permission: never a verdict
            raise JudgeInvocationError(f"invoke failed: {type(e).__name__}: {e}")
        if r.get("FunctionError"):                                  # handler raised, timed out, or the environment died (exit 86 shows up here)
            raise JudgeInvocationError(f"judge function error ({r['FunctionError']}): {raw[:300].decode('utf-8', 'replace')}")
        try:
            verdict = __import__("json").loads(raw)
        except ValueError:
            raise JudgeInvocationError("judge returned something that is not JSON")
        if not isinstance(verdict, dict) or verdict.get("tainted") or "verdict" not in verdict:
            raise JudgeInvocationError("judge result missing or tainted")
        return verdict
