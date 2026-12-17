# Claim check (2026-12-17): every factual claim on the homepage and the proof in the code

| Claim on the site | Verdict | Proof |
|---|---|---|
| Submit Python or C++ | True | `services/verdict_svc/api.py:8` (`LANGS = {"python", "cpp"}`), rejected otherwise at `api.py:22` |
| A "sandboxed" judge | True for the judge that exists today (the local Docker judge). The AWS judge Lambda is not deployed. | `services/verdict_svc/container.py:10-14`: `--network none --read-only --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges --pids-limit 1024 --memory 1g`. Escape tests: `tests/test_escape.py` |
| Run against hidden tests | True | Test data stays on the judge. `services/verdict_svc/views.py:7-8` (the failing test's index is deliberately not shown to contestants) |
| Verdicts AC, WA, TLE, MLE, RE, CE | True | `views.py:9` (`VISIBLE_DETAIL_FOR = {"CE","RE"}`), `tests/test_verdicts.py` |
| ICPC-style ranking: solved, then penalty | True | `services/verdict_svc/scoring.py` (module docstring) |
| Penalty = minute of first Accepted + 20 per earlier wrong try | True | `scoring.py:9, 13, 32` (`PENALTY_PER_WRONG_MIN = 20`). CE and IE never count (`scoring.py:9`) |
| Public board freezes N minutes before the end | True; N comes from the contest record | `http_api.py:173` (`freeze_min`), `http_api.py:310` |
| A short cooldown between submissions | True; seconds come from the contest record | `http_api.py:173` (`min_interval_s`), `tests/test_throttle_api.py` |
| Retrying a lost submit returns the same submission | True | `tests/test_browser_limit.py`, `tests/test_throttle_api.py`, `docs/REHEARSAL.md:77` |
| A duplicate or redelivered message is judged once and scored once | True | `tests/test_pipeline.py:49` and `:76` |
| A worker killed mid-judge is retried, nothing is lost | True | `tests/test_pipeline.py:102`, `tests/test_sweeper.py` |
| 232 submissions, 232 judge calls, 13 duplicate messages, 12 lost confirmations all recovered | True (local rehearsal, 60 simulated contestants) | `docs/REHEARSAL.md:77` |
| p90 time to verdict 26.9 s without the per-user limiter, 0.44 s with it; median 0.13 s judge side | True (local Docker judge, 4 workers) | `docs/measurements/burst_local.json` (cases B, C and A) |
| The recorded run: Wrong answer then Accepted, 9 ms and 10 ms, penalty 20 | True | `web/demo-run.json`, captured by `scripts/capture_hero_run.py` |
| Timeline (Received / Judged / Verdict) uses stored times | True | `views.py:19` (`judged_at`), `tests/test_contest.py` |
| Standings "Updated N s ago" | True; measured in the browser since the last successful fetch | `web/app.js` (`viewBoard`) |

## Not claimed (cannot be proven today)
Anything about AWS performance, a "judge offline" state, queue position, per-test results, p95 numbers on AWS, testimonials. None appears on the site.

## Needs your wording
Nothing so far. The brief's "the failing test is shown" is not possible: contestants are deliberately not shown which test failed (`views.py:7-8`), so the replay shows only "Wrong answer" plus a note that the tests stay hidden.
