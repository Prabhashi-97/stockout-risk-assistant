# Stock-out Risk Assistant

This prototype helps inventory planners decide which items to check first.

- A **machine learning model** on Amazon SageMaker predicts if an item has a high or low risk of running out.
- A **foundation model** on Amazon Bedrock writes a short summary and a handover note about that risk.
- The planner makes the final decision. The system never places an order.

All data is synthetic. The names, phone numbers and email addresses in the test files are made up.

![Architecture diagram](docs/architecture.png)

## Contents

| Path | Purpose |
|---|---|
| `src/model/` | Training, evaluation and the prediction server |
| `src/assistant/` | Foundation model call, personal data removal, output checks and failure handling |
| `infra/` | AWS resources as CloudFormation templates |
| `scripts/pipeline-definition.py` | The SageMaker pipeline, including the quality gate |
| `scripts/local-gate-test.py` | Local test with a good model and a failing model |
| `.github/workflows/ci.yml` | Tests on every push |
| `.github/workflows/deploy-approved.yml` | Separate workflow that deploys an approved model |
| `events/` and `data/` | Synthetic test requests and training data |
| `tests/` | Offline tests |
| `docs/` | [Setup steps](docs/setup.md), [decision note](docs/technical-decision-note.md), [evidence](docs/evidence.md) |

## Run locally

Python 3.13 is needed. No AWS account is needed for this part.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows Git Bash: source .venv/Scripts/activate
pip install -r requirements.txt -r requirements-app.txt pytest
python scripts/local-gate-test.py
pytest -q
```

## Run on AWS

Follow [docs/setup.md](docs/setup.md). It covers the build, approval, deployment, tests and cleanup.

## Test cases for the assistant

| Command after `python3 src/assistant/app.py` | Expected result |
|---|---|
| `events/request-high-risk.json --show-steps` | Personal details are replaced, then a checked note is shown |
| `events/request-low-risk.json` | Low risk with a note |
| `events/request-harmful-note.json --show-steps` | The guardrail should stop the note before it reaches the foundation model |
| `events/request-high-risk.json --simulate bedrock-down` | Risk is still shown with a standard message |
| `events/request-high-risk.json --simulate endpoint-down` | No risk is shown and the planner is told to check by hand |
| `events/request-high-risk.json --simulate unsafe-output` | A wrong answer is stopped by the output checks |

## Security

- No keys or passwords are stored in this repository. The deployment key is kept in GitHub Secrets. It can only switch to one deployment role, and that access ends after one hour.
- The endpoint only accepts signed requests from an allowed AWS identity.
- Training, evaluation and serving containers have no internet access.
- The data bucket is encrypted and blocks public access.

Reused code and own work are listed in [ATTRIBUTION.md](ATTRIBUTION.md).
