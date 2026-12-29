#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "$#" != 1 || ! "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$ ]]; then
  echo "Usage: bash scripts/build-candidate.sh RELEASE_VERSION" >&2
  exit 2
fi
version="$1"
: "${AWS_REGION:?Set AWS_REGION to the project Region}"
export AWS_PAGER=""

stack="${PROJECT_STACK:-stockout-risk-assistant}"
if [[ ! "$stack" =~ ^[A-Za-z][A-Za-z0-9-]{0,53}$ ]]; then
  echo "Choose a CloudFormation base stack name of at most 54 characters." >&2
  exit 2
fi
assets_stack="$stack-assets"
registry_stack="$stack-registry"
pipeline_stack="$stack-pipeline"
studio_stack="$stack-studio"

aws sts get-caller-identity --query Account --output text >/dev/null
docker info >/dev/null 2>&1 || { echo "Docker is not running." >&2; exit 1; }

# Pick the first machine type that this account is allowed to use.
echo "Reading the SageMaker machine limits. This can take a minute."
quotas=$(aws service-quotas list-service-quotas --service-code sagemaker \
  --query 'Quotas[?Value > `0`].QuotaName' --output text | tr '\t' '\n')
pick_machine() {
  local usage="$1" family size
  for size in medium large xlarge 2xlarge; do
    for family in t2 t3 m5 c5 m6i c6i m7i c7i m4 c4; do
      if grep -qxF "ml.$family.$size for $usage usage" <<< "$quotas"; then
        echo "ml.$family.$size"
        return
      fi
    done
  done
  return 1
}
no_machine() {
  echo "This account has no allowed machine for: $1" >&2
  echo "Allowed SageMaker limits for jobs and endpoints:" >&2
  grep -E 'for (training job|processing job|endpoint) usage$' <<< "$quotas" | head -n 40 >&2 || echo "(none)" >&2
  exit 1
}
# New accounts often have no training job quota. A processing job can train the model too.
training_type="${PROJECT_TRAINING_INSTANCE_TYPE:-$(pick_machine 'training job' || echo processing)}"
evaluation_type="${PROJECT_EVALUATION_INSTANCE_TYPE:-$(pick_machine 'processing job' || true)}"
serving_type="${PROJECT_INSTANCE_TYPE:-$(pick_machine endpoint || true)}"
[[ -n "$evaluation_type" ]] || no_machine "processing job"
[[ -n "$serving_type" ]] || no_machine "endpoint"
printf 'Training: %s\nEvaluation: %s\nEndpoint: %s\n' "$training_type" "$evaluation_type" "$serving_type"

# Provision the artifact bucket before granting Studio access to evaluation reports.
aws cloudformation deploy --template-file infra/assets.yaml --stack-name "$assets_stack" \
  --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset

asset_output() {
  aws cloudformation describe-stacks --stack-name "$assets_stack" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text
}

bucket=$(asset_output ArtifactBucket)
repository_uri=$(asset_output ImageRepositoryUri)
repository_name="${repository_uri#*/}"
job_role=$(asset_output TrainingRoleArn)
# Studio is only used to look at the pipeline. Set SKIP_STUDIO=true to leave it out.
if [[ "${SKIP_STUDIO:-false}" != true ]]; then
  aws cloudformation deploy --template-file infra/studio.yaml --stack-name "$studio_stack" \
    --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
    --parameter-overrides "ProjectStackName=$stack" "ArtifactBucket=$bucket" ||
    echo "Studio could not be created. Continuing without it." >&2
fi
aws ecr get-login-password | docker login --username AWS --password-stdin "${repository_uri%%/*}"

sha256_of() {
  python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
}

publish_image() {
  local target="$1" tag="$2" details digest media_type
  # ECR serves the stored manifest as-is when SageMaker pulls by digest.
  if docker buildx version >/dev/null 2>&1; then
    docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
      --target "$target" --tag "$repository_uri:$tag" \
      --output type=registry,oci-mediatypes=false . >&2 || return
  else
    DOCKER_BUILDKIT=0 docker build --target "$target" --tag "$repository_uri:$tag" . >&2 || return
    docker push "$repository_uri:$tag" >&2 || return
  fi
  details=$(aws ecr describe-images --repository-name "$repository_name" \
    --image-ids "imageTag=$tag" --query 'imageDetails[0].[imageDigest,imageManifestMediaType]' \
    --output text) || return
  IFS=$'\t' read -r digest media_type <<< "$details"
  if [[ ! "$digest" =~ ^sha256:[0-9a-f]{64}$ || "$media_type" != application/vnd.docker.distribution.manifest.v2+json ]]; then
    printf 'Unexpected ECR manifest for %s (%s, %s). Rebuild with a fresh release label.\n' \
      "$tag" "$digest" "$media_type" >&2
    return 1
  fi
  printf '%s@%s\n' "$repository_uri" "$digest"
}
training_image=$(publish_image training "train-$version")
serving_image=$(publish_image serving "serve-$version")

# Publish the immutable inputs and install the native SageMaker graph.
definition=$(mktemp "${TMPDIR:-/tmp}/project-pipeline.XXXXXX")
trap 'rm -f -- "$definition"' EXIT
data_digest=$(sha256_of data/stock_items.csv)
data_uri="s3://$bucket/training-data/$data_digest/stock_items.csv"
python3 scripts/pipeline-definition.py "$bucket" "$data_uri" "$training_image" \
  "$serving_image" "$job_role" "$registry_stack" "$version" \
  "$training_type" "$evaluation_type" "$serving_type" > "$definition"
definition_digest=$(sha256_of "$definition")
definition_key="pipelines/$version/$definition_digest.json"
aws s3 cp data/stock_items.csv "$data_uri"
aws s3 cp "$definition" "s3://$bucket/$definition_key"
aws cloudformation deploy --template-file infra/registry.yaml --stack-name "$registry_stack" \
  --no-fail-on-empty-changeset
aws cloudformation deploy --template-file infra/pipeline.yaml --stack-name "$pipeline_stack" \
  --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
  --parameter-overrides "ArtifactBucket=$bucket" "DefinitionKey=$definition_key" \
  "JobRoleArn=$job_role" "PackageGroup=$registry_stack" "ImageRepositoryName=$repository_name"

printf 'Studio domain: %s\nStudio profile: project-reviewer\nPipeline: %s\n' \
  "$studio_stack" "$pipeline_stack"
aws sagemaker start-pipeline-execution --pipeline-name "$pipeline_stack" \
  --pipeline-execution-description "Project candidate $version" \
  --query PipelineExecutionArn --output text
