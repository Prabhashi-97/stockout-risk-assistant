# Reused code and contributions

## Reused from the workshop

Source: [sagemaker-ai-signal-to-action-workshop](https://github.com/rav94/sagemaker-ai-signal-to-action-workshop) by Ravindu Fernando.

| File | Change |
|---|---|
| `infra/assets.yaml`, `registry.yaml`, `pipeline.yaml`, `studio.yaml` | Renamed for this project |
| `infra/endpoint.yaml`, `infra/github-deploy-iam.yaml` | Renamed. Live rollback drill and its permissions removed. OIDC login replaced with a limited user, because the AWS Free plan blocks it |
| `scripts/build-candidate.sh` | Based on `deploy.sh`. Studio made optional, allowed machine types chosen automatically and a second image build method added |
| `scripts/deploy-approved.sh`, `deploy-approved.yml` | Renamed. Rollback drill removed |
| `scripts/pipeline-definition.py` | Same structure. New data, two-part quality gate and new limits |
| `src/model/serve.py`, `src/model/evaluate.py`, `Dockerfile` | Same structure. New input checks, features, metrics and response |

The second workshop repository, [ai-signal-insight-action-workshop](https://github.com/rav94/ai-signal-insight-action-workshop), was used as a reference for the Bedrock call and the guardrail template.

## New in this project

- Stock-out use case, synthetic data generator, features and model
- Local gate test that reads the limits from the real pipeline definition
- Assistant in `src/assistant/`: personal data removal, guardrail handling, output checks and failure handling
- GitHub access setup, guardrail policy, endpoint access check, cleanup script, tests and CI workflow
- Architecture diagram and documents
