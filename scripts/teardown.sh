#!/usr/bin/env bash
# Destroy the main stack. Never touches the state bucket (infra/bootstrap) unless --include-bootstrap.
set -euo pipefail
cd "$(dirname "$0")/../infra"
export AWS_PROFILE=verdict AWS_REGION=ap-south-1
aws sts get-caller-identity >/dev/null || { echo "Not logged in: aws sso login --profile verdict"; exit 1; }
echo "About to destroy infra/main in $(aws sts get-caller-identity --query Account --output text)"
read -r -p "Type 'destroy' to continue: " ok; [ "$ok" = destroy ] || exit 1
if [ -f main/backend.tf ] || ls main/*.tf >/dev/null 2>&1; then
  (cd main && terraform init -input=false && terraform destroy)
fi
if [ "${1:-}" = "--include-bootstrap" ]; then
  echo "Bootstrap bucket is versioned; empty all versions first, then:"
  (cd bootstrap && terraform destroy)
fi
