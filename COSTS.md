# COSTS.md — resource ledger

Rule: no AWS resource is created until its row here has a verified free limit and a source.
Account type: **legacy Free Tier** (account created 2021-07-30; `aws freetier get-account-plan-state` returns "Missing data").
12-month trial offers are therefore **expired**. Only **Always-Free** limits count. Nothing below relies on a 12-month offer.
Last researched: 2026-12-16. Limits come from AWS pages (search-result summaries; re-confirm on the page before each milestone).

| Resource | Used in | Expected use | Free limit | Source | Status |
|---|---|---|---|---|---|
| **S3: BANNED (user decision 2026-12-16)** | - | none | not free for this legacy account | - | **Never create.** See "Designs without S3" below. |
| DynamoDB provisioned | M3 | 25 RCU + 25 WCU total, all tables and GSIs | 25 WCU, 25 RCU, 25 GB, per region, provisioned mode, Standard table class | https://aws.amazon.com/dynamodb/pricing/ | Verified (summary) |
| Lambda | M2+ | see arithmetic below | 1M requests and 400,000 GB-s per month, always free | https://aws.amazon.com/lambda/pricing/ | Verified |
| SQS (+DLQ) | M3 | thousands of requests | 1M requests per month, always free | https://aws.amazon.com/sqs/pricing/ | Verified |
| CloudWatch Logs | M2+ | KBs, 7-day retention | 5 GB combined (ingest, storage, Insights scans) | https://aws.amazon.com/cloudwatch/pricing/ | Verified |
| CloudFront | M4/M5 | small | 1 TB transfer per month, always free, pay-as-you-go. Request allowance not confirmed. | https://aws.amazon.com/cloudfront/pricing/ | Partial. Do not use flat-rate plans. |
| VPC, isolated subnets, no NAT/endpoints/public IPv4 | M2 | 1 VPC, 2 subnets, 1 SG | **Still unverified (2nd attempt 2026-12-16).** The Lambda FAQ, VPC pricing page and Lambda networking docs have no sentence saying VPC attachment is free. VPC pricing page lists as billed: NAT gateway-hours, public IPv4, interface endpoints. Gateway endpoints are free. It lists no charge for VPC/subnets/SGs, but does not say free. An unverified *summary* of the Lambda pricing page claims VPC use with Event functions "will incur additional charges" (probably data transfer, not checked verbatim). | https://aws.amazon.com/vpc/pricing/ , https://aws.amazon.com/lambda/pricing/ | **ASK USER before creating** |
| Lambda layer (C++ toolchain) | M2 | 34.5 MB zip, 97 MB unzipped | Lambda code storage allowance not yet verified; 50 MB direct-upload limit and 250 MB unzipped limit are respected | https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html | Verify storage free allowance |
| Lambda function URLs | M3 | small | no separate charge (to verify) | TODO | Pending |
| API Gateway, ECR, Cognito | - | none | - | - | **Not planned. Ask first.** |

## Lambda arithmetic (2 h contest, 100 people)
TODO in M2 once judge memory and duration are measured. Do not estimate before measuring.

## DynamoDB capacity plan
TODO in M3/M4: single table, total 25 RCU / 25 WCU across table and GSIs.

## Designs without S3 (user rule: zero S3 cost)
- **Terraform state:** local, in `~/.verdict-state/` (outside the repo, never committed, back it up by hand). Costs: no remote state and no locking. Only one person and one machine apply, so that is acceptable. M6 CI will need another answer (ask the user then; e.g. HCP Terraform free tier is an external service).
- **Frontend:** the built SPA is served by the `api` Lambda function URL, with CloudFront caching in front. No S3 origin.
- **Lambda code and layers:** Terraform uploads zips directly (<= 50 MB zipped, no S3 hop). Risk for M2: a C++ toolchain may not fit in 50 MB. Alternatives are a trimmed toolchain or an ECR image, and ECR needs your approval first.
- **Hidden tests:** DynamoDB items (400 KB limit each) or baked into the dispatcher zip at deploy time. Decide in M4 against the 25 RCU limit.

## M2 deployment budget (prepared, not applied): see docs/M2_DEPLOY_PLAN.md
- <= 6 invocations, <= 180 GB-s worst case (400,000 free), same-day destroy, VPC attachment cost still UNVERIFIED.
- Account Lambda concurrency limit is 10, so reserved concurrency is impossible; cap in SQS mapping (M3).
