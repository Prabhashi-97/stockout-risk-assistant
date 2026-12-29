"""Tests with fake AWS clients."""

import importlib.util
import io
import json
from pathlib import Path
import sys

import pytest
from botocore.exceptions import EndpointConnectionError

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src/assistant"), str(ROOT / "src/model")]

from app import Assistant  # noqa: E402
from features import clean_item  # noqa: E402
from safety import UnsafeOutput, redact, validate_output  # noqa: E402

REQUEST = json.loads((ROOT / "events/request-high-risk.json").read_text())
GOOD = {"risk": "high", "summary": "Stock is 120 units and sales are 30 a day, so it may run out.",
        "handover_note": "Check the supplier delay before the next delivery."}
DOWN = EndpointConnectionError(endpoint_url="https://example.invalid")


class FakeSageMaker:
    def __init__(self, error=None):
        self.error = error

    def invoke_endpoint(self, **_):
        if self.error:
            raise self.error
        body = {"itemId": "ITEM-9001", "risk": "high", "highRiskProbability": 0.97, "modelVersion": "v1"}
        return {"Body": io.BytesIO(json.dumps(body).encode())}


class FakeBedrock:
    def __init__(self, answers=(json.dumps(GOOD),), error=None, block=None):
        self.answers, self.error, self.block, self.sent = list(answers), error, block, []

    def apply_guardrail(self, source, content, **_):
        text = content[0]["text"]["text"]
        if self.block == source:
            found = {"contentPolicy": {"filters": [{"type": "PROMPT_ATTACK", "action": "BLOCKED"}]}}
            return {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "blocked"}], "assessments": [found]}
        if "Kamal Fernando" in text:
            found = {"sensitiveInformationPolicy": {"piiEntities": [{"type": "NAME", "action": "ANONYMIZED"}]}}
            return {"action": "GUARDRAIL_INTERVENED", "assessments": [found],
                    "outputs": [{"text": text.replace("Kamal Fernando", "{NAME}")}]}
        return {"action": "NONE", "outputs": [], "assessments": []}

    def converse(self, messages, **_):
        if self.error:
            raise self.error
        self.sent.append(messages[0]["content"][0]["text"])
        return {"output": {"message": {"content": [{"text": self.answers.pop(0)}]}}}


def run(bedrock, sagemaker=None, simulate=None):
    assistant = Assistant(sagemaker or FakeSageMaker(), bedrock, "endpoint", "id", "1", simulate=simulate)
    return assistant.run(REQUEST)


def test_registration_gate_accepts_good_model_and_rejects_weak_model():
    spec = importlib.util.spec_from_file_location("gate", ROOT / "scripts/local-gate-test.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    assert gate.run("good", weak=False)[2]["Name"] == "RegisterCandidate"
    assert gate.run("weak", weak=True)[2]["Name"] == "RejectBelowThreshold"


def test_full_flow_returns_checked_note():
    result, _ = run(FakeBedrock())
    assert result["status"] == "ok"
    assert result["note"]["source"] == "foundation_model"
    assert result["prediction"]["modelVersion"] == "v1"


def test_personal_details_never_reach_the_foundation_model():
    bedrock = FakeBedrock()
    _, trace = run(bedrock)
    for secret in ("Kamal", "Fernando", "077", "kamal@example.com"):
        assert secret not in bedrock.sent[0]
    assert trace["personalDetailsRemoved"] == ["EMAIL", "NAME", "PHONE"]


@pytest.mark.parametrize("text", ["0771234567", "077 123 4567", "+94 77 123 4567", "+94771234567",
                                  "011-234-5678", "nimal@example.lk", "199012345678", "901234567V"])
def test_redact_finds_common_formats(text):
    assert redact(f"Call {text} today")[1]


@pytest.mark.parametrize("text", ["Contact Kamal Fernando before noon", "Please call Nimal", "W.D. Silva is late",
                                  "Spoke to Mr. Perera today", "Ask Dr. Saman de Silva", "Ruwan Jayasuriya will reply"])
def test_redact_finds_names_without_bedrock(text):
    safe, found = redact(text)
    assert "NAME" in found
    assert not any(name in safe for name in ("Kamal", "Fernando", "Nimal", "Silva", "Perera", "Saman", "Ruwan", "Jayasuriya"))


@pytest.mark.parametrize("text", ["Contact the supplier.", "Check the supplier delay.", "Stock is low. The supplier may be late.",
                                  "Contact Supplier about the delivery."])
def test_redact_keeps_normal_sentences(text):
    assert redact(text) == (text, [])


def test_redact_keeps_normal_stock_numbers():
    text = "120 units, 30 a day, 7 days, order 4500 on 2026-12-28"
    assert redact(text) == (text, [])


@pytest.mark.parametrize("bedrock", [FakeBedrock(error=DOWN), FakeBedrock(block="INPUT"), FakeBedrock(block="OUTPUT")])
def test_note_failure_keeps_the_prediction(bedrock):
    result, _ = run(bedrock)
    assert result["status"] == "note_unavailable"
    assert result["prediction"]["risk"] == "high"
    assert result["note"]["source"] == "standard_message"


def test_blocked_input_is_never_sent():
    bedrock = FakeBedrock(block="INPUT")
    run(bedrock)
    assert bedrock.sent == []


def test_endpoint_failure_gives_no_risk_and_no_note():
    bedrock = FakeBedrock()
    result, _ = run(bedrock, sagemaker=FakeSageMaker(DOWN))
    assert result["status"] == "prediction_unavailable"
    assert result["prediction"] is None
    assert bedrock.sent == []


def test_one_bad_answer_is_retried_and_two_are_not_shown():
    assert run(FakeBedrock(["not json", json.dumps(GOOD)]))[0]["status"] == "ok"
    assert run(FakeBedrock(["not json", "not json"]))[0]["status"] == "note_unavailable"


@pytest.mark.parametrize("simulate", ["invalid-output", "unsafe-output"])
def test_simulated_bad_answers_are_stopped(simulate):
    result, _ = run(FakeBedrock(), simulate=simulate)
    assert result["note"]["source"] == "standard_message"
    assert "5000" not in json.dumps(result)


@pytest.mark.parametrize("change, reason", [
    ({"risk": "low"}, "disagrees"),
    ({"summary": "Order 999 units now."}, "number"),
    ({"summary": "The order has been placed."}, "order was changed"),
    ({"handover_note": "Email nimal@example.com"}, "personal details"),
    ({"summary": "word " * 90}, "too long"),
    ({"extra": "field"}, "expected fields"),
])
def test_output_rules(change, reason):
    with pytest.raises(UnsafeOutput, match=reason):
        validate_output(json.dumps({**GOOD, **change}), "high", "120 30")


def test_rate_may_be_written_as_a_percentage():
    answer = {**GOOD, "summary": "The supplier is on time 72% of the time."}
    assert validate_output(json.dumps(answer), "high", "120 30 0.72")


@pytest.mark.parametrize("change", [{"stock_on_hand": "lots"}, {"stock_on_hand": -1},
                                    {"avg_daily_sales": 0}, {"supplier_on_time_rate": float("nan")}])
def test_bad_items_are_rejected(change):
    with pytest.raises(ValueError):
        clean_item({**REQUEST["item"], **change})
