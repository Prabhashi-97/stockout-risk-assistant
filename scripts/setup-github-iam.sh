#!/usr/bin/env bash
# Create the AWS access that the GitHub deployment workflow uses.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_REGION:?Set AWS_REGION first, for example ap-south-1}"
export AWS_PAGER=""
stack="${PROJECT_STACK:-stockout-risk-assistant}"

output() {
  aws cloudformation describe-stacks --stack-name "$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue | [0]" --output text
}
bucket=$(output "$stack-assets" ArtifactBucket)
repository_uri=$(output "$stack-assets" ImageRepositoryUri)

aws cloudformation deploy --template-file infra/github-deploy-iam.yaml \
  --stack-name "$stack-github-iam" --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
  --parameter-overrides "ProjectStack=$stack" "ArtifactBucket=$bucket" \
  "ImageRepositoryName=${repository_uri#*/}"

echo
echo "Add these as GitHub VARIABLES:"
printf '  AWS_DEPLOY_ROLE_ARN = %s\n' "$(output "$stack-github-iam" GitHubDeployRoleArn)"
printf '  AWS_MODEL_EXECUTION_ROLE_ARN = %s\n' "$(output "$stack-github-iam" ModelExecutionRoleArn)"
printf '  AWS_REGION = %s\n' "$AWS_REGION"
printf '  PROJECT_ACCOUNT_ID = %s\n' "$(aws sts get-caller-identity --query Account --output text)"
printf '  PROJECT_STACK = %s\n' "$stack"

user=$(output "$stack-github-iam" GitHubUserName)
if [[ "$(aws iam list-access-keys --user-name "$user" --query 'length(AccessKeyMetadata)' --output text)" != 0 ]]; then
  echo
  echo "This user already has an access key, so no new key was made."
  exit
fi
echo
read -r -p "Next, a secret key will be shown once. Press Enter when nobody can see the screen. "
key=$(aws iam create-access-key --user-name "$user" --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text)
echo "Add these as GitHub SECRETS. Never put them in a file, a chat or a screenshot:"
printf '  AWS_ACCESS_KEY_ID = %s\n  AWS_SECRET_ACCESS_KEY = %s\n' $key
echo "Run 'clear' after you have saved them."
