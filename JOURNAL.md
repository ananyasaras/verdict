# JOURNAL

## 2026-12-16 — M0 start
- Env checks passed (WSL2 kernel, git, py 3.14.4, docker 29.10.1, terraform 1.17.3, aws-cli 2.44.1).
- Mistake/finding: terraform and aws-cli were missing at start; user installed them.
- AWS: SSO profile `verdict` -> AdministratorAccess role (not root). Region ap-south-1. Account ID: see `aws sts get-caller-identity` (not stored in repo).
- Budgets present: "Monthly 1 USD cap", "My Zero-Spend Budget" (alerts only, not hard stops).
- Finding: account is legacy (created 2021). The 12-month offers are over. Only Always-Free applies. Even S3 may cost cents. See COSTS.md.
- Finding: the Lambda VPC attachment charge could not be confirmed from the official docs I could read. Left as a blocker for M2.
- Month-to-date cost: TODO (record after Cost Explorer check).

## 2026-12-16 — Decision: no S3
- User rule: no S3 costs at all. Dropped the S3 state bucket (infra/bootstrap deleted, never applied). Nothing was created in AWS.
- Consequences recorded in COSTS.md: local state, frontend via Lambda+CloudFront, direct zip uploads, hidden tests in DynamoDB or the zip.
- The freetier API showed one S3 row (12-month request allowance), so S3 free status for this account was not conclusive. Rule stands regardless.

## 2026-12-16 — M1 local judge core (all measurements: local Docker, --network none, WSL2)
Built: comparator, rlimit sandbox, judge, warm worker, Dockerfile, 14-case verdict matrix, 28 escape cases.
Result: 85 tests pass (43 comparator + 14 verdict + 28 escape). Escape suite run 4 times in a row, no flakes.
Docker safety net on the dev box only: `--pids-limit 1024 --memory 1g` (the rlimits are what is tested; see mutation check).
Bugs found by the tests (not by reading code):
1. Comparator: float mode accepted `1e999` vs `-1e999` (inf-inf comparison). Fixed: overflowed literals match only if byte-identical.
2. Survivor scan killed a daemonised process, rescanned, found nothing, and returned [] -> daemon escape went unreported (AC, not tainted). Fixed: accumulate across passes.
3. Survivor scan flagged group members still mid-exit as escapees (fork bomb false positive). Fixed: classify by process group; wait for group members, report only escapees.
4. Orphans reparent to PID 1 and zombies still count toward NPROC. Fixed: worker is a child subreaper and reaps after each run.
5. Docker `--tmpfs` is noexec (C++ binary couldn't run); worker died on an unexpected exception instead of answering. Fixed both.
6. RLIMIT_NPROC counts the whole host uid; container user was 1000 == my WSL user. Moved to uid 10001.
7. kill_parent was untestable as PID 1 (kernel ignores signals to a namespace's init). Added `--init` so the worker is not PID 1, like Lambda.
Mutation check (`scripts/mutation_check.sh`): removed one defence at a time. Two mutants SURVIVED the first suite
(no RLIMIT_NPROC; no RLIMIT_AS) because other layers still contained the attack. Added fork_limit_py and memory_cap_py (asserts peak RSS <= cap). All 6 mutants now killed.
Finding: same-uid processes other than the worker expose their environ (see THREAT_MODEL). Mitigation is zero-permission role; verify in M2.
Accepted behaviour: kill_parent cannot be prevented (SIGKILL, same uid): the attacker only loses their own invocation.
MLE is detected heuristically (MemoryError/bad_alloc text, or RSS >= 90% of cap). A program that handles MemoryError and prints the right answer still gets MLE.
NOT proven: any of this on Lambda (M2). Local container != Lambda kernel/Firecracker. Verdict latency not measured yet.
Month-to-date cost: not checked this milestone (no AWS resources exist; AWS not touched in M1).

## 2026-12-16 — M2 start: feasibility checks (no AWS resources created)
- C++ on Lambda: a trimmed g++ toolchain built from the AL2023 Lambda base image is **34.5 MB zipped, 97 MB unzipped** (`scripts/build_cpp_layer.sh`).
  Smoke test (local Docker, clean AL2023 Lambda image, layer mounted read-only at /opt): compiled and ran a C++17 program. NOT yet tested on real Lambda.
  Needed: --sysroot=/opt, -B/opt/usr/bin, -fno-use-linker-plugin, LD_LIBRARY_PATH=/opt/usr/lib64 for the compiler only, `lib64 -> usr/lib64` symlink.
  Mistakes on the way: extra packages not in the base image (glibc-headers-x86, jansson, libmpc), an over-broad exclude pattern that removed strings.h, `ld` symlink into /etc/alternatives, a heredoc delimiter collision in my own script. ECR is NOT needed.
- VPC attachment cost: still unverified from official pages (see COSTS.md). Asked the user.

## 2026-12-16 — M2 prepared (NOT deployed)
- Smoke test: **passed locally in the Lambda base image** (public.ecr.aws/lambda/python:3.12 + layer at /opt, RIE, uid 993, read-only rootfs): C++17 AC x3, 0.85-1.3 s each. Not a real-Lambda result.
- Terraform written (infra/main), `terraform plan`: 9 to add, 0 change/destroy. Plan inspected: SG has no rules, subnets no public IP, VPC DNS off, no env vars, no S3/NAT/EIP/endpoint/log group.
- Findings that corrected my earlier design:
  1. Account Lambda concurrency limit is 10 -> reserved concurrency impossible (Lambda keeps 10 unreserved). Cap goes to the SQS event source mapping in M3. The spec's "reserved concurrency 5" cannot be met on this account unless a quota increase is granted.
  2. A VPC-attached function's role is NOT zero-permission: it needs six ec2 ENI actions. Mitigated with an explicit self-deny (per docs; untested).
  3. VPC resolver is a DNS exfiltration path even with no NAT; disabled with enable_dns_support=false.
  4. Free Tier API shows no Lambda row, so remaining Lambda allowance cannot be read for free.
- Mistake: forgot --profile on one IAM call (NoCredentials); rerun fine. Earlier heredoc-delimiter and symlink mistakes are in the M2-start entry.
- Cost: nothing created. Month-to-date: still not read (Cost Explorer not called; billed per request).
- Waiting for the owner's decision on VPC pricing before any apply.
