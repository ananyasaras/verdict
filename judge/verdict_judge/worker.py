"""Warm-environment stand-in: reads one JSON submission per line on stdin, writes one JSON verdict per line.

If the environment is tainted the worker exits right after answering, so the (Lambda) environment is discarded.
"""
import json
import os
import sys

from .judge import judge
from .sandbox import set_non_dumpable, set_subreaper

EXIT_TAINTED = 86


def main() -> None:
    set_non_dumpable()
    set_subreaper()
    exit_on_taint = os.environ.get("VERDICT_EXIT_ON_TAINT", "1") != "0"
    for line in sys.stdin:
        if not line.strip():
            continue
        sub = json.loads(line)
        try:
            res = judge(sub)
        except Exception as e:  # never die silently on a bug: answer IE, and discard the environment
            res = {"verdict": "IE", "failed_test": None, "time_ms": 0, "mem_kb": 0,
                   "detail": f"internal error: {type(e).__name__}", "tainted": True}
        res["id"] = sub.get("id")
        sys.stdout.write(json.dumps(res) + "\n")
        sys.stdout.flush()
        if res.get("tainted") and exit_on_taint:
            os._exit(EXIT_TAINTED)


if __name__ == "__main__":
    main()
