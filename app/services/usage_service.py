
from app.models.usage import UsageLog


def extract_usage(response):
    """
    Extract actual token usage returned by the provider.
    """

    usage = getattr(response, "usage", None)

    if usage is None:
        return {
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "available": False
        }

    input_tokens = getattr(usage, "prompt_tokens", None)
    output_tokens = getattr(usage, "completion_tokens", None)
    total_tokens = getattr(usage, "total_tokens", None)

    if (
        input_tokens is None
        or output_tokens is None
        or total_tokens is None
    ):
        return {
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "available": False
        }

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "available": True
    }


def record_usage(
    db,
    team_id,
    api_key_id,
    provider,
    model,
    usage,
    cost_inr
):
    """
    Add actual provider usage to the current database transaction.

    This function deliberately does not commit.
    The caller commits usage and reservation settlement together.
    """

    if not usage["available"]:
        return None

    log = UsageLog(
        team_id=team_id,
        api_key_id=api_key_id,
        provider=provider,
        model=model,
        input_tokens=usage["input_tokens"],
        output_tokens=usage["output_tokens"],
        total_tokens=usage["total_tokens"],
        cost_inr=cost_inr
    )

    db.add(log)

    return log
