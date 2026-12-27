RATE_LIMIT_SCRIPT = """
local current = redis.call('INCR', KEYS[1])

if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end

local ttl = redis.call('TTL', KEYS[1])

return {current, ttl}
"""


def check_rate_limit(redis_client, api_key_id, rpm_limit):

    key = f"rate_limit:{api_key_id}"

    result = redis_client.eval(
        RATE_LIMIT_SCRIPT, 1,
        key, 60
    )

    current_requests = int(result[0])
    remaining_seconds = int(result[1])

    allowed = current_requests <= rpm_limit

    return {
        "allowed": allowed,
        "current_requests": current_requests,
        "rpm_limit": rpm_limit,
        "retry_after": remaining_seconds
    }