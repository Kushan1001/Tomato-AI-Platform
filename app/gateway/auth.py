from fastapi import Header, HTTPException

VALID_API_KEYS = {
    'tomato-test-key': 'Team 1'
}

async def verify_api_key(authorization: str | None = Header(default = None)):
    print(authorization)
    if not authorization:
        raise HTTPException(status_code= 401, detail='Missing API Key')

    if not authorization.startswith('Bearer '):
        raise HTTPException(status_code= 401, detail= 'Missing API Key')

    api_key = authorization.replace('Bearer ', '', 1)

    if api_key not in VALID_API_KEYS:
        raise HTTPException(status_code= 401, detail= 'Invalid API Key')

    return VALID_API_KEYS[api_key]
