#!/usr/bin/env bash
# Create the Bedrock guardrail and save its ID for the assistant.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_REGION:?Set AWS_REGION first, for example ap-south-1}"
export AWS_PAGER=""
export AWS_REGION="${BEDROCK_REGION:-$AWS_REGION}"  # Bedrock may use another Region
stack="${PROJECT_STACK:-stockout-risk-assistant}-guardrail"
aws cloudformation deploy --template-file infra/guardrail.yaml --stack-name "$stack" \
  --no-fail-on-empty-changeset
output() {
  aws cloudformation describe-stacks --stack-name "$stack" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text
}
printf 'export BEDROCK_GUARDRAIL_ID=%s\nexport BEDROCK_GUARDRAIL_VERSION=%s\n' \
  "$(output GuardrailId)" "$(output GuardrailVersion)" > .env.guardrail
cat .env.guardrail
echo "Now run: source .env.guardrail"
