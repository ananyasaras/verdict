# TASKS
## Current: M2 judge on Lambda — waiting for user decision on VPC cost
- [x] C++ toolchain layer feasible (34.5 MB zip), built by scripts/build_cpp_layer.sh
- [ ] DECISION NEEDED: VPC attachment cost unverified (see COSTS.md)
- [ ] After decision: terraform for IAM zero-permission role, log group (7d), layer, judge Lambda (reserved concurrency)
- [ ] Taint -> discard mechanism on Lambda; verify zero-permission role; scan other writable paths
- [ ] Re-run escape suite on real Lambda; measure cold/warm start
## Blocked / needs decision
- M6 CI needs a state/plan strategy without S3 (ask user then)
- Month-to-date cost still not recorded (Cost Explorer API costs $0.01/call: user to read Billing console)
