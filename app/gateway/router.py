
from dataclasses import dataclass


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
        "openai",
        "gpt-4o-mini",
        1.0,
        500,
        7.0,
        True,
        True,
    ),
    ModelOption(
        "gemini",
        "gemini-3.5-flash-lite",
        3.0,
        450,
        7.5,
        True,
        True,
    ),
]


# Default policy for newly created teams.
DEFAULT_ROUTING_POLICY = "cheapest"

# Existing team-specific policies.
TEAM_ROUTING_POLICIES = {
    "team_1": "cheapest",
    "team_2": "fastest",
    "team_3": "best_quality",
}


ROUTING_POLICIES = ["cheapest", "fastest", "best_quality"]


def get_routing_policy(team_id: str, policy: str | None = None) -> str:
    return policy or TEAM_ROUTING_POLICIES.get(team_id, DEFAULT_ROUTING_POLICY)


def select_model(team_id: str, policy: str | None = None):

    policy = get_routing_policy(team_id, policy)

    available_models = [
        model for model in MODEL_CATALOGUE
        if model.enabled
    ]

    if not available_models:
        raise ValueError("No models available")

    if policy == "cheapest":
        return min(
            available_models,
            key=lambda model: model.cost_score,
        )

    elif policy == "fastest":
        return min(
            available_models,
            key=lambda model: model.estimated_latency_ms,
        )

    elif policy == "best_quality":
        return max(
            available_models,
            key=lambda model: model.quality_score,
        )

    raise ValueError(f"Unknown routing policy: {policy}")


def get_fallback_models(selected_model):
    available_models = [
        model for model in MODEL_CATALOGUE
        if model.enabled
    ]

    return [
        model for model in available_models
        if model.provider != selected_model.provider
    ]


def is_provider_fault(error):
    """True when another provider could still answer.

    A 400 or 422 means the request itself is wrong and would fail everywhere.
    Bad credentials (401, 403) or a missing model (404) concern one provider.
    """
    return getattr(error, "status_code", None) not in (400, 413, 422)


def is_retryable_error(error):
    """True when trying the same provider again may work."""
    status_code = getattr(error, "status_code", None)

    if status_code == 429:
        return True

    if status_code is not None and 500 <= status_code <= 599:
        return True

    error_name = type(error).__name__

    if error_name in [
        "APITimeoutError",
        "APIConnectionError",
        "TimeoutError",
    ]:
        return True

    return False


def resolve_model(requested: str, team_id: str, team_policy: str | None):
    """Known names pick that model. Anything else is routed by policy.

    "cheapest", "fastest" and "best_quality" choose a policy for one request.
    """
    provider, _, name = requested.rpartition(":")

    for model in MODEL_CATALOGUE:
        if model.enabled and model.model == name and provider in ("", model.provider):
            return model

    return select_model(team_id, requested if requested in ROUTING_POLICIES else team_policy)
