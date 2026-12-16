#!/usr/bin/env bash
# Destroy everything in infra/main (VPC, Lambda, layer, role). Test resources must be destroyed the same day.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export AWS_PROFILE=verdict AWS_REGION=ap-south-1
aws sts get-caller-identity >/dev/null || { echo "Not logged in: aws sso login --profile verdict"; exit 1; }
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
aws ec2 describe-network-interfaces --filters Name=description,Values='AWS Lambda VPC ENI*' --query 'NetworkInterfaces[].NetworkInterfaceId' --output text
