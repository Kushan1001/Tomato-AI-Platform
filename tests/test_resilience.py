import asyncio

import pytest

from app.gateway import execution
from app.gateway.circuit_breaker import CircuitBreaker
from app.gateway.router import resolve_model


class ProviderError(Exception):
    def __init__(self, status_code):
        self.status_code = status_code


class FakeProvider:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    async def chat(self, **_):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def run(monkeypatch):
    def start(openai, gemini, **options):
        monkeypatch.setattr(execution, "BACKOFF_SECONDS", 0)
        monkeypatch.setattr(execution, "providers", {"openai": openai, "gemini": gemini})
        monkeypatch.setattr(execution, "circuit_breakers", {"openai": CircuitBreaker(), "gemini": CircuitBreaker()})
        return asyncio.run(execution.execute_with_fallback(resolve_model("auto", "t", "cheapest"), [], **options))
    return start


def test_a_short_problem_is_retried(run):
    openai = FakeProvider(ProviderError(429))
    assert run(openai, FakeProvider()).provider == "openai"
    assert openai.calls == 2


@pytest.mark.parametrize("error", [ProviderError(500), ProviderError(429), ProviderError(401), TimeoutError()])
def test_falls_back_when_a_provider_keeps_failing(run, error):
    assert run(FakeProvider(*[error] * 9), FakeProvider()).provider == "gemini"


def test_a_bad_request_is_not_sent_to_another_provider(run):
    gemini = FakeProvider()
    with pytest.raises(ProviderError):
        run(FakeProvider(ProviderError(400)), gemini)
    assert gemini.calls == 0


def test_chaos_header_skips_the_provider(run):
    openai = FakeProvider()
    assert run(openai, FakeProvider(), failed_provider="openai").provider == "gemini"
    assert openai.calls == 0


def test_circuit_breaker_opens_and_closes():
    breaker = CircuitBreaker(failure_threshold=2, recovery_time=30)
    breaker.record_failure()
    assert breaker.allow_request()
    breaker.record_failure()
    assert breaker.state == "OPEN" and not breaker.allow_request()

    breaker.opened_at -= 31
    assert breaker.allow_request() and breaker.state == "HALF_OPEN"
    assert not breaker.allow_request()  # one trial at a time

    breaker.record_failure()
    assert breaker.state == "OPEN"
    breaker.opened_at -= 31
    breaker.allow_request()
    breaker.record_success()
    assert breaker.state == "CLOSED"
