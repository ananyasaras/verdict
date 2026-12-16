# ADR 0001: where hidden tests live and how the dispatcher loads them

Status: **APPROVED for local development** (owner, 2026-12-16). Not deployed; AWS deployment still on hold. S3 is out of scope by owner decision.

## Constraints
- No S3. DynamoDB provisioned at 25 RCU / 25 WCU for the whole table. Hidden tests must never be committed to git, never be readable by the judge sandbox, never be sent to a browser.
- The dispatcher (outside the VPC, holds AWS access) fetches tests and passes them to the judge in the invoke payload. The judge never reads storage.
- Lambda: synchronous invoke payload limit is 6 MB; direct-upload layer/zip limit is 50 MB zipped, 250 MB unzipped per function including layers.

## Options
| | Option | Read cost per judging | Update during a contest | Verdict |
|---|---|---|---|---|
| A | Tests as DynamoDB items | An item is up to 400 KB. A strongly consistent read of 400 KB = 100 RCU (50 eventually consistent). A problem with 5 MB of tests = 13 items = **about 1,300 RCU per fetch** against a budget of 25 RCU/s. Even with warm-memory caching, every cold environment re-pays it, and chunking plus reassembly adds failure modes. | Easy (a write) | **Rejected** |
| B | **Lambda layer attached to the dispatcher only, built at deploy time from a gitignored directory** | **0 RCU.** Files are on local disk (`/opt/verdict/tests`), read once per warm environment and cached in memory. | Publish a new layer version and update the dispatcher's config: seconds, free, and old versions stay immutable for audit. | **Proposed** |
| C | Tests inside the dispatcher's own zip | 0 RCU | Any test change redeploys code | Works, but couples tests to code; B is the same mechanism with better separation |
| D | S3 | n/a | n/a | **Banned** |
| E | Environment variables | 0 | n/a | Rejected: 4 KB total limit, and visible in the console |

## Decision (proposed): B
- `scripts/pack_tests.py <dir> <out.zip>` validates every problem, computes a SHA-256 manifest, enforces the size caps, and writes a zip laid out as `verdict/tests/...` so Lambda extracts it to `/opt/verdict/tests`.
- The packer **refuses a source directory that git does not ignore** (hidden tests must live in the gitignored `data/hidden_tests/`). The public sample problem is packed with an explicit `--allow-tracked`.
- `ProblemStore` (services/verdict_svc/problems.py) loads one problem on first use, verifies every file's hash against the manifest, enforces the size cap again, caches the immutable result in memory, and rejects unsafe ids and paths (traversal, symlinks).
- **Cap: at most 5 MB of test data per problem**, so the whole list fits the 6 MB invoke payload with the source. Larger tests would need batching, which would recompile per batch; we do not support that in this project.
- The judge Lambda gets no layer containing tests and no read permission to anything. The dispatcher's role needs only `lambda:InvokeFunction` on the judge.

## Consequences and risks
- Anyone with `lambda:GetLayerVersion` on our account can download the tests. That is us (the owner's SSO admin). It is a trade-off to state in the threat model.
- A contest needs its tests packaged **before** deploy; fixing a wrong test mid-contest means a new layer version and then re-judging affected submissions (re-judge tooling is not built).
- Layer size: 50 MB zipped for ALL problems together. Typical ICPC-style tests are small (KBs to a few MB); the packer fails loudly if the total is too big.
- Recommended follow-up: record the manifest hash with each verdict so a verdict can be traced to the exact test set. Not built yet.
- Cost: layer storage is a few MB and is covered by the same UNVERIFIED Lambda storage allowance as the C++ layer (see COSTS.md). No new service.


## Addendum 2026-12-16 (owner's three pre-conditions, all implemented locally)
1. **Version pinning.** The bundle id is the first 16 hex of the SHA-256 of the canonical manifest, so it certifies its own contents. The layer carries every bundle still referenced (`pack_tests.py --keep`); the contest record names the CURRENT bundle; `submit` copies it into the submission (`bundle`), and the worker always loads that one. A retry, a sweeper requeue or a bundle change never alters which tests a submission runs against. If a pinned bundle is missing from the dispatcher, that is an infrastructure error (redelivery, then DLQ and IE), never a WA. Cost: old bundles stay in the layer, so the 50 MB zip limit bounds how many corrected versions we can carry; the packer enforces the zip cap.
2. **Request size.** The limit is enforced on the real serialized request (`wire.serialize_request`, the one serializer every backend uses). At pack time the worst case (the tests plus a 64 KB source made entirely of control characters, which JSON expands 6x, plus a 4 KB envelope) must fit under 6 MiB minus a 256 KiB margin. At judge time the actual request is measured again. Lambda's own docs say "6 MB" and define MB as 1,024 KB (https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html); they do not say exactly what is counted, hence the margin. UNVERIFIED on real Lambda.
3. **Secrecy.** Expected answers live only in dispatcher memory and the invoke payload; the judge writes only the current test's INPUT to an unlinked stdin file and never writes expected output anywhere. Contestant-visible output is a whitelist (`views.py`): verdict, time, memory, and `detail` only for CE (their own compiler output) and RE (exit code or signal). The failing test index is organizer-only.
