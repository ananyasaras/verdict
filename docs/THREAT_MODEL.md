# Threat model (DRAFT, written before the sandbox)

Assets: other users' verdicts and source code, hidden tests, AWS credentials, the bill.
Attacker: any signed-in participant submitting arbitrary Python/C++.

| Attempt | Control | Residual risk |
|---|---|---|
| Fork bomb | RLIMIT_NPROC, process-group kill | TBD, measure on Lambda |
| Infinite loop / sleep dodge | RLIMIT_CPU + wall-clock timeout | |
| Memory hog | RLIMIT_AS, Lambda memory cap | |
| Huge output / big file | capped capture, RLIMIT_FSIZE | |
| Read env/credentials | judge role has zero permissions, no env secrets | Lambda runtime env vars still exist in-process; strip them from the child env |
| Network (HTTP/DNS) | VPC with no NAT, no endpoints | |
| Daemonised survivors | post-run process/file scan; taint -> discard environment | Mechanism TBD |
| Tampering for next submission | fresh tmp dir per run, read-only code, taint scan | Same-user residue in warm environments |
| Cost attack (submission spam) | reserved concurrency, per-user rate limit | |

Residual risk accepted: shared OS user in a warm Lambda environment. Mitigation is the taint check, not hard isolation.
