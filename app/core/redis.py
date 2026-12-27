import redis
from redis.asyncio import Redis

from app.core.config import settings


redis_client = redis.Redis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    socket_timeout=10,
    socket_connect_timeout=5,
    health_check_interval=30
)


async_redis_client = Redis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    socket_timeout=10,
    socket_connect_timeout=5,
    health_check_interval=30
)


def get_redis():
    return redis_client


def get_async_redis():
    return async_redis_client
