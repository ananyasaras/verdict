import subprocess
import time
import uuid

import pytest

DDB_IMAGE = "amazon/dynamodb-local:latest"
SQS_IMAGE = "softwaremill/elasticmq-native:latest"


def _host_port(cid: str, container_port: int) -> str:
    out = subprocess.check_output(["docker", "port", cid, str(container_port)], text=True).splitlines()[0]
    return out.rsplit(":", 1)[1]


@pytest.fixture(scope="session")
def emulators():
    """DynamoDB Local + ElasticMQ in Docker, bound to 127.0.0.1 only. LOCAL emulators: no AWS account, no credentials, no cost."""
    from verdict_svc import queueing, store
    ids = []
    try:
        ddb = subprocess.check_output(["docker", "run", "-d", "--rm", "-p", "127.0.0.1::8000", DDB_IMAGE,
                                       "-jar", "DynamoDBLocal.jar", "-inMemory", "-sharedDb"], text=True).strip()
        sqs = subprocess.check_output(["docker", "run", "-d", "--rm", "-p", "127.0.0.1::9324", SQS_IMAGE], text=True).strip()
        ids = [ddb, sqs]
        ddb_url, sqs_url = f"http://127.0.0.1:{_host_port(ddb, 8000)}", f"http://127.0.0.1:{_host_port(sqs, 9324)}"
        c, q = store.make_client(ddb_url), queueing.make_client(sqs_url)
        for _ in range(60):
            try:
                c.list_tables(); q.list_queues(); break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("emulators did not start")
        yield {"ddb": ddb_url, "sqs": sqs_url}
    finally:
        for cid in ids:
            subprocess.run(["docker", "rm", "-f", cid], capture_output=True)


class Env:
    def __init__(self, emulators, visibility_s, max_receives):
        from verdict_svc import queueing, store
        self.urls = emulators
        self.table = "t" + uuid.uuid4().hex[:10]
        self.ddb = store.make_client(emulators["ddb"])
        store.create_table(self.ddb, self.table)
        self.store = store.Store(self.ddb, self.table)
        self.sqs = queueing.make_client(emulators["sqs"])
        qname = "q" + uuid.uuid4().hex[:10]
        qurl, dlq_url = queueing.create_queues(self.sqs, qname, visibility_s, max_receives)
        self.queue, self.dlq = queueing.Queue(self.sqs, qurl), queueing.Queue(self.sqs, dlq_url)

    def scan(self, prefix: str):
        from verdict_svc.store import _unitem
        out, kw = [], {}
        while True:
            r = self.ddb.scan(TableName=self.table, **kw)
            out += [_unitem(i) for i in r["Items"]]
            if "LastEvaluatedKey" not in r:
                return [i for i in out if i["PK"].startswith(prefix)]
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def wait_idle(self, timeout=30):
        """Queue and DLQ-less: no visible and no in-flight messages for 2 consecutive polls."""
        end, calm = time.time() + timeout, 0
        while time.time() < end:
            d = self.queue.depth()
            calm = calm + 1 if d["visible"] == 0 and d["in_flight"] == 0 else 0
            if calm >= 2:
                return True
            time.sleep(0.5)
        return False


@pytest.fixture
def make_env(emulators):
    return lambda visibility_s=2, max_receives=5: Env(emulators, visibility_s, max_receives)
