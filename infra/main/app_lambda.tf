# Application functions. Zips are uploaded directly (no S3). NOT applied: see docs/AWS_DEMO_PLAN.md.
resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.api_name}"
  retention_in_days = 7 # the code logs ids and outcomes only, never source
}
resource "aws_cloudwatch_log_group" "dispatcher" {
  name              = "/aws/lambda/${local.disp_name}"
  retention_in_days = 7
}

resource "aws_lambda_layer_version" "tests" {
  layer_name               = "verdict-tests"
  filename                 = var.tests_layer_zip
  source_code_hash         = filebase64sha256(var.tests_layer_zip)
  compatible_runtimes      = ["python3.12"]
  compatible_architectures = ["x86_64"]
}

resource "aws_lambda_function" "api" {
  function_name    = local.api_name
  role             = aws_iam_role.api.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "verdict_svc.lambda_entry.api_handler"
  filename         = var.api_zip
  source_code_hash = filebase64sha256(var.api_zip)
  memory_size      = 512 # argon2id uses about 64 MiB per hash (library default): 128 MB is too small
  timeout          = 15
  ephemeral_storage { size = 512 }
  environment {
    variables = {
      VERDICT_TABLE         = aws_dynamodb_table.verdict.name
      VERDICT_QUEUE_URL     = aws_sqs_queue.jobs.url
      VERDICT_CONTEST       = var.contest_id
      VERDICT_INVITE_SHA256 = var.invite_code_sha256 # a hash of a long random code, not the code
    }
  }
  tracing_config { mode = "PassThrough" }
  depends_on = [aws_cloudwatch_log_group.api, aws_iam_role_policy.api]
}

# Public URL, guarded by the invite code at sign-up (application level). AWS_IAM auth would make a browser unable to call it.
resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.api.function_name
  authorization_type = "NONE"
}
resource "aws_lambda_permission" "url_invoke_url" {
  statement_id           = "FunctionURLAllowPublicAccess"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.api.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}
resource "aws_lambda_permission" "url_invoke" {
  statement_id             = "FunctionURLAllowInvokeAction"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.api.function_name
  principal                = "*"
  invoked_via_function_url = true
}

resource "aws_lambda_function" "dispatcher" {
  function_name    = local.disp_name
  role             = aws_iam_role.dispatcher.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "verdict_svc.lambda_entry.dispatcher_handler"
  filename         = var.dispatcher_zip
  source_code_hash = filebase64sha256(var.dispatcher_zip)
  layers           = [aws_lambda_layer_version.tests.arn]
  memory_size      = 256
  timeout          = 60
  ephemeral_storage { size = 512 }
  environment {
    variables = {
      VERDICT_TABLE          = aws_dynamodb_table.verdict.name
      VERDICT_QUEUE_URL      = aws_sqs_queue.jobs.url
      VERDICT_CONTEST        = var.contest_id
      VERDICT_JUDGE_FUNCTION = aws_lambda_function.judge.function_name
      VERDICT_LEASE_S        = "60"
      VERDICT_DDB_ATTEMPTS   = "8"
    }
  }
  tracing_config { mode = "PassThrough" }
  depends_on = [aws_cloudwatch_log_group.dispatcher, aws_iam_role_policy.dispatcher]
}

# Queue -> dispatcher. One message per invocation; at most 2 run at once (the account limit is 10 concurrent executions in total and none can be reserved).
resource "aws_lambda_event_source_mapping" "jobs" {
  event_source_arn        = aws_sqs_queue.jobs.arn
  function_name           = aws_lambda_function.dispatcher.arn
  batch_size              = 1
  enabled                 = var.dispatcher_enabled
  function_response_types = ["ReportBatchItemFailures"]
  scaling_config {
    maximum_concurrency = 2
  }
}
resource "aws_lambda_event_source_mapping" "dlq" {
  count            = var.dlq_drain_enabled ? 1 : 0
  event_source_arn = aws_sqs_queue.dlq.arn
  function_name    = aws_lambda_function.dispatcher.arn
  batch_size       = 1
  scaling_config {
    maximum_concurrency = 2
  }
}
