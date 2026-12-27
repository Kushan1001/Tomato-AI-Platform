from dataclasses import dataclass
import asyncio
import time

@dataclass
class ModelOption:
    provider: str
    model: str
    cost_score: float
    estimated_latency_ms: int
    quality_score: float
    supports_streaming: bool
    supports_tools: bool
    enabled: bool = True


MODEL_CATALOGUE = [
    ModelOption(
        provider="openai",
        model="gpt-4o-mini",
        cost_score=1.0,
        estimated_latency_ms=500,
        quality_score=7.0,
        supports_streaming=True,
        supports_tools=True
    ),

    ModelOption(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        cost_score=1.0,
        estimated_latency_ms=450,
        quality_score=7.5,
        supports_streaming=True,
        supports_tools=True
    )
]



TEAM_ROUTING_POLICIES = {
    "team_1": "cheapest",
    "team_2": "fastest",
    "team_3": "best_quality"
}


def select_model(team_id: str):
    policy = TEAM_ROUTING_POLICIES[team_id]

    available_models = [model for model in MODEL_CATALOGUE if model.enabled]

    if available_models is None:
        raise ValueError('No Models available')

    elif policy == 'cheapest':
        return min(available_models, key = lambda model: model.cost_score)

    elif policy == 'fastest':
        return min(available_models, key=lambda model: model.estimated_latency_ms)

    if policy == 'best_quality':
        return max(available_models, key=lambda model: model.quality_score)
    
    else:
        raise ValueError(f"Unknown routing policy: {policy}")


def get_fallback_models(selected_model):

    available_models = [model for model in MODEL_CATALOGUE if model.enabled]

    fallback_models = [model for model in available_models if 
                       model.provider != selected_model.provider]

    return fallback_models


def is_retryable_error(error):

    status_code = getattr(error, 'status_code', None)

    if status_code == 429:
        return True

    if status_code is not None and 500 <= status_code <= 599:
        return True

    error_name = type(error).__name__

    if error_name in ['APITimeoutError','APIConnectionError' ,'TimeoutError']:
        return True

    else:
        return False



async def call_with_retry(provider, messages, model):

    max_retries = 2

    for attempt in range(0, max_retries + 1):
        try:
            response = provider.chat(messages = messages, model = model)
            return response
        except Exception as e:
            if not is_retryable_error(e):
                raise
            if attempt == max_retries:
                raise

            delay = 1 * (2 ** attempt)
            await asyncio.sleep(delay)



