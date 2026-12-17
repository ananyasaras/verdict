# Hosted proof: the existing judge on Vercel Sandbox, Hobby plan (2026-12-17)

Account plan read from the CLI (`vercel teams ls`): **hobby**. Resources created: one empty project (`verdict-proof`, no deployment, nothing public), one
base snapshot (about 1.05 GB, no expiry), and short-lived sandboxes (all deleted). No card, trial, AWS call or paid feature was used.
Scripts: `build_snapshot.mjs` (builds the base image) and `proof.mjs` (runs the cases). Token comes from `vercel env pull` in a scratch folder, never the repo.

## Design that passed
Base snapshot = Ubuntu 26.04 sandbox + `g++-14` (same major as the local Docker judge) + a non-sudo user `judge` (uid 10001) + the unchanged `verdict_judge` package,
root-owned. Per submission: a fresh sandbox from the snapshot with **`networkPolicy: "deny-all"`** and **`persistent: false`**, the submission JSON written
as `ubuntu` mode 600, the unchanged worker run as `judge`, then the sandbox is **deleted**. About 3 to 4 seconds from create to deleted at 1 vCPU.

## Results: 15 of 15 as expected
| Case | Expected | Got |
|---|---|---|
| Python correct / wrong | AC / WA | AC / WA |
| C++ correct / wrong | AC / WA | AC / WA |
| C++ compile error, Python syntax error | CE | CE, CE |
| Python / C++ infinite loop | TLE | TLE (about 1 s CPU), TLE |
| Python exit 3 / C++ segfault | RE | RE (exit code 3), RE (signal 11) |
| C++ 900 MB vector / Python 900 MB bytearray (limit 256 MB) | MLE | MLE (signal 6), MLE |
| Python fork bomb | contained | TLE, killed, sandbox deleted |
| Outbound connection while judging | blocked | blocked (solution fell through to the correct answer) |
| Solution reading the hidden-tests file | denied | denied |
| Sandboxes left after the run | 0 | 0 listed |

## Findings that matter
- **Hobby quota rejects, it does not bill:** after 16 stopped sandboxes the API answered `402 Hobby plan usage limit exceeded for Snapshots Storage`. Cause: stopped persistent sandboxes keep disk snapshots. Fix: `persistent: false` and delete every sandbox after judging.
- **Do not use `deleteOrphanSnapshots`:** it deleted the base snapshot once (asynchronously). Delete sandboxes plainly; delete snapshots only by id.
- **GCC 15 (the image default) turned a C++ allocation failure into a silent exit 1 (RE, not MLE).** Pinning `g++-14` gives the same MLE as the local Docker judge.
- Not measured: Active CPU hours per judging (5 h/month allowance); read it from the Vercel usage page before opening the site.
- Not read: Hobby terms of service on commercial use; Sandbox beta or GA status.
