"""Static guards on infra/main (text checks, offline, no Terraform run and no AWS): the cost rules and the permission boundaries cannot silently drift.
Real validation of the configuration is scripts/check_infra.sh (terraform fmt + validate)."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TF = {os.path.basename(p): open(p).read() for p in glob.glob(os.path.join(ROOT, "infra", "main", "*.tf"))}
ALL = "\n".join(TF.values())
FORBIDDEN = ("aws_s3", "aws_nat_gateway", "aws_instance", "aws_eip", "aws_lb", "aws_db_", "aws_rds", "aws_elasticache", "aws_opensearch", "aws_kms_key",
             "aws_secretsmanager", "aws_apigateway", "aws_api_gateway", "aws_ecr", "aws_cognito", "aws_xray", "aws_vpc_endpoint", "aws_internet_gateway",
             "aws_cloudfront", "aws_scheduler", "aws_cloudwatch_event", "aws_bedrock", "aws_sagemaker")


def block(src, header):
    i = src.index(header)
    depth, j = 0, src.index("{", i)
    for k in range(j, len(src)):
        depth += src[k] == "{"
        depth -= src[k] == "}"
        if depth == 0:
            return src[i:k + 1]


def test_no_resource_type_that_the_cost_rules_forbid():
    types = re.findall(r'^resource "([a-z0-9_]+)"', ALL, re.M)
    assert types and not [t for t in types if t.startswith(FORBIDDEN)]
    assert not re.search(r"reserved_concurrent_executions\s*=|provisioned_concurrent|snap_start|kms_key_arn", ALL)


def test_dynamodb_is_provisioned_at_the_free_allowance_with_no_index_and_no_backups():
    t = block(TF["dynamodb.tf"], 'resource "aws_dynamodb_table"')
    assert re.search(r'billing_mode\s*=\s*"PROVISIONED"', t) and re.search(r"read_capacity\s*=\s*25\b", t) and re.search(r"write_capacity\s*=\s*25\b", t)
    assert "global_secondary_index" not in t and re.search(r"enabled\s*=\s*false", block(t, "point_in_time_recovery")) and 'attribute_name = "ttl"' in t


def test_the_judge_keeps_no_permissions_no_environment_and_no_public_url():
    judge = block(TF["lambda.tf"], 'resource "aws_lambda_function" "judge"')
    assert not re.search(r"^\s*environment\s*\{", judge, re.M) and "vpc_config" in judge
    assert "dynamodb" not in TF["iam.tf"] and "sqs" not in TF["iam.tf"] and "logs:" not in TF["iam.tf"]
    assert ALL.count('resource "aws_lambda_function_url"') == 1 and "aws_lambda_function.api.function_name" in block(TF["app_lambda.tf"], 'resource "aws_lambda_function_url"')


def test_permission_boundaries_between_the_functions():
    api, disp = block(TF["app_iam.tf"], 'data "aws_iam_policy_document" "api"'), block(TF["app_iam.tf"], 'data "aws_iam_policy_document" "dispatcher"')
    assert "lambda:InvokeFunction" not in api and "sqs:ReceiveMessage" not in api and 'actions   = ["sqs:SendMessage"]' in api       # the public function can only enqueue
    assert "lambda:InvokeFunction" in disp and "aws_lambda_function.judge.arn" in disp and "dynamodb:Scan" not in api + disp
    assert '"*"' not in api.replace('principals', "") and "resources = [\"*\"]" not in api + disp                                      # no wildcard resources


def test_queue_mapping_is_capped_reports_partial_failures_and_polling_can_be_switched_off():
    m = block(TF["app_lambda.tf"], 'resource "aws_lambda_event_source_mapping" "jobs"')
    assert "maximum_concurrency = 2" in m and "ReportBatchItemFailures" in m and "batch_size              = 1" in m and "var.dispatcher_enabled" in m
    assert re.search(r'variable "dlq_drain_enabled"[^}]*default\s*=\s*false', TF["variables.tf"], re.S)
    q = block(TF["sqs.tf"], 'resource "aws_sqs_queue" "jobs"')
    assert re.search(r"visibility_timeout_seconds\s*=\s*180", q) and "maxReceiveCount     = 5" in q          # >= dispatcher timeout (60 s)
    assert 'name                      = "verdict-jobs-dlq"' in TF["sqs.tf"]                                  # the dispatcher recognises dead letters by this suffix


def test_the_invite_value_is_a_sensitive_hash_with_no_default_and_logs_expire():
    v = block(TF["variables.tf"], 'variable "invite_code_sha256"')
    assert "sensitive   = true" in v and "default" not in v.split("validation")[0]
    assert ALL.count("retention_in_days = 7") == 2
