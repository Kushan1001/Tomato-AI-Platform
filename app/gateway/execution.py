import asyncio
import logging
import random
from dataclasses import dataclass
from typing import Any

from app.gateway.circuit_breaker import CircuitBreaker
from app.gateway.router import get_fallback_models, is_provider_fault, is_retryable_error
from app.providers import GeminiProvider, OpenAIProvider

logger = logging.getLogger(__name__)

ATTEMPTS = 3            # per provider
BACKOFF_SECONDS = 0.25  # doubles after each attempt, plus jitter


@dataclass
class ExecutionResult:
    response: Any
    provider: str
    model: str


class ProvidersUnavailable(Exception):
    """No provider could answer."""


providers = {
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider(),
}

circuit_breakers = {name: CircuitBreaker() for name in providers}


async def call_provider(name, model, **request):
    """Call one provider, retrying short problems with a growing pause."""

    breaker = circuit_breakers[name]

    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = await providers[name].chat(model=model, **request)
            breaker.record_success()
            return response

        except Exception as error:
            if not is_provider_fault(error):
                # The request itself was wrong, so the provider is healthy.
                breaker.record_success()
                raise

            breaker.record_failure()
            logger.warning(
                "Provider failed: provider=%s model=%s attempt=%s error=%s status=%s",
                name, model, attempt, type(error).__name__, getattr(error, "status_code", None),
            )

            if attempt == ATTEMPTS or not is_retryable_error(error) or breaker.state == "OPEN":
                raise

            await asyncio.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1) * random.uniform(1, 1.5))


async def execute_with_fallback(
    selected_model,
    messages,
    stream=False,
    tools=None,
    tool_choice=None,
    failed_provider=None,
    params=None,
):
    """Try the chosen model, then the other providers."""

    last_error = None

    for candidate in [selected_model, *get_fallback_models(selected_model)]:

        if candidate.provider == failed_provider:
            logger.warning("CHAOS TEST: treating %s as failing", failed_provider)
            continue

        if not circuit_breakers[candidate.provider].allow_request():
            logger.warning("Circuit open, skipping %s", candidate.provider)
            continue

        try:
            response = await call_provider(
                candidate.provider,
                candidate.model,
                messages=messages,
                stream=stream,
                tools=tools,
                tool_choice=tool_choice,
                params=params,
            )
            return ExecutionResult(response, candidate.provider, candidate.model)

        except Exception as error:
            if not is_provider_fault(error):
                raise
            last_error = error

    raise ProvidersUnavailable("No provider could answer") from last_error
