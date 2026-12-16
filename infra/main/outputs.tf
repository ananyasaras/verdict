output "function_name" { value = aws_lambda_function.judge.function_name }
output "subnet_ids" { value = aws_subnet.judge[*].id }
output "vpc_id" { value = aws_vpc.judge.id }
output "site_url" { value = aws_lambda_function_url.api.function_url }
output "table_name" { value = aws_dynamodb_table.verdict.name }
output "queue_url" { value = aws_sqs_queue.jobs.url }
