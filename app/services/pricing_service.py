USD_TO_INR = 90

MODEL_PRICING = {
    "gpt-4o-mini": {
        "input": 0.15,
        "output": 0.60
    },
    "gemini-3.5-flash-lite": {
        "input": 0.30,
        "output": 2.50
    }
}


def calculate_cost(model, input_tokens, output_tokens):

    pricing = MODEL_PRICING.get(model)

    if pricing is None:
        raise ValueError(f"Pricing not configured for {model}")

    input_cost = (
        input_tokens / 1_000_000
    ) * pricing["input"]

    output_cost = (
        output_tokens / 1_000_000
    ) * pricing["output"]

    total_cost_usd = input_cost + output_cost

    return total_cost_usd * USD_TO_INR