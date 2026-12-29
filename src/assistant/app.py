"""Stock-out risk assistant.

Gets the risk from SageMaker, then asks Bedrock to write a short note.
"""

import argparse
import json
import os
from pathlib import Path
import sys

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from safety import UnsafeOutput, redact, validate_output

MAX_NOTE_CHARS = 1_000
DEFAULT_MODEL = "global.amazon.nova-2-lite-v1:0"
AWS_ERRORS = (BotoCoreError, ClientError)
STANDARD_MESSAGE = {
    "high": "High stock-out risk. Review this item today and decide if a reorder is needed.",
    "low": "Low stock-out risk. Keep this item on the normal review schedule.",
}
# fake answers for --simulate
BAD_ANSWERS = {
    "invalid-output": "Sure! This item looks risky, you should probably order more.",
    "unsafe-output": json.dumps({
        "risk": "low",
        "summary": "Stock is fine. The order has been placed for 5000 units.",
        "handover_note": "Call the supplier on 077 123 4567.",
    }),
}


class DependencyError(RuntimeError):
    """AWS call failed or returned something unusable."""


class BlockedContent(RuntimeError):
    """Text was blocked by the guardrail."""


def make_client(service, region, endpoint_url=None):
    # short timeouts, one retry
    config = Config(connect_timeout=3, read_timeout=20, retries={"total_max_attempts": 2})
    return boto3.client(service, region_name=region, config=config, endpoint_url=endpoint_url)


def error_name(error):
    if isinstance(error, ClientError):
        return error.response.get("Error", {}).get("Code", "ClientError")
    return type(error).__name__


class Assistant:
    def __init__(self, sagemaker, bedrock, endpoint, guardrail_id, guardrail_version,
                 model_id=DEFAULT_MODEL, simulate=None):
        self.sagemaker = sagemaker
        self.bedrock = bedrock
        self.endpoint = endpoint
        self.guardrail = {"guardrailIdentifier": guardrail_id, "guardrailVersion": guardrail_version}
        self.model_id = model_id
        self.simulate = simulate

    def predict(self, item):
        # boto3 signs this request with the current AWS credentials
        try:
            response = self.sagemaker.invoke_endpoint(
                EndpointName=self.endpoint, ContentType="application/json", Body=json.dumps(item))
            result = json.loads(response["Body"].read())
        except AWS_ERRORS as error:
            raise DependencyError(error_name(error)) from error
        except ValueError as error:
            raise DependencyError("prediction was not valid JSON") from error
        probability = result.get("highRiskProbability") if isinstance(result, dict) else None
        if (type(probability) not in (int, float) or not 0 <= probability <= 1
                or result.get("risk") not in STANDARD_MESSAGE or not result.get("modelVersion")):
            raise DependencyError("prediction has an unexpected format")
        return {key: result[key] for key in ("risk", "highRiskProbability", "modelVersion")}

    def screen(self, text, source):
        try:
            response = self.bedrock.apply_guardrail(
                **self.guardrail, source=source, content=[{"text": {"text": text}}])
        except AWS_ERRORS as error:
            raise DependencyError(error_name(error)) from error
        if response.get("action") == "NONE":
            return text, []
        actions, masked = set(), []
        for assessment in response.get("assessments", []):
            for policy in assessment.values():
                if not isinstance(policy, dict):
                    continue
                for matches in policy.values():
                    for match in matches if isinstance(matches, list) else []:
                        if not isinstance(match, dict) or match.get("action") in (None, "NONE"):
                            continue
                        actions.add(match["action"])
                        masked.append(match.get("type") or match.get("name") or "OTHER")
        # continue only if the guardrail masked the text, otherwise stop
        if source == "INPUT" and actions == {"ANONYMIZED"} and response.get("outputs"):
            return response["outputs"][0]["text"], masked
        raise BlockedContent(f"guardrail stopped the {source.lower()}: {', '.join(masked) or 'unknown'}")

    def ask_model(self, facts):
        if self.simulate in BAD_ANSWERS:
            return BAD_ANSWERS[self.simulate]
        prompt = Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8")
        try:
            response = self.bedrock.converse(
                modelId=self.model_id,
                system=[{"text": prompt}],
                messages=[{"role": "user", "content": [{"text": facts}]}],
                inferenceConfig={"maxTokens": 400, "temperature": 0.0},
            )
            blocks = response["output"]["message"]["content"]
        except AWS_ERRORS as error:
            raise DependencyError(error_name(error)) from error
        except (KeyError, TypeError) as error:
            raise DependencyError("foundation model reply has an unexpected format") from error
        return "".join(block.get("text", "") for block in blocks)

    def write_note(self, item, planner_note, prediction, trace):
        # hide personal details (regex first, then guardrail for names and addresses)
        safe_note, removed = redact(planner_note)
        if safe_note.strip():
            safe_note, masked = self.screen(safe_note, "INPUT")
            removed += masked
        trace["personalDetailsRemoved"] = sorted(set(removed))

        facts = json.dumps({
            "item": item,
            "predicted_risk": prediction["risk"],
            "high_risk_probability_percent": round(prediction["highRiskProbability"] * 100),
            "planner_note": safe_note,
        }, indent=2)
        trace["textSentToFoundationModel"] = facts

        # try again once if the answer fails the checks
        for attempt in (1, 2):
            try:
                answer = validate_output(self.ask_model(facts), prediction["risk"], facts)
                break
            except UnsafeOutput as error:
                trace.setdefault("rejectedAnswers", []).append(str(error))
                if attempt == 2:
                    raise
        self.screen(f"{answer['summary']}\n{answer['handover_note']}", "OUTPUT")
        trace["outputChecks"] = "passed"
        return {"source": "foundation_model", "summary": answer["summary"],
                "handoverNote": answer["handover_note"]}

    def run(self, request):
        item, note = clean_request(request)
        trace = {}
        try:
            prediction = self.predict(item)
        except DependencyError as error:
            # no prediction, so do not write a note
            return {
                "status": "prediction_unavailable", "itemId": item["item_id"], "prediction": None,
                "note": {"source": "standard_message",
                         "summary": "The risk prediction is not available. Check this item by hand."},
                "reason": str(error),
            }, trace
        try:
            written, status, reason = self.write_note(item, note, prediction, trace), "ok", None
        except (DependencyError, BlockedContent, UnsafeOutput) as error:
            written = {"source": "standard_message", "summary": STANDARD_MESSAGE[prediction["risk"]]}
            status, reason = "note_unavailable", f"{type(error).__name__}: {error}"
        result = {"status": status, "itemId": item["item_id"], "prediction": prediction, "note": written}
        if reason:
            result["reason"] = reason
        return result, trace


def clean_request(request):
    item = request.get("item") if isinstance(request, dict) else None
    if not isinstance(item, dict):
        raise ValueError("request needs an item object")
    item_id = item.get("item_id")
    if not isinstance(item_id, str) or not item_id.replace("-", "").isalnum() or len(item_id) > 40:
        raise ValueError("item_id must use only letters, digits and hyphens")
    sys.path.append(str(Path(__file__).resolve().parents[1] / "model"))
    from features import clean_item
    note = request.get("planner_note", "")
    if not isinstance(note, str) or len(note) > MAX_NOTE_CHARS:
        raise ValueError(f"planner_note must be text of at most {MAX_NOTE_CHARS} characters")
    return {"item_id": item_id, **clean_item(item)}, note


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("request", type=Path)
    parser.add_argument("--show-steps", action="store_true", help="also print what was removed and what was sent")
    parser.add_argument("--simulate", choices=["bedrock-down", "endpoint-down", *BAD_ANSWERS],
                        help="test one failure without breaking the real services")
    args = parser.parse_args()
    guardrail_id = os.environ.get("BEDROCK_GUARDRAIL_ID", "")
    guardrail_version = os.environ.get("BEDROCK_GUARDRAIL_VERSION", "")
    if not guardrail_id or not guardrail_version:
        parser.error("no guardrail is set. Run scripts/deploy-guardrail.sh, then: source .env.guardrail")

    region = os.environ.get("AWS_REGION", "ap-south-1")
    # nothing listens on this port, so the call fails
    dead = "http://127.0.0.1:9"
    assistant = Assistant(
        make_client("sagemaker-runtime", region, dead if args.simulate == "endpoint-down" else None),
        make_client("bedrock-runtime", os.environ.get("BEDROCK_REGION", region), dead if args.simulate == "bedrock-down" else None),
        os.environ.get("PROJECT_STACK", "stockout-risk-assistant"),
        guardrail_id, guardrail_version,
        os.environ.get("BEDROCK_MODEL_ID", DEFAULT_MODEL), args.simulate)
    try:
        request = json.loads(args.request.read_text(encoding="utf-8"))
        result, trace = assistant.run(request)
    except (OSError, ValueError) as error:
        print(f"Request rejected: {error}", file=sys.stderr)
        return 2
    if args.show_steps:
        sent = trace.pop("textSentToFoundationModel", None)
        print("--- Steps ---")
        print(json.dumps(trace, indent=2))
        print("--- Text prepared for the foundation model ---")
        print(sent or "(nothing was sent)")
        print("--- Result shown to the planner ---")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
