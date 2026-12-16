"""Run a worker as a real OS process (so tests can kill -9 it mid-judge). Config comes from argv; local emulators only."""
import argparse
import json
import sys
import time

from . import queueing, store as st
from .backends import ContainerJudge, FakeJudge
from .worker import Worker


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ddb"); ap.add_argument("--sqs"); ap.add_argument("--table"); ap.add_argument("--queue-url")
    ap.add_argument("--problems", help="path to JSON {problem_id: {tests: [...]}}")
    ap.add_argument("--backend", default="fake:delay=0")
    ap.add_argument("--lease", type=float, default=60.0)
    ap.add_argument("--name", default="proc")
    ap.add_argument("--idle-exit", type=float, default=0, help="exit after this many idle seconds (0 = run until killed)")
    a = ap.parse_args()
    store = st.Store(st.make_client(a.ddb), a.table)
    queue = queueing.Queue(queueing.make_client(a.sqs), a.queue_url)
    problems = json.load(open(a.problems))
    if a.backend.startswith("fake"):
        delay = float(a.backend.split("delay=")[1]) if "delay=" in a.backend else 0.0
        backend = FakeJudge(delay=delay)
    else:
        backend = ContainerJudge()
    w = Worker(store, queue, backend, lambda p, b=None: problems[p], lease_s=a.lease, name=a.name)
    idle_since = time.time()
    print(f"[{a.name}] started", flush=True)
    while True:
        if w.run_once(wait_s=1):
            idle_since = time.time()
        elif a.idle_exit and time.time() - idle_since > a.idle_exit:
            print(f"[{a.name}] idle, exiting stats={w.stats}", flush=True)
            return


if __name__ == "__main__":
    main()
