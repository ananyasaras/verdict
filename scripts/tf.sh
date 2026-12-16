#!/usr/bin/env bash
# terraform wrapper for infra/main: local state outside the repo (no S3), SSO profile, no prompts about backend.
set -euo pipefail
cd "$(dirname "$0")/../infra/main"
mkdir -p "$HOME/.verdict-state" && chmod 700 "$HOME/.verdict-state"
terraform init -input=false -reconfigure -backend-config="path=$HOME/.verdict-state/main.tfstate" >/dev/null
exec terraform "$@"
