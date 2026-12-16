"""60-person contest rehearsal, LOCAL. Run configurations are chosen with VERDICT_REH (comma list of names below); results are merged into
VERDICT_REH_OUT (default docs/measurements/rehearsal_local.json). Slow: several minutes per configuration."""
import json
import os

import pytest
from rehearsal import Rehearsal

pytestmark = [pytest.mark.docker, pytest.mark.local_aws, pytest.mark.slow]

CONFIGS = {
    "control_no_throttle": dict(throttle=False),
    # R1: the design as it stands: API and workers both use botocore's DynamoDB default (10 attempts), workers give the message back on failure
    "r1_as_designed": dict(throttle=True),
    # R2: only the API fails fast (3 attempts, about 0.15 s of SDK backoff) so a refused click returns "busy" quickly instead of competing for the bucket
    "r2_api_fails_fast": dict(throttle=True, api_attempts=3),
    # (R3 and R4 changed the WORKER to retry throttled calls itself; that patch was tried, did not pay for itself and is kept only as
    #  docs/experiments/worker_throttle_retry.patch. Their results are in docs/measurements/ and described in docs/REHEARSAL.md.)
    "r1_as_designed_seed8": dict(throttle=True, seed=8),
    "r1_lost_fix": dict(throttle=True),            # batch 3: the loss now happens at each planned student's first ACCEPTED answer
}
OUT = os.environ.get("VERDICT_REH_OUT", "docs/measurements/rehearsal_local.json")
N = int(os.environ.get("VERDICT_REH_CONTESTANTS", "60"))
WANTED = [x for x in os.environ.get("VERDICT_REH", "").split(",") if x] or ["__not_requested__"]   # opt-in: a configuration takes ~10 minutes


@pytest.mark.parametrize("name", WANTED)
def test_rehearsal(emulators, name):
    if name == "__not_requested__":
        pytest.skip("set VERDICT_REH=control_no_throttle,r1_as_designed,... to run the 60-person rehearsal (about 10 minutes per configuration)")
    r = Rehearsal(emulators, contestants=N, label=name, **CONFIGS[name])
    try:
        res = r.run()
    finally:
        r.close()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    data = json.load(open(OUT)) if os.path.exists(OUT) else {}
    slim = {k: v for k, v in res.items() if k != "records"}
    data[name] = {**slim, "contestants": N}
    json.dump(data, open(OUT, "w"), indent=1, default=str)
    inv = res["invariants"]
    assert inv["ok"], {k: v for k, v in inv.items() if k not in ("slots_left",)}
