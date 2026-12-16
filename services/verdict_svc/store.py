"""DynamoDB single-table access. Correctness lives HERE, not in the queue: SQS may deliver a message twice, a worker may die
mid-judge or stall past its lease. Every state change is a conditional write, and the verdict + score change commit atomically.

Table `verdict` (PK S, SK S), provisioned, NO GSIs (the 25 RCU/25 WCU free allowance is shared by table + indexes):
  SUB#<id> / META   small, hot: status PENDING|RUNNING|DONE, lease, attempt, verdict fields, contest/user/problem, timestamps
  SUB#<id> / SRC    source code (up to 64 KB), written once. Kept out of META because an update is billed on item size:
                    a 10 KB source inside META would make every status update cost 10 WCU instead of 1.
  PEND / <submitted_at:012d>#<id>          "unfinished" marker. Exists exactly while the submission is not DONE (written with META+SRC,
                    deleted in the same transaction that records the verdict). The sweeper Queries it by time: a hand-made sparse index
                    with strongly consistent reads and no second capacity pool (a GSI would share the 25/25 and double write costs).
  STAND#<contest> / U#<user>   ONE row per user: ledger {problem: {sub_id: {ts, cls}}} + `ver` for optimistic locking. Derived numbers are
                    computed on read. One row per user (not per user+problem) so the leaderboard reads about 1 item per user, not 10.
  CONTEST#<id> / META          name, start, end, freeze_min, problems [{label, problem}], bundle (current test bundle), unfrozen_at
  CONTEST#<id> / USER#<user>   participant (display name)
  CONTEST#<id> / ORG#<user>    organizer (never on the board)
  USUB#<contest>#<user> / <submitted_at:012d>#<id>   the user's own submission list (+1 WCU per submission)
"""
import time
from decimal import Decimal
from typing import Optional, Tuple

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from .scoring import derive, verdict_class

_ser, _de = TypeSerializer(), TypeDeserializer()
MAX_SOURCE_BYTES = 64 * 1024


def _py(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, dict):
        return {k: _py(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_py(x) for x in v]
    return v


def _item(d: dict) -> dict:
    return {k: _ser.serialize(v) for k, v in d.items()}


def _unitem(d: Optional[dict]) -> Optional[dict]:
    return None if not d else _py({k: _de.deserialize(v) for k, v in d.items()})


def _vals(d: dict) -> dict:
    return {k: _ser.serialize(v) for k, v in d.items()}


def make_client(endpoint_url: Optional[str], region="ap-south-1"):
    # Local emulators ignore credentials; these dummy strings are not real and never leave this process.
    kw = {"aws_access_key_id": "local", "aws_secret_access_key": "local"} if endpoint_url else {}
    return boto3.client("dynamodb", endpoint_url=endpoint_url, region_name=region, **kw)


def create_table(client, name: str) -> None:
    client.create_table(
        TableName=name,
        AttributeDefinitions=[{"AttributeName": "PK", "AttributeType": "S"}, {"AttributeName": "SK", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        BillingMode="PROVISIONED",
        ProvisionedThroughput={"ReadCapacityUnits": 25, "WriteCapacityUnits": 25},  # whole free allowance; no GSIs
    )


PEND_PK = "PEND"


def marker_key(submitted_at: int, sid: str) -> dict:
    return {"PK": PEND_PK, "SK": f"{int(submitted_at):012d}#{sid}"}


def _cancel_codes(e: ClientError) -> list:
    return [r.get("Code") for r in e.response.get("CancellationReasons", [])]


class Store:
    def __init__(self, client, table: str):
        self.c, self.t = client, table

    # ---- reads -------------------------------------------------------------------------------------------------------
    def get_meta(self, sid: str) -> Optional[dict]:
        r = self.c.get_item(TableName=self.t, Key=_item({"PK": f"SUB#{sid}", "SK": "META"}), ConsistentRead=True)
        return _unitem(r.get("Item"))

    def get_source(self, sid: str) -> Optional[str]:
        r = self.c.get_item(TableName=self.t, Key=_item({"PK": f"SUB#{sid}", "SK": "SRC"}), ConsistentRead=True)
        it = _unitem(r.get("Item"))
        return it["source"] if it else None

    def get_user_row(self, contest: str, user: str) -> Optional[dict]:
        r = self.c.get_item(TableName=self.t, Key=_item({"PK": f"STAND#{contest}", "SK": f"U#{user}"}), ConsistentRead=True)
        return _unitem(r.get("Item"))

    def get_standing(self, contest: str, user: str, problem: str) -> Optional[dict]:
        """Per-problem view of the user's row: {"ledger", "solved", "penalty", "wrong", "ver"}; ver is the ROW version (count of score changes for this user)."""
        row = self.get_user_row(contest, user)
        if not row or problem not in row["ledger"]:
            return None
        led = row["ledger"][problem]
        return {"ledger": led, **derive(led, int(row["contest_start"])), "ver": row["ver"]}

    def all_user_rows(self, contest: str, consistent: bool = False):
        """Every user's row for the leaderboard: (rows, consumed_RCU). Eventually consistent by default (half the cost)."""
        rows, rcu, kw = [], 0.0, {}
        while True:
            r = self.c.query(TableName=self.t, KeyConditionExpression="PK = :p", ConsistentRead=consistent,
                             ExpressionAttributeValues=_vals({":p": f"STAND#{contest}"}), ReturnConsumedCapacity="TOTAL", **kw)
            rows += [_unitem(i) for i in r["Items"]]
            rcu += r.get("ConsumedCapacity", {}).get("CapacityUnits", 0.0)
            if "LastEvaluatedKey" not in r:
                return rows, rcu
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def list_user_submissions(self, contest: str, user: str, limit: int = 20) -> list:
        """Newest first. Strongly consistent so a contestant sees the submission they just made."""
        r = self.c.query(TableName=self.t, KeyConditionExpression="PK = :p", ConsistentRead=True, ScanIndexForward=False, Limit=limit,
                         ExpressionAttributeValues=_vals({":p": f"USUB#{contest}#{user}"}))
        ids = [_unitem(i)["id"] for i in r["Items"]]
        if not ids:
            return []
        keys = [_item({"PK": f"SUB#{i}", "SK": "META"}) for i in ids]
        got = self.c.batch_get_item(RequestItems={self.t: {"Keys": keys, "ConsistentRead": True}})["Responses"][self.t]
        by_id = {m["id"]: m for m in map(_unitem, got)}
        return [by_id[i] for i in ids if i in by_id]

    def add_organizer(self, cid: str, user: str, name: str) -> None:
        self.c.put_item(TableName=self.t, Item=_item({"PK": f"CONTEST#{cid}", "SK": f"ORG#{user}", "user": user, "name": name}))

    def list_organizers(self, cid: str) -> list:
        r = self.c.query(TableName=self.t, KeyConditionExpression="PK = :p AND begins_with(SK, :u)", ConsistentRead=True,
                         ExpressionAttributeValues=_vals({":p": f"CONTEST#{cid}", ":u": "ORG#"}))
        return [_unitem(i) for i in r["Items"]]

    def get_organizer(self, cid: str, user: str) -> Optional[dict]:
        r = self.c.get_item(TableName=self.t, Key=_item({"PK": f"CONTEST#{cid}", "SK": f"ORG#{user}"}), ConsistentRead=True)
        return _unitem(r.get("Item"))

    # ---- contests and participants -------------------------------------------------------------------------------------
    def create_contest(self, c: dict) -> bool:
        try:
            self.c.put_item(TableName=self.t, Item=_item({**c, "PK": f"CONTEST#{c['id']}", "SK": "META"}), ConditionExpression="attribute_not_exists(PK)")
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def get_contest(self, cid: str) -> Optional[dict]:
        r = self.c.get_item(TableName=self.t, Key=_item({"PK": f"CONTEST#{cid}", "SK": "META"}), ConsistentRead=True)
        return _unitem(r.get("Item"))

    def _update_contest(self, cid: str, expr: str, vals: dict) -> None:
        self.c.update_item(TableName=self.t, Key=_item({"PK": f"CONTEST#{cid}", "SK": "META"}), UpdateExpression=expr,
                           ConditionExpression="attribute_exists(PK)", ExpressionAttributeValues=_vals(vals))

    def set_bundle(self, cid: str, bundle: str) -> None:
        """Operator action: new submissions are pinned to this bundle from now on. Existing submissions keep theirs."""
        self._update_contest(cid, "SET bundle = :b", {":b": bundle})

    def unfreeze(self, cid: str, now: Optional[float] = None) -> None:
        self._update_contest(cid, "SET unfrozen_at = :t", {":t": int(time.time() if now is None else now)})

    def register(self, cid: str, user: str, name: str) -> bool:
        try:
            self.c.put_item(TableName=self.t, Item=_item({"PK": f"CONTEST#{cid}", "SK": f"USER#{user}", "user": user, "name": name}),
                            ConditionExpression="attribute_not_exists(PK)")
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def get_participant(self, cid: str, user: str) -> Optional[dict]:
        r = self.c.get_item(TableName=self.t, Key=_item({"PK": f"CONTEST#{cid}", "SK": f"USER#{user}"}), ConsistentRead=True)
        return _unitem(r.get("Item"))

    def list_participants(self, cid: str):
        out, rcu, kw = [], 0.0, {}
        while True:
            r = self.c.query(TableName=self.t, KeyConditionExpression="PK = :p AND begins_with(SK, :u)", ConsistentRead=False,
                             ExpressionAttributeValues=_vals({":p": f"CONTEST#{cid}", ":u": "USER#"}), ReturnConsumedCapacity="TOTAL", **kw)
            out += [_unitem(i) for i in r["Items"]]
            rcu += r.get("ConsumedCapacity", {}).get("CapacityUnits", 0.0)
            if "LastEvaluatedKey" not in r:
                return out, rcu
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    # ---- submit ------------------------------------------------------------------------------------------------------
    def create_submission(self, meta: dict, source: str) -> bool:
        """Atomically write META(PENDING)+SRC. False if the id already exists (client retry): idempotent."""
        sid = meta["id"]
        m = {**meta, "PK": f"SUB#{sid}", "SK": "META", "status": "PENDING", "attempt": 0}
        s = {"PK": f"SUB#{sid}", "SK": "SRC", "source": source}
        mk = {**marker_key(meta["submitted_at"], sid), "id": sid, "submitted_at": int(meta["submitted_at"]), "requeued_at": 0, "n": 0}
        usub = {"PK": f"USUB#{meta['contest']}#{meta['user']}", "SK": f"{int(meta['submitted_at']):012d}#{sid}", "id": sid}
        try:
            self.c.transact_write_items(TransactItems=[
                {"Put": {"TableName": self.t, "Item": _item(m), "ConditionExpression": "attribute_not_exists(PK)"}},
                {"Put": {"TableName": self.t, "Item": _item(s), "ConditionExpression": "attribute_not_exists(PK)"}},
                {"Put": {"TableName": self.t, "Item": _item(mk)}},
                {"Put": {"TableName": self.t, "Item": _item(usub)}},       # per-user list, so "my submissions" needs no GSI and no scan
            ])
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "TransactionCanceledException" and "ConditionalCheckFailed" in _cancel_codes(e):
                return False
            raise

    # ---- state machine -----------------------------------------------------------------------------------------------
    def claim(self, sid: str, token: str, lease_s: float, now: Optional[float] = None) -> Tuple[str, Optional[dict]]:
        """PENDING -> RUNNING, or take over a RUNNING one whose lease expired (its worker died or stalled).
        Returns ('claimed', meta) | ('done', meta) | ('busy', meta) | ('missing', None)."""
        now = time.time() if now is None else now
        try:
            r = self.c.update_item(
                TableName=self.t, Key=_item({"PK": f"SUB#{sid}", "SK": "META"}),
                UpdateExpression="SET #s=:run, lease_token=:tok, lease_until=:lu, started_at=:now ADD attempt :one",
                ConditionExpression="attribute_exists(PK) AND (#s=:pend OR (#s=:run AND lease_until < :now))",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues=_vals({":run": "RUNNING", ":pend": "PENDING", ":tok": token,
                                                 ":lu": int(now + lease_s), ":now": int(now), ":one": 1}),
                ReturnValues="ALL_NEW")
            return "claimed", _unitem(r["Attributes"])
        except ClientError as e:
            if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
        meta = self.get_meta(sid)
        if meta is None:
            return "missing", None
        return ("done" if meta["status"] == "DONE" else "busy"), meta

    def release(self, sid: str, token: str) -> bool:
        """Worker hit a handled infrastructure error: put it back to PENDING so a retry needn't wait for lease expiry."""
        try:
            self.c.update_item(
                TableName=self.t, Key=_item({"PK": f"SUB#{sid}", "SK": "META"}),
                UpdateExpression="SET #s=:pend REMOVE lease_token, lease_until",
                ConditionExpression="#s=:run AND lease_token=:tok",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues=_vals({":pend": "PENDING", ":run": "RUNNING", ":tok": token}))
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def complete(self, sid: str, token: str, verdict: dict, now: Optional[float] = None, max_tries: int = 20) -> str:
        """RUNNING(token) -> DONE with the verdict AND the score change, in ONE transaction.
        Returns 'applied' | 'lost' (someone else finished it, or our lease was taken over)."""
        now = int(time.time() if now is None else now)
        for _ in range(max_tries):
            meta = self.get_meta(sid)
            if meta is None or meta["status"] != "RUNNING" or meta.get("lease_token") != token:
                return "lost"
            cls = verdict_class(verdict["verdict"])
            done = {"Update": {
                "TableName": self.t, "Key": _item({"PK": f"SUB#{sid}", "SK": "META"}),
                "UpdateExpression": "SET #s=:done, verdict=:v, failed_test=:ft, time_ms=:tm, mem_kb=:mk, detail=:dt, judged_at=:now REMOVE lease_token, lease_until",
                "ConditionExpression": "#s=:run AND lease_token=:tok",
                "ExpressionAttributeNames": {"#s": "status"},
                "ExpressionAttributeValues": _vals({":done": "DONE", ":run": "RUNNING", ":tok": token, ":v": verdict["verdict"],
                                                    ":ft": verdict.get("failed_test") or 0, ":tm": int(verdict.get("time_ms", 0)),
                                                    ":mk": int(verdict.get("mem_kb", 0)), ":dt": str(verdict.get("detail", ""))[:500], ":now": now})}}
            items = [done, {"Delete": {"TableName": self.t, "Key": _item(marker_key(meta["submitted_at"], sid))}}]
            if cls is not None:
                cur = self.get_user_row(meta["contest"], meta["user"])
                ledger = {p: dict(v) for p, v in (cur["ledger"] if cur else {}).items()}
                ledger.setdefault(meta["problem"], {})[sid] = {"ts": int(meta["submitted_at"]), "cls": cls}   # keyed by id: re-applying is a no-op
                row = {"PK": f"STAND#{meta['contest']}", "SK": f"U#{meta['user']}", "contest": meta["contest"], "user": meta["user"],
                       "contest_start": int(meta["contest_start"]), "ledger": ledger, "ver": (cur["ver"] + 1) if cur else 1}
                cond = "attribute_not_exists(PK)" if cur is None else "ver = :ev"
                put = {"TableName": self.t, "Item": _item(row), "ConditionExpression": cond}
                if cur is not None:
                    put["ExpressionAttributeValues"] = _vals({":ev": cur["ver"]})
                items.append({"Put": put})
            try:
                self.c.transact_write_items(TransactItems=items)
                return "applied"
            except ClientError as e:
                if e.response["Error"]["Code"] != "TransactionCanceledException":
                    raise
                codes = _cancel_codes(e)
                if codes and codes[0] == "ConditionalCheckFailed":
                    return "lost"          # the submission is no longer ours to finish
                # else: another verdict for the same (user, problem) updated the ledger first -> re-read, recompute, retry
        raise RuntimeError("standings update kept conflicting")

    def fail(self, sid: str, reason: str, now: Optional[float] = None) -> bool:
        """Retries exhausted (dead-letter queue): finish with IE so the user isn't left waiting. No score change."""
        now = int(time.time() if now is None else now)
        meta = self.get_meta(sid)
        if meta is None or meta["status"] == "DONE":
            return False
        try:
            self.c.transact_write_items(TransactItems=[
                {"Update": {
                    "TableName": self.t, "Key": _item({"PK": f"SUB#{sid}", "SK": "META"}),
                    "UpdateExpression": "SET #s=:done, verdict=:ie, detail=:dt, judged_at=:now REMOVE lease_token, lease_until",
                    "ConditionExpression": "attribute_exists(PK) AND #s <> :done",
                    "ExpressionAttributeNames": {"#s": "status"},
                    "ExpressionAttributeValues": _vals({":done": "DONE", ":ie": "IE", ":dt": reason[:500], ":now": now})}},
                {"Delete": {"TableName": self.t, "Key": _item(marker_key(meta["submitted_at"], sid))}},
            ])
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "TransactionCanceledException" and "ConditionalCheckFailed" in _cancel_codes(e):
                return False
            raise

    # ---- sweeper support ---------------------------------------------------------------------------------------------
    def overdue_markers(self, cutoff: int, max_items: int = 500):
        """Markers of unfinished submissions submitted at or before `cutoff`, oldest first. Returns (markers, consumed_RCU, truncated).
        Strongly consistent Query on ONE partition: cost = ceil(bytes read / 4 KB), about 1 RCU when nothing is overdue."""
        out, rcu, kw = [], 0.0, {}
        while True:
            r = self.c.query(TableName=self.t, KeyConditionExpression="PK = :p AND SK < :c", ConsistentRead=True,
                             ExpressionAttributeValues=_vals({":p": PEND_PK, ":c": f"{int(cutoff) + 1:012d}"}),
                             ReturnConsumedCapacity="TOTAL", Limit=max(1, max_items - len(out)), **kw)
            out += [_unitem(i) for i in r["Items"]]
            rcu += r.get("ConsumedCapacity", {}).get("CapacityUnits", 0.0)
            if "LastEvaluatedKey" not in r:
                return out, rcu, False
            if len(out) >= max_items:
                return out, rcu, True
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def mark_requeued(self, marker: dict, now: float) -> bool:
        """Compare-and-swap on the marker's retry counter. Of two sweepers racing on the same marker exactly one wins and
        sends the message. Also fails (False) if the verdict was recorded meanwhile, because that deleted the marker."""
        try:
            self.c.update_item(
                TableName=self.t, Key=_item({"PK": marker["PK"], "SK": marker["SK"]}),
                UpdateExpression="SET n = :n1, requeued_at = :now",
                ConditionExpression="attribute_exists(PK) AND n = :n",
                ExpressionAttributeValues=_vals({":n": marker["n"], ":n1": marker["n"] + 1, ":now": int(now)}))
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise
