#!/usr/bin/env bash
# Show that the endpoint refuses an unsigned request and accepts a signed one.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_REGION:?Set AWS_REGION first, for example ap-south-1}"
export AWS_PAGER=""
endpoint="${PROJECT_STACK:-stockout-risk-assistant}"
event=events/item-high-risk.json

echo "1. Request without AWS credentials"
status=$(curl -sS -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  --data-binary "@$event" "https://runtime.sagemaker.$AWS_REGION.amazonaws.com/endpoints/$endpoint/invocations")
echo "   HTTP status: $status"
[[ "$status" == 403 ]] || { echo "   Expected 403." >&2; exit 1; }

echo "2. Request signed with the current AWS identity"
aws sts get-caller-identity --query Arn --output text | sed 's/^/   Caller: /'
result=$(mktemp)
trap 'rm -f -- "$result"' EXIT
aws sagemaker-runtime invoke-endpoint --endpoint-name "$endpoint" \
  --content-type application/json --body "fileb://$event" "$result" >/dev/null
echo "   Answer: $(cat "$result")"

echo "3. Status and creation details"
aws sagemaker describe-endpoint --endpoint-name "$endpoint" \
  --query '{Status:EndpointStatus,Config:EndpointConfigName,LastModified:LastModifiedTime}' --output table
