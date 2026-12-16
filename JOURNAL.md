# JOURNAL

## 2026-12-16 — M0 start
- Env checks passed (WSL2 kernel, git, py 3.14.4, docker 29.10.1, terraform 1.17.3, aws-cli 2.44.1).
- Mistake/finding: terraform and aws-cli were missing at start; user installed them.
- AWS: SSO profile `verdict` -> AdministratorAccess role (not root). Region ap-south-1. Account ID: see `aws sts get-caller-identity` (not stored in repo).
- Budgets present: "Monthly 1 USD cap", "My Zero-Spend Budget" (alerts only, not hard stops).
- Finding: account is legacy (created 2021). The 12-month offers are over. Only Always-Free applies. Even S3 may cost cents. See COSTS.md.
- Finding: the Lambda VPC attachment charge could not be confirmed from the official docs I could read. Left as a blocker for M2.
- Month-to-date cost: TODO (record after Cost Explorer check).

## 2026-12-16 — Decision: no S3
- User rule: no S3 costs at all. Dropped the S3 state bucket (infra/bootstrap deleted, never applied). Nothing was created in AWS.
- Consequences recorded in COSTS.md: local state, frontend via Lambda+CloudFront, direct zip uploads, hidden tests in DynamoDB or the zip.
- The freetier API showed one S3 row (12-month request allowance), so S3 free status for this account was not conclusive. Rule stands regardless.

## 2026-12-16 — M1 local judge core (all measurements: local Docker, --network none, WSL2)
Built: comparator, rlimit sandbox, judge, warm worker, Dockerfile, 14-case verdict matrix, 28 escape cases.
Result: 85 tests pass (43 comparator + 14 verdict + 28 escape). Escape suite run 4 times in a row, no flakes.
Docker safety net on the dev box only: `--pids-limit 1024 --memory 1g` (the rlimits are what is tested; see mutation check).
Bugs found by the tests (not by reading code):
1. Comparator: float mode accepted `1e999` vs `-1e999` (inf-inf comparison). Fixed: overflowed literals match only if byte-identical.
2. Survivor scan killed a daemonised process, rescanned, found nothing, and returned [] -> daemon escape went unreported (AC, not tainted). Fixed: accumulate across passes.
3. Survivor scan flagged group members still mid-exit as escapees (fork bomb false positive). Fixed: classify by process group; wait for group members, report only escapees.
4. Orphans reparent to PID 1 and zombies still count toward NPROC. Fixed: worker is a child subreaper and reaps after each run.
5. Docker `--tmpfs` is noexec (C++ binary couldn't run); worker died on an unexpected exception instead of answering. Fixed both.
6. RLIMIT_NPROC counts the whole host uid; container user was 1000 == my WSL user. Moved to uid 10001.
7. kill_parent was untestable as PID 1 (kernel ignores signals to a namespace's init). Added `--init` so the worker is not PID 1, like Lambda.
Mutation check (`scripts/mutation_check.sh`): removed one defence at a time. Two mutants SURVIVED the first suite
(no RLIMIT_NPROC; no RLIMIT_AS) because other layers still contained the attack. Added fork_limit_py and memory_cap_py (asserts peak RSS <= cap). All 6 mutants now killed.
Finding: same-uid processes other than the worker expose their environ (see THREAT_MODEL). Mitigation is zero-permission role; verify in M2.
Accepted behaviour: kill_parent cannot be prevented (SIGKILL, same uid): the attacker only loses their own invocation.
MLE is detected heuristically (MemoryError/bad_alloc text, or RSS >= 90% of cap). A program that handles MemoryError and prints the right answer still gets MLE.
NOT proven: any of this on Lambda (M2). Local container != Lambda kernel/Firecracker. Verdict latency not measured yet.
Month-to-date cost: not checked this milestone (no AWS resources exist; AWS not touched in M1).

## 2026-12-16 — M2 start: feasibility checks (no AWS resources created)
- C++ on Lambda: a trimmed g++ toolchain built from the AL2023 Lambda base image is **34.5 MB zipped, 97 MB unzipped** (`scripts/build_cpp_layer.sh`).
  Smoke test (local Docker, clean AL2023 Lambda image, layer mounted read-only at /opt): compiled and ran a C++17 program. NOT yet tested on real Lambda.
  Needed: --sysroot=/opt, -B/opt/usr/bin, -fno-use-linker-plugin, LD_LIBRARY_PATH=/opt/usr/lib64 for the compiler only, `lib64 -> usr/lib64` symlink.
  Mistakes on the way: extra packages not in the base image (glibc-headers-x86, jansson, libmpc), an over-broad exclude pattern that removed strings.h, `ld` symlink into /etc/alternatives, a heredoc delimiter collision in my own script. ECR is NOT needed.
- VPC attachment cost: still unverified from official pages (see COSTS.md). Asked the user.

## 2026-12-16 — M2 prepared (NOT deployed)
- Smoke test: **passed locally in the Lambda base image** (public.ecr.aws/lambda/python:3.12 + layer at /opt, RIE, uid 993, read-only rootfs): C++17 AC x3, 0.85-1.3 s each. Not a real-Lambda result.
- Terraform written (infra/main), `terraform plan`: 9 to add, 0 change/destroy. Plan inspected: SG has no rules, subnets no public IP, VPC DNS off, no env vars, no S3/NAT/EIP/endpoint/log group.
- Findings that corrected my earlier design:
  1. Account Lambda concurrency limit is 10 -> reserved concurrency impossible (Lambda keeps 10 unreserved). Cap goes to the SQS event source mapping in M3. The spec's "reserved concurrency 5" cannot be met on this account unless a quota increase is granted.
  2. A VPC-attached function's role is NOT zero-permission: it needs six ec2 ENI actions. Mitigated with an explicit self-deny (per docs; untested).
  3. VPC resolver is a DNS exfiltration path even with no NAT; disabled with enable_dns_support=false.
  4. Free Tier API shows no Lambda row, so remaining Lambda allowance cannot be read for free.
- Mistake: forgot --profile on one IAM call (NoCredentials); rerun fine. Earlier heredoc-delimiter and symlink mistakes are in the M2-start entry.
- Cost: nothing created. Month-to-date: still not read (Cost Explorer not called; billed per request).
- Waiting for the owner's decision on VPC pricing before any apply.

## 2026-12-16 — M2 status (owner decision): local C++17 smoke test passed; AWS deployment and billing unverified.
- terraform apply is ON HOLD. Saved plan kept at build/m2.tfplan (gitignored). No S3. COSTS.md now separates the published Lambda allowance from our unknown remaining balance.

## 2026-12-16 — M3 local parts (all LOCAL: DynamoDB Local + ElasticMQ in Docker, real sandboxed judge in Docker; no AWS resources, no AWS calls)
Built: services/verdict_svc (scoring ledger, DynamoDB store, SQS wrapper, submit API, worker, DLQ drain, process runner).
Design: queue = trigger only. Correctness = conditional writes. claim (PENDING->RUNNING or lease takeover), complete = ONE transaction (verdict + score ledger update, conditional on RUNNING and lease token, optimistic lock `ver` on the standings row), message deleted only after DONE.
Score = ICPC derived from a per-(user,problem) ledger keyed by submission id: order-independent and re-apply is a no-op. (A naive counter gives different penalties for different arrival orders: test shows it.) CE/IE never score.
Results (local): 126 tests pass in total = 71 unit (43 comparator + 28 scoring) + 14 verdict + 28 escape + 11 pipeline + 2 real-judge pipeline (end-to-end and the 200-submission run).
  - same message delivered twice (sequential, simultaneous to two workers, replayed after completion): 1 judge call, 1 verdict, 1 ledger entry, standings ver 1.
  - worker kill -9 mid-judge: submission stays RUNNING (not lost), rescued after lease expiry by another process: attempt 2, 1 verdict, 1 score change.
  - slow worker that lost its lease cannot overwrite the result; poison message -> DLQ -> finished as IE with no score change; transient infra error retried to success; failed score write rolls the verdict back.
  - M3 exit check, LOCAL version: 200 scripted submissions (20 users, 2 problems, py+cpp, AC/WA/RE/CE) + 60 duplicate messages + 3 worker processes + 1 kill -9: exactly 200 DONE metas with the expected verdicts, 160 scoring ledger entries and `ver` sum 160 (no double score), scoreboard recomputed independently from raw records matches, queue and DLQ empty. 16 s wall, local Docker, judge = real sandbox. These timings are NOT Lambda latency.
Mutation check (scripts/mutation_check_pipeline.sh): 7 defences removed one at a time (claim guard, lease takeover, token check, ack-before-done, optimistic lock, atomic transaction, ledger keying): all 7 killed. The lease-token check exists in two layers (Python pre-check + DynamoDB condition), so removing one layer alone survives by design; the test kills the mutant that removes both.
Things I did NOT prove / known gaps:
  - ElasticMQ is not SQS and DynamoDB Local is not DynamoDB: no real throttling/capacity, real SQS redelivery timing and duplicate rate unknown.
  - No visibility-timeout heartbeat: if judging outlasts the lease, a second worker may steal it. Score stays correct (token) but compute is wasted. Lease must exceed max judge time (Lambda timeout 30 s + compile).
  - A submission written but never enqueued (api crash between the two writes) is only recovered if the client retries; a sweeper for stale PENDING is not built yet.
  - Dispatcher -> Lambda invoke and its error mapping to JudgeInvocationError are untested (no Lambda).
  - Hidden tests: still a local dict. DynamoDB capacity arithmetic (COSTS.md) shows tests cannot be read from DynamoDB per submission. Decide in M4.
Cost: no AWS resource touched. Month-to-date not read (Cost Explorer is billed per call).

## 2026-12-16 — M3 sweeper (local: DynamoDB Local + ElasticMQ; no AWS)
Built: a `PEND` marker item per unfinished submission, written in the submit transaction and deleted in the same transaction that records the verdict (complete/fail). Sweeper Queries overdue markers (strongly consistent, one partition) and re-sends the ordinary queue message after a compare-and-swap on the marker; back-off grace*(n+1).
Acceptance (passes): the API runs in a real process that is SIGKILLed after the DB write and before the enqueue; no client retry. Submission stays PENDING with no message anywhere; sweeper leaves it alone inside the grace period, requeues it after; one worker run gives 1 judge call, 1 verdict, standings ver 1 (one score update), no markers left. Also passing: late original message after recovery (dup_done, nothing changes), original arriving mid-judge (busy, no second judge), two sweepers forced to overlap on the same 5 submissions (5 requeues, 5 lost races, 5 messages not 10, 5 verdicts), non-scoring CE recovered with no score change, message lost after a worker claimed it, back-off.
Read cost (emulator-reported): empty sweep 0 RCU (I budget 1), 20 overdue 1.0 RCU, full scan of 300 submissions 408 RCU. Write cost: marker adds +4 WCU per submission (about 21 WCU total at 5 KB source).
Mutation check: 12/12 killed (7 pipeline + 5 sweeper: no CAS, no back-off, no marker on create, marker kept after DONE, CAS ignored).
Total: 134 tests pass locally (about 2 min). Not proven: real SQS/DynamoDB behaviour and capacity, the sweeper's cadence on Lambda (needs a scheduler: EventBridge Scheduler pricing UNVERIFIED, or run it inside the dispatcher on each invocation), >500 stuck markers.
No AWS resources created or called.

## 2026-12-16 — M4 first decision: hidden-test loading (ADR 0001, PROPOSED; nothing deployed, no S3)
- Proposed: tests packaged into a Lambda layer attached ONLY to the dispatcher, built at deploy time from the gitignored data/hidden_tests/, read from /opt/verdict/tests into warm memory. 0 RCU. Rejected DynamoDB (a 5 MB problem = about 1,300 RCU per fetch vs a 25 RCU/s budget), S3 (banned), env vars (4 KB).
- Cap: 5 MB of test data per problem (6 MB invoke payload). Packer (scripts/pack_tests.py) validates ids/paths/symlinks, writes a SHA-256 manifest, refuses any directory git does not ignore (public sample needs --allow-tracked). Loader (services/verdict_svc/problems.py) verifies every file hash before use, enforces the cap again, caches immutable results.
- 17 tests (sample packs and loads, cache serves from memory, tampered file detected, traversal/symlink/unsafe ids rejected, size cap at pack and load time, git-ignore refusal, hidden dir invisible to git, worker run with the real loader). Mutation: loader hash check, cache, size cap, id checks (both layers) and the packer's git-ignore refusal and size cap are each proven necessary. The regex id check alone is redundant with manifest membership by design.
- Total: 151 tests, **150 passed and 1 failed in the run I recorded this under** (test_verdicts MLE-python; see the incident entry below). I originally wrote '151 pass' here because my command chain committed without checking pytest's exit status. That was wrong.
- A test-suite failure I did NOT wave away: the 200-submission test failed once after the marker change. Cause was in my test: it killed all workers as soon as the 200th verdict landed, leaving the duplicate messages with nobody to acknowledge them; it had passed before only because timing happened to drain duplicates first. Fixed by keeping workers alive until the queue is idle; then 3/3 repeat passes and a full-suite pass. The pipeline itself was not at fault.
- Not built: manifest hash recorded on each verdict; re-judge tooling; rest of M4 (contest model, freeze, cached leaderboard) not started. Burst fairness and wait-time estimates deferred as instructed.

## 2026-12-16 — Incident: timing-sensitive MLE test (found while committing M4 loader work)
- Symptom: tests/test_verdicts.py::test_verdict[MLE-python] returned TLE (cpu 1.0 s, RSS 58-242 MB, far below the 256 MB cap) 6 times in a row over about a minute, then passed 3/3, then the whole matrix passed 2/2. Raw allocation inside the container ran normally (0.11-0.37 s CPU to reach the cap) and the real judge gave MLE in 134-347 ms on 8/8 direct runs.
- Likely cause (UNPROVEN): a host stall (WSL2 memory growth slowing first-touch page faults), so the gradual memory hog used its whole CPU budget before reaching the cap. The judge's TLE was correct for that run; the test's expectation depended on host speed. Machine load and containers were checked afterwards: nothing was left running.
- Mistake: my command chain (`pytest | tail && write journal && git commit`) ignored pytest's exit status and committed a journal line claiming all tests passed. Corrected above. From now on I check the pytest exit status before recording or committing results.
- Fix: the matrix MLE case is now `bytearray(10**9)` (hits RLIMIT_AS immediately, no page touching). NOT fixed: the gradual-hog escape tests (memory_hog_py/cpp, memory_cap_py) touch pages and have the same host-speed sensitivity. They passed in all other runs; if they fail with TLE and low RSS, suspect the host, rerun, and record it.

## 2026-12-16 — M4 local: contest model, test-bundle pinning, request-size limit, secrecy, 30-minute freeze, cached leaderboard
Decided with the owner: ADR 0001 approved for local development. Everything below ran locally (DynamoDB Local, ElasticMQ, the real sandboxed judge in Docker). No AWS call, no S3.
Built:
- Contest in the single table (`CONTEST#id/META`, `CONTEST#id/USER#u`); standings changed from one row per (user, problem) to ONE row per user (`STAND#c/U#u`, ledger by problem) so a leaderboard refresh reads about one item per user. Derived numbers are computed on read.
- Pinning: the contest names its current bundle; submit copies it into the submission; the worker loads that bundle only. Bundle ids are content hashes.
- Size: `wire.py`, one serializer, checked at pack time (worst case incl. 64 KB of control characters) and again on every real request. Too large = IE, no score, message deleted (not retried forever). 
- Secrecy: new escape case `find_expected_answers_py` (attack program scans /tmp, /var/tmp, /dev/shm, /opt, /home, /run, /srv, /mnt and /proc/*/{cmdline,environ,mem} for canaries); mutant "judge writes expected.txt" is killed. Leak tests run 4 hostile programs through the whole pipeline with canaries in the hidden tests: no canary in the contestant view, public board or stored verdict. Contestant view is a whitelist.
- Freeze: public board counts a submission iff `submitted_at < end - 30 min`, independent of judge time and of the clock when the board is computed. Boundary tests to the second (11:29:59 counts, 11:30:00 hidden) and a clock-skew test.
- Cache: in-process, TTL 5 s, single-flight; staleness bound about 5 s + 2 s CloudFront + about 1 s DynamoDB consistency (design, not measured). Local refresh of 100 users: 2.5 RCU (emulator-reported, eventually consistent, tiny rows). Full board is admin-only.
End-to-end example (real judge, DynamoDB Local, ElasticMQ, contest 09:00-12:00): alice WA 10:00, AC submitted 11:29 and judged 11:31 -> public board counts it at once (149+20 penalty). bob AC submitted 11:31, judged 11:32 -> hidden from the public board at 11:32, 11:40, 11:59:59 and 12:05 after forced cache refreshes, no mark of any try; organizers see it. After unfreeze the public board equals both the full board and a naive recomputation from raw submission records ({carol 1/30, bob 1/151, alice 1/169}).
Tests: 186 passed, pytest exit status 0 (about 3 min). Mutation check: 33 mutants (12 pipeline/sweeper, 6 loader, 15 M4) all killed; two initially survived and were fixed properly: one was a redundant defence (now asserted via dup_done == 0), one was a weak mutant (replaced by a clock-skew test). A full-suite run failed once because my new attack probe walked /etc and /usr and hit the 1 s CPU cap under load; the probe now scans fewer places (3/3 pass, mutant still killed). 
Not proven: real Lambda payload limit (docs only), real CloudFront caching, DynamoDB capacity, the board with many hundred users, exactly what Lambda counts in the 6 MB.
Cost: no AWS resource touched. Month-to-date not read.

## 2026-12-16 — M5 local: HTTP layer, roles, caching rules, browser flow (no AWS, no S3)
Built: `http_api.py` (one pure `App.handle`, roles enforced per route), `auth.py` (HMAC-signed HttpOnly SameSite=Strict cookie; local test identities only, Cognito NOT built because it needs approval), `devstack.py` + `scripts/dev_up.sh` (DynamoDB Local + ElasticMQ + server + judge worker, loopback only, simulated contest clock), `web/` (plain JS, no build step, textContent only, strict CSP), `lambda_api.py` (function-URL adapter, hand-made events only). Store: per-user submission list (`USUB`), organizer records. Cost table updated (+2 WCU per submission, now about 23).
Browser acceptance (`tests/test_browser.py`, headless Chromium, 5 separate cookie jars, real sandboxed judge): Alice WA at 10:00; compile error containing `<img onerror>` shows as text; Alice AC submitted 11:29 and judged 11:31 counts publicly (169); Bob AC submitted 11:31 is visible to Bob, NOT to the public board across two cache refreshes, visible to the organizer (151); Carol gets 404 on Bob's verdict and 403 on admin board and unfreeze, anonymous gets 401; unfreeze offered only after 12:00 and needs an acknowledgement; after unfreeze the public board shows Bob and equals a recomputation from raw submissions. The page raised no alert, script error or console error. Passed 2 of 2 consecutive runs, about 28 s each.
Measured (LOCAL only; not a guarantee): browser: organizer click -> public board shows Bob: 2.01 s (one sample per run, 2 runs). HTTP, 30 trials, 1 process, DynamoDB Local, FakeJudge, cache TTL 5 s, background viewer 0.5 s, no CDN, no browser cache: verdict visible -> on public board: min 0.06 s, median 3.02 s, p90 4.6 s, max 4.75 s. This is what the TTL predicts, but only under these conditions. In a real browser the page polls every 2 s and the response has max-age=2, so a viewer can see up to roughly 4 s more; with several Lambda environments each holding its own cache, and with CloudFront in front, it will be different. Nothing here supports an upper bound for a deployment.
Mutation checks (remove one defence, a test must fail): 18 HTTP/session mutants (role checks x3, owner check, confirmation, unfreeze-while-running, default-private, admin board public cache, CSRF header, origin, source limit, SameSite, HttpOnly, dev endpoints, session expiry, signature, security headers, error leak) and 4 frontend mutants (innerHTML XSS, form limit, unfreeze acknowledgement, frozen banner) all killed; the web harness was sanity-checked with an unmutated copy (passes).
Found and fixed while building: (1) pausing the worker's receive loop did not hold judging (a message could already be in flight), so "judged at 11:31" came out as 11:29; the hold now sits at the judge call. (2) my first "My submissions" page polled the whole list every 3 s, about 20 RCU per poll per tab against a 25 RCU budget: now loads once and polls only pending rows. (3) the server refused oversized bodies without reading them, giving clients a broken pipe instead of the 413; it now drains (bounded) and answers. (4) Playwright's string-eval waits violate our CSP; the test polls from Python and does not use bypass_csp.
Tooling I added to this machine (local only): Playwright (pip, project venv), Chromium in ~/.cache/ms-playwright, and three system libraries unpacked from .deb files into build/browser-libs (no sudo, nothing installed system-wide). `scripts/setup_browser_test.sh` reproduces it.
Not proven: anything on real Lambda/CloudFront/Cognito; behaviour under many concurrent users; DynamoDB capacity; real Ctrl-C shutdown of dev_up.sh was not exercised (I stopped it with SIGTERM and confirmed the script's trap removed both containers).
Cost: no AWS resource touched. Month-to-date not read.
Total: 207 tests passed (205 in the default run, about 3 min, plus 2 slow-marked in a separate run, about 3 min), pytest exit status 0 for both. Mutation scripts: scripts/mutation_check_pipeline.sh (now 51 mutants incl. the 18 HTTP ones) and scripts/mutation_check_web.sh (4); the HTTP and web mutants all killed in the runs above; I did not re-run the older 33 after the last frontend polling change (they do not touch it).

## 2026-12-16 — Burst fairness (local only: no AWS, no S3)
Built: per-contestant limit of 2 outstanding submissions (slot taken in the submit transaction, released in the verdict transaction; 10-minute reclaim of leaked slots), optional minimum interval between submissions (`min_interval_s`, default OFF; same item, no extra writes), cheap refusals (0.5 RCU pre-check, one confirming read, then a 2 s in-process memo with zero database calls; contest and registration cached 5 s), eventually consistent polling reads, page polling backed off (2 s for 10 s, then 5 s), "My submissions" unchanged. Retry safety: an accepted submission's own id is never refused (checked before the limit; also the most recent one and, on the refusal path, any earlier one).
Measured (LOCAL, 3 reps, 4 workers; full table in docs/BURST_FAIRNESS.md): ordinary verdict wait median 0.13 s with no flooder; **26.7 s with a flooder and no limiter; 0.34 s with the limit; 0.28 s with limit + 10 s interval**. Flooder accepted 103 / 20 / 2. No accepted submission lost or scored twice in any of 15 runs; board equals recomputation; no redelivery; no slot left over.
Projected (arithmetic, unverified on AWS): about 27 WCU per submission (21 at 2 KB): writes bind at about 0.93 submissions/s; 60 simultaneous submissions need 50-65 s of write budget unless banked burst capacity exists; a fast flooder with only the outstanding limit still uses 85-108% of the table's write capacity, the interval cuts that to about 10%. A 60-person contest at one submission per person per 5 min peaks at about 65% of the write budget (peak = 3x average is my assumption).
Wait-time estimate: NOT added. It is accurate only when the job time is known (synthetic scenario) and the real Lambda job time is unmeasured; with the limiter the waits are sub-second locally.
Bugs and mistakes found on the way:
- UI: after a failed submit the form printed the server's message and the next line cleared it, so no server error (this limit, the 64 KB message) was ever visible since M5. Found by the new browser test; the M5 test never exercised a form error. Fixed (own container for server messages) with a frontend mutant.
- Design: my first rejection path cost about 3.5 RCU per refusal (about 5,130 calls for one flood run), which would have let a flooder exhaust the read budget. Fixed with the pre-check, memo and caches (about 309 calls for the same flood).
- Design: the advisory pre-check refused a user before the transaction could reclaim a leaked slot. Fixed; test added.
- Harness: when a mutant's target text was missing the run still printed "killed". Fixed (now an ERROR); five mutant targets were stale after refactors (so non_atomic and no_marker_on_create had silently stopped testing what they claimed) and were corrected and re-run; all killed. The old results I recorded for those two before today were valid when written.
- My load harness lets the flooder overshoot its 100-submission cap by about 3 (threads race on the check); harmless, recorded as 103.
- Known limitation, documented: after a refusal, a retry within 2 s can be refused again from memory even if a verdict just freed a slot.
Tests: 228 pass (225 default + 3 slow), pytest exit status 0 for both runs. Mutation: scripts/mutation_check_pipeline.sh now has 70 mutants (13 for the limiter/interval/memo/caches), all killed in the runs above after the corrections; scripts/mutation_check_web.sh 5 of 5.
Not proven: anything on AWS (throttling, burst capacity, real job times, SQS batch size 1 on the event source mapping), more than 4 workers or 60 users, a whole-contest run. Deployment, S3 and paid services untouched.
Cost: no AWS resource touched. Month-to-date not read.

## 2026-12-16 — 60-person rehearsal with simulated 25 RCU / 25 WCU (local only: no AWS, no S3)
Decisions recorded (yours): `min_interval_s=10` enabled for the college configuration and kept configurable per contest (`contest_config.py`, `Store.set_limits`); cap of 2 outstanding and the 2 s refusal memory approved; safe retry with the same `client_id`, code kept in the editor and "Judging..." without a queue estimate unchanged.
Built: `throttle_sim.py` (token buckets in the SDK's send hook, real `ProvisionedThroughputExceededException`, botocore's real retries run against it; documented limits), API 503 "busy" answer, rehearsal harness (`tests/rehearsal.py`; control + simulated runs; invariants incl. raw-record recomputation, freeze and unfreeze), `scripts/summarize_rehearsal.py`.
Result (LOCAL SIMULATION, labelled in docs/REHEARSAL.md): bottleneck is write capacity: 19.1 WCU per submission; a synchronized burst of 60 needs about 46 s of the table's 25 WCU/s; students saw click -> id median about 9-12 s and id -> verdict about 20-24 s in a burst (42-48 of 60 first clicks "busy"), and under a second for both in the normal phase. No submission lost, none duplicated, none scored twice; board equals the raw-record recomputation before and after unfreeze.
Mistakes and findings:
- My first full run was invalid: the harness polled 60 submissions every 0.5 s through the same simulated read bucket (about 120 RCU/s), starving the workers and producing 60 s verdict tails. Fixed with a bypass for harness reads; that run is not used.
- The harness compared the displayed board to the recomputation without the same "solved >= 1" filter on both sides and reported a board mismatch that was not real (ledger invariants were fine). Fixed, and the rerun matched.
- Real defect found: the page left the Submit button disabled forever when a response never arrived (unhandled rejected `fetch`). Fixed with a 20 s timeout and a clear message; same client_id on retry.
- Real defect found: DynamoDB throttling surfaced as a generic 500. Now a 503 "busy" with Retry-After.
- Real defect found via one collapsed run: `BoardCache` cached nothing on a failed refresh, so under read throttling every poll repeated the full refresh (board reads 186 -> 2,062 units; 46 students unable to get an id in 12 presses). Fixed (serve last good board up to 60 s, retry every 2 s, forget on unfreeze). I did not rerun that exact variant after the fix.
- My planned "lost confirmation" students were mostly refused on their first press under throttling, so the loss did not happen for them; found while proofreading my write-up, fixed (loss applies at the first accepted answer), batch 3 rerun records how many losses really happened.
- Tried and NOT adopted: API fail-fast (no effect) and a worker that retries throttled calls itself (median -4 to -5 s, 3x the refused calls, 2-3 students never got an id). Kept as `docs/experiments/worker_throttle_retry.patch`, production worker unchanged.
Tests: 249 passed in the default suite, slow suite 3 passed and 1 skipped (the rehearsal is opt-in); new mutants (10 pipeline, 2 frontend) all killed; the web script now has 7 mutants.
Not proven: everything on AWS (real throttling and burst bank, Lambda concurrency, SQS settings, simulator cost rules).
Cost: no AWS resource touched. Month-to-date not read.

## 2026-12-16 — Accounts, code that stays visible, hosting research (LOCAL ONLY: no AWS call, nothing deployed or pushed)
Built: real sign-up/sign-in (argon2id via `argon2-cffi`, server-side sessions stored as sha256 of a random token, logout deletes the record, 5 wrong passwords lock 300 s, sign-up is always contestant, organizers only via `scripts/create_organizer.py`), explicit "enter the contest" step, owner-only `GET /api/submissions/<id>/source` (identical 404 for not-yours, missing, malformed; organizer cannot read), editor keeps code after submit, attempt label, "editor changed since this attempt" note, View code snapshot, persistent local DynamoDB (`~/.verdict-local/app`), `--demo` mode for the old presets, `scripts/reset_local_data.sh` (types RESET).
Decisions: organizers cannot read source until the M9 plagiarism work; demo identities and dev routes exist only with `--demo`; a retry of identical code reuses the id, edited code is a new attempt.
Verified locally: 278 default tests pass; real-Chromium scenario (register, WA with `+ 1`, fix, AC, reopen first attempt, second user gets 404/403); `scripts/e2e_real_restart.py` drove the real launcher with Docker and file-backed DynamoDB, stopped and restarted it: both attempts, the snapshot and the score (solved 1, penalty 20) survived; organizer created by the tool signs in. 13 new pipeline mutants and 4 new web mutants killed.
Mistakes: full suite found 3 failing old tests (one grep for the old "clear editor" behaviour; two cost tests failing because each request now reads its session: the tests ran with the session cache off, production uses 5 s). Real finding: with the cache off a refused submission costs one GetItem; keep the cache on. A web mutant targeted a string that no longer existed (script reported "not found"; replaced).
Not verified: anything on AWS; argon2 under Lambda packaging; argon2 CPU load with many sign-ups (no per-IP limit yet).
Hosting (docs/HOSTING.md): no option verified as meeting every requirement; Oracle Always Free A1 VM is the least-bad, needs a deployment test and your card; AWS probably cannot give you the Free plan (existing account) and the Free plan ends at 6 months.
Cost: no AWS resource touched. Month-to-date not read.

## 2026-12-16 (later) — Redesign for recording, and the AWS trace (LOCAL ONLY; AWS untouched)
Reference: opened the FlowForge page in headless Chromium and looked at the screenshot: dark, one warm accent, restrained, big type. I took the restraint and the dark base only; no hero, no gradients, no slogans.
Built: dark theme with one amber accent and system fonts (CSP forbids external assets); workspace with problem/example/limits beside the editor, language, Submit and the verdict visible together at 1280x720; phone view with Problem/Code switch that keeps the draft; Ctrl+Enter; live "Next submission in N s" countdown driven by the contest's `min_interval_s` (now in `/api/contest`); verdict labels carry a dot and text, not colour alone; My submissions and View code restyled; leaderboard with my row marked, rank/contestant/solved/penalty, and `+1 (60)` explained by a legend plus a tip that works on hover, keyboard focus and tap; the board no longer rebuilds when nothing changed.
Mistakes found by LOOKING at the real pages, not by tests: (1) inline `style=` attributes and a data: favicon were blocked by the page's own CSP (console errors) -> classes and a served `favicon.svg`; (2) the leaderboard tip was clipped by the table's scroll box -> fixed positioning; (3) the 2 s board refresh rebuilt the table and would drop keyboard focus -> rebuild only on change; (4) mobile header and toolbar wrapped badly; (5) my first "tap opens the tip" mutant survived because hover also shows the tip -> the test now checks the open state.
Tests: new tests/test_browser_design.py (2); 5 new frontend mutants killed; scripts/capture_screens.py runs the real stack (real judge, real clock, 10 s cooldown) at 1440x900, 1280x720 and 390x844 and asserts submit + language + verdict are inside the viewport, no sideways scroll, no console errors, tip visible on keyboard focus.
AWS trace: docs/AWS_DEMO_PLAN.md. Dispatcher handler, Lambda-invoke backend, API Lambda entry, DynamoDB/SQS Terraform, and an access gate do not exist yet. Billing: account is legacy (2021); the Free plan is probably unavailable; 0 rupees cannot be established -> deployment ON HOLD.
Cost: no AWS call. Month-to-date not read.
Full default suite after the redesign: first run 279 passed, 1 failed (`test_the_limit_is_exact_under_a_race`: one of 25 racing client threads got a `ConnectionResetError`, client-side socket reset under load; passed 3 of 3 isolated reruns), second full run 280 passed, exit 0. Treat that test as occasionally flaky (25 simultaneous connections to the dev server); cause not proven.

## 2026-12-16 (later still) — AWS integration built and verified LOCALLY (no AWS call, nothing deployed, nothing pushed)
Built: `lambda_entry.py` (`api_handler`, `dispatcher_handler`, env config, sweeper without a scheduler), `backends.LambdaJudge`, invite gate in `App` (only the SHA-256 is configured), `bootstrap.py` + `scripts/bootstrap_contest.py`, `scripts/make_invite.py`, `scripts/build_app_zips.sh`, Terraform for table/queues/roles/functions/URL/mapping/logs, `scripts/check_infra.sh`, extended `scripts/teardown.sh`.
Verified locally: duplicate SQS delivery (sequential and 4 concurrent) -> one judging, one verdict, one score; WA then AC through the entry points with the real sandbox (penalty 20 counted once); infra failures keep the message and the retry scores once; DLQ record -> IE with no score; zips (api 0.42 MB, dispatcher 0.04 MB) import and run in the python3.12 Lambda image with the real tests layer and argon2 wheels; `terraform fmt` + `validate` pass offline; 9 new mutants killed.
Mistakes: my first image driver failed on a missing content-type header (415) and on parsing an HTML body as JSON (driver bugs, not product bugs); a Terraform guard test assumed unformatted spacing; one sweeper test forgot the handler already swept on its first request (the rate limit working).
Decisions: no EventBridge (cost unverified): the API and dispatcher sweep at most once a minute per warm environment, with the limitation that an idle system does not sweep. DLQ mapping off by default (extra idle polling). Dispatcher mapping has an `enabled` switch. API 512 MB because argon2 needs memory.
Still live-only: everything in docs/AWS_DEMO_PLAN.md column 4. Billing: unchanged, 0 rupees not established (legacy account; Free plan unlikely; budgets only alert).
