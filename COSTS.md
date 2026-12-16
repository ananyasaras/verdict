# COSTS.md — resource ledger

Rule: no AWS resource is created until its row here has a verified free limit and a source.
Account type: **legacy Free Tier** (account created 2021-07-30; `aws freetier get-account-plan-state` returns "Missing data").
12-month trial offers are therefore **expired**. Only **Always-Free** limits count. Nothing below relies on a 12-month offer.
Last researched: 2026-12-16. Limits come from AWS pages (search-result summaries; re-confirm on the page before each milestone).

| Resource | Used in | Expected use | Free limit | Source | Status |
|---|---|---|---|---|---|
| S3 (state, frontend, tests) | M0+ | < 100 MB | **Not yet verified.** S3 free storage was a 12-month offer, so it is probably expired for this account. | TODO | **Cost check needed.** Expect cents, not $0. Ask before creating the bucket. |
| DynamoDB provisioned | M3 | 25 RCU + 25 WCU total, all tables and GSIs | 25 WCU, 25 RCU, 25 GB, per region, provisioned mode, Standard table class | https://aws.amazon.com/dynamodb/pricing/ | Verified (summary) |
| Lambda | M2+ | see arithmetic below | 1M requests and 400,000 GB-s per month, always free | https://aws.amazon.com/lambda/pricing/ | Verified |
| SQS (+DLQ) | M3 | thousands of requests | 1M requests per month, always free | https://aws.amazon.com/sqs/pricing/ | Verified |
| CloudWatch Logs | M2+ | KBs, 7-day retention | 5 GB combined (ingest, storage, Insights scans) | https://aws.amazon.com/cloudwatch/pricing/ | Verified |
| CloudFront | M4/M5 | small | 1 TB transfer per month, always free, pay-as-you-go. Request allowance not confirmed. | https://aws.amazon.com/cloudfront/pricing/ | Partial. Do not use flat-rate plans. |
| VPC, private subnets, no NAT/endpoints | M2 | none | Lambda VPC attachment charge: **unverified**. The docs I could read are silent. | https://docs.aws.amazon.com/lambda/latest/dg/configuration-vpc.html | **Blocked until resolved** |
| Lambda function URLs | M3 | small | no separate charge (to verify) | TODO | Pending |
| API Gateway, ECR, Cognito | - | none | - | - | **Not planned. Ask first.** |

## Lambda arithmetic (2 h contest, 100 people)
TODO in M2 once judge memory and duration are measured. Do not estimate before measuring.

## DynamoDB capacity plan
TODO in M3/M4: single table, total 25 RCU / 25 WCU across table and GSIs.
