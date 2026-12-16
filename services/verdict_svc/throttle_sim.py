"""LOCAL SIMULATION of DynamoDB provisioned throughput. Not AWS, not a measurement of AWS. Used only by the local rehearsal and its tests.

What it does: sits in the DynamoDB client's HTTP-send hook (botocore `before-send`), so every attempt, including botocore's own retries, passes
through it. Two token buckets, one for reads and one for writes, each refilling at `rcu` / `wcu` units per second and holding at most
`depth_s` seconds of capacity (default 1 s: that is the "no banked burst capacity" case; real DynamoDB can bank up to about 5 minutes of
unused capacity, which this deliberately does not).
  - A request is ADMITTED if its bucket balance is above zero, and is then charged; a charge may push the balance below zero (one request may
    overspend), after which everything is refused until the balance is positive again. Long-run average consumption therefore cannot exceed the rate.
  - A refused request gets HTTP 400 ProvisionedThroughputExceededException, the real error name, so botocore's real retry/backoff logic runs
    (DynamoDB default: up to 10 attempts, exponential delay with base 50 ms) and, if attempts run out, the caller sees a real ClientError.
Cost model (my recollection of the published rules; UNVERIFIED here): write = ceil(item KB) per item, x2 inside a transaction; update, delete and
condition checks are charged as a 1 KB item (an assumption); a transaction that fails its conditions is still charged in full (pessimistic;
whether AWS charges cancelled transactions is not verified). Reads are charged AFTER the call from the units the emulator reports (its read
accounting matched the rules in earlier measurements): 1 per 4 KB consistent, 0.5 eventual.
What it does NOT model: DynamoDB partition-level limits and hot keys, adaptive capacity, the banked burst, request-size effects on latency,
Lambda concurrency limits, SQS limits, network latency. Real DynamoDB would likely be less harsh in short spikes (burst bank) and differ at hot keys."""
import contextlib
import json
import math
import threading
import time
from collections import Counter, defaultdict

from botocore.awsrequest import AWSResponse

READ_OPS = {"GetItem", "Query", "Scan", "BatchGetItem"}
WRITE_OPS = {"PutItem", "UpdateItem", "DeleteItem", "TransactWriteItems", "BatchWriteItem"}


class _Raw:
    def __init__(self, body: bytes):
        self._b = body

    def stream(self, *a, **k):
        yield self._b

    def read(self, *a, **k):
        return self._b


def value_size(v) -> int:
    """Approximate DynamoDB size in bytes of one attribute value in DynamoDB-JSON ({"S": "..."} etc.)."""
    (t, x), = v.items()
    if t == "S":
        return len(x.encode("utf-8"))
    if t == "N":
        return len(x) // 2 + 1
    if t == "B":
        return len(x) * 3 // 4
    if t in ("BOOL", "NULL"):
        return 1
    if t == "M":
        return 3 + sum(len(k.encode("utf-8")) + value_size(e) + 1 for k, e in x.items())
    if t == "L":
        return 3 + sum(value_size(e) + 1 for e in x)
    return len(json.dumps(x))


def item_size(item: dict) -> int:
    return sum(len(k.encode("utf-8")) + value_size(v) for k, v in item.items())


def write_units(op: str, body: dict) -> float:
    kb = lambda n: max(1, math.ceil(n / 1024))
    if op == "PutItem":
        return kb(item_size(body["Item"]))
    if op in ("UpdateItem", "DeleteItem"):
        return 1
    if op == "TransactWriteItems":
        total = 0
        for t in body["TransactItems"]:
            if "Put" in t:
                total += kb(item_size(t["Put"]["Item"]))
            else:
                total += 1
        return 2 * total
    if op == "BatchWriteItem":
        return sum(kb(item_size(r["PutRequest"]["Item"])) if "PutRequest" in r else 1 for rs in body["RequestItems"].values() for r in rs)
    return 1


def write_breakdown(op: str, body: dict):
    """[(kind, units)] per written item, same rules as write_units, so a total can be explained item by item."""
    kb = lambda n: max(1, math.ceil(n / 1024))
    def kind(key):
        pk, sk = key.get("PK", {}).get("S", "?"), key.get("SK", {}).get("S", "?")
        sk = sk.split("#")[0]
        return f"{pk.split('#')[0]}/{'<time>' if sk[:1].isdigit() else sk}"          # PEND/USUB sort keys start with a timestamp: one kind, not thousands
    out = []
    if op == "PutItem":
        out.append((kind(body["Item"]) + " put", kb(item_size(body["Item"]))))
    elif op in ("UpdateItem", "DeleteItem"):
        out.append((kind(body["Key"]) + " " + op[:3].lower(), 1))
    elif op == "TransactWriteItems":
        for t in body["TransactItems"]:
            (name, v), = t.items()
            if name == "Put":
                out.append((kind(v["Item"]) + " txn-put", 2 * kb(item_size(v["Item"]))))
            else:
                out.append((kind(v["Key"]) + f" txn-{name.lower()}", 2))
    return out


class ThrottleModel:
    def __init__(self, client, rcu: float = 25, wcu: float = 25, depth_s: float = 1.0, clock=time.monotonic):
        self.rate, self.depth, self.clock = {"r": float(rcu), "w": float(wcu)}, depth_s, clock
        self.tokens = {k: v * depth_s for k, v in self.rate.items()}
        self.last = clock()
        self.enabled = False
        self.lock, self.tl = threading.Lock(), threading.local()
        self.t0 = clock()
        self.per_second = defaultdict(lambda: {"r": 0.0, "w": 0.0, "throttled": 0})
        self.throttled, self.admitted, self.units = Counter(), Counter(), Counter()
        self.by_item, self.item_calls = Counter(), Counter()
        self.attach(client)

    def attach(self, client):
        """Put another DynamoDB client behind the SAME bucket (all of a deployment's clients share one table's capacity)."""
        ev = client.meta.events
        ev.register("provide-client-params.dynamodb", self._params)
        ev.register("before-send.dynamodb", self._before_send)
        ev.register("after-call.dynamodb", self._after)

    @contextlib.contextmanager
    def bypass(self):
        """Calls made inside are neither limited nor charged: for the TEST HARNESS's own reads, which are not part of the system under test."""
        old = getattr(self.tl, "bypass", False)
        self.tl.bypass = True
        try:
            yield
        finally:
            self.tl.bypass = old

    @contextlib.contextmanager
    def tag(self, name):
        old = getattr(self.tl, "tag", None)
        self.tl.tag = name
        try:
            yield
        finally:
            self.tl.tag = old

    def _tag(self):
        return getattr(self.tl, "tag", "untagged")

    def _refill(self):
        now = self.clock()
        dt = now - self.last
        self.last = now
        for k in self.tokens:
            self.tokens[k] = min(self.rate[k] * self.depth, self.tokens[k] + self.rate[k] * dt)

    def _sec(self):
        return int(self.clock() - self.t0)

    def _params(self, params, model, **kw):
        if model.name in READ_OPS:
            params.setdefault("ReturnConsumedCapacity", "TOTAL")

    def _before_send(self, request, **kw):
        if not self.enabled or getattr(self.tl, "bypass", False):
            return None
        target = request.headers.get("X-Amz-Target")
        op = (target.decode() if isinstance(target, bytes) else target).split(".")[-1]
        body = json.loads(request.body) if op in WRITE_OPS else {}
        kind = "r" if op in READ_OPS else "w"
        with self.lock:
            self._refill()
            if self.tokens[kind] <= 0:
                self.throttled[(kind, self._tag())] += 1
                self.per_second[self._sec()]["throttled"] += 1
                payload = json.dumps({"__type": "com.amazonaws.dynamodb.v20120810#ProvisionedThroughputExceededException",
                                      "message": "SIMULATED LOCALLY: provisioned throughput exceeded"}).encode()
                return AWSResponse(request.url, 400, {"Content-Type": "application/x-amz-json-1.0", "x-amzn-RequestId": "sim"}, _Raw(payload))
            self.admitted[(kind, self._tag())] += 1
            if kind == "w":
                cost = write_units(op, body)
                self.tokens["w"] -= cost
                self.units[("w", self._tag())] += cost
                for k, u in write_breakdown(op, body):
                    self.by_item[k] += u; self.item_calls[k] += 1
                self.per_second[self._sec()]["w"] += cost
        return None

    def _after(self, parsed, model, **kw):
        if not self.enabled or getattr(self.tl, "bypass", False) or model.name not in READ_OPS:
            return
        cc = parsed.get("ConsumedCapacity")
        units = sum(x["CapacityUnits"] for x in cc) if isinstance(cc, list) else (cc or {}).get("CapacityUnits", 0.5)
        with self.lock:
            self.tokens["r"] -= units
            self.units[("r", self._tag())] += units
            self.per_second[self._sec()]["r"] += units

    def summary(self) -> dict:
        secs = sorted(self.per_second)
        active = [self.per_second[s] for s in secs]
        return {"seconds_observed": len(secs),
                "peak_write_units_in_a_second": round(max((a["w"] for a in active), default=0), 1),
                "peak_read_units_in_a_second": round(max((a["r"] for a in active), default=0), 1),
                "seconds_write_saturated": sum(1 for a in active if a["w"] >= 0.9 * self.rate["w"]),
                "seconds_read_saturated": sum(1 for a in active if a["r"] >= 0.9 * self.rate["r"]),
                "seconds_with_throttling": sum(1 for a in active if a["throttled"]),
                "throttled_attempts_write": sum(v for (k, _), v in self.throttled.items() if k == "w"),
                "throttled_attempts_read": sum(v for (k, _), v in self.throttled.items() if k == "r"),
                "write_units_by_item_kind": {k: {"units": v, "writes": self.item_calls[k]} for k, v in sorted(self.by_item.items(), key=lambda kv: -kv[1])},
                "units_by_tag": {f"{k}:{t}": round(v, 1) for (k, t), v in sorted(self.units.items())},
                "throttled_by_tag": {f"{k}:{t}": v for (k, t), v in sorted(self.throttled.items())}}
