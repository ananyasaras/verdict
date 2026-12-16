# Short AWS demo: what is built, what was verified, what is still live-only (updated 2026-12-16)

**Status: BUILT AND VERIFIED LOCALLY. DEPLOYMENT ON HOLD. Nothing was created or called on AWS.** (Terraform `plan`/`apply` were never run: `plan` itself calls AWS.)

## 1. The flow, hop by hop
| Hop | What exists now | Verified how (all local) | Still needs a LIVE AWS check |
|---|---|---|---|
| Browser -> site | `verdict_svc.lambda_entry.api_handler` (Function URL event 2.0 -> `App`), web files + statements inside `api.zip` | `tests/test_lambda_entry.py` (Function URL event shapes); in the **python3.12 Lambda runtime image** with the real zip contents (`tests/test_lambda_image.py`): `/` serves, CSP present, cookie `HttpOnly; Secure; SameSite=Strict` | real Function URL event/response details (cookies array, base64), CORS none, https cookie behaviour, the two-permission requirement for public URLs |
| Sign-up gate | invite code: only its SHA-256 is configured (`VERDICT_INVITE_SHA256`); wrong guesses throttled per environment; login not gated; `scripts/make_invite.py` | unit + browser tests, 3 mutants killed | per-environment counter is weak across many warm environments: relies on a long random code |
| Sessions, accounts | argon2id, server-side sessions (unchanged) | `argon2-cffi` Linux x86_64 cp312 wheels load and hash/verify in the Lambda image | memory use and latency at 512 MB (the 64 MiB figure is the library default, not measured on Lambda); TTL cleanup |
| Submit -> queue | API sends the SQS message (unchanged `App`) | entry-point tests against ElasticMQ | real SQS |
| Queue -> dispatcher | `lambda_entry.dispatcher_handler`: SQS record -> `Worker.process` (claim, lease, conditional complete); reports `batchItemFailures` for busy/missing/infra errors; DLQ records finish as IE | duplicate delivery (sequential and 4 concurrent) -> **one judging, one verdict, one score**; infra failure keeps the message and the retry scores once; garbled record reported; in the Lambda image with the real tests layer at `/opt/verdict/tests` | real event source mapping behaviour (`ReportBatchItemFailures`, `maximum_concurrency = 2`), idle polling cost, redelivery timing |
| Dispatcher -> judge | `backends.LambdaJudge`: `lambda:Invoke` (sync, botocore retries off), maps throttle/timeout/crash/exit-86/bad JSON to a retryable infrastructure error | all failure modes tested with a stand-in Lambda client; real sandbox A+B (WA then AC) through the entry points (`tests/test_lambda_entry_real.py`, local Docker judge behind the client shape) | **the real judge Lambda**: VPC attach, cold start, sandbox syscalls on Lambda, how exit 86 surfaces (assumed `FunctionError`) |
| Result + score | unchanged conditional-write state machine and scoring | A+B: WA then fix -> solved 1, penalty 20, counted once despite 4 deliveries; owner can still read the first attempt | real DynamoDB throttling (25/25), TTL |
| Leaderboard refresh | unchanged `BoardCache` + 2 s polling | board read through the API entry point after each judging | per-environment cache with several warm environments |
| Lost messages | sweeper runs from the API and the dispatcher, at most once a minute per environment (no scheduler) | requeue test + rate-limit test | an idle system with a lost message is not swept until something calls it |
| Bootstrap | `scripts/bootstrap_contest.py` (contest from the tests layer's bundle id; organizer with hidden prompt; idempotent; refuses non-loopback `--endpoint`; asks to type `seed` before touching AWS) | run against DynamoDB Local, twice | a real run |
| Packaging | `scripts/build_app_zips.sh`: `api.zip` 0.42 MB, `dispatcher.zip` 0.04 MB, tests layer 2 KB; limit 50 MB direct upload, no S3 | loaded in `public.ecr.aws/lambda/python:3.12` | real Lambda unzip/import |
| Terraform | `infra/main`: `dynamodb.tf`, `sqs.tf`, `app_iam.tf`, `app_lambda.tf` + the existing judge/VPC | `scripts/check_infra.sh`: `terraform fmt -check` + `validate` (offline) + forbidden-resource scan; `tests/test_infra_static.py` (6 guards) | `plan` and `apply` (need AWS) |
| Teardown | `scripts/teardown.sh` covers the whole stack and lists leftovers (functions, layers, VPC, tables, queues, mappings, log groups, roles, ENIs) | `bash -n` only | a real destroy (never run) |

## 2. Billing eligibility (what is known)
- Account created 2021-07-30 (COSTS.md). `aws freetier get-account-plan-state` returned "Missing data" in an earlier read-only call, so **no evidence it is on the new Free plan**.
- AWS FAQ (read 2026-12-16 via a fetch helper): "You would be ineligible for the Free plan or Free Tier credits if you have an existing AWS account or have previously had one", and "you cannot downgrade your Paid plan to the Free plan". So the "no charges on the Free plan" guarantee very likely does **not** apply to this account.
- Always Free allowances are published (Lambda 1M requests and 400,000 GB-s, DynamoDB 25 RCU/WCU/25 GB, SQS 1M requests per month) but **my remaining balance cannot be read** (the usage API shows no Lambda row), and nothing caps spending above them. AWS Budgets alert, they do not stop usage.
- Unverified costs: VPC-attached Lambda, layer storage, SQS idle polling, EventBridge Scheduler, argon2 memory sizing (larger memory = more GB-s).
- Honest size of the risk: a 60-second demo with a handful of submissions uses seconds of Lambda time against hundreds of thousands of GB-s published. That is arithmetic on published numbers, not a guarantee. A forgotten resource or retry loop is the real exposure.
- **Conclusion: 0 rupees cannot be established. Deployment stays on hold until you decide to accept the residual uncertainty or a safer plan exists.**

## 3. Resources `apply` would create (from `scripts/check_infra.sh`)
| Type | Count | Notes |
|---|---|---|
| aws_dynamodb_table | 1 | provisioned 25/25, no GSI, no PITR, TTL on `ttl`. **If any other DynamoDB table already exists in ap-south-1 the 25/25 allowance is shared: not checked (needs an AWS call).** |
| aws_sqs_queue | 2 | jobs + dead-letter queue, 1-day retention, SQS-managed encryption |
| aws_lambda_function | 3 | api (512 MB, 15 s, public URL), dispatcher (256 MB, 60 s, tests layer), judge (existing design, isolated VPC) |
| aws_lambda_function_url + aws_lambda_permission | 1 + 2 | auth NONE (public), invite code at sign-up |
| aws_lambda_layer_version | 2 | C++ toolchain (34.5 MB), tests (2 KB) |
| aws_lambda_event_source_mapping | 1 (+1 if `dlq_drain_enabled`, default off) | batch 1, max concurrency 2, `enabled` switch |
| aws_iam_role + aws_iam_role_policy | 3 + 3 | api: table + enqueue + own logs; dispatcher: table + queues + invoke judge + own logs; judge: ENI only |
| aws_cloudwatch_log_group | 2 | 7-day retention, ids/outcomes only |
| aws_vpc, aws_subnet, aws_security_group, aws_default_security_group | 1, 2, 1, 1 | the isolated judge network, unchanged |
Never present: S3, NAT, EC2, load balancers, API Gateway, ECR, Cognito, endpoints, KMS keys, Secrets Manager, X-Ray, provisioned/reserved concurrency, EventBridge.

## 4. Runbook (NOT executed; every step needs your approval)
1. `scripts/make_invite.py` -> share the code privately; `export TF_VAR_invite_code_sha256=<hash>`.
2. `scripts/build_cpp_layer.sh` (if absent), `scripts/build_judge_zip.sh`, `scripts/build_app_zips.sh`, `scripts/check_infra.sh`.
3. `scripts/tf.sh plan -out ../../build/demo.tfplan` (first AWS call), review, `scripts/tf.sh apply ../../build/demo.tfplan`.
4. `AWS_PROFILE=verdict .venv/bin/python scripts/bootstrap_contest.py --table verdict --tests-zip build/sample-tests-layer.zip --organizer <name>`.
5. Open `site_url` (terraform output), sign up with the invite, submit A+B, record (docs/RECORDING.md; the page name and flow are identical).
6. **Same day:** `scripts/teardown.sh` and confirm every leftover line is empty. If anything looks wrong (a loop, unexpected invocations): `dispatcher_enabled = false` first, then destroy.

## 5. Teardown details
`scripts/teardown.sh` types `destroy`, retries because Lambda releases VPC network interfaces late, creates placeholder zips if the build outputs are gone (destroy only needs a file to hash), and prints the leftovers listed above. Local state: `~/.verdict-state/main.tfstate` (it holds the invite hash and resource ids: keep it private; delete it after a clean teardown).
