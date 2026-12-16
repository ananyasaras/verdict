"""The exact bytes sent to the judge, and the size rules for them.

A 5 MB cap on test FILES says nothing about the size of the REQUEST: JSON escapes control characters to 6 bytes each (\\u0001), quotes and
backslashes to 2, newlines to 2, and the source code and envelope ride in the same request. So the limit is enforced on the real serialized
bytes, using the one serializer every backend uses.

Lambda: synchronous invoke request limit is "6 MB" where the docs say MB means 1,024 KB (https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html),
i.e. 6,291,456 bytes. We keep a 256 KiB margin because the page does not say exactly what the limit counts."""
import json

LAMBDA_SYNC_LIMIT = 6 * 1024 * 1024
MAX_REQUEST_BYTES = LAMBDA_SYNC_LIMIT - 256 * 1024
MAX_SOURCE_BYTES = 64 * 1024
WORST_JSON_EXPANSION = 6          # one control byte -> "\u00XX"
ENVELOPE_BYTES = 4096             # id, lang, limits, float_tol, keys, braces: generous


class RequestTooLarge(Exception):
    pass


def serialize_request(event: dict) -> bytes:
    return json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def check_request(event: dict, max_bytes: int = MAX_REQUEST_BYTES) -> bytes:
    payload = serialize_request(event)
    if len(payload) > max_bytes:
        raise RequestTooLarge(f"serialized request is {len(payload)} bytes, limit {max_bytes}")
    return payload


def tests_budget_ok(tests: list, max_bytes: int = MAX_REQUEST_BYTES) -> int:
    """Pack-time check: serialized size of the tests plus the WORST-CASE source (64 KB of control bytes) plus envelope must fit.
    Returns the worst-case request size. Raises RequestTooLarge otherwise."""
    shell = serialize_request({"id": "x" * 36, "lang": "python", "source": "", "tests": tests, "limits": {}, "float_tol": None})
    worst = len(shell) + MAX_SOURCE_BYTES * WORST_JSON_EXPANSION + ENVELOPE_BYTES
    if worst > max_bytes:
        raise RequestTooLarge(f"worst-case request {worst} bytes exceeds {max_bytes} (tests serialize to {len(shell)} bytes)")
    return worst
