# TASKS
## Current: M2 prepared, NOT deployed. Waiting for the owner to authorize the AWS run after reading docs/M2_DEPLOY_PLAN.md
- [x] C++ layer (34.5 MB), judge zip, handler, Terraform (9 resources), plan saved to build/ (gitignored)
- [x] Smoke test passed locally in the Lambda base image (not real Lambda)
- [ ] OWNER DECISION: authorize first AWS run (<= 6 invocations of the trusted C++17 smoke test, same-day destroy)?
- [ ] Only after that: escape suite on Lambda is a SEPARATE authorization (attack code on Lambda); public submissions out of scope for M2
- [ ] Verify on real Lambda: VPC cost, zero egress, DNS closed, role self-deny, taint -> exit(86) discards the environment, cold/warm times
## Blocked / needs decision
- Reserved concurrency impossible (account limit 10): ask for a quota increase, or cap in SQS mapping (M3)
- M6 CI needs a state/plan strategy without S3 (ask user then)
- Month-to-date cost not recorded (Cost Explorer is billed per call): owner to read the Billing console
