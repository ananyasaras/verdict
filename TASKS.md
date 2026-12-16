# TASKS
## Status
- M0 done. M1 done locally (85 tests). M2: **local C++17 smoke test passed; AWS deployment and billing unverified** (apply ON HOLD, plan saved).
- M3: local parts DONE incl. sweeper (acceptance, late-message and overlapping-sweeper tests pass; 12 pipeline mutants killed). 151 tests. No AWS resources exist.
- M4 local parts done: ADR 0001 APPROVED (local), bundle pinning, request-size enforcement, secrecy checks, contest model, 30-minute freeze, cached leaderboard. Not deployed.
- Accounts + code snapshot done locally (docs/HOSTING.md has the public-hosting research; nothing deployed).
- Redesign + recording kit done locally (docs/RECORDING.md, docs/screenshots). AWS demo ON HOLD: docs/AWS_DEMO_PLAN.md (0 rupees not establishable; dispatcher, API entry, Terraform for DynamoDB/SQS, access gate missing).
- AWS integration built and verified locally (docs/AWS_DEMO_PLAN.md). Deployment ON HOLD: needs the owner's decision (accept unestablished 0 rupees, approve plan/apply/bootstrap/public URL/teardown).
## Next (local, no AWS)
- [x] M4 locally: contest/problem/participant model, freeze (last 30 min), cached leaderboard, bundle id on every submission
- [x] M5 local: HTTP handlers + roles + cache rules + browser acceptance flow (docs/M5_LOCAL.md)
- [x] Burst fairness locally (docs/BURST_FAIRNESS.md): outstanding limit on, minimum interval built (default OFF, awaiting owner decision), measurements and projection recorded
- [x] 60-person rehearsal locally with simulated 25/25 (docs/REHEARSAL.md); college config (max_outstanding 2, min_interval_s 10) in contest_config.py
- [ ] Open: decide how to run the opening (stagger or tell students about the busy message); verify burst bank and real throttling on AWS in M7
- [ ] (superseded) Owner decisions: enable `min_interval_s` (suggest 10); accept the 2 s refusal-memo window; wait-time estimate waits for real Lambda timings
- [x] Local sign-in and revocable sessions (own implementation, no Cognito)
- [ ] Per-IP rate limit for sign-up/login before any public hosting
- [ ] M5 open: React vs plain JS decision, real-Lambda payload limit check
- [ ] Where does the sweeper run on AWS (EventBridge Scheduler cost UNVERIFIED, or inside the dispatcher)? Decide at deploy time
- [ ] DEFERRED until the contest flow works end to end: burst fairness, per-user rate limits, wait-time estimates
## Needs the owner
- [ ] Confirm ADR 0001 (hidden tests as a dispatcher-only Lambda layer built from a gitignored dir)
- [ ] Authorize any AWS deployment (VPC pricing and remaining Lambda balance unverified; SQS idle-polling cost unverified)
- [ ] Reserved concurrency impossible (account limit 10): quota increase request or cap via SQS mapping
- [ ] M6 CI needs a state strategy without S3
- [ ] Month-to-date cost: read the Billing console (Cost Explorer API is billed per call)
