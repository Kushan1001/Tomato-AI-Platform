
import logging
from dataclasses import dataclass
from typing import Any

from app.gateway.circuit_breaker import CircuitBreaker
from app.gateway.router import (
    get_fallback_models,
    is_retryable_error,
)
from app.providers import OpenAIProvider, GeminiProvider


logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    response: Any
    provider: str
    model: str


providers = {
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider(),
}

circuit_breakers = {
    "openai": CircuitBreaker(),
    "gemini": CircuitBreaker(),
}


async def execute_with_fallback(
    selected_model,
    messages,
    stream=False,
    tools=None,
    tool_choice=None,
    failed_provider=None,
):
    candidates = [
        selected_model,
        *get_fallback_models(selected_model),
    ]

    last_error = None

    for candidate in candidates:
        provider_name = candidate.provider
        model_name = candidate.model

        if provider_name == failed_provider:
            logger.warning(
                "CHAOS TEST: Simulating failure for %s",
                provider_name,
            )
            last_error = RuntimeError(
                f"Simulated failure for {provider_name}"
            )
            continue

        breaker = circuit_breakers[provider_name]

        if not breaker.allow_request():
            logger.warning(
                "Circuit breaker is open for provider %s",
                provider_name,
            )
            continue

        provider = providers[provider_name]

        try:
            logger.info(
                "Calling provider=%s model=%s",
                provider_name,
                model_name,
            )

            response = await provider.chat(
                messages=messages,
                model=model_name,
                stream=stream,
                tools=tools,
                tool_choice=tool_choice,
            )

            breaker.record_success()

            logger.info(
                "Provider succeeded: %s / %s",
                provider_name,
                model_name,
            )

            return ExecutionResult(
                response=response,
                provider=provider_name,
                model=model_name,
            )

        except Exception as error:
            last_error = error

            logger.exception(
                "Provider failed: provider=%s model=%s "
                "error_type=%s error=%s",
                provider_name,
                model_name,
                type(error).__name__,
                str(error),
            )

            if is_retryable_error(error):
                breaker.record_failure()
                continue

            # Do not silently retry invalid requests or credentials.
            raise

    raise RuntimeError(
        f"All available providers failed. "
        f"Last error: {type(last_error).__name__}: {last_error}"
    ) from last_error
