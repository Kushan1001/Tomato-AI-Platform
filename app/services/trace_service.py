import json
from datetime import datetime, timezone
from app.core.redis import async_redis_client

TRACE_QUEUE = "tomato:trace_queue"


async def publish_trace(trace_data: dict):
    event = {
        **trace_data,
        "created_at": datetime.now(timezone.utc).isoformat()
    }

    await async_redis_client.lpush(
        TRACE_QUEUE,
        json.dumps(event)
    )
