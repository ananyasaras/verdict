"""AWS Lambda entry point for the sandboxed judge. Event = one submission (see verdict_judge.judge.judge)."""
import os

from verdict_judge.judge import judge
from verdict_judge.sandbox import set_non_dumpable, set_subreaper

EXIT_TAINTED = 86

# init phase: protect this process from same-uid children, and own any orphans so we can reap them
set_non_dumpable()
set_subreaper()


def handler(event, context):
    res = judge(event)
    if res.get("tainted"):
        # Environment can't be trusted any more. A crash is the only thing that makes Lambda discard the
        # execution environment (an ordinary exception does not), so die; the caller sees a failed invocation, retries on a fresh one.
        os._exit(EXIT_TAINTED)
    return res
