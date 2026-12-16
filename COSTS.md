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
| API Gateway, ECR, Cognito | - | none | - | - | - | **Not planned. Ask first.** |

## Lambda arithmetic (published allowance vs. planned use)
- M2 smoke run (prepared, NOT applied): at most 6 invocations; worst case 6 x 30 s x 1 GB = **180 GB-s**; realistic about 9 GB-s. Against the *published* 400,000 GB-s that is 0.045% worst case. Whether those 400,000 are all still available to us is unknown.
- 2-hour, 100-person contest estimate: TODO. It needs real measured judge durations from real Lambda (M2/M7). Not estimating before measuring.

## DynamoDB capacity (PAPER arithmetic, not measured; DynamoDB Local does not enforce capacity)
Single table, provisioned 25 RCU / 25 WCU, **no GSIs** (indexes would share the same 25/25). Billing rules used: 1 WCU = one write of up to 1 KB; transactional writes cost 2x; 1 RCU = one strongly consistent read of up to 4 KB.
Per submission with a 5 KB source (typical contest solutions are 1-5 KB):
| Step | Operation | WCU | RCU |
|---|---|---|---|
| submit | transaction: META (<1 KB) + SRC (5 KB) | 2 x (1 + 5) = **12** | 0 |
| claim | update META | 1 | 0 |
| fetch source | get SRC (strongly consistent) | 0 | 2 |
| complete | get META, get standings, then transaction (META update + standings put) | 2 x (1 + 1) = **4** | 1 + 1 |
| total | | **about 17 WCU** | **about 4 RCU** |
- Sustained at 25 WCU/s: roughly 1.5 submissions/second (about 88/minute). Burst: DynamoDB can spend up to 5 minutes of unused provisioned capacity, so a 100-submission opening burst (about 1,700 WCU) is plausible but **not proven**; M7 must measure throttling on real DynamoDB.
- Source sits in its own item on purpose: an update is billed on item size, so a 10 KB source inside META would make every status update cost 10 WCU instead of 1.
- **Design alarm for M4:** hidden tests must NOT be fetched from DynamoDB per judging. An item can be up to 400 KB = up to 100 RCU per strongly consistent read, which alone would exceed the 25 RCU/s budget in a burst. Tests must be cached in the dispatcher's warm memory or packaged into its deployment zip at deploy time (never committed to git, never in S3).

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
