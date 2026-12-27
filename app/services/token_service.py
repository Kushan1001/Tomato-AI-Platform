
import tiktoken


def estimate_input_tokens(messages, model="gpt-4o-mini"):

    try:
        # Use the model-specific tokenizer for OpenAI models
        encoding = tiktoken.encoding_for_model(model)

    except KeyError:
        # Fallback tokenizer for models not recognised by tiktoken,
        # including Gemini. This is an approximation.
        encoding = tiktoken.get_encoding("cl100k_base")

    total_tokens = 0

    for message in messages:

        # Include message role in the estimate
        role = message.get("role", "")
        total_tokens += len(encoding.encode(str(role)))

        # Estimate content tokens
        content = message.get("content") or ""

        total_tokens += len(
            encoding.encode(str(content))
        )

        # Include tool calls if present
        tool_calls = message.get("tool_calls")

        if tool_calls:
            total_tokens += len(
                encoding.encode(str(tool_calls))
            )

    return total_tokens
