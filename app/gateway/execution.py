
from dataclasses import dataclass
from typing import Any

from app.gateway.circuit_breaker import CircuitBreaker
from app.gateway.router import get_fallback_models, is_retryable_error
from app.providers import OpenAIProvider, GeminiProvider


# Store provider instances
providers = {
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider()
}


# Maintain a separate circuit breaker for each provider
circuit_breakers = {
    "openai": CircuitBreaker(),
    "gemini": CircuitBreaker()
}


# Store the response and details of the provider that handled it
@dataclass
class ExecutionResult:
    response: Any
    provider: str
    model: str


async def execute_with_fallback(
    selected_model,
    messages,
    stream=False,
    tools=None,
    tool_choice=None,
    failed_provider=None
):

    # Try the selected provider first, followed by fallback providers
    candidates = [
        selected_model,
        *get_fallback_models(selected_model)
    ]

    last_error = None

    for candidate in candidates:

        provider_name = candidate.provider

        # Simulate provider failure using the chaos hook
        if provider_name == failed_provider:
            last_error = Exception("Simulated provider failure")
            continue

        breaker = circuit_breakers[provider_name]

        # Skip providers whose circuit breaker is open
        if not breaker.allow_request():
            continue

        provider = providers[provider_name]

        try:
            response = await provider.chat(
                messages=messages,
                model=candidate.model,
                stream=stream,
                tools=tools,
                tool_choice=tool_choice
            )

            breaker.record_success()

            return ExecutionResult(
                response=response,
                provider=provider_name,
                model=candidate.model
            )

        except Exception as error:

            last_error = error

            if is_retryable_error(error):
                breaker.record_failure()
                continue

            raise

    raise RuntimeError(
        f"All available providers failed: {last_error}"
    )
