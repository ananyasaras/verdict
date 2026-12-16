# Burst fairness (local): limits, measurements, projected AWS usage

**Everything marked MEASURED ran on this machine**: DynamoDB Local, ElasticMQ, the real sandboxed judge in 4 Docker containers, simulated browsers (Python threads making the page's HTTP requests). Nothing ran on AWS. **PROJECTED** means arithmetic from documented capacity rules that I have not verified against AWS here (`scripts/capacity_model.py`). Raw results: `docs/measurements/burst_local.json`; summary: `python3 scripts/summarize_burst.py`. Re-run: `VERDICT_BURST_REPS=3 VERDICT_BURST_OUT=docs/measurements/burst_local.json .venv/bin/pytest tests/test_burst.py -s`.

## What was built
| Rule | Behaviour | Safe retry |
|---|---|---|
| **At most 2 submissions waiting or running per contestant** (contest setting `max_outstanding`, default 2) | The slot is taken inside the submit transaction (condition: fewer than the limit) and released inside the verdict transaction, so it cannot be raced past and cannot leak on any normal path (AC/WA/CE/IE/too-large/dead-letter all release). A leaked slot is reclaimed after 10 minutes. | A retry of an accepted submission (same `client_id`) returns the same submission; it is checked **before** the limit, so it is never refused for counting its own slot. |
| **Optional minimum interval between submissions** (contest setting `min_interval_s`, **default 0 = off**) | Same limiter update, so **no extra writes**. | Same exemption, including the most recent accepted submission and any earlier one (looked up on the refusal path). |
| Refusals are nearly free | 0.5 RCU pre-check; a refusal is confirmed with one consistent read; then an in-process 2 s memo refuses with **zero** database calls. Contest and registration lookups are cached 5 s. | The memo never blocks a retry of an accepted id. |

What a contestant sees (screenshot: `docs/measurements/ui_limit_message.png`, taken from the real page in headless Chromium):
> You already have 2 submissions waiting to be judged (the limit is 2 at a time). Wait for a verdict, then submit again. Your code is still in the box.

With the interval on: "Please wait 7 more seconds before submitting again. Your code is still in the box." (exact: it comes from the rule, not a prediction; also sent as `Retry-After`.)

## MEASURED locally (3 repetitions each, same seeds; 4 judge workers; ordinary users submit within a 3 s window and poll like the page does)
Ordinary contestants only. Times in seconds.

| Scenario | Wait until judging starts: median / p90 / max | Wait until verdict recorded: median / p90 / max | Flooder: attempts / accepted / refused |
|---|---|---|---|
| **A** 60 contestants, one submission each, no flooder | 0.03 / 0.28 / 0.43 | 0.13 / 0.47 / 0.68 | - |
| **B** 59 + 1 flooder (100+ CPU-burning submissions), **no limiter** | **26.6 / 27.0 / 27.2** | **26.7 / 27.1 / 27.3** | 103 / 103 / 0 |
| **C** same flood, **limit of 2 outstanding** | 0.22 / 0.49 / 0.58 | 0.34 / 0.59 / 0.68 | about 1,520 / 20 / about 1,500 |
| **E** same flood, limit of 2 **plus 10 s interval** | 0.14 / 0.44 / 0.66 | 0.28 / 0.59 / 0.80 | about 1,520 / 2 / about 1,520 |

Before/after for the flood: ordinary contestants waited **about 27 s** for a verdict without the limiter and **about 0.3 s** with it (A, with no flooder at all, is 0.13 s).

**Nothing lost, nothing scored twice** (all 15 runs): every accepted submission reached DONE exactly once; ledger entries = scoring verdicts = sum of standings versions; the board equals a recomputation from raw submission records; no judge redelivery occurred; no slot was left behind; refused requests left no submission record. (Accepted: A 60, B 162, C 79, E 61 per run.)

**What the page shows vs when the verdict exists.** With the page's polling (first poll after 2 s) the verdict is first *seen* at about 2.0 s in A/C/E even though it exists at about 0.1-0.3 s. Polling granularity, not judging, sets what a contestant perceives when the system is idle.

## MEASURED call counts (DynamoDB Local) per accepted submission
Submit: about 3 calls (participant + limiter pre-check + the transaction; contest is cached). Judging: 5 calls (claim, get source, get meta, get standings row, completion transaction). Each page poll: 1 call. Leaderboard refresh: 3 calls. A refused submission inside the 2 s memo: **0 calls** (tested). Flood C: about 1,520 attempts produced about 309 submit-path calls in total, against about 5,130 before the memo and caches existed (first measurement of this same scenario, 1 run).
The emulator **under-reports transactional write units** (about 2 WCU for a 5-item transaction), so write capacity below is PROJECTED from the documented rules, not read from the emulator. Its read units matched the rules (1 per consistent read, 0.5 per eventual).

## PROJECTED AWS usage (provisioned 25 RCU / 25 WCU for the whole table)
Per accepted submission (5 KB source / 2 KB source): **27 / 21 WCU** (submit 18 / 12, claim 1, completion 8; the limiter adds 4 WCU: one slot item in each transaction) and about **4.5 / 3.5 RCU** for judging plus about **1.2 RCU** of polling for a verdict that takes about 3 s (polls: every 2 s for 10 s, then every 5 s; eventually consistent, 0.5 RCU each). Leaderboard: about 4.5 RCU per refresh per warm environment, at most once per 5 s: under 1 RCU/s per environment, independent of how many people watch.
- **Writes are the binding limit**, not reads and not the judge: 25 / 27 = **about 0.93 submissions/s sustained** (1.19/s at 2 KB). Reads allow about 3.9/s.
- **A burst of 60 simultaneous submissions** needs about 1,260-1,620 WCU = **50-65 s of the write budget** if no banked burst capacity is available (DynamoDB may bank up to about 5 minutes of idle capacity; I have not verified that for this table or account). If it is not available, contestants would wait about a minute for verdicts, because of throttling and retries, not because of judging. Reads for the same burst: about 280-340 RCU, about 11-14 s.
- **The outstanding limit alone does not protect the write budget from a fast flooder.** In C the flooder got 20 submissions in 20 s through (1/s) because each one finished quickly and freed its slot: PROJECTED 21-27 WCU/s, i.e. **85-108% of the whole table's write capacity** from one contestant. With the 10 s interval (E): 2 accepted in 20 s, about 0.1/s, PROJECTED about 2-3 WCU/s (about 10%). **That is why I built the interval and recommend turning it on** (see below).
- Realistic contest size (writes, 5 KB sources, peak = 3x average, no banked burst; **the 3x is my assumption**): one submission per person every 10 min: about 186 contestants; every 5 min: about 93; every 2 min: about 37. **A 60-person contest at one submission per person per 5 minutes peaks at about 0.6/s, about 65% of the write budget.** A synchronized burst at the start or end (everyone at once) is the case that does not fit without banked capacity.

## Wait-time estimate: NOT added
I tested the obvious one, `jobs ahead x mean job time / workers`, after the fact:
- With the limiter on and short jobs (A, C, E) it is accurate (median error 0.02-0.15 s) but the waits are under a second, so there is nothing worth telling a contestant.
- Without the limiter (B) it is useless: median error about 22 s when it has to learn the job time, about 5 s even when given the true mean, because the queue held a mix of long and short jobs.
- In a deep queue (D: 60 simultaneous, **synthetic** 1.0 s jobs on 4 workers, median verdict 7.7 s, max 14.7 s) it is accurate **only if the job time is known in advance** (median error 0.3 s); it cannot learn it, because nothing has finished when the burst arrives.
So the estimate depends on the real job time and judge concurrency on Lambda, which are exactly what has not been measured (deployment is on hold). Contestants see "Judging...". Reconsider once real Lambda timings exist.

## Decisions that change what contestants see (yours to confirm)
1. **Limit of 2 outstanding submissions** (on by default). Needed: without it one contestant delayed everyone by about 27 s in the measurement.
2. **Minimum interval: built, default OFF.** It is the thing that protects the write budget from a fast flooder, but it blocks an honest contestant from fixing a typo within N seconds. I suggest 10 s; set `min_interval_s` on the contest to enable.
3. **A refusal can repeat for up to 2 s.** After a refusal, a retry within 2 s is refused from memory even if a verdict has just freed a slot (same message). Shorter memo = more database reads under a flood. Lengthening the polling-free window is the cost of cheap refusals.

## Not proven
Anything on real DynamoDB/SQS/Lambda (throttling, retries, burst capacity, real job times, SQS batch size must be 1 on the event source mapping), more than 4 workers, more than 60 users, and behaviour over a whole contest. The flooder here is a script that never sleeps; a smarter one that stays at the limits (2 outstanding, one every 10 s) is the intended steady state, not an attack. Per-IP limits, many accounts, and an organizer-side "pause this user" are not built.
