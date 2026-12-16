"""AWS Lambda entry points: `api_handler` (Function URL -> App) and `dispatcher_handler` (SQS -> Worker -> judge Lambda).

They add NO logic of their own: the API is the same `App`, the dispatcher is the same `Worker` (claim, lease, conditional complete, duplicate-safe)
the local stack runs. What lives here is only wiring from environment variables, SQS event shapes, and one safety net (the sweeper).
STATUS: exercised locally through these functions (DynamoDB Local, ElasticMQ, a stand-in for the Lambda client, and inside the python3.12 Lambda
runtime image against the local emulators). NOT run on real AWS.

Environment (set by Terraform; the names are the contract):
  VERDICT_TABLE, VERDICT_QUEUE_URL, VERDICT_CONTEST           required
  VERDICT_INVITE_SHA256                                       API: sign-up needs the invite code whose SHA-256 this is (unset = open sign-up)
  VERDICT_JUDGE_FUNCTION                                      dispatcher: name of the judge Lambda
  VERDICT_TESTS_ROOT (default /opt/verdict/tests)             dispatcher: the tests layer
  VERDICT_LEASE_S (60), VERDICT_SWEEP_GRACE_S (60), VERDICT_SESSION_CACHE_S (5), VERDICT_DDB_ATTEMPTS (4)
  VERDICT_DDB_ENDPOINT, VERDICT_SQS_ENDPOINT                  LOCAL TESTING ONLY (loopback addresses only); unset on AWS
Logging: ids and outcomes only. Never source code, never test data."""
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger("verdict")
log.setLevel(logging.INFO)
SWEEP_EVERY_S = 60.0


@dataclass
class Config:
    table: str
    queue_url: str
    contest: str
    invite_sha256: Optional[str] = None
    judge_function: Optional[str] = None
    tests_root: str = "/opt/verdict/tests"
    lease_s: float = 60.0
    sweep_grace_s: float = 60.0
    session_cache_s: float = 5.0
    ddb_attempts: int = 4                                      # DynamoDB tries per call when throttled: gives up well inside the function timeout, then a 503 'busy'
    ddb_endpoint: Optional[str] = None
    sqs_endpoint: Optional[str] = None

    @classmethod
    def from_env(cls, env=None) -> "Config":
        e = os.environ if env is None else env
        missing = [k for k in ("VERDICT_TABLE", "VERDICT_QUEUE_URL", "VERDICT_CONTEST") if not e.get(k)]
        if missing:
            raise RuntimeError("missing environment: " + ", ".join(missing))
        c = cls(table=e["VERDICT_TABLE"], queue_url=e["VERDICT_QUEUE_URL"], contest=e["VERDICT_CONTEST"],
                invite_sha256=e.get("VERDICT_INVITE_SHA256") or None, judge_function=e.get("VERDICT_JUDGE_FUNCTION") or None,
                tests_root=e.get("VERDICT_TESTS_ROOT", "/opt/verdict/tests"), lease_s=float(e.get("VERDICT_LEASE_S", 60)),
                sweep_grace_s=float(e.get("VERDICT_SWEEP_GRACE_S", 60)), session_cache_s=float(e.get("VERDICT_SESSION_CACHE_S", 5)),
                ddb_attempts=int(e.get("VERDICT_DDB_ATTEMPTS", 4)), ddb_endpoint=e.get("VERDICT_DDB_ENDPOINT") or None, sqs_endpoint=e.get("VERDICT_SQS_ENDPOINT") or None)
        for url in (c.ddb_endpoint, c.sqs_endpoint):          # the endpoint overrides also switch to dummy credentials: never allow them to point off-machine
            if url and not url.startswith(("http://127.0.0.1:", "http://localhost:")):
                raise RuntimeError("VERDICT_*_ENDPOINT may only be a loopback address (local testing)")
        if c.invite_sha256 and (len(c.invite_sha256) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in c.invite_sha256)):
            raise RuntimeError("VERDICT_INVITE_SHA256 must be 64 hex characters")
        return c


class _AckedByLambda:
    """The SQS event source mapping deletes a message when the handler succeeds and keeps it when the handler reports it as failed, so the worker's
    own delete() must not run against SQS here. (Locally the Worker deletes its own message; the state machine is identical.)"""
    def delete(self, msg):
        pass


def _root():
    return os.environ.get("LAMBDA_TASK_ROOT") or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _first_dir(*cands):
    for c in cands:
        if os.path.isdir(c):
            return c
    raise RuntimeError("missing directory: " + " or ".join(cands))


class _Sweep:
    """Safety net without a scheduler (EventBridge Scheduler cost is unverified): any warm environment re-sends overdue submissions at most once a
    minute, from the API on any request and from the dispatcher on any batch. The sweeper's compare-and-swap makes overlapping sweeps harmless."""
    def __init__(self, store, queue, grace_s):
        from .sweeper import Sweeper
        self.sweeper, self._next, self._lock = Sweeper(store, queue, grace_s=grace_s), 0.0, threading.Lock()

    def maybe(self, now=None):
        t = time.monotonic()
        with self._lock:
            if t < self._next:
                return None
            self._next = t + SWEEP_EVERY_S
        try:
            r = self.sweeper.run_once(now)
            if r["requeued"]:
                log.info("sweeper re-queued %d submission(s)", r["requeued"])
            return r
        except Exception as e:                                   # a sweep problem must never break a request or a batch
            log.warning("sweep failed: %s: %s", type(e).__name__, e)
            return None


def _clients(cfg: Config):
    from . import queueing, store as st
    return st.Store(st.make_client(cfg.ddb_endpoint, max_attempts=cfg.ddb_attempts), cfg.table), queueing.Queue(queueing.make_client(cfg.sqs_endpoint), cfg.queue_url)


def build_api(cfg: Config, store=None, queue=None, clock=time.time, board_ttl_s=2.0):
    from .auth import Sessions
    from .http_api import App
    from .leaderboard import BoardCache
    from .lambda_api import make_handler
    if store is None:
        store, queue = _clients(cfg)
    root = _root()
    app = App(store, queue, BoardCache(store, cfg.contest, ttl_s=board_ttl_s, clock=time.monotonic, now=clock), Sessions(store, cache_s=cfg.session_cache_s),
              contest_id=cfg.contest, clock=clock, statements_dir=_first_dir(os.path.join(root, "statements"), os.path.join(root, "examples", "statements")),
              web_dir=_first_dir(os.path.join(root, "web")), dev=False, secure_cookie=True, config_ttl_s=5.0, reject_ttl_s=2.0, invite_sha256=cfg.invite_sha256)
    sweep = _Sweep(store, queue, cfg.sweep_grace_s)
    inner = make_handler(app)

    def handler(event, context=None):
        out = inner(event, context)
        sweep.maybe()                                            # after the response is built: a slow sweep cannot change the answer
        return out
    handler.app, handler.sweep = app, sweep
    return handler


def build_dispatcher(cfg: Config, store=None, queue=None, judge=None, problems=None, clock=time.time):
    from .backends import LambdaJudge
    from .problems import ProblemStore
    from .worker import Worker
    if store is None:
        store, queue = _clients(cfg)
    backend = judge or LambdaJudge(cfg.judge_function or _need("VERDICT_JUDGE_FUNCTION"))
    problems = problems or ProblemStore(cfg.tests_root)         # cold start fails fast if the tests layer is missing
    worker = Worker(store, _AckedByLambda(), backend, problems.load, lease_s=cfg.lease_s, name="aws", clock=clock)
    sweep = _Sweep(store, queue, cfg.sweep_grace_s)

    def handler(event, context=None):
        failures = []
        for rec in event.get("Records", []):
            mid = rec.get("messageId")
            try:
                if str(rec.get("eventSourceARN", "")).endswith("-dlq"):          # optional second mapping on the dead-letter queue
                    store.fail(json.loads(rec["body"])["submission_id"], "judging failed repeatedly (retries exhausted)", now=clock())
                    continue
                outcome = worker.process({"Body": rec["body"], "ReceiptHandle": rec.get("receiptHandle")})
                log.info("submission outcome: %s", outcome)
                if outcome in ("busy", "missing", "infra_error"):                # keep the message: SQS redelivers it after the visibility timeout
                    failures.append({"itemIdentifier": mid})
            except Exception as e:                                               # ANY surprise: report the record, never lose it silently
                log.warning("record failed: %s: %s", type(e).__name__, e)
                failures.append({"itemIdentifier": mid})
        sweep.maybe()
        return {"batchItemFailures": failures}
    handler.worker, handler.sweep = worker, sweep
    return handler


def _need(name):
    raise RuntimeError(f"missing environment: {name}")


_cache = {}
_lock = threading.Lock()


def _once(key, build):
    with _lock:
        if key not in _cache:
            _cache[key] = build(Config.from_env())
        return _cache[key]


def api_handler(event, context=None):
    return _once("api", build_api)(event, context)


def dispatcher_handler(event, context=None):
    return _once("dispatcher", build_dispatcher)(event, context)


def reset_for_tests():
    _cache.clear()
