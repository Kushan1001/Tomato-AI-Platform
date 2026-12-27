import re

NEGATIONS = {"not", "no", "never", "without", "cannot", "except", "नहीं", "मत", "बिना"}


def is_cacheable(messages, tools) -> bool:
    """Only plain questions. Tool results and live actions must never be replayed."""

    if tools or not messages or messages[-1].get("role") != "user":
        return False

    return all(
        message.get("role") != "tool"
        and not message.get("tool_calls")
        and isinstance(message.get("content"), str)
        and message["content"].strip()
        for message in messages
    )


def _facts(text):
    words = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text)
    numbers = sorted(w.lower() for w in words if any(c.isdigit() for c in w))
    # Names and places: capitalised words, except the first word of a sentence.
    names = {w.lower() for w in re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][^\W_]+", text)}
    negated = any(w.lower() in NEGATIONS or w.lower().endswith(("n't", "n’t")) for w in words)
    return numbers, names, negated


def same_facts(question: str, cached_question: str) -> bool:
    """Similar wording is not enough: "refund order 12" and "refund order 13"
    have almost the same embedding but need different answers."""

    return _facts(question) == _facts(cached_question)
