"""The built deployment packages, loaded in the matching Lambda runtime image (public.ecr.aws/lambda/python:3.12, the image the Lambda base is built
from) against the LOCAL emulators. Proves: the zips contain what they need (argon2 wheels for 3.12/x86_64, web files, tests layer), the entry points
import and run on Python 3.12, the real tests layer loads, and the whole API -> queue -> dispatcher path works there. It does not prove anything about real
Lambda (cold start, IAM, VPC, quotas). Needs Docker, the image, and `scripts/build_app_zips.sh` output; skips with a reason if they are missing."""
import json
import os
import shutil
import subprocess
import sys
import uuid
import zipfile

import pytest
from test_lambda_entry import CODE, INVITE_HASH
from verdict_svc import bootstrap, queueing, store as st

pytestmark = [pytest.mark.local_aws, pytest.mark.slow]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE = "public.ecr.aws/lambda/python:3.12"


def have_image():
    return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode == 0


def run_in_image(which, taskdir, layerdir, env, driver):
    cmd = ["docker", "run", "--rm", "--network", "host", "--entrypoint", "python", "-v", f"{taskdir}:/var/task:ro", "-v", f"{layerdir}:/opt:ro",
           "-v", f"{driver}:/driver.py:ro"] + [x for k, v in env.items() for x in ("-e", f"{k}={v}")] + [IMAGE, "/driver.py", which]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    assert r.returncode == 0 and line, (r.stdout[-1500:], r.stderr[-1500:])
    return json.loads(line[0][7:])


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if not have_image():
        pytest.skip(f"{IMAGE} not present locally")
    r = subprocess.run([os.path.join(ROOT, "scripts", "build_app_zips.sh")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-800:]
    d = tmp_path_factory.mktemp("lambda-pkg")
    for name in ("api", "dispatcher"):
        zipfile.ZipFile(os.path.join(ROOT, "build", f"{name}.zip")).extractall(d / name)
    zipfile.ZipFile(os.path.join(ROOT, "build", "sample-tests-layer.zip")).extractall(d / "layer")        # -> /opt/verdict/tests/<bundle>
    return d


def test_packages_load_in_the_lambda_python312_image_and_run_the_flow_against_local_emulators(emulators, built):
    ddb, sqs = st.make_client(emulators["ddb"]), queueing.make_client(emulators["sqs"])
    table = "img" + uuid.uuid4().hex[:8]
    st.create_table(ddb, table)
    store = st.Store(ddb, table)
    qurl, _dlq = queueing.create_queues(sqs, "imgq" + uuid.uuid4().hex[:8], 30, 5)
    queue = queueing.Queue(sqs, qurl)
    bundle = os.listdir(built / "layer" / "verdict" / "tests")[0]
    assert bootstrap.seed_contest(store, contest_id="club", bundle=bundle, hours=3)
    env = {"VERDICT_TABLE": table, "VERDICT_QUEUE_URL": qurl, "VERDICT_CONTEST": "club", "VERDICT_DDB_ENDPOINT": emulators["ddb"], "VERDICT_SQS_ENDPOINT": emulators["sqs"],
           "VERDICT_INVITE_SHA256": INVITE_HASH, "INVITE": CODE, "VERDICT_JUDGE_FUNCTION": "verdict-judge", "AWS_DEFAULT_REGION": "ap-south-1", "BUNDLE": bundle}
    api = run_in_image("api", built / "api", built / "layer", env, os.path.join(ROOT, "tests", "lambda_image_driver.py"))
    assert api["python"].startswith("3.12.") and api["argon2_hash_prefix"] == "$argon2id" and api["argon2_verify"] is True
    assert api["contest"] == [200, True] and api["index_status"] == 200 and api["csp"].startswith("default-src")
    assert api["bad_invite"] == 403 and api["register"] == 200 and api["cookie_flags"] == ["HttpOnly", "Secure", "SameSite=Strict"]
    assert api["enter"] == 200 and api["submit"] == 202
    msgs = queue.receive(1)
    assert len(msgs) == 1 and json.loads(msgs[0]["Body"]) == {"submission_id": api["submission_id"]}
    rec = {"messageId": "m1", "receiptHandle": "r", "body": msgs[0]["Body"], "eventSourceARN": "arn:aws:sqs:ap-south-1:1:verdict-jobs"}
    disp = run_in_image("dispatcher", built / "dispatcher", built / "layer", {**env, "RECORD": json.dumps(rec)}, os.path.join(ROOT, "tests", "lambda_image_driver.py"))
    assert disp["python"].startswith("3.12.") and disp["argon2_in_dispatcher"] is False        # the dispatcher zip really is lean
    assert disp["first"] == {"batchItemFailures": []} and disp["duplicate"] == {"batchItemFailures": []}
    meta = store.get_meta(api["submission_id"])
    assert meta["status"] == "DONE" and meta["verdict"] == "AC"
