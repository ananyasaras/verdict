#!/usr/bin/env bash
# OFFLINE Terraform checks (no AWS account call, no credentials): formatting, validation against the provider schema (provider already cached by an
# earlier `terraform init`), and a scan for resource types the cost rules forbid. `terraform plan` is NOT run: it would call AWS.
set -euo pipefail
cd "$(dirname "$0")/../infra/main"
terraform fmt -check -recursive
terraform init -backend=false -input=false >/dev/null
terraform validate
FORBIDDEN='aws_s3|aws_nat_gateway|aws_instance|aws_eip|aws_lb|aws_alb|aws_db_|aws_rds|aws_elasticache|aws_opensearch|aws_kms_key|aws_secretsmanager|aws_apigateway|aws_api_gateway|aws_apigatewayv2|aws_ecr|aws_cognito|aws_xray|aws_vpc_endpoint|aws_internet_gateway|aws_cloudfront|aws_scheduler|aws_cloudwatch_event|aws_bedrock|aws_sagemaker|aws_lambda_provisioned_concurrency_config'
if grep -nE "^resource \"($FORBIDDEN)" *.tf; then echo "FORBIDDEN resource type found"; exit 1; fi
if grep -nE 'reserved_concurrent_executions|provisioned_concurrent|snap_start|kms_key_arn' *.tf | grep -v '^\S*:[0-9]*:\s*#'; then echo "forbidden setting found"; exit 1; fi
echo "resources:"; grep -hE '^resource "' *.tf | sed -E 's/resource "([^"]+)".*/\1/' | sort | uniq -c
echo "infra checks OK (offline)"
