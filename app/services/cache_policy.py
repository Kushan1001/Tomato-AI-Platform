
def is_cacheable(request) -> bool:
    if request.stream:
        return False

    if request.tools:
        return False

    if not request.messages:
        return False

    for message in request.messages:

        if message.role == "tool":
            return False

        if message.tool_calls:
            return False

    for message in request.messages:

        if not isinstance(message.content, str):
            return False

        if not message.content.strip():
            return False

    return True
