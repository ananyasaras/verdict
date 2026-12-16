#!/usr/bin/env python3
"""Seed the contest (and optionally an organizer) into a Verdict table. NOT run against AWS yet: it makes AWS calls with YOUR credentials the moment you
run it without --endpoint, so it asks for typed confirmation first. Safe to run twice (the contest is created only if absent).

  # local check against DynamoDB Local (loopback only, dummy credentials):
  .venv/bin/python scripts/bootstrap_contest.py --endpoint http://127.0.0.1:8000 --table verdict --tests-zip build/sample-tests-layer.zip
  # AWS (after the owner approves deployment):  AWS_PROFILE=verdict .venv/bin/python scripts/bootstrap_contest.py --table verdict --tests-zip build/sample-tests-layer.zip --organizer olga
The organizer password is read with a hidden prompt, stored only as an argon2id hash. The bundle id comes from the SAME tests layer zip you deploy."""
import argparse
import getpass
import os
import re
import sys
import time
import zipfile

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "services")]
from verdict_svc import bootstrap, store as storemod   # noqa: E402


def bundle_of(zip_path: str) -> str:
    ids = sorted({m.group(1) for n in zipfile.ZipFile(zip_path).namelist() for m in [re.match(r"verdict/tests/([0-9a-f]{16})/MANIFEST\.json$", n)] if m})
    if len(ids) != 1:
        sys.exit(f"{zip_path} holds {len(ids)} bundles ({ids}); pass --bundle to choose the current one")
    return ids[0]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", default="verdict"); ap.add_argument("--region", default="ap-south-1"); ap.add_argument("--contest", default="club")
    ap.add_argument("--hours", type=float, default=3.0); ap.add_argument("--name", default="Verdict demo contest")
    ap.add_argument("--tests-zip", required=True); ap.add_argument("--bundle"); ap.add_argument("--organizer")
    ap.add_argument("--endpoint", help="LOCAL emulator only (loopback)"); ap.add_argument("--yes", action="store_true", help="skip the typed confirmation (local emulator only)")
    a = ap.parse_args(argv)
    bundle = a.bundle or bundle_of(a.tests_zip)
    if a.endpoint:
        if not a.endpoint.startswith(("http://127.0.0.1:", "http://localhost:")):
            sys.exit("--endpoint must be a loopback address")
    elif not a.yes:
        print(f"This will write to the REAL DynamoDB table '{a.table}' in {a.region} using your AWS credentials.")
        if input("Type 'seed' to continue: ").strip() != "seed":
            sys.exit("aborted")
    st = storemod.Store(storemod.make_client(a.endpoint, region=a.region), a.table)
    made = bootstrap.seed_contest(st, contest_id=a.contest, bundle=bundle, name=a.name, hours=a.hours, now=time.time())
    print(("created" if made else "already existed (unchanged)") + f": contest '{a.contest}', bundle {bundle}")
    if a.organizer:
        pw = getpass.getpass("Organizer password (hidden): ")
        if pw != getpass.getpass("Again: "):
            sys.exit("The passwords differ.")
        bad = bootstrap.create_organizer(st, a.contest, a.organizer, pw)
        print(bad or f"organizer '{a.organizer}' created")


if __name__ == "__main__":
    main()
