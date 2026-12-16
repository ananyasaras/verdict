locals {
  fn_name = "verdict-judge"
  fn_arn  = "arn:aws:lambda:${data.aws_region.here.region}:${data.aws_caller_identity.me.account_id}:function:verdict-judge"
  # Per AWS docs, Lambda uses the function's execution role to create/manage the VPC network interfaces.
  eni_actions = [
    "ec2:CreateNetworkInterface",
    "ec2:DescribeNetworkInterfaces",
    "ec2:DescribeSubnets",
    "ec2:DeleteNetworkInterface",
    "ec2:AssignPrivateIpAddresses",
    "ec2:UnassignPrivateIpAddresses",
  ]
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "eni_only" {
  statement {
    sid       = "LambdaServiceManagesItsNetworkInterfaces"
    actions   = local.eni_actions
    resources = ["*"]
  }
  # From the AWS docs' security best practices: the service may use these, code running in the function may not.
  statement {
    sid       = "DenyUsingThemFromInsideTheFunction"
    effect    = "Deny"
    actions   = local.eni_actions
    resources = ["*"]
    condition {
      test     = "ArnEquals"
      variable = "lambda:SourceFunctionArn"
      values   = [local.fn_arn]
    }
  }
}

# NOT zero permissions (VPC attachment needs the ENI actions) but nothing else: no logs, no DynamoDB, no S3, no SQS.
resource "aws_iam_role" "judge" {
  name               = "verdict-judge-sandbox"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

resource "aws_iam_role_policy" "eni_only" {
  name   = "eni-only"
  role   = aws_iam_role.judge.id
  policy = data.aws_iam_policy_document.eni_only.json
}
