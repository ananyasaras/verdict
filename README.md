# Verdict

An online judge for a college coding club. Contestants submit Python or C++, the code runs against hidden tests in an isolated sandbox, and the verdict and an ICPC-style leaderboard update right away.

Live demo: https://verdict-proof.vercel.app (the homepage is public; creating an account needs an invite code).

![A wrong answer on test 1, then the fix is accepted](docs/screenshots/final-08-workspace-wrong-answer.png)

## What it does

- **Contests with problems and hidden tests.** Python 3 and C++17. Each problem has a time limit (1 s CPU in the sample problem), a memory limit (256 MB) and a source-size limit (64 KB).
- **Verdicts:** `AC` accepted, `WA` wrong answer, `TLE` time limit, `MLE` memory limit, `RE` runtime error, `CE` compile error, and `IE` for judge-side failures. A wrong answer names the failing test and shows its input, the expected output and yours.
- **ICPC scoring.** Ranked by problems solved, then by penalty: the minute of the first Accepted plus 20 for each earlier wrong try.
- **Accounts, sessions and a submission cooldown** (10 s between submissions), plus a "My submissions" history where each attempt's source can be reopened.
- **Run sample** checks your code against the example before you spend a submission.
- **A homepage that replays a real recorded run** (`web/demo-run.json`): a wrong answer, the fix, then Accepted, with the standings moving. The hero photo changes with the visitor's local time of day.
- Plain JavaScript and CSS, no build step. Keyboard focus is visible, touch targets are 44 px, and `prefers-reduced-motion` is respected.

## How it works

```
browser ──► HTTP API (services/verdict_svc) ──► store (DynamoDB or PostgreSQL)
                         │
                         ├─► queue (SQS / in-process) ──► judge worker
                         │                                  └─ compile + run each test in a sandbox
                         └─► leaderboard, sessions, rate limits
```

- **`judge/verdict_judge`**: the judge core. It runs a submission under `setrlimit` limits (CPU, memory, file size, processes, open files) with a wall-clock timeout, a clean environment and a fresh working directory, compares output with the expected answer, and checks afterwards that nothing survived or was left behind. Expected outputs never touch disk. The threat model and the controls for each attack are in [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md); [`tests/escape`](tests/escape) holds the escape attempts (fork bomb, memory hog, network access, reading the parent process, tampering with files, and so on).
- **`services/verdict_svc`**: the API, accounts, contest and leaderboard logic, and the storage and queue backends. `store.py` is the DynamoDB store and `pgstore.py` is a PostgreSQL store with the same interface. `backends.py` has the Docker judge used locally and the Vercel Sandbox judge used when hosted.
- **`web/`**: the single-page front end.
- **`infra/main`**: Terraform for an AWS deployment (Lambda, SQS, DynamoDB). It is included but has not been applied to an account.
- **`scripts/`**: local stack, test packing, the Vercel bundle build, and capture/measurement tools.

## Run it locally

Requirements: Python 3, Docker, and a virtual environment at `.venv` with the packages the code imports: `boto3`, `psycopg[binary]`, `argon2-cffi`, `pytest`, and `playwright` (browser tests only). There is no requirements file yet.

```bash
scripts/dev_up.sh            # DynamoDB Local + ElasticMQ in Docker, the API, and judge workers, on http://127.0.0.1:8080
scripts/dev_up.sh --demo     # the same with preset identities and a simulated contest clock
PORT=8081 scripts/dev_up.sh  # another port
```

Everything binds to 127.0.0.1 and needs no cloud account. Data is kept in `~/.verdict-local/`. Create an organizer with `.venv/bin/python scripts/create_organizer.py <name>` while the app runs.

## Tests

```bash
.venv/bin/python -m pytest -q                     # everything (several minutes; needs Docker)
.venv/bin/python -m pytest -q -m "not slow"       # skip the long ones
.venv/bin/python -m pytest -q tests/test_browser_home.py tests/test_browser_look.py   # headless-Chromium homepage tests
```

Markers (`pytest.ini`): `local_aws` needs the DynamoDB Local and ElasticMQ containers, `docker` needs the `verdict-judge:dev` image, `browser` needs headless Chromium (`scripts/setup_browser_test.sh`), `slow` takes more than about 30 s. `scripts/audit_ui.py` checks focus, target sizes and contrast on the rendered pages. Mutation checks (`scripts/mutation_check*.sh`) confirm the test suites fail when the judge or the board logic is broken on purpose.

## Hosted version

The demo runs on free tiers: a Vercel Python function (`services/verdict_svc/vercel_entry.py`), Neon PostgreSQL, and a fresh Vercel Sandbox with no network access for every judged submission. `scripts/build_vercel.py` assembles the deployable bundle; `scripts/vercel_setup.py` prepares the database. Registration is invite-only: the server holds only a SHA-256 of the invite code. Hidden test cases are packed separately and are not in this repository.

Configuration is by environment variables, for example `DATABASE_URL`, `VERDICT_CONTEST`, `VERDICT_INVITE_SHA256`, `VERDICT_SANDBOX_SNAPSHOT` and, for the AWS variant, `VERDICT_TABLE` and `VERDICT_QUEUE_URL`. No credentials are stored in the repository.

## Limits worth knowing

- The free tiers have monthly quotas (Sandbox creations, function CPU time, database compute). When a quota runs out the service stops accepting work rather than billing.
- Hobby-plan terms are for non-commercial use, which fits a club contest.
- Python runs on 3.12 when hosted; local development and the tests use 3.14.
- The scale numbers in `docs/measurements/` come from local runs and a model, not from a production deployment. Read the notes in each file before quoting one.

## Credits

Photographs from Unsplash, used under the Unsplash License: [Sirisvisual](https://unsplash.com/photos/JVqJU4PyRoA) (hero; the morning and midday versions are colour variants of it), [Aydin Hassan](https://unsplash.com/photos/1eW9dq_3yBk), [Simon Infanger](https://unsplash.com/photos/C8JCb3rYZiQ) and [Pascal Debrunner](https://unsplash.com/photos/xsbLx28ewOw). Headline font: Bricolage Grotesque, SIL Open Font License.

## Licence

The code is released under the [MIT License](LICENSE). The photographs and fonts listed under Credits keep their own licences.
