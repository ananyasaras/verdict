# TASKS
## Current: M0 skeleton and guardrails
- [x] Section 0 checks
- [x] repo skeleton, git init
- [x] COSTS.md first pass
- [ ] THREAT_MODEL.md draft
- [x] ~~terraform bootstrap (S3 state bucket)~~ removed: user bans S3. State is local (see COSTS.md).
- [ ] scripts/teardown.sh
- [ ] record month-to-date cost
## Blocked / needs decision
- M6 CI needs a state/plan strategy without S3 (ask user then)
- M2: C++ toolchain must fit a direct-upload layer (<=50 MB zipped) or we need ECR (ask)
- Lambda VPC attachment charge unverified (blocks M2)
