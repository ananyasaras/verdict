#!/usr/bin/env python3
"""Create an ORGANIZER account on your LOCAL stack. Sign-up on the website can only ever create contestants; this is the separate way.
Run it while scripts/dev_up.sh is running (it finds the local database through ~/.verdict-local/<mode>/endpoints.json).
The password is read with a hidden prompt (never on the command line, never printed, never stored except as an argon2id hash).

  .venv/bin/python scripts/create_organizer.py olga2            # normal mode
  .venv/bin/python scripts/create_organizer.py olga2 --mode demo
"""
import argparse
import getpass
import json
import os
import sys
import time

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "services")]
from verdict_svc import store as storemod                      # noqa: E402
from verdict_svc.auth import check_password, check_username, hash_password   # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("username"); ap.add_argument("--mode", choices=["app", "demo"], default="app")
a = ap.parse_args()
state_file = os.path.expanduser(f"~/.verdict-local/{a.mode}/endpoints.json")
if not os.path.exists(state_file):
    sys.exit(f"{state_file} not found: start the app first (scripts/dev_up.sh{' --demo' if a.mode == 'demo' else ''}).")
ep = json.load(open(state_file))
if not ep["ddb"].startswith("http://127.0.0.1:"):
    sys.exit("refusing: the database endpoint is not on loopback")
user = a.username.strip().lower()
bad = check_username(user)
if bad:
    sys.exit(bad)
pw = getpass.getpass("Password (hidden): ")
if pw != getpass.getpass("Again: "):
    sys.exit("The passwords differ.")
bad = check_password(pw, user)
if bad:
    sys.exit(bad)
st = storemod.Store(storemod.make_client(ep["ddb"]), ep["table"])
if st.get_participant(ep["contest"], user) or st.get_organizer(ep["contest"], user) or not st.create_account(user, hash_password(pw), "organizer", time.time()):
    sys.exit(f"The username '{user}' is already taken.")
st.add_organizer(ep["contest"], user, user)
print(f"Organizer '{user}' created for contest '{ep['contest']}'. Sign in with it on the normal Sign in form.")
