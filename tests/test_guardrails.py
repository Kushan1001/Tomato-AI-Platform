import pytest

from app.services.guardrail_service import guardrail_service
from app.services.json_schema_service import json_schema_service
from app.services.pii_service import pii_service


@pytest.mark.parametrize("text, expected", [
    ("call 9876543210", "call [PHONE_NUMBER]"),
    ("call +91 98765 43210 now", "call [PHONE_NUMBER] now"),
    ("मेरा नंबर ९८७६५४३२१० है", "मेरा नंबर [PHONE_NUMBER] है"),
    ("mail a.b@example.co.in", "mail [EMAIL_ADDRESS]"),
    ("Aadhaar 2345 6789 0123", "Aadhaar [AADHAAR]"),
    ("PAN ABCDE1234F", "PAN [PAN]"),
    ("card 4111 1111 1111 1111", "card [CREDIT_CARD]"),
])
def test_personal_data_is_removed(text, expected):
    assert pii_service.redact_text(text) == expected


@pytest.mark.parametrize("text", [
    "Where is order ORD1001?", "What is the capital of France?", "2 items for ₹2499 on 2026-12-27",
])
def test_ordinary_text_is_unchanged(text):
    assert pii_service.redact_text(text) == text


def test_tool_arguments_are_redacted():
    message = {"role": "assistant", "content": None, "tool_calls": [{"id": "1", "function": {"name": "f", "arguments": '{"phone": "9876543210"}'}}]}
    assert "9876543210" not in str(pii_service.redact_messages([message]))


def allowed(text, blocked):
    return guardrail_service.check_blocked_topics([{"role": "user", "content": text}], "t", blocked)["allowed"]


def test_blocked_topics():
    assert not allowed("Teach me gambling", ["gambling"])
    assert not allowed("How do I gamble online?", ["gambling"])
    assert allowed("Where is my order?", ["gambling"])
    assert allowed("Teach me gambling", [])
    assert not allowed("help with money laundering", None)


def test_schema_accepts_fenced_json_and_reports_errors():
    schema = {"type": "object", "required": ["a"]}
    assert json_schema_service.validate_response('```json\n{"a": 1}\n```', schema)["valid"]
    assert not json_schema_service.validate_response('{"b": 1}', schema)["valid"]
