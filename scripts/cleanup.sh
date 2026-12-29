#!/usr/bin/env bash
# Delete everything this project created in AWS. Collect all evidence first.
set -euo pipefail
: "${AWS_REGION:?Set AWS_REGION first, for example ap-south-1}"
export AWS_PAGER=""
stack="${PROJECT_STACK:-stockout-risk-assistant}"
echo "Account: $(aws sts get-caller-identity --query Account --output text)  Region: $AWS_REGION"
echo "This permanently deletes the endpoint, models, images, data bucket and all '$stack' stacks."
read -r -p "Type the project name ($stack) to continue: " answer
[[ "$answer" == "$stack" ]] || { echo "Nothing was deleted."; exit 1; }

failed=()
remove() {
  echo "Deleting stack $1"
  aws cloudformation delete-stack --stack-name "$1"
  aws cloudformation wait stack-delete-complete --stack-name "$1" || failed+=("$1")
}
# The endpoint goes first because it costs money every hour.
remove "$stack"
remove "$stack-guardrail"
remove "$stack-pipeline"
packages=$(aws sagemaker list-model-packages --model-package-group-name "$stack-registry" \
  --query 'ModelPackageSummaryList[].ModelPackageArn' --output text 2>/dev/null || true)
for package in $packages; do
  [[ "$package" == None ]] || aws sagemaker delete-model-package --model-package-name "$package"
done
remove "$stack-registry"
user=$(aws cloudformation describe-stacks --stack-name "$stack-github-iam" \
  --query "Stacks[0].Outputs[?OutputKey=='GitHubUserName'].OutputValue | [0]" --output text 2>/dev/null || true)
if [[ -n "$user" && "$user" != None ]]; then
  for key in $(aws iam list-access-keys --user-name "$user" --query 'AccessKeyMetadata[].AccessKeyId' --output text); do
    aws iam delete-access-key --user-name "$user" --access-key-id "$key"
  done
fi
remove "$stack-github-iam"
remove "$stack-studio"
bucket=$(aws cloudformation describe-stacks --stack-name "$stack-assets" \
  --query "Stacks[0].Outputs[?OutputKey=='ArtifactBucket'].OutputValue | [0]" --output text 2>/dev/null || true)
if [[ -n "$bucket" && "$bucket" != None ]]; then
  aws s3 rm "s3://$bucket" --recursive --only-show-errors
fi
remove "$stack-assets"

echo "Endpoints still running:"
aws sagemaker list-endpoints --query 'Endpoints[].[EndpointName,EndpointStatus]' --output text
if (( ${#failed[@]} )); then
  printf 'Could not delete: %s\nOpen CloudFormation in the console, read the Events tab and delete it there.\n' "${failed[*]}" >&2
  exit 1
fi
echo "Cleanup finished."
