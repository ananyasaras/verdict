resource "aws_sqs_queue" "dlq" {
  name                      = "verdict-jobs-dlq" # the dispatcher recognises dead-letter records by this suffix
  message_retention_seconds = 86400
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "jobs" {
  name                       = "verdict-jobs"
  visibility_timeout_seconds = 180 # >= the dispatcher timeout (60 s); a worker lease is 60 s, so a live lease never outlasts the hidden window
  message_retention_seconds  = 86400
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 5
  })
}
