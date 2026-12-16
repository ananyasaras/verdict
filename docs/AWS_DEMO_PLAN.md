# Short AWS demo: trace, gaps, resources, billing, teardown (2026-12-16)

**Status: ON HOLD. Nothing was created or called on AWS. Read from local files only (code, Terraform, COSTS.md, M2 plan).**
Reason for the hold: a spending limit of 0 rupees **cannot be established for this account** (see "Billing eligibility").

## 1. The browser flow on AWS, hop by hop
| Hop | Local (verified on this machine) | Written for AWS? | What is missing |
|---|---|---|---|
| Browser -> frontend | `App` serves `/`, `/app.js`, `/style.css`, `/favicon.svg` with CSP | `lambda_api.py` converts a Function URL event (payload v2.0) to `App.handle` and back; **tested only with hand-made events** | No Lambda entry module that builds `Store/Queue/Sessions/App` from environment variables; static files and statements must be in the zip; Terraform for the function and its URL |
| Sign in / sign up | argon2id, DB-backed sessions, lockout, tests + real Chromium | same code | `argon2-cffi` must be packaged as a Linux x86_64 py3.12 wheel (not tried). Hashing needs about 64 MiB per call (argon2 default; my reading of the library, not measured here), so the API function needs well over 128 MB. DynamoDB table needs **TTL enabled on `ttl`** (not in Terraform; sessions are also checked against `expires`, so correctness does not depend on it) |
| Enter contest, submit | `POST /api/enter`, `POST /api/submissions`, 10 s cooldown | same code | contest and problem must be **seeded** in DynamoDB; the local organizer tool is loopback-only, so a one-off AWS bootstrap script is needed |
| DynamoDB | DynamoDB Local, file-backed, conditional writes, simulated 25/25 throttle | same `Store` (boto3) | Terraform table (provisioned 25/25, no GSI, on-demand off). **Real throttling and burst behaviour never observed** |
| SQS delivery | ElasticMQ: queue, DLQ, redrive, visibility timeout | `queueing.py` uses boto3 | Terraform queue + DLQ; event source mapping with `maximum_concurrency` (account Lambda concurrency limit is 10 and none can be reserved); idle-polling request cost **unverified** |
| Dispatcher -> judge | in-process `Worker` + `ContainerJudge` (real sandbox, Docker, Lambda base image) | **no dispatcher handler and no Lambda-invoke backend exist** (`grep invoke` finds nothing) | SQS-event handler that calls `Worker.process`; `LambdaJudge` backend using `lambda:Invoke`; hidden tests packaged per ADR 0001 |
| Judge Lambda | C++17 smoke test passed in the Lambda base image + toolchain layer (not on real Lambda) | Terraform for VPC (no egress), role, layer, function: **saved plan, never applied** | A real invocation: cold start, real timings, whether the sandbox syscalls work on Lambda, whether VPC attachment is free |
| Result storage | conditional-write state machine, lease token, sweeper | same | where the sweeper runs (EventBridge Scheduler cost unverified, or inside the dispatcher) |
| Leaderboard refresh | `BoardCache` + 2 s polling, freeze rules, tests | same code | cache is per warm Lambda environment: behaviour with several environments untested |
| Access control | none for the public URL | none | a Function URL with auth NONE is public to the internet. **Proposed, not built:** an invite code required by `/api/register` (env var), plus a per-IP limit on register/login |

## 2. Billing eligibility (what is known)
- Account created 2021-07-30 (COSTS.md). `aws freetier get-account-plan-state` returned "Missing data" in an earlier read-only call, so **no evidence it is on the new Free plan**.
- AWS FAQ (read 2026-12-16 via a fetch helper): "You would be ineligible for the Free plan or Free Tier credits if you have an existing AWS account or have previously had one", and "you cannot downgrade your Paid plan to the Free plan". So the "no charges on the Free plan" guarantee very likely does **not** apply to this account.
- Always Free allowances are published (Lambda 1M requests and 400,000 GB-s, DynamoDB 25 RCU/WCU/25 GB, SQS 1M requests per month) but **my remaining balance cannot be read** (the usage API shows no Lambda row), and nothing caps spending above them. AWS Budgets alert, they do not stop usage.
- Unverified costs: VPC-attached Lambda, layer storage, SQS idle polling, EventBridge Scheduler, argon2 memory sizing (larger memory = more GB-s).
- Honest size of the risk: a 60-second demo with a handful of submissions uses seconds of Lambda time against hundreds of thousands of GB-s published. That is arithmetic on published numbers, not a guarantee. A forgotten resource or retry loop is the real exposure.
- **Conclusion: 0 rupees cannot be established. Deployment stays on hold until you decide to accept the residual uncertainty or a safer plan exists.**

## 3. Proposed resources (NOT created)
| # | Resource | Count |
|---|---|---|
| 1 | DynamoDB table `verdict`, provisioned 25 RCU / 25 WCU, TTL on `ttl`, no GSI, no backups/PITR | 1 |
| 2 | SQS queue + dead-letter queue | 2 |
| 3 | Lambda `verdict-api` (zip, 512 MB+, Function URL, auth NONE + invite code) | 1 |
| 4 | Lambda `verdict-dispatcher` (zip, SQS event source mapping, max concurrency 2-3, hidden-test layer) | 1 + mapping |
| 5 | Lambda `verdict-judge` + C++ layer + isolated VPC (VPC, 2 subnets, 2 SGs), as already planned | 1 + layer + 5 network items |
| 6 | IAM roles (api, dispatcher, judge) with least-privilege policies | 3 |
| 7 | CloudWatch log groups, 7-day retention, never log source (optional; off in the plan so far) | 0-3 |
| Never | S3, NAT, EC2, load balancers, API Gateway, ECR, Cognito, interface endpoints, KMS keys, Secrets Manager, X-Ray, provisioned concurrency | 0 |

## 4. Work needed before a demo deployment (all can be done and tested locally first)
1. API Lambda entry module + zip builder (with argon2 wheel, web files, statements).
2. Dispatcher handler + `LambdaJudge` backend + local tests with a fake Lambda client.
3. Terraform for items 1-6 and an updated `scripts/teardown.sh`; `terraform plan` only.
4. Invite-code gate and per-IP limits on register/login (local tests).
5. AWS bootstrap script (seed contest, create organizer with a hidden prompt), tested against DynamoDB Local.
6. After approval: apply, run the recording flow once, record, destroy.

## 5. Teardown (to be extended before use; the current script only covers the judge stack)
1. `scripts/teardown.sh` (types `destroy`): terraform destroy, retried because Lambda releases VPC network interfaces asynchronously.
2. Leftover checks that must all print nothing: Lambda functions and layers, DynamoDB tables, SQS queues, log groups, event source mappings, VPCs tagged verdict, Lambda VPC ENIs, IAM roles named verdict*.
3. Delete the local state file copy only after the checks pass. Target: destroyed the same day.
