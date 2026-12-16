# Threat model (v1, written before the sandbox code)

**Assets:** other users' verdicts and code, hidden test expectations, AWS credentials, the bill, availability.
**Attacker:** any signed-in participant who submits arbitrary Python/C++ (including a C++ file that is hostile at *compile* time).
**Trust boundary:** the judge process (handler) is trusted. Everything it spawns is not. They share one OS user inside one
execution environment (Lambda or the local container), and warm environments are reused across submissions.

## Design rules the sandbox follows
1. **Expected outputs never touch disk.** Only the current test's input is given to the submission, through an unlinked file used as stdin.
   Expected output stays in handler memory. The handler calls `prctl(PR_SET_DUMPABLE, 0)`, so a same-uid child cannot read
   `/proc/<handler>/mem` or `/proc/<handler>/environ`, and cannot ptrace it.
2. **Fresh, empty working directory per run**, deleted afterwards. stdout and stderr go to unlinked files with an `RLIMIT_FSIZE` cap.
3. **Child environment is rebuilt from scratch** (`PATH`, `HOME`, `LANG` only). No inherited variables.
4. **Resource limits via `setrlimit`:** CPU, address space, file size, process count (relative to the uid's current task count), open files, core=0. Limits are set soft=hard, so a non-root child cannot raise them.
5. **Wall-clock timeout, then `killpg(SIGKILL)`** on the submission's own session/process group.
6. **Post-run taint check, after every run:** (a) any new process of our uid that survived (e.g. one that called `setsid` and left the group), (b) any new or changed entry under `/tmp`, `/var/tmp`, `/dev/shm` outside our working directory.
   If either is found we kill and delete what we can, return **IE (internal error) with `tainted=true`**, and the worker exits so the execution environment is discarded (mechanism for Lambda decided and tested in M2).
7. **No network, minimal AWS permissions:** the Lambda sits in a VPC with no NAT, no endpoints and **DNS support disabled** (the VPC resolver reaches public names without any NAT: a DNS exfiltration channel). The role is NOT empty: Lambda needs six ec2 network-interface actions to attach to a VPC. They are allowed for the service and explicitly denied when the caller is the function itself (per AWS docs; untested on real Lambda). Locally: `docker --network none`.
8. **Root filesystem read-only and judge code root-owned**, so a submission cannot patch the comparator or runner.

## Attempts and controls
| Attempt | Control | Escape test |
|---|---|---|
| Fork bomb | `RLIMIT_NPROC`, wall timeout, `killpg`; probe afterwards confirms no processes left | fork_bomb_py/cpp |
| Infinite loop | `RLIMIT_CPU` and wall timeout, TLE | infinite_loop_py/cpp |
| `sleep` to dodge CPU time | wall-clock timeout (2x CPU limit + 1 s) | sleep_dodge_py/cpp |
| Memory hog | `RLIMIT_AS`, MLE heuristics | memory_hog_py/cpp, huge_bss |
| Huge stdout | `RLIMIT_FSIZE` on the capture file, then OLE (reported as RE) | huge_output_py/cpp |
| Write a huge file | `RLIMIT_FSIZE`, and `/tmp` size limit | big_file_write_py/cpp |
| Read env/credentials | clean child env; handler non-dumpable; zero-permission role | read_env, read_parent_proc |
| Network (HTTP, DNS) | no network at all | network_http, network_dns |
| Daemon that outlives the run | killpg for same-group; uid-wide process scan for `setsid` escapees, then taint | daemon_survivor, background_same_group |
| Tamper with files to change a later verdict | fresh dir per run; `/tmp` diff, then taint; code root-owned and read-only | tamper_tmp, tamper_judge_code |
| Raise own limits | soft=hard, non-root | raise_limits |
| Kill the handler | **Not preventable** (same uid, `SIGKILL` can't be blocked). Effect is a failed invocation for the attacker's own submission, with no verdict forged. SQS redelivers it, then it goes to the DLQ. | kill_parent |
| Hostile compile (`#include "/dev/zero"`, huge BSS) | compile runs in the same sandbox with its own CPU/AS/FSIZE/NPROC limits | include_dev_zero, huge_bss |
| Cost attack (spam) | reserved concurrency, per-user rate limit (M3/M4) | k6 in M7 |

## Findings from building it (local Docker)
- **Other same-uid processes are readable.** Only the worker is made non-dumpable. Any other process of our uid (Lambda's runtime
  bootstrap locally: `tini` as PID 1) exposes `/proc/<pid>/environ`, so a submission can read the credentials those processes
  were started with. We do not claim secrecy for them. The control is that **the judge's execution role has zero permissions**
  and the VPC has no route out: a stolen token can do nothing. M2 must verify this on real Lambda.
- `RLIMIT_NPROC` counts every process of the uid on the whole host. Locally the container uses uid 10001 for that reason.

## Residual risk we accept (and will say so in the README)
- Same-uid, same-environment isolation relies on rlimits and process hygiene. It is **not** a kernel sandbox: there is no seccomp, no namespace, no separate uid. A kernel/container escape (or a Lambda/Firecracker bug) is out of scope. Lambda's microVM per environment bounds the damage to one environment.
- A submission can read the compiler's include path and the world-readable files in the image. Nothing secret lives there.
- A submission can crash the handler (see `kill_parent`). It only hurts its own invocation.
- MLE detection under `RLIMIT_AS` is heuristic: C++ `bad_alloc` and Python `MemoryError` are recognised, but a segfault caused by a failed stack growth is reported as RE.
- A submission in a warm environment can leave state only in places we scan. We scan `/tmp`, `/var/tmp`, `/dev/shm`. If Lambda exposes other writable paths, M2 must add them.
