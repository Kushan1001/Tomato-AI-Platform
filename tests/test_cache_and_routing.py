import pytest

from app.gateway.router import resolve_model
from app.services.cache_policy import is_cacheable, same_facts


@pytest.mark.parametrize("a, b, same", [
    ("What is your refund policy?", "Tell me your refund policy", True),
    ("Refund order 12", "Refund order 13", False),
    ("What is the capital of France?", "What is the capital of Germany?", False),
    ("Can I return shoes?", "Can I not return shoes?", False),
])
def test_only_the_same_facts_share_an_answer(a, b, same):
    assert same_facts(a, b) is same


def test_tool_conversations_are_never_cached():
    question = {"role": "user", "content": "hi"}
    assert is_cacheable([question], None)
    assert not is_cacheable([question], [{"type": "function"}])
    assert not is_cacheable([question, {"role": "tool", "content": "x"}, question], None)


def test_routing():
    assert resolve_model("auto", "t", "cheapest").provider == "openai"
    assert resolve_model("a-model-nobody-knows", "t", "best_quality").provider == "gemini"
    assert resolve_model("fastest", "t", "cheapest").provider == "gemini"
    assert resolve_model("gpt-4o-mini", "t", "best_quality").provider == "openai"
    assert resolve_model("gemini:gemini-3.5-flash-lite", "t", None).provider == "gemini"
