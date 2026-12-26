from app.gateway.circuit_breaker import CircuitBreaker
from app.gateway.router import get_fallback_models, is_retryable_error
from app.providers import OpenAIProvider, GeminiProvider


providers = {
    "openai": OpenAIProvider(),
    "gemini": GeminiProvider()
}

circuit_breakers = {
    'openai': CircuitBreaker(),
    'gemini': CircuitBreaker()
}

async def execute_with_fallback(selected_model, messages, stream = False, 
                                tools = None, tool_choice = None, failed_provider = False):

    candidates = [selected_model, *get_fallback_models(selected_model)]

    last_error = None

    for candidate in candidates:
        provider_name = candidate.provider

        if provider_name == failed_provider:
            last_error = Exception('Simulated provider failure')
            continue


        breaker = circuit_breakers[provider_name]

        if not breaker.allow_request():
            continue

        provider = providers[provider_name]

        try:
            response = await provider.chat(messages = messages, model = candidate.model,
                                           stream = stream, tools = tools, tool_choice = tool_choice)

            breaker.record_success()
            return response

        except Exception as e:
            last_error = e

            if is_retryable_error(e):
                breaker.record_failure()
                continue

            raise

    raise RuntimeError(
        f'All available providers failed: {last_error}'
    )