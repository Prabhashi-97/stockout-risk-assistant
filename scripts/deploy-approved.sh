#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "$#" != 1 ]]; then
  echo "Usage: bash scripts/deploy-approved.sh MODEL_PACKAGE_ARN" >&2
  exit 2
fi
package_arn="$1"
: "${AWS_REGION:?Set AWS_REGION to the project Region}"
: "${PROJECT_ACCOUNT_ID:?Set PROJECT_ACCOUNT_ID to the approved project account ID}"
export AWS_PAGER=""

stack="${PROJECT_STACK:-stockout-risk-assistant}"
registry_group="${stack}-registry"

account=$(aws sts get-caller-identity --query Account --output text)
if [[ "$account" != "$PROJECT_ACCOUNT_ID" ]]; then
  echo "AWS caller account does not match the approved project account." >&2
  exit 2
fi
package_number="${package_arn##*/}"
if [[ ! "$package_number" =~ ^[1-9][0-9]*$ ||
      "$package_arn" != arn:*:sagemaker:"$AWS_REGION":"$account":model-package/"$registry_group/$package_number" ]]; then
  echo "Use a versioned package ARN from the project model group in this account and Region." >&2
  exit 2
fi

release=$(aws sagemaker describe-model-package --model-package-name "$package_arn" \
  --query '[ModelApprovalStatus,ModelPackageStatus,InferenceSpecification.Containers[0].Image,InferenceSpecification.Containers[0].ModelDataUrl,CustomerMetadataProperties.ReleaseVersion,InferenceSpecification.SupportedRealtimeInferenceInstanceTypes[0]]' \
  --output text)
IFS=$'\t' read -r approval status image_uri model_uri version instance_type <<< "$release"
if [[ "$approval" != Approved || "$status" != Completed ]]; then
  printf 'Deployment blocked. The package must be Approved and Completed. Found approval=%s, status=%s.\n' \
    "$approval" "$status" >&2
  exit 3
fi

asset_output() {
  aws cloudformation describe-stacks --stack-name "${stack}-assets" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text
}
bucket=$(asset_output ArtifactBucket)
repository_uri=$(asset_output ImageRepositoryUri)
digest="${image_uri##*@sha256:}"
if [[ "$bucket" == None || -z "$bucket" || "$repository_uri" == None || -z "$repository_uri" ||
      "$image_uri" != "$repository_uri@sha256:"* || ! "$digest" =~ ^[0-9a-f]{64}$ ||
      "$model_uri" != "s3://$bucket/training-output/"*/model.tar.gz ||
      ! "$version" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$ || ! "$instance_type" =~ ^ml\.[a-z0-9]+\.[a-z0-9]+$ ]]; then
  echo "Package is missing a release version, serving type, or pinned asset from this project." >&2
  exit 2
fi

printf 'Approved package: %s\nServing image: %s\nModel artifact: %s\n' "$package_arn" "$image_uri" "$model_uri"
artifact_key="${model_uri#s3://"$bucket"/}"

watch_stack_status() {
  local status previous=""
  while :; do
    if status=$(aws cloudformation describe-stacks --stack-name "$stack" \
        --cli-connect-timeout 5 --cli-read-timeout 5 --query 'Stacks[0].StackStatus' \
        --output text 2>/dev/null) && [[ -n "$status" && "$status" != "$previous" ]]; then
      printf 'CloudFormation stack status: %s\n' "$status" >&2
      previous="$status"
    fi
    sleep 10 </dev/null >/dev/null 2>&1
  done
}

stop_stack_watch() {
  if [[ -n "$stack_watch_pid" ]]; then
    kill "$stack_watch_pid" 2>/dev/null || true
    wait "$stack_watch_pid" 2>/dev/null || true
    stack_watch_pid=""
  fi
}

deploy_endpoint() {
  local deploy_status=0
  if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    watch_stack_status &
    stack_watch_pid=$!
  fi
  aws cloudformation deploy --template-file infra/endpoint.yaml --stack-name "$stack" \
    --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
    --parameter-overrides "ArtifactBucket=$bucket" "ArtifactKey=$artifact_key" \
    "ImageUri=$image_uri" "ImageRepositoryName=${repository_uri#*/}" "InstanceType=$instance_type" \
    "ExistingModelExecutionRoleArn=${AWS_MODEL_EXECUTION_ROLE_ARN:-}" "$@" || deploy_status=$?
  stop_stack_watch
  return "$deploy_status"
}

scratch=$(mktemp -d "${TMPDIR:-/tmp}/project-approved.XXXXXX")
stack_watch_pid=""
cleanup() {
  stop_stack_watch
  rm -rf -- "$scratch"
}
trap cleanup EXIT

invoke() {
  aws sagemaker-runtime invoke-endpoint --endpoint-name "$stack" \
    --cli-connect-timeout 5 --cli-read-timeout 10 \
    --content-type application/json --body fileb://events/item-high-risk.json "$1" >/dev/null
}

verify_release() {
  invoke "$scratch/prediction.json"
  python3 - "$scratch/prediction.json" "$1" <<'PY'
import json
import sys
from pathlib import Path

result, expected = sys.argv[1:]
prediction = json.loads(Path(result).read_text())
if prediction.get("modelVersion") != expected:
    raise SystemExit(f"Smoke test expected modelVersion={expected}, received {prediction.get('modelVersion')}")
print(json.dumps(prediction))
PY
}

deploy_endpoint || {
  aws cloudformation describe-stack-events --stack-name "$stack" --max-items 30 \
    --query "StackEvents[?ResourceStatus=='CREATE_FAILED' || ResourceStatus=='UPDATE_FAILED'].[LogicalResourceId,ResourceStatus,ResourceStatusReason]" \
    --output table || true
  exit 1
}
aws sagemaker describe-endpoint --endpoint-name "$stack" \
  --query '{Endpoint:EndpointName,Status:EndpointStatus}' --output table
verify_release "$version"
