from fastapi import Header, HTTPException


VALID_API_KEYS = {
    "tomato-test-key": {
        "team_id": "team_1",
        "api_key_id": "key_123"
    }
}


async def verify_api_key(
    authorization: str | None = Header(default=None)
):
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail="Missing API key"
        )

    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Invalid authorization format"
        )

    api_key = authorization.replace("Bearer ", "", 1)

    key_data = VALID_API_KEYS.get(api_key)

    if not key_data:
        raise HTTPException(
            status_code=401,
            detail="Invalid API key"
        )

    return key_data