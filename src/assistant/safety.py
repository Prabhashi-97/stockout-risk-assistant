"""Personal data removal and answer checks."""

import json
import re

# check emails and NIC numbers before phone numbers
PII_PATTERNS = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("NATIONAL_ID", re.compile(r"\b(?:\d{9}[VvXx]|\d{12})\b")),
    ("PHONE", re.compile(r"(?<![\w.])(?:\+\d{1,3}[\s-]?|0)\d{2}[\s-]?\d{3}[\s-]?\d{3,4}\b")),
]
# Bedrock can miss a name, so likely names are removed here too: after a title or
# a word like "contact", after initials, or two capitalised words together.
_NOT_NAMES = r"(?!(?:Mr|Mrs|Ms|Miss|Dr|Supplier|Planner|Stock|Item|Contact|Call|Ask|Email|Check|The|This)\b)"
_WORD = _NOT_NAMES + r"[A-Z][a-z]+(?:[A-Z][a-z]+)?"
_FULL_NAME = rf"{_WORD}(?:\s+(?:de\s+)?{_WORD})*"
_INITIALS = r"(?:[A-Z]\.\s*)"
_LEAD = (r"(?:(?:[Cc]ontact|[Cc]all|[Aa]sk|[Ee]mail|[Pp]hone|[Mm]essage|[Tt]ell|[Ii]nform|"
         r"(?:[Ss]peak|[Tt]alk|[Ss]poke) (?:to|with))(?:\s+(?:Mrs?|Ms|Miss|Dr)\b\.?)?|(?:Mrs?|Ms|Miss|Dr)\b\.?)")
NAME_PATTERNS = [
    (re.compile(rf"\b({_LEAD}\s+){_INITIALS}*{_FULL_NAME}"), r"\1[NAME]"),
    (re.compile(rf"\b{_INITIALS}+{_FULL_NAME}"), "[NAME]"),
    (re.compile(rf"\b{_WORD}(?:\s+(?:de\s+)?{_WORD})+"), "[NAME]"),
]
ORDER_CLAIM = re.compile(
    r"\b(?:order|purchase)\b[^.]{0,30}\b(?:has been|have been|was|were|is now)\s+"
    r"(?:placed|submitted|cancelled|canceled|approved|changed)\b", re.IGNORECASE)
WORD_LIMITS = {"summary": 50, "handover_note": 40}


class UnsafeOutput(ValueError):
    """Answer failed a check."""


def redact(text):
    found = []
    for label, pattern in PII_PATTERNS:
        text, count = pattern.subn(f"[{label}]", text)
        found += [label] * count
    for pattern, label in NAME_PATTERNS:
        text, count = pattern.subn(label, text)
        found += ["NAME"] * count
    return text, found


def _numbers(text):
    return {float(value.replace(",", "")) for value in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _allowed_numbers(facts):
    given = _numbers(facts)
    # 0.72 can also be written as 72%
    return given | {round(value * 100, 2) for value in given if value <= 1}


def validate_output(raw, expected_risk, facts):
    text = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    try:
        answer = json.loads(fenced.group(1) if fenced else text)
    except (ValueError, RecursionError):
        raise UnsafeOutput("answer is not valid JSON") from None
    if not isinstance(answer, dict) or set(answer) != {"risk", *WORD_LIMITS}:
        raise UnsafeOutput("answer does not have exactly the expected fields")
    if answer["risk"] != expected_risk:
        raise UnsafeOutput("answer disagrees with the risk model")
    for field, limit in WORD_LIMITS.items():
        value = answer[field]
        if not isinstance(value, str) or not value.strip():
            raise UnsafeOutput(f"{field} is empty")
        # allow some extra words
        if len(value.split()) > limit * 1.5:
            raise UnsafeOutput(f"{field} is too long")
        if redact(value)[1]:
            raise UnsafeOutput(f"{field} contains personal details")
        if ORDER_CLAIM.search(value):
            raise UnsafeOutput(f"{field} claims that an order was changed")
        if _numbers(value) - _allowed_numbers(facts):
            raise UnsafeOutput(f"{field} contains a number that was not in the input")
    return answer
