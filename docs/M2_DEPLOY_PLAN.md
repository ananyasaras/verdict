# M2 deployment plan (PREPARED, NOT APPLIED)

**M2 status: local C++17 smoke test passed; AWS deployment and billing unverified.** `terraform apply` is on HOLD by the owner. The saved plan (`build/m2.tfplan`) is kept; re-plan before any apply if the zips or code changed.

Status 2026-12-16: nothing in AWS has been created. `terraform plan` was run (read-only API calls) and saved locally.
**Awaiting the owner's decision on pricing before any `apply`.** Scope of the first deployment: ONE trusted C++17 smoke-test
submission (`tests/smoke/cpp17_smoke.cpp`). No escape/attack code and no public submissions in this milestone step.

## Result so far
**C++17 smoke test: passed locally in the Lambda base image** (`public.ecr.aws/lambda/python:3.12` + the toolchain layer mounted at `/opt`,
runtime interface emulator, non-root uid 993, read-only rootfs). Verdict AC x3, 0.85–1.3 s per invocation, nearly all of it g++.
This is NOT a Lambda result: no real Lambda, no VPC, no real cold start. Real-Lambda numbers are still unmeasured.

## What `apply` would create (9 Terraform resources, region ap-south-1)
| # | Resource | Notes |
|---|---|---|
| 1 | `aws_vpc.judge` 10.77.0.0/16 | DNS support OFF (VPC resolver can resolve public names = exfil channel). No IGW. |
| 2-3 | `aws_subnet.judge[0..1]` | ap-south-1a/1b, no public IPs |
| 4 | `aws_security_group.judge` | no ingress, no egress rules |
| 5 | `aws_default_security_group.lockdown` | adopts the VPC's default SG and strips all rules |
| 6 | `aws_iam_role.judge` | trust: lambda.amazonaws.com |
| 7 | `aws_iam_role_policy.eni_only` | six `ec2:*NetworkInterface*`-type actions (needed by Lambda for VPC attach) + explicit Deny of the same when the caller is the function's own code. No logs, S3, DynamoDB, SQS. |
| 8 | `aws_lambda_layer_version.cpp` | 34.5 MB zip, direct upload |
| 9 | `aws_lambda_function.judge` | python3.12, x86_64, 1024 MB, 30 s timeout, 512 MB /tmp, VPC-attached, no env vars |

Created implicitly by AWS (no Terraform resource): the VPC's main route table (local route only) and default network ACL;
Lambda-managed ("Hyperplane") network interfaces in the two subnets while the function exists.
**Deliberately not created:** S3, NAT, Elastic IP, internet gateway, any VPC endpoint, log group, reserved/provisioned concurrency, X-Ray, function URL, API Gateway, ECR, Cognito.

## Limits on the first deployment
- **Invocations: at most 6 in total** (1 cold + up to 5 warm), all with the same trusted smoke event, from my machine via `aws lambda invoke`.
- **Worst case compute:** 6 x 30 s x 1 GB = **180 GB-s** (Lambda always-free: 400,000 GB-s/month, so 0.045%). Realistic: about 6 x 1.5 s x 1 GB = 9 GB-s.
- **Requests:** 6 of 1,000,000 free.
- **How long things exist:** apply -> invoke -> destroy in one sitting, **target under 60 minutes**, hard rule: destroyed the same day (`scripts/teardown.sh`).
- Teardown caveat: Lambda releases its network interfaces asynchronously after the function is deleted; subnet/SG deletion can fail until then. The script retries (6 x 2 min) and then lists leftovers. Do not leave it half-destroyed.

## Anything that could incur a charge
| Item | Status | Exposure |
|---|---|---|
| **Lambda in a VPC** (Hyperplane ENIs, VPC itself) | **UNVERIFIED.** No official page I could read says it is free. VPC pricing page lists only NAT gateway-hours, public IPv4, interface endpoints (and notes gateway endpoints are free) and no charge for VPC/subnets/SGs. An unverified summary of the Lambda pricing page says "VPC usage with Event functions will incur additional charges" (probably data transfer; not confirmed). | Unknown, expected $0. We create no billed item from the VPC pricing page. |
| Lambda requests/compute | **Published** allowance: 1M requests and 400,000 GB-s per month. **Our remaining balance this month is UNKNOWN** (Free Tier API shows no Lambda row). | 180 GB-s worst case vs the published 400,000; unproven that all of it is available to us |
| Lambda code/layer storage (about 35 MB) | **UNVERIFIED** free allowance (I recall 75 GB; not confirmed). The account quota TotalCodeSize 300 GB is a quota, not a free allowance. | 35 MB, negligible even if billed |
| CloudWatch Logs | None: role has no logs permission and no log group is created | $0 |
| Data transfer | Invoke responses are about 1 KB to my machine | negligible; not verified against the free tier |
| Public IPv4 / NAT / EIP / endpoints | None created (inventory below confirms none exist) | $0 |
| API calls (Lambda, EC2, IAM, STS) | control-plane calls, no charge known | $0 |
| Free Tier / Service Quotas APIs I called | believed free, **not verified from a pricing page** | negligible |
| Cost Explorer | **NOT called** (billed $0.01 per request) | none |

**The $1 budgets only alert; they stop nothing.** If you want a hard ceiling before deploying, the only real controls are the
short window, the invocation cap and the same-day destroy above. I have no way to set a hard spending cap.

## Free-allowance and account checks (all free, read-only)
- Lambda account settings: concurrency limit **10**, unreserved 10, 0 functions, 0 bytes of code. **Reserved concurrency cannot be used** (Lambda requires 10 to remain unreserved). The cap moves to the SQS event source mapping in M3.
- Inventory in ap-south-1: 0 NAT gateways, 0 Elastic IPs, 0 VPC endpoints, 0 network interfaces, 0 EC2 instances, 0 Lambda functions/layers; 1 VPC (the default one), quota 5 so a new VPC fits. No existing IAM role named `verdict*`.
- Free Tier usage API (only lists services with usage): Glue, KMS (always free) and S3 (12-month tier, 3 requests, **not ours; we have never touched S3**). **No Lambda row, so the remaining Lambda allowance cannot be read from this API.** Unverified.

## To run it (only after the owner authorizes)
```
scripts/build_cpp_layer.sh && scripts/build_judge_zip.sh      # already built locally
scripts/tf.sh apply ../../build/m2.tfplan                    # the saved plan; re-plan if anything changed
aws lambda invoke --profile verdict --region ap-south-1 --function-name verdict-judge \
   --cli-binary-format raw-in-base64-out --payload fileb://build/smoke_event.json out.json   # x <= 6
scripts/teardown.sh                                          # same session
```
Abort and destroy if: any invocation errors in a way that suggests a loop, anything unexpected appears in the inventory,
or the 60-minute window is exceeded.
