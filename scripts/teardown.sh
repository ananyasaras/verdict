#!/usr/bin/env bash
# Destroy everything in infra/main (the whole stack: judge VPC and Lambda, API and dispatcher Lambdas, tests layer, DynamoDB table, SQS queues, roles, log groups). Test resources must be destroyed the same day.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export AWS_PROFILE=verdict AWS_REGION=ap-south-1
aws sts get-caller-identity >/dev/null || { echo "Not logged in: aws sso login --profile verdict"; exit 1; }
# `terraform destroy` still evaluates every variable and file() call: give it a dummy invite hash and placeholder zips when the real ones are gone.
export TF_VAR_invite_code_sha256="${TF_VAR_invite_code_sha256:-0000000000000000000000000000000000000000000000000000000000000000}"
for z in judge cpp-toolchain-layer api dispatcher sample-tests-layer; do
  [ -f "$HERE/../build/$z.zip" ] || { mkdir -p "$HERE/../build"; python3 -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1],'w').writestr('placeholder.txt','x')" "$HERE/../build/$z.zip"; echo "placeholder $z.zip created (destroy only needs a file to hash)"; }
done
echo "About to DESTROY infra/main in account $(aws sts get-caller-identity --query Account --output text)"
read -r -p "Type 'destroy' to continue: " ok; [ "$ok" = destroy ] || exit 1
# Lambda deletes its VPC network interfaces asynchronously after the function is gone; the subnet/SG delete can fail
# until they are released (can take a while). Retry a few times before giving up.
for i in 1 2 3 4 5 6; do
  if "$HERE/tf.sh" destroy -auto-approve; then echo "destroyed"; break; fi
  echo "destroy attempt $i failed (likely ENIs still being released); waiting 120s"; sleep 120
done
echo "Leftovers check (all should be empty):"
aws lambda list-functions --query 'Functions[].FunctionName' --output text
aws lambda list-layers --query 'Layers[].LayerName' --output text
aws ec2 describe-vpcs --filters Name=tag:project,Values=verdict --query 'Vpcs[].VpcId' --output text
aws dynamodb list-tables --query 'TableNames' --output text
aws sqs list-queues --queue-name-prefix verdict- --query 'QueueUrls' --output text
aws lambda list-event-source-mappings --query 'EventSourceMappings[].UUID' --output text
aws logs describe-log-groups --log-group-name-prefix /aws/lambda/verdict- --query 'logGroups[].logGroupName' --output text
aws iam list-roles --query "Roles[?starts_with(RoleName, 'verdict')].RoleName" --output text
aws ec2 describe-network-interfaces --filters Name=description,Values='AWS Lambda VPC ENI*' --query 'NetworkInterfaces[].NetworkInterfaceId' --output text
