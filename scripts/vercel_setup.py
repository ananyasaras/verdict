#!/usr/bin/env python3
"""One-time (idempotent) database setup for the hosted site: creates the tables and the contest. DATABASE_URL comes from the environment only.
usage: DATABASE_URL=... vercel_setup.py <bundle_id> [contest_id] [hours]   (bundle_id is printed by build_vercel.py)"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "services"))
from verdict_svc.bootstrap import seed_contest  # noqa: E402
from verdict_svc.pgstore import PgStore  # noqa: E402

if "DATABASE_URL" not in os.environ or len(sys.argv) < 2:
    sys.exit(__doc__)
st = PgStore(os.environ["DATABASE_URL"])
st.ensure_schema()
made = seed_contest(st, contest_id=sys.argv[2] if len(sys.argv) > 2 else "main", bundle=sys.argv[1], name="Verdict practice contest",
                    hours=float(sys.argv[3]) if len(sys.argv) > 3 else 24 * 30)
print("contest created" if made else "contest already existed (left unchanged)")
