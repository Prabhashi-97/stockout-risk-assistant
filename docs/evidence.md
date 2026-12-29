# Evidence

| Criterion | What it shows | Evidence |
|---|---|---|
| Automated ML pipeline | Pipeline run with all steps successful | [Pipeline](../evidence/01-pipeline.png) |
| Registration gate and failure test | Evaluation report, and a local test where one model passes and one is rejected | [Evaluation](../evidence/02-evaluation.png), [Gate test](../evidence/03-gate-test.png) |
| Registry, versions and approval | Model version before and after approval | [Pending](../evidence/04-pending.png), [Approved](../evidence/05-approved.png) |
| Separate deployment workflow | Successful run of the deployment workflow in GitHub Actions | [Deployment](../evidence/06-deploy.png) |
| Authenticated inference | Request without credentials refused, signed request answered with the model version | [Endpoint](../evidence/07-endpoint.png) |
| Rollback | Steps to return to an older approved version | [Decision note](technical-decision-note.md) |
| Foundation model integration | Risk result with a written note | [Assistant](../evidence/08-assistant.png) |
| Output validation | Badly formed answer stopped, and automatic test results | [Invalid output](../evidence/09-invalid-output.png), [Tests](../evidence/10-tests.png) |
| Personal data | Names and contact details removed before the foundation model is called | [Personal data](../evidence/11-personal-data.png) |
| Output safety and guardrails | Unsafe answer stopped, harmful note result and guardrail settings | [Unsafe output](../evidence/12-unsafe-output.png), [Harmful note](../evidence/13-harmful-note.png), [Guardrail](../evidence/14-guardrail.png) |
| Dependency failure | Results when Bedrock or the endpoint is not available | [Failures](../evidence/15-failures.png) |
| Architecture diagram | System design | [Diagram](architecture.png) |
| Repository and instructions | Project overview and setup steps | [README](../README.md), [Setup](setup.md) |
| Demonstration | Recorded demo | ADD VIDEO LINK HERE |
| Cleanup | No endpoint left in AWS | [Cleanup](../evidence/16-cleanup.png) |