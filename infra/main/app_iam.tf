# Least privilege for the two application functions. The judge role (iam.tf) stays ENI-only: it can reach nothing.
locals {
  table_arn   = aws_dynamodb_table.verdict.arn
  api_name    = "verdict-api"
  disp_name   = "verdict-dispatcher"
  ddb_actions = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Query", "dynamodb:BatchGetItem", "dynamodb:ConditionCheckItem"]
}

resource "aws_iam_role" "api" {
  name               = "verdict-api"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}
resource "aws_iam_role" "dispatcher" {
  name               = "verdict-dispatcher"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

data "aws_iam_policy_document" "api" {
  statement {
    sid       = "TableOnly"
    actions   = local.ddb_actions
    resources = [local.table_arn]
  }
  statement {
    sid       = "EnqueueOnly"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.jobs.arn]
  }
  statement {
    sid       = "OwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.api.arn}:*"]
  }
}
resource "aws_iam_role_policy" "api" {
  name   = "api"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

data "aws_iam_policy_document" "dispatcher" {
  statement {
    sid       = "TableOnly"
    actions   = local.ddb_actions
    resources = [local.table_arn]
  }
  statement {
    sid       = "ReadTheQueuesTheMappingPolls"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.jobs.arn, aws_sqs_queue.dlq.arn]
  }
  statement {
    sid       = "SweeperRequeues"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.jobs.arn]
  }
  statement {
    sid       = "CallTheJudgeOnly"
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.judge.arn]
  }
  statement {
    sid       = "OwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.dispatcher.arn}:*"]
  }
}
resource "aws_iam_role_policy" "dispatcher" {
  name   = "dispatcher"
  role   = aws_iam_role.dispatcher.id
  policy = data.aws_iam_policy_document.dispatcher.json
}
