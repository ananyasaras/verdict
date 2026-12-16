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
