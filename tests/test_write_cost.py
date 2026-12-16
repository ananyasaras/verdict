"""Where the write units of ONE typical submission go (2 KB Python source), by item kind, with the throttle simulator's cost rules (UNVERIFIED on AWS).
This is arithmetic on the real request bodies the code sends; it does not measure AWS."""
import json
import time

import pytest
from verdict_svc.devstack import Stack

pytestmark = pytest.mark.local_aws
SRC = "import sys\n" + "# padding to a realistic size\n" * 60 + "a, b = map(int, sys.stdin.read().split())\nprint(a + b)\n"


def test_cost_of_one_two_kb_submission_by_item(emulators):
    s = Stack(emulators["ddb"], emulators["sqs"], judge="fake", ttl_s=0.2, config_ttl_s=0.0, reject_ttl_s=0.0).start()
    try:
        assert 1800 < len(SRC.encode()) < 2300
        s.throttle.rate["w"] = 1e6; s.throttle.tokens["w"] = 1e6; s.throttle.depth = 1e6
        s.throttle.enabled = True
        from httplib import Client
        c = Client(s.url).login("alice")
        st, _, js, _ = c.req("POST", "/api/submissions", {"label": "A", "lang": "python", "source": SRC})
        assert st == 202
        t0 = time.time()
        while s.store.get_meta(js["id"], consistent=True)["status"] != "DONE" and time.time() - t0 < 20:
            time.sleep(0.1)
        rep = s.throttle.summary()
        by_item = rep["write_units_by_item_kind"]
        total = sum(v["units"] for v in by_item.values())
        out = {"source_bytes": len(SRC.encode()), "total_write_units": total, "by_item_kind": by_item, "by_tag": {k: v for k, v in rep["units_by_tag"].items() if k.startswith("w:")}}
        print(json.dumps(out, indent=1))
        json.dump(out, open("docs/measurements/write_cost_one_submission.json", "w"), indent=1)
        assert 10 <= total <= 40
    finally:
        s.close()
