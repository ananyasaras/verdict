"""MEASUREMENT, not a guarantee: how long after a contestant can SEE their AC verdict does it show on the public leaderboard?
Conditions (all LOCAL): one server process, DynamoDB Local, FakeJudge (judge time excluded), board cache TTL 5 s in the process, a steady
background viewer polling the board every 0.5 s (so cache refreshes happen on their own schedule and verdicts land at random phases),
no CDN, no browser cache (plain HTTP client), 30 trials with a fixed random seed. Results are printed and saved to build/freshness.json."""
import json
import os
import random
import statistics
import threading
import time

import pytest
from httplib import Client
from verdict_svc.devstack import Stack, at

pytestmark = [pytest.mark.local_aws, pytest.mark.slow]
TRIALS = 30


def test_measure_public_board_freshness(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=5.0).start()
    try:
        users = [f"m{i:02d}" for i in range(TRIALS)]
        for u in users:
            s.store.register("demo", u, u)
        stop, viewer_polls = threading.Event(), [0]

        def viewer():
            c = Client(s.url)
            while not stop.is_set():
                c.req("GET", "/api/board"); viewer_polls[0] += 1; time.sleep(0.5)
        threading.Thread(target=viewer, daemon=True).start()
        time.sleep(1.0)
        rng, deltas = random.Random(7), []
        for u in users:
            time.sleep(rng.uniform(0, 5.0))                             # random phase relative to the cache's refresh cycle
            c = Client(s.url).login(u)
            sid = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": "AC"})[2]["id"]
            while c.req("GET", f"/api/submissions/{sid}")[2]["status"] != "DONE":
                time.sleep(0.05)
            t0 = time.monotonic()                                       # the contestant can see AC from here on
            pub = Client(s.url)
            while True:
                rows = {r["user"]: r for r in pub.req("GET", "/api/board")[2]["rows"]}
                if rows[u]["solved"] == 1:
                    break
                time.sleep(0.05)
                assert time.monotonic() - t0 < 60, "board never showed the solve"
            deltas.append(time.monotonic() - t0)
        stop.set()
        d = sorted(deltas)
        stats = {"n": len(d), "min_s": round(d[0], 2), "median_s": round(statistics.median(d), 2), "p90_s": round(d[int(0.9 * len(d)) - 1], 2),
                 "max_s": round(d[-1], 2), "conditions": "LOCAL: 1 process, DynamoDB Local, FakeJudge, cache TTL 5 s, background viewer 0.5 s, no CDN, no browser cache",
                 "board_refreshes": s.cache.refreshes, "viewer_polls": viewer_polls[0]}
        os.makedirs("build", exist_ok=True)
        json.dump({**stats, "samples_s": [round(x, 2) for x in deltas]}, open("build/freshness.json", "w"), indent=1)
        print("\nMEASURED freshness (verdict visible -> on public board):", json.dumps(stats))
        assert 0 <= d[0] and d[-1] < 30            # sanity bound only; this is NOT a service-level promise
    finally:
        s.close()
