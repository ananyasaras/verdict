# COSTS.md — resource ledger

Rule: no AWS resource is created until its row here has a verified free limit and a source.
Account type: **legacy Free Tier** (created 2021-07-30; `aws freetier get-account-plan-state` returns "Missing data"). 12-month trial offers are
expired for planning purposes; only **Always-Free** limits are relied on. **S3 is banned** (owner decision 2026-12-16).

**How to read the "Allowance" columns.** *Published* = what AWS documents as the free allowance. *Our remaining balance* = what is left for THIS account
this month. Those are different things and we only know the first. The Free Tier usage API lists only services with recorded usage, so for most
rows our balance is **UNKNOWN**; "assumed full" means "no usage recorded, not proven".

Last researched: 2026-12-16. Published limits come from AWS pages via search-result summaries, to be re-read on the page before each deployment.

| Resource | Used in | Expected use | Published always-free allowance | Our remaining balance | Source | Status |
|---|---|---|---|---|---|---|
| **S3** | none | none | not relied on | n/a | - | **BANNED. Never create.** |
| DynamoDB provisioned | M3+ | 25 RCU + 25 WCU total, all tables and GSIs (we use no GSIs) | 25 WCU, 25 RCU, 25 GB, per region, provisioned mode, Standard class | no DynamoDB usage recorded; **unknown** | https://aws.amazon.com/dynamodb/pricing/ | Published limit confirmed (summary). Balance unknown. |
| **Lambda** | M2+ | see below | **1M requests and 400,000 GB-seconds per month** (published, aggregate x86 + Arm) | **UNKNOWN.** 0 functions exist, but the Free Tier API returns no Lambda row, so we cannot read what is left this month. "Full" is an assumption. | https://aws.amazon.com/lambda/pricing/ | Published limit confirmed. **Balance unverified.** |
| SQS (+DLQ) | M3 | thousands of requests + idle polling (see below) | 1M requests per month | unknown (no SQS usage recorded) | https://aws.amazon.com/sqs/pricing/ | Published limit confirmed (summary). Balance unknown. |
| CloudWatch Logs | none planned | judge writes none | 5 GB combined (ingest, storage, Insights scans) | unknown | https://aws.amazon.com/cloudwatch/pricing/ | Published limit confirmed (summary) |
| CloudFront | M4/M5 | small | 1 TB transfer per month pay-as-you-go. Request allowance not confirmed. | unknown | https://aws.amazon.com/cloudfront/pricing/ | Partial. No flat-rate plans. |
| **Lambda in a VPC** (VPC, 2 subnets, SG, Hyperplane ENIs) | M2 | 1 VPC, 2 subnets, 1 SG | **No published statement that it is free.** VPC pricing page bills NAT gateway-hours, public IPv4, interface endpoints; gateway endpoints free; no charge listed for VPC/subnets/SGs. An unverified summary of the Lambda pricing page says VPC use with Event functions "will incur additional charges". | n/a | https://aws.amazon.com/vpc/pricing/ , https://aws.amazon.com/lambda/pricing/ | **UNVERIFIED. Not created. Owner decides.** |
| Lambda layer + code storage (~35 MB) | M2 | 34.5 MB layer + 8 KB code | free storage allowance **not verified** (I recall 75 GB; unconfirmed). The account quota (300 GB) is a quota, not an allowance. | unknown | https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html | **UNVERIFIED** |
| Free Tier / Service Quotas APIs (my read-only calls) | - | a few calls | believed free, not verified from a pricing page | - | - | Unverified, negligible |
| Cost Explorer API | - | **never called** | billed $0.01 per request | - | - | Avoided |
| **API/dispatcher Lambdas + Function URL** | demo | a few dozen invocations | Lambda always-free allowance (above); **Function URL: no separate charge found on the Lambda pricing page, summary-based, unverified**; 512 MB API means up to 4x the GB-s of a 128 MB function | unknown | https://aws.amazon.com/lambda/pricing/ | Built and validated offline. **Not created.** |
| **DynamoDB table (app)** | demo | 25/25 provisioned, TTL on | published always-free 25/25; **shared with any other table in the region: not checked** | unknown | https://aws.amazon.com/dynamodb/pricing/provisioned/ | Not created |
| **SQS + DLQ, event source mapping** | demo | a handful of messages | 1M requests/month; **mapping idle polling unverified** (switch `dispatcher_enabled` off between sessions) | unknown | https://aws.amazon.com/sqs/pricing/ | Not created |
| **CloudWatch Logs (api, dispatcher)** | demo | tiny (ids, outcomes) | 5 GB combined | unknown | https://aws.amazon.com/cloudwatch/pricing/ | Not created; 7-day retention |
| API Gateway, ECR, Cognito | - | none | - | - | - | **Not planned. Ask first.** |

## Lambda arithmetic (published allowance vs. planned use)
- M2 smoke run (prepared, NOT applied): at most 6 invocations; worst case 6 x 30 s x 1 GB = **180 GB-s**; realistic about 9 GB-s. Against the *published* 400,000 GB-s that is 0.045% worst case. Whether those 400,000 are all still available to us is unknown.
- 2-hour, 100-person contest estimate: TODO. It needs real measured judge durations from real Lambda (M2/M7). Not estimating before measuring.

## DynamoDB capacity (PAPER arithmetic, not measured on AWS; DynamoDB Local does not enforce capacity)
Single table, provisioned 25 RCU / 25 WCU, **no GSIs** (an index would share the same 25/25 and double write costs). Rules used: 1 WCU = one write of up to 1 KB; transactional writes cost 2x; 1 RCU = one strongly consistent read of up to 4 KB (unverified recollection of the pricing rules).
Per submission with a 5 KB source (typical contest solutions are 1-5 KB), including the sweeper's marker item:
| Step | Operation | WCU | RCU |
|---|---|---|---|
| submit | transaction: META (<1 KB) + SRC (5 KB) + PEND marker + USUB list entry + LIM slot (each <1 KB) | 2 x (1 + 5 + 1 + 1 + 1) = **18** | 0.5 (limiter pre-check, eventual) |
| claim | update META | 1 | 0 |
| fetch source | get SRC (strongly consistent) | 0 | 2 |
| complete | get META, get standings, then transaction: META update + marker delete + LIM slot release + standings put | 2 x (1 + 1 + 1 + 1) = **8** | 1 + 1 |
| total | | **about 27 WCU** (21 with a 2 KB source) | **about 4.5 RCU** (3.5 with 2 KB), plus about 1.2 RCU of page polling |
- Sustained at 25 WCU/s: roughly **0.93 submissions/second** (about 55/minute) at 5 KB, 1.19/s at 2 KB (recomputed after the per-user list entry and the burst-fairness limiter slot; see docs/BURST_FAIRNESS.md and scripts/capacity_model.py). Writes, not reads and not the judge, are the binding limit. Burst: DynamoDB can spend up to 5 minutes of unused provisioned capacity, so a 100-submission opening burst (about 2,100 WCU) is plausible but **not proven**; M7 must measure throttling on real DynamoDB.
- **60-person rehearsal (LOCAL, simulated 25/25, no banked burst; docs/REHEARSAL.md):** one submission cost **19.1 write units** with sources of a few hundred bytes (21 at 2 KB, 27 at 5 KB), so a synchronized burst of 60 needs about **46 s** of the table's write budget; the normal phase (about 0.3 submissions/s) used about 25-29% of it; reads were about 13 of 25 units/s in a burst. The simulation's cost rules are unverified against AWS and it models no burst bank, so it is a worst case.
- The limiter (per-contestant outstanding-submission slot) costs +4 WCU per submission (+2 on submit, +2 on complete) and 0.5 RCU on submit; the optional minimum interval costs nothing extra (same item, same update). Refusals cost 0 database calls inside a 2 s in-process memo (MEASURED on DynamoDB Local: 60 refusals, 0 calls). Without the memo and caches the same flood cost about 5,130 calls versus about 309 (local, 1 run each).
- **One fast flooder with only the outstanding limit can still use about 85-108% of the table's write capacity (PROJECTED from a measured 1 accepted submission/s); the minimum interval cuts that to about 10%. docs/BURST_FAIRNESS.md.**
- The marker costs +4 WCU per submission (+2 on submit, +2 on complete). That is the price of making stuck submissions findable.
- The per-user list entry (USUB) lets a contestant list their own submissions without a GSI or a scan: +2 WCU per submission. Reading the list: one strongly consistent Query (about 1 RCU) + a batch get of up to 10 META items (about 10 RCU, strongly consistent so a contestant sees what they just submitted). The page loads the list ONCE per tab open (plus a Refresh button) and then polls only rows still judging, one GetItem (about 1 RCU) each every 3 s. An earlier draft polled the whole list every 3 s: about 20 RCU per poll per open tab, which would have used the whole read budget with a few dozen contestants. Fixed before anything was deployed; still unmeasured on real DynamoDB. The submit form polls its one submission every 2 s (about 0.5 RCU/s per judging contestant).
- Leaderboard: one refresh reads every user row (measured on DynamoDB Local: 2.5 RCU for 100 tiny rows; real rows with long ledgers are larger) at most once per cache TTL per warm Lambda environment.
- Source sits in its own item on purpose: an update is billed on item size, so a 10 KB source inside META would make every status update cost 10 WCU instead of 1.

### Sweeper read cost (how it finds stuck submissions)
It Queries the `PEND` partition (strongly consistent) for markers older than the grace period. No scan, no GSI.
| Approach | Reads | Verdict |
|---|---|---|
| **Query of overdue markers** (chosen) | markers are about 150 B. Nothing overdue: the emulator reported 0 RCU; AWS's per-Query minimum is, as I recall, 1 RCU strongly consistent (unverified), so I budget **1 RCU per sweep**. 20 overdue: emulator reported 1.0 RCU. Worst case at the default cap of 500 markers: about 19 RCU for that one sweep. | **Fits.** Sweeping every 30 s at 1 RCU = 0.033 RCU/s = 0.13% of the 25 RCU budget. |
| Table scan with a filter on status | reads every item including 5 KB sources. Emulator-reported: **408 RCU** for one consistent scan of only 300 submissions (about 2,700 for 2,000). | Rejected: one scan costs 16 s of the whole read budget. |
| Sparse GSI on pending | cheap reads, but eventually consistent, extra write per status change, and its capacity is carved out of the same 25/25 (a throttled GSI can throttle table writes). | Rejected |
Emulator numbers are DynamoDB Local's reported capacity units, not AWS billing. Known limit: the sweeper reads oldest-first and caps at 500 markers per sweep, so more than 500 unfinished old submissions at once could delay newer ones. That would mean the system is already failing.
- **Design alarm for M4:** hidden tests must NOT be fetched from DynamoDB per judging (see docs/adr/0001-hidden-test-loading.md).

## SQS request arithmetic (unverified details)
Per submission: 1 send + 1 receive + 1 delete = 3 requests, plus duplicates. 100 users x 10 submissions = about 3,000 requests: trivial. **The risk is idle polling:** Lambda's SQS event source mapping polls continuously, and every poll counts as a request even when empty. I have not verified the poll rate. If the mapping runs 24/7 it could consume a large part of the 1M monthly allowance. Plan: create the mapping only for the contest window, or disable it between tests. Verify before M3 deployment.

## Designs without S3 (owner rule: zero S3 cost)
- **Terraform state:** local, `~/.verdict-state/main.tfstate` (outside the repo, never committed; back it up by hand). No remote state or locking. M6 CI needs another answer (ask then).
- **Frontend:** served by the `api` Lambda function URL, optionally cached by CloudFront. No S3 origin.
- **Lambda code and layers:** Terraform uploads zips directly (<= 50 MB zipped, no S3 hop). The C++ toolchain layer is 34.5 MB zipped, so it fits; ECR is not needed.
- **Hidden tests:** packaged in the dispatcher zip at deploy time, or DynamoDB with warm-memory caching. Decide in M4.

## M2 deployment budget (prepared, NOT applied): see docs/M2_DEPLOY_PLAN.md
- At most 6 invocations, at most 180 GB-s worst case, same-day destroy. VPC attachment cost and our remaining Lambda balance are both UNVERIFIED.
- Account Lambda concurrency limit is 10, so reserved concurrency is impossible; cap concurrency in the SQS event source mapping (M3).
