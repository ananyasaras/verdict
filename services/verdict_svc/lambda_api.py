"""Adapter from a Lambda function URL event (payload format 2.0) to App.handle. NOT deployed and NOT run on Lambda: the event shape below is
from the documented format and checked only against hand-made events in tests/test_lambda_api.py. The App itself is the same code the local
server runs."""
import base64


def to_request(event: dict):
    http = event["requestContext"]["http"]
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    if event.get("cookies"):                                   # format 2.0 moves cookies out of headers
        headers["cookie"] = "; ".join(event["cookies"])
    body = event.get("body") or ""
    raw = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode("utf-8")
    return http["method"], event.get("rawPath", "/"), headers, raw


def to_response(status: int, headers: dict, body: bytes) -> dict:
    headers = dict(headers)
    cookies = [headers.pop("Set-Cookie")] if "Set-Cookie" in headers else []
    out = {"statusCode": status, "headers": headers, "body": base64.b64encode(body).decode(), "isBase64Encoded": True}
    if cookies:
        out["cookies"] = cookies
    return out


def make_handler(app):
    def handler(event, context=None):
        return to_response(*app.handle(*to_request(event)))
    return handler
