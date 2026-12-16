# TASKS
## Status
- M0 done. M1 done locally (85 tests). M2: **local C++17 smoke test passed; AWS deployment and billing unverified** (apply ON HOLD, plan saved).
- M3: local parts done and demonstrated (126 tests incl. 200-submission run). No AWS resources exist.
## Next (local, no AWS)
- [ ] Sweeper for stale PENDING submissions (written but never enqueued)
- [ ] Per-user rate limit / fair queueing + "waiting time shown to users" design (burst at minute 0)
- [ ] M4 locally: contest/problem/participant model, hidden tests loading (cache or in-zip, NOT per-judge DynamoDB read), freeze, cached leaderboard
## Needs the owner
- [ ] Authorize any AWS deployment (VPC pricing and remaining Lambda balance unverified; SQS idle-polling cost unverified)
- [ ] Reserved concurrency impossible (account limit 10): quota increase request or cap via SQS mapping
- [ ] M6 CI needs a state strategy without S3
- [ ] Month-to-date cost: read the Billing console (Cost Explorer API is billed per call)
