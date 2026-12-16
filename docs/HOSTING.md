# Public hosting at 0 rupees: research (2026-12-16)

Research only. Nothing was created, called, deployed or exposed. Every fact below was read from an official page on 2026-12-16 by a fetch helper
(quotes are from those pages; I did not read the pages myself, so re-check anything you rely on). Pages that failed to load are listed, not guessed.

## What "done" means (your requirements)
A public URL; a stranger registers, submits Python or C++, gets a real verdict, comes back later and sees history; works while the laptop is off;
no tunnel; no S3; **no automatic charge possible** (a billing alert is not enough); an isolated judge for strangers' code.

## Verdict
**No option I could verify meets every requirement. Nothing is proven; the least-bad route is an Oracle Cloud Always Free Ampere A1 VM running the
existing stack, and it still needs a deployment test and a credit card on file.** Specific blockers per option are below.

| Option | Frontend/auth/storage | Isolated judge for strangers' code | Quota exhausted | Can it charge automatically? | Verdict |
|---|---|---|---|---|---|
| **AWS (planned design)** | api Lambda + DynamoDB: fits | Lambda, no NAT: fits technically, C++ compiler packaging unverified (zip size or ECR, which needs your approval) | Always Free: Lambda 1M req + 400k GB-s, DynamoDB 25 RCU/25 WCU/25 GB, SQS 1M req per month | **Free plan:** "ensures you won't incur any charges", but it "ends after six months or when your credits are fully used", the account then closes and data is deleted after 90 days. **Paid plan:** "charged the standard pay-as-you-go pricing"; a spend limit "starting at $20" exists on the Paid plan but I did not verify it covers Lambda/DynamoDB. The FAQ says you are ineligible for the Free plan "if you have an existing AWS account or have previously had one". Your account already exists, so you probably cannot get the Free plan: check the Billing console. | **Blocker:** not zero-spend for good (6 months at most on the Free plan, probably unavailable to you) |
| **Oracle Always Free VM** | One VM runs everything (disk persistence, no S3) | Docker sandbox on your own VM: needs the same hardening as local; arm64 image build untested | No metered quota to exhaust for compute; 10 TB/month outbound | Docs: "Your credit card will not be charged unless you upgrade your account". Not stated as "can never be charged"; Always Free is "for the life of the account" | **Best fit, unproven.** Risks: card and phone needed ("most users need a mobile phone number and a credit card"); India card verification and the acceptable-use policy could not be read (pages returned 403); "Idle Always Free compute instances may be reclaimed" if 7-day 95th-percentile CPU, network and (A1) memory are all below 20%, which a quiet judge may be; "out of host capacity" errors are documented for A1; A1 is 2 OCPU / 12 GB on the page I read (a search snippet said 4/24: the page wins); micro VMs (1 GB) are too small. |
| Cloudflare | Workers + D1 free | **Blocker:** Containers and Sandbox are Paid only ("Free: N/A"; "$5 minimum"); Free Workers get 10 ms CPU and cannot run C++ or a compiler | Error 1027 / D1 errors | Free plan shows errors, no explicit "cannot be charged" sentence | Blocked: no isolated judge on Free |
| Google Cloud | Cloud Run + Firestore Always Free quotas exist | gVisor-class isolation not verified | Overage is billed on a Paid account | Card required; "Setting an alerts-only budget doesn't automatically cap ... spending". The trial closes at 90 days; spend caps exist only "if supported for your service" (I did not read the list) | Blocked by card + uncapped overage |
| Azure for Students | Credit $100 | Not verified (docs do not mention Container Apps/Functions/Cosmos) | "your Azure subscription will be disabled" | No card required; disabled, not charged (stated indirectly) | Only 12 months, student verification, India eligibility not named ("140+ countries"), services unverified: weak |
| Render free | web service 0.1 CPU/512 MB, sleeps after 15 min | No privileged mode/shell, DinD not documented | Suspended until next month | No card needed | **Blocker:** no persistent disk on Free web services; free Postgres "expire 30 days after creation"; cannot run the sandbox |
| Hugging Face Spaces | Docker needs a paid plan to create | – | – | – | **Blocker:** free accounts cannot create Docker Spaces |
| Vercel Hobby | serverless only | – | – | "personal or non-commercial use"; may terminate without notice | Not a judge host |
| Koyeb | no free compute on the pricing page | – | billed pay-per-use after credit | – | No free compute |
| Fly.io | page timed out; **unknown** | – | – | – | Not assessed: re-check manually |
| Neon (database only) | free, no card, 1 GB, no charges on Free | – | writes blocked, data kept | none | Possible database later; not a judge host |

## Why Oracle, and what it would take
1. Create an Oracle Cloud account (needs your card and phone; ask first). Pick the home region carefully: Always Free compute lives only there.
2. One A1 VM (2 OCPU/12 GB), Docker, the existing `scripts/dev_up.sh` stack without the AWS parts: DynamoDB Local on a disk volume (already persistent), ElasticMQ, the judge image rebuilt for arm64.
3. Changes in Verdict: bind to the public interface behind a TLS reverse proxy (needs a domain and certificate: not researched), per-IP registration and login rate limiting (currently none), a systemd unit, backups of the DB directory, remove the demo/dev routes (already off in normal mode), and re-run the threat model for a public host.
4. This drops the "serverless AWS" story for the public instance; the AWS design stays as the documented target.

## Still needs a deployment test (cannot be settled by reading)
- India sign-up with your card, home-region capacity for A1, whether the VM is reclaimed as idle, and that the account never bills without an upgrade.
- Oracle acceptable-use policy for running strangers' code (page returned 403).
- The Docker sandbox on arm64 (seccomp, no network, cgroup limits), and the real CPU load of argon2 on a 2-OCPU VM.
- On AWS: whether your existing account has any free plan at all, and the C++ compiler in a Lambda.

## Sources
- AWS Free Tier plans: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html · FAQ https://aws.amazon.com/free/faqs/ · terms https://aws.amazon.com/free/terms · Lambda https://aws.amazon.com/lambda/pricing/ · DynamoDB https://aws.amazon.com/dynamodb/pricing/provisioned/ · SQS https://aws.amazon.com/sqs/pricing/ · AUP https://aws.amazon.com/aup/
- Oracle: https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm · https://docs.oracle.com/iaas/Content/FreeTier/freetier.htm (FAQ, product and AUP pages: 403)
- Cloudflare: https://developers.cloudflare.com/workers/platform/limits/ · https://developers.cloudflare.com/containers/pricing/ · https://developers.cloudflare.com/d1/platform/pricing/ · https://developers.cloudflare.com/sandbox/
- Google: https://docs.cloud.google.com/free/docs/free-cloud-features · https://cloud.google.com/run/pricing · https://docs.cloud.google.com/billing/docs/how-to/budgets
- Azure: https://azure.microsoft.com/en-in/free/free-account-students-faq/ · https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/spending-limit
- Render https://render.com/docs/free · Hugging Face https://huggingface.co/docs/hub/spaces-overview · Neon https://neon.com/pricing · Vercel https://vercel.com/legal/terms · Koyeb https://www.koyeb.com/pricing

## Known gaps in this research
Sources disagreed in places (AWS credit expiry 6 vs 12 months; "closes" vs "suspends"; DynamoDB data-transfer allowance). Helpers summarized truncated pages for Lambda, DynamoDB and the Vercel limits. The Google spend-cap eligibility list and Azure's always-free list were not read.
