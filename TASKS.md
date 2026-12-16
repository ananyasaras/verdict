# TASKS
## Current: M1 done locally, awaiting user read of summary -> then M2
- [x] M0 skeleton (no AWS resources exist yet)
- [x] M1 judge core: 85 tests green, 6/6 mutants killed
## Next: M2 judge on Lambda
- [ ] RESOLVE FIRST: is Lambda VPC attachment free? (COSTS.md blocker)
- [ ] C++ toolchain must fit a direct-upload layer (<=50 MB zipped); else ask user about ECR
- [ ] Decide taint -> discard mechanism on Lambda; verify role has zero permissions; scan other writable paths
- [ ] Re-run escape suite on real Lambda; measure cold/warm start
## Blocked / needs decision
- M6 CI needs a state/plan strategy without S3 (ask user then)
- Month-to-date cost still not recorded (Cost Explorer API costs $0.01/call: user to read Billing console)
