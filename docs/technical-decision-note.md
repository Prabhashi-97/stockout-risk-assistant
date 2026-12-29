# Technical Decision Note

## Use case

Inventory planners check many items every day. My system predicts which items may run out of stock. It also writes a short note for the next planner. All the data is synthetic.

## Architecture

I used AWS because it has both services I needed. SageMaker runs the ML model and Bedrock gives the foundation model. The workshop also used AWS.

Training and deployment are separate. A SageMaker pipeline trains, tests and registers the model. After I approve it, a GitHub workflow deploys it.

The assistant is a small Python program, which keeps the cost low. GitHub signs in to AWS with a key saved in GitHub Secrets. This key can only be used for deployment.

## When a model can be released

I used logistic regression because it is simple and easy to explain. The model is tested on 200 items it has not seen before. It must pass two limits:

- **It must find at least 80% of the real stock-outs.** A missed stock-out means lost sales.
- **At least 60% of its warnings must be correct.** Planners will ignore the system if there are too many wrong warnings.

My model got 85% and 69% in the local test. I did not use accuracy as a limit. A model that always says "low" gets 73% accuracy but finds no stock-outs.

A failed model is not registered. A passed model still needs approval before it can be deployed.

## Foundation model safety

- My code removes emails, phone numbers, NIC numbers and likely names from the planner's note.
- Bedrock Guardrails is a second check for names and addresses, and it also blocks harmful text. In my test it missed a name, so I added name removal to my code.
- The answer is checked before the planner sees it. It must have the correct format, match the predicted risk, and have no new numbers or personal details.

These checks cannot find every mistake, so the planner makes the final decision.

## Failure handling

- **Bedrock is down or a check fails:** the planner sees the risk with a standard message.
- **The endpoint is down:** no risk is shown, and the planner is asked to check the item manually.

## Rollback

1. Find the last good approved version in the model registry.
2. Run the GitHub deployment workflow again with that version.
3. Check that the endpoint is running and shows the old version name.
4. Send the test items again and compare the results.
5. Mark the bad version as rejected.

## Limits

The scores come from synthetic data, so real results may be different. A real system would also need monitoring.