# CONTEXT

Working reference for the website redesign. Every claim below was checked against the code or a recorded run; the source is named.

## Who uses Verdict
- **Contestants**: students in a college coding club, on laptops and phones, solving a problem under a clock with a limited number of attempts.
- **Organizers**: run the contest from the same site (freeze and unfreeze the public leaderboard). Organizer accounts are created only by `scripts/create_organizer.py`; the sign-up form always creates a contestant.
- **Visitors**: anyone who opens the public page or the public leaderboard. They cannot submit.
- **The portfolio reader** (a recruiter or interviewer) who sees a recording and a link. The homepage has to explain Verdict in one screen without a login.

## What a contestant can actually do (web/app.js, services/verdict_svc/http_api.py)
1. Create an account (username 3-20 chars of lowercase letters, digits, `_`; password 8+ chars; an invite code when the organizer requires one) or sign in. 5 wrong passwords lock the account for 300 s. Sessions last 8 h and are revoked on sign-out.
2. Press **Enter contest** (an explicit step), then read the problem (A + B: statement, one example, limits: 1 s CPU, 256 MB, source up to 64 KB).
3. Write Python 3 or C++17 and **Submit** (Ctrl+Enter also submits). The code stays in the editor. A cooldown (`min_interval_s`, 10 s in the dev stack) limits how often one person can submit.
4. Receive a verdict: AC accepted, WA wrong answer, TLE, MLE, RE, CE; IE (internal error) never counts against the contestant.
5. Open **My submissions** and **View code** on any earlier attempt: an owner-only read-only snapshot of exactly what was submitted (`GET /api/submissions/<id>/source`).
6. Read the **Leaderboard** (public): ICPC scoring. Only the first Accepted counts; penalty = minutes from contest start to that Accepted + 20 per earlier wrong try (`scoring.py`). The organizer can freeze it near the end.
What a contestant cannot do: see hidden tests, see anyone else's code, submit after the contest ends, or submit while the cooldown runs.

## What has been measured, and where (all LOCAL; nothing ran on AWS)
- One real A+B run on the local Docker sandbox judge, recorded 2026-12-16 into `web/demo-run.json`: WA in 9 ms / 17.0 MB, then AC in 10 ms / 17.0 MB, ranked 1st with 1 solved and penalty 20. The homepage replays exactly this file.
- 60 simultaneous ordinary submissions, local Docker judge, 4 workers: all 60 judged once, none lost, no duplicate scoring, board equal to a recomputation from raw submissions (`docs/measurements/burst_local.json`). Median time from enqueue to verdict 0.13 s.
- A 60-person contest rehearsal with simulated DynamoDB throttling (25 RCU / 25 WCU model) and the real judge: `docs/REHEARSAL.md`. The throttle is a model, not DynamoDB.
- One submission costs 20 DynamoDB write units (`docs/measurements/write_cost_one_submission.json`, local count by the published rules, unverified against AWS).
- Test suite (default, final revision of the redesign, 2026-12-16): 307 passed, 1 skipped, exit 0. The skip is the opt-in 60-person rehearsal (`VERDICT_REH=...`).
- Found and fixed while testing: same-second attempts were ordered by random id; a millisecond tie-break now orders them (JOURNAL 2026-12-16).

## Where the AWS integration stands
- **Built and verified locally**: api Lambda entry point (serves the site and API), SQS dispatcher Lambda, `LambdaJudge` backend, DynamoDB single-table store, Terraform in `infra/main`, deploy zips (api 0.42 MB, dispatcher 0.04 MB) loaded in the Lambda Python 3.12 image against local emulators, duplicate-delivery tests (one judging, one verdict, one score), invite-only sign-up, `scripts/teardown.sh`, offline Terraform checks.
- **Not done**: no deployment, no AWS call, no measured Lambda latency or cost, no public URL. The judge on AWS is designed as a Lambda in a VPC with no internet; locally it is a Docker container. The 0 INR claim cannot be established for this account (see `docs/AWS_DEMO_PLAN.md`), so deployment is on hold.
- No S3 anywhere. Vercel Hobby is the intended host for a future recorded-demo page only.

## Constraints that shape the design
- Page CSP: `default-src 'self'`: no inline styles, no external fonts, scripts or images. Fonts are self-hosted (IBM Plex, SIL OFL).
- No framework and no build step (plain JS, CSS). References inform decisions; none is a dependency.
