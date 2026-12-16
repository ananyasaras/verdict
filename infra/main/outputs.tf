output "function_name" { value = aws_lambda_function.judge.function_name }
output "subnet_ids" { value = aws_subnet.judge[*].id }
output "vpc_id" { value = aws_vpc.judge.id }
