# Setup

I ran this project on AWS in the Mumbai Region (`ap-south-1`) using a Free plan account.

## What is needed

- An AWS account
- A GitHub repository with this code on the `main` branch
- Access to a text model in Amazon Bedrock

I used AWS CloudShell, so nothing had to be installed on my computer.

## 1. Open the project in CloudShell

Upload the project zip using **Actions > Upload file**. Then run:

```bash
unzip stockout-risk-assistant.zip
cd stockout-risk-assistant
export AWS_REGION=ap-south-1 AWS_RETRY_MODE=adaptive AWS_MAX_ATTEMPTS=15
```

If CloudShell closes, open it again, go to the project folder and run the `export` line again.

## 2. Train the model

```bash
bash scripts/build-candidate.sh v1
```

This creates the AWS resources and starts the pipeline. The pipeline trains the model, tests it and registers it if it passes. Copy the pipeline execution ARN shown at the end.

To check the progress:

```bash
execution_arn='PASTE_THE_ARN_HERE'
aws sagemaker list-pipeline-execution-steps --pipeline-execution-arn "$execution_arn" \
  --query 'PipelineExecutionSteps[].[StepName,StepStatus]' --output table
```

Use a new name such as `v2` to train again.

## 3. Approve the model

Get the ARN of the registered model:

```bash
package_arn=$(aws sagemaker list-pipeline-execution-steps --pipeline-execution-arn "$execution_arn" \
  --query "PipelineExecutionSteps[?StepName=='RegisterCandidate'].Metadata.RegisterModel.Arn | [0]" --output text)
echo "$package_arn"
```

Check the test scores:

```bash
report=$(aws sagemaker describe-model-package --model-package-name "$package_arn" \
  --query 'ModelMetrics.ModelQuality.Statistics.S3Uri' --output text)
aws s3 cp "$report" -
```

If the scores are good, approve it:

```bash
aws sagemaker update-model-package --model-package-arn "$package_arn" \
  --model-approval-status Approved --approval-description "Passed both limits"
```

## 4. Connect GitHub to AWS

This is done only once.

```bash
bash scripts/setup-github-iam.sh
```

In GitHub, go to **Settings > Secrets and variables > Actions**. Add the five values under **Variables** and the two keys under **Secrets**. The keys must not be saved in the code.

## 5. Deploy the model

In GitHub, go to **Actions > Deploy approved model > Run workflow**. Paste the model ARN from step 3 and run it.

The endpoint uses credit for every hour it is running.

## 6. Test the endpoint

```bash
bash scripts/check-endpoint.sh
```

The request without AWS credentials should give 403. The signed request should return the risk and the model version.

## 7. Test the assistant

```bash
bash scripts/deploy-guardrail.sh
source .env.guardrail
python3 src/assistant/app.py events/request-high-risk.json --show-steps
```

The other test commands are in the [README](../README.md#test-cases-for-the-assistant).

## 8. Delete everything

```bash
bash scripts/cleanup.sh
```

After this, check in the AWS console that no SageMaker endpoint is left.