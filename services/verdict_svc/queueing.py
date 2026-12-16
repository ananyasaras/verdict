"""SQS wrapper. The queue is only a *trigger*: delivery is at-least-once, so nothing here is trusted for correctness."""
import json
from typing import Optional

import boto3


def make_client(endpoint_url: Optional[str], region="ap-south-1"):
    kw = {"aws_access_key_id": "local", "aws_secret_access_key": "local"} if endpoint_url else {}
    return boto3.client("sqs", endpoint_url=endpoint_url, region_name=region, **kw)


def create_queues(client, name: str, visibility_s: int, max_receives: int):
    """Main queue + dead-letter queue. After `max_receives` deliveries a message moves to the DLQ."""
    dlq = client.create_queue(QueueName=f"{name}-dlq")["QueueUrl"]
    dlq_arn = client.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    q = client.create_queue(QueueName=name, Attributes={
        "VisibilityTimeout": str(visibility_s),
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(max_receives)}),
    })["QueueUrl"]
    return q, dlq


class Queue:
    def __init__(self, client, url: str):
        self.c, self.url = client, url

    def send(self, submission_id: str) -> None:
        self.c.send_message(QueueUrl=self.url, MessageBody=json.dumps({"submission_id": submission_id}))

    def receive(self, wait_s: int = 1):
        r = self.c.receive_message(QueueUrl=self.url, MaxNumberOfMessages=1, WaitTimeSeconds=wait_s,
                                   AttributeNames=["ApproximateReceiveCount"])
        return r.get("Messages", [])

    def delete(self, msg) -> None:
        try:
            self.c.delete_message(QueueUrl=self.url, ReceiptHandle=msg["ReceiptHandle"])
        except Exception:
            pass  # stale handle after redelivery: harmless, the state machine decides outcomes, not the queue

    def depth(self) -> dict:
        a = self.c.get_queue_attributes(QueueUrl=self.url, AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
        return {"visible": int(a["ApproximateNumberOfMessages"]), "in_flight": int(a["ApproximateNumberOfMessagesNotVisible"])}
