resource "aws_lambda_layer_version" "cpp" {
  layer_name               = "verdict-cpp-toolchain"
  filename                 = var.layer_zip # direct upload (<= 50 MB zipped); no S3
  source_code_hash         = filebase64sha256(var.layer_zip)
  compatible_runtimes      = ["python3.12"]
  compatible_architectures = ["x86_64"]
}

resource "aws_lambda_function" "judge" {
  function_name    = local.fn_name
  role             = aws_iam_role.judge.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "lambda_handler.handler"
  filename         = var.judge_zip
  source_code_hash = filebase64sha256(var.judge_zip)
  layers           = [aws_lambda_layer_version.cpp.arn]
  memory_size      = var.judge_memory_mb
  timeout          = var.judge_timeout_s

  ephemeral_storage { size = 512 } # the free default

  vpc_config {
    subnet_ids                  = aws_subnet.judge[*].id
    security_group_ids          = [aws_security_group.judge.id]
    ipv6_allowed_for_dual_stack = false
  }

  # Deliberately absent:
  #  - environment {}                          no env vars at all
  #  - reserved_concurrent_executions          account limit is 10; Lambda requires 10 to stay unreserved, so none can be reserved.
  #                                            Concurrency is capped upstream in M3 (SQS event source maximum_concurrency).
  #  - logging / log group                     role has no logs permissions, so nothing is written. Debug via return values.
  #  - provisioned concurrency, X-Ray, function URL, snapstart
  tracing_config { mode = "PassThrough" }

  depends_on = [aws_iam_role_policy.eni_only]
}
