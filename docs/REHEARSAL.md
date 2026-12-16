# 60-person contest rehearsal (LOCAL, simulated DynamoDB throughput)

Status: **local simulation. Nothing here ran on AWS, nothing was deployed, no AWS call, no S3, no paid service.** AWS deployment and billing remain unverified.

Raw data: `docs/measurements/rehearsal_batch1_before_board_fix.json`, `rehearsal_batch2_after_board_fix.json`, `rehearsal_batch3_lost_confirmation.json`, `write_cost_one_submission.json`.
Reproduce: `VERDICT_REH=control_no_throttle,r1_as_designed pytest tests/test_rehearsal.py -m slow` (about 10 minutes per configuration; opt-in). Print tables: `scripts/summarize_rehearsal.py <json>`.

## What was run

| | |
|---|---|
| Contest | the dev stack's college configuration: `freeze_min=30`, `max_outstanding=2`, `min_interval_s=10` (`services/verdict_svc/contest_config.py`, all stored on the contest record, changed with `Store.set_limits`, no deploy) |
| People | 60 simulated browsers (Python threads making the same HTTP requests the page makes, own cookies), 30 of them also watching the leaderboard every 2 s throughout |
| Judge | the real sandboxed judge in Docker on this machine, 6 workers (a number I chose; real Lambda concurrency is unmeasured). Mix of submissions: 55% Python AC, 25% WA, 5% runtime error, 5% TLE, 10% C++ AC |
| Phases | (1) opening burst: all 60 click within 3 s; (2) normal: 150 s window, each student about one submission per 3 minutes (about 0.3/s overall), at least 20 s apart; (3) closing burst 20 s before the freeze; (4) burst during the freeze; then the organizer unfreezes |
| Contest time | the simulated clock is moved between phases (`START+5 s`, `+1 h`, `freeze-20 s`, `freeze+2 min`, `end+1 min`). **Each phase's load runs in real wall-clock time, so the rates are honest, but the 2.5-hour contest is not replayed in real time: the quiet stretches between phases are skipped.** |
| Queue | visibility timeout 60 s, lease 60 s (visibility >= lease, the worker's own rule 5), 5 receives before the dead-letter queue. These are my local settings; the AWS design has not fixed them yet. |

## How throttling is approximated (`services/verdict_svc/throttle_sim.py`)

DynamoDB Local does not throttle, so a small model sits in the SDK's send hook (botocore `before-send`), which means **every attempt, including the SDK's own retries, goes through it**:

- Two token buckets, reads and writes, refilling at **25 units/s each**, holding at most **1 second** of capacity. That is the "no banked burst" case you asked for. (Real DynamoDB can bank unused capacity for up to about 5 minutes; this simulation deliberately does not, so it is a worst case. Whether the real table would absorb these bursts is **unverified**.)
- A request is admitted if its bucket is above zero and is then charged; one request may overspend (balance goes negative) and everything is refused until it recovers. The long-run average cannot exceed the rate (tested).
- A refused request gets HTTP 400 `ProvisionedThroughputExceededException`, the real error name, so botocore's real retry logic runs (DynamoDB default: 10 attempts, exponential backoff from 50 ms, no jitter). If attempts run out the caller sees a real `ClientError`.
- Costs, by the published rules as I remember them (**unverified against AWS**): write = ceil(item KB) per item, x2 inside a transaction, updates/deletes/condition checks charged as 1 KB; failed transactions charged in full is NOT modelled (refused requests cost nothing). Reads are charged after the call from the units the emulator reports.
- Not modelled: partition limits and hot keys, adaptive capacity, latency, Lambda concurrency, SQS limits, network.
- The harness's own reads (checking that everything finished) bypass the model, because they are not load on the system under test. **My first run did not do this**: its settle loop polled 60 submissions every 0.5 s (about 120 RCU/s against a 25 RCU bucket) and starved the workers' reads. That produced 143 worker failures and 60-second verdict tails that were an artifact of my harness, not a finding. It is superseded; only the corrected runs are used below.

Assumed student behaviour (labelled in the code): after a "busy" message a student takes 2-4 s to press Submit again; a student whose answer was lost waits 5 s before pressing again (the page's own limit is 20 s); a student gives up after 12 presses.

## Results

Times are seconds, median / p90 / max. "id" = the confirmed submission id (the page's "Submitted. Judging...").

### Control: same rehearsal with throttling off (local speed)

| phase | click -> id | id -> verdict | click -> verdict |
|---|---|---|---|
| 1 opening burst (60) | 0.04 / 0.06 / 5.06 | 0.83 / 1.13 / 1.68 | 0.88 / 1.19 / 1.74 |
| 2 normal (52) | 0.02 / 0.02 / 0.04 | 0.08 / 0.27 / 1.05 | 0.10 / 0.29 / 1.07 |
| 3 closing burst (60) | 0.02 / 0.05 / 5.04 | 0.09 / 0.29 / 1.07 | 0.11 / 0.37 / 1.08 |
| 4 burst in freeze (60) | 0.02 / 0.05 / 5.05 | 0.11 / 0.51 / 1.22 | 0.15 / 0.61 / 1.24 |

(The 5 s maxima are the students whose confirmation was lost on purpose: they wait 5 s by assumption.) The page shows the verdict about 2 s after it exists because it polls every 2 s.

### Simulated 25 RCU / 25 WCU, no banked burst: the design as it stands (two seeds)

| phase | seed | presses > 1 | click -> id | id -> verdict | click -> verdict |
|---|---|---|---|---|---|
| 1 opening burst | 7 | 45 of 60 | 9.2 / 19.2 / 23.9 | 23.6 / 27.0 / 48.2 | 34.1 / 42.4 / 55.3 |
| | 8 | 42 of 60 | 8.8 / 19.0 / 24.7 | 24.2 / 27.5 / 50.8 | 35.5 / 43.4 / 51.9 |
| 2 normal | 7 | 0 of 52 | 0.02 / 0.02 / 0.86 | 0.08 / 0.27 / 1.05 | 0.10 / 0.30 / 1.07 |
| | 8 | 0 of 45 | 0.01 / 0.02 / 0.03 | 0.07 / 0.14 / 1.04 | 0.09 / 0.16 / 1.06 |
| 3 closing burst | 7 | 47 of 60 | 9.8 / 19.8 / 25.0 | 22.7 / 27.1 / 51.2 | 33.3 / 43.0 / 51.5 |
| | 8 | 46 of 60 | 12.5 / 22.1 / 32.8 | 20.5 / 25.7 / 58.6 | 34.0 / 42.4 / 59.6 |
| 4 burst in freeze | 7 | 47 of 60 | 10.4 / 19.6 / 22.0 | 22.6 / 25.6 / 55.4 | 33.9 / 42.6 / 55.4 |
| | 8 | 48 of 60 | 10.4 / 20.3 / 23.0 | 22.6 / 25.8 / 58.0 | 33.8 / 42.3 / 52.4 |

Whole run (232 / 225 submissions): click -> verdict median 30.9 / 31.3 s, p90 42.1 / 42.2 s, max 55.4 / 59.6 s. No student gave up. The page shows the verdict a further 0 to 5 s later because of its polling schedule (median 25 s after the id in the bursts).

**Two waits, separately.** In a burst the student waits about 9-12 s (median) for the id, because 42-48 of 60 first clicks were refused as "busy" and the student had to press again, then another 20-24 s between the id and the verdict. In the normal phase both are under a second (id 0.02 s; verdict 0.1 s median, 0.3 s p90, 1.1 s max) and nobody had to press twice.

### Where the time goes: the write budget is the bottleneck

- One submission costs **19.1 write units** in total (19.2 in the second run), measured from the real request bodies with the simulator's rules, with sources of a few hundred bytes: 10.1 in the submit request, 9.0 in judging. By item: limiter slot updates 4.0, submission record 2.0, source 2.0, sweeper marker put 2.0 + delete 2.0, per-user list entry 2.0, verdict update 2.0, standings 2.0, claim 1.0. A realistic 2 KB source adds 2 (about 21); a 5 KB source adds 8 (about 27).
- A 60-person burst therefore needs 60 x 19.1 = **1,146 units, which is 46 s of the table's 25 WCU/s**. The simulation admitted 1,140 to 1,213 units in each burst phase. The slowest verdict arrived 52-60 s after the first click. The table was the limit; nothing was wasted.
- Reads were not binding: about 690-755 units over each burst phase (about 13/s of 25) with 30 viewers polling the board and 60 pages polling their submission.
- In the normal phase the table used 855-1,018 write units over about 140 s (about 6-7/s, about 25-29% of the budget).

The arithmetic scales linearly, so a simultaneous burst of N submissions takes about 0.77 x N seconds to drain (30: about 23 s, 120: about 92 s). **Only N = 60 was measured; the other sizes are arithmetic.**

### What happens to one student (real timelines, batch 3: `rehearsal_batch3_lost_confirmation.json`, same configuration and seed as the design runs)

**First click throttled** (student p04, closing burst): presses at 0, 7.5, 10.7, 16.4 and 20.1 s each got "busy" (the first took 5.2 s to answer: the SDK retried inside the server first); the press at 25.5 s was accepted. Id confirmed **25.6 s after the first click**, verdict 18.9 s after that, the page showed it 2.3 s later. Every press carried the same `client_id` and the code stayed in the box. The message shown each time: "The system is busy and did not accept that yet. Press Submit again in a few seconds: it will not be counted twice. Your code is still in the box."

**Confirmation lost** (student p45, opening burst): the server accepted the first press and stored it, but the answer never reached the student (assumed: they stare at the spinner for 5 s). Their next presses, 5.2 s, 7.5 s and 11.5 s, were told "busy" (the table was saturated), and the press at 20.1 s returned the **same submission** (`created: false`) at once. The verdict already existed 6.1 s after that confirmation. Nothing was created twice. In the whole run **12 confirmations were really lost; all 12 students got the same submission back on their next accepted press; none were left unconfirmed.** Each retry re-sent the queue message, so 13 duplicate messages arrived; the worker saw the submission was already finished and ignored them (judge calls = submissions = 232). This flow is also tested with a real browser (`tests/test_browser_limit.py`: response dropped after the server processed it, code kept, the second press sends the same `client_id`, exactly one submission) and against the HTTP handler (`tests/test_throttle_api.py`).

**Double click** (student p53): two concurrent requests with one id: both accepted, one submission, `created` true for exactly one. Three double-clicks in the run, all one submission each.

(In batches 1 and 2 the "lost" students were mostly refused on their first press under throttling, so for them nothing was lost: I only noticed when proofreading. Batch 3 applies the loss at each such student's first accepted answer. The timing tables above are from batches 1-2 and batch 3 agrees with them: whole run click -> verdict 32.0 / 42.6 / 52.1 s, opening burst click -> id 11.6 / 21.3 / 27.6 s.)

### Correctness checks (every run of the design: control, batch 1 `r1`, batch 2 both seeds, batch 3; all passed)

- Retrying produced one submission: **0** client ids with more than one stored submission; stored submissions equal confirmed submissions (232 = 232, 225 = 225).
- **Every accepted submission reached a verdict**: 0 not DONE, 0 internal errors, 0 completed twice; judge calls equal submissions (no re-judging) in the design runs.
- Scoring: ledger entries = scoring verdicts = sum of standings counters (232 = 232 = 232).
- Slots: none left over after the run.
- Board: while frozen, the public board equals a recomputation from raw records using only pre-freeze submissions; after the organizer's unfreeze (HTTP 200) the public board equals the recomputation from all raw records; the frozen board differed from the final one.
- A submission that was stored but whose student never got the id (possible only after giving up) must return the same submission on one more press; checked in every run. Batch 3 adds: 12 really-lost confirmations all recovered the same submission; 3 double-clicks made one submission each.

## Findings

1. **Bottleneck: DynamoDB write capacity (25 WCU).** About 19 units per submission; the table, not the judge, not Lambda, not reads, sets the pace. At the normal rate (about 0.3 submissions/s) the system is comfortable (about a quarter of the write budget). A synchronized burst of 60 takes about 46 s of table budget, and students feel it as 20-55 s waits plus repeated "busy" messages.
2. **Bug found in the page** (before the rehearsal, by walking through the lost-confirmation case): if the response never arrived, `fetch` rejected, the submit handler died and the **Submit button stayed disabled forever**. Fixed: the page now shows "No answer from the server. Your submission may or may not have arrived. Press Submit again: it will not be counted twice. Your code is still in the box.", re-enables the button, keeps the same id, and gives up waiting after 20 s. Browser test plus two frontend mutants.
3. **The API returned a generic 500 when DynamoDB throttled.** Now it returns 503 with the "busy" message above and `Retry-After: 2`; nothing is stored by the refused request; a throttled transaction (which DynamoDB reports as `TransactionCanceledException` with a throttling reason) is recognized too.
4. **Board refresh stampede under read throttling.** In one run (batch 1, "worker patient" variant) board refreshes failed under read throttling, nothing was cached, and every viewer's next poll repeated the whole refresh: board reads rose from 186 to 2,062 units, 3,753 refresh attempts were refused, and during the closing burst 46 students could not get a confirmation within 12 presses and verdicts took 98-185 s. That is a defect in `BoardCache` regardless of cause: a failed refresh cached nothing. Fixed: serve the last good board (at most 60 s old), try again at most every 2 s, no stale board after an unfreeze (`invalidate` forgets it), real bugs never hidden. 7 unit tests, 5 mutants. **I did not rerun that exact variant after the fix**, so I cannot show that the fix cured that run; the fix is justified by the mechanism and the tests, and two later runs of a throttled configuration (both seeds) completed with the stale-board path exercised once each (120 stale boards served, 1 refresh refused) and no collapse.
5. **Retry policy tweaks did not pay for themselves.** I tried (a) the API failing fast (3 SDK attempts instead of 10) and (b) the worker retrying throttled calls itself with jitter for up to 30 s instead of handing the message back. Click -> verdict, whole run, median / p90 / max:

   | variant | seed 7 | seed 8 | other |
   |---|---|---|---|
   | as designed (10 attempts everywhere) | 30.9 / 42.1 / 55.4 | 31.3 / 42.2 / 59.6 | 0 students gave up; throttled writes 1,904 / 1,926 |
   | API fails fast (batch 1, one run) | 31.1 / 42.3 / 55.4 | - | no change |
   | API fast + worker patient | 26.3 / 39.7 / 43.6 | 27.1 / 40.2 / 45.0 | 2 and 3 students gave up; throttled writes 5,671 / 5,942; throttled reads 1,269 / 772 |

   A median gain of 4-5 s and a shorter worst case, paid for with three times the refused calls and a few students who never got an id. The table runs flat out either way, so these only shuffle who waits. **Not adopted.** The worker patch is kept as `docs/experiments/worker_throttle_retry.patch` so the numbers can be reproduced; the production worker is unchanged.

## The smallest change the rehearsal justifies

There is **no code change that makes a simultaneous 60-person burst fast on 25 WCU with no banked capacity**: it costs 46 s of budget whatever the retry policy. What the rehearsal does justify, all small and already done: the page's lost-response handling (3 lines plus a message), the 503 "busy" answer (one handler branch), and the board cache's serve-stale-on-throttle (about 25 lines). In addition, **what to do about the burst itself is an operating decision, not a code change**:

- Do not start the contest with everyone submitting at the same second: have people read the problem first, or stagger the first submissions. In the normal phase nothing was throttled.
- Expect a minute of "busy" messages around a synchronized deadline burst (the freeze). Tell students: "If you see 'busy', press Submit again. It will not be counted twice."
- If you want fewer units per submission, the largest items in order: the limiter slot updates (4.0, 21%), the sweeper marker (4.0, 21%), the per-user list entry (2.0). Removing any of them changes a design decision (rate limit, sweeper, "my submissions"), saves at most about a fifth (46 s becomes about 37 s), and is **not** justified by this rehearsal; I left them.
- Whether the real table absorbs the opening burst from banked capacity is the one thing that could change the picture, and it can only be settled on AWS (M7). If it does, the burst phases here would look like the normal phase.

## Not proven

Anything on AWS (real throttling and burst behaviour, real Lambda start-up and concurrency, SQS batch size 1 on the event source mapping, the visibility/lease values); the simulator's cost rules; more than one contest-length of real time; a real browser at 60-person scale (the 60 are Python threads); the effect of a CDN; whether real students behave like the assumed 2-4 s retry delay.
