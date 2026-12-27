
import json
import math
import uuid

from app.core.config import settings
from app.core.redis import async_redis_client


class SemanticCache:

    def __init__(self):
        self.redis = async_redis_client
        self.ttl = settings.CACHE_TTL_SECONDS
        self.threshold = settings.CACHE_SIMILARITY_THRESHOLD

    def cosine_similarity(self, vector_a, vector_b):

        if len(vector_a) != len(vector_b):
            return 0.0

        dot_product = sum(
            a * b for a, b in zip(vector_a, vector_b)
        )

        magnitude_a = math.sqrt(
            sum(a * a for a in vector_a)
        )

        magnitude_b = math.sqrt(
            sum(b * b for b in vector_b)
        )

        if magnitude_a == 0 or magnitude_b == 0:
            return 0.0

        return dot_product / (magnitude_a * magnitude_b)

    async def get(
        self,
        team_id: str,
        cache_namespace: str,
        embedding: list[float]
    ):

        if not settings.CACHE_ENABLED:
            return None

        prefix = (
            f"semantic_cache:{team_id}:{cache_namespace}:"
        )

        async for key in self.redis.scan_iter(
            match=f"{prefix}*"
        ):

            cached_data = await self.redis.get(key)

            if cached_data is None:
                continue

            try:

                cached_item = json.loads(cached_data)

                cached_embedding = cached_item["embedding"]
                cached_response = cached_item["response"]

                similarity = self.cosine_similarity(
                    embedding,
                    cached_embedding
                )

                if similarity >= self.threshold:

                    print(
                        f"CACHE HIT | Similarity: {similarity:.4f} "
                        f"| Threshold: {self.threshold}",
                        flush=True
                    )

                    return cached_response

            except (
                KeyError,
                ValueError,
                TypeError,
                json.JSONDecodeError
            ):
                continue

        return None

    async def set(
        self,
        team_id: str,
        cache_namespace: str,
        embedding: list[float],
        response: dict
    ):

        if not settings.CACHE_ENABLED:
            return

        cache_id = str(uuid.uuid4())

        cache_key = (
            f"semantic_cache:{team_id}:{cache_namespace}:{cache_id}"
        )

        cache_data = {
            "embedding": embedding,
            "response": response
        }

        serialized_data = json.dumps(cache_data)

        await self.redis.set(
            cache_key,
            serialized_data,
            ex=self.ttl
        )

    async def get_cache_hit_rate(self, team_id: str):

        hits = int(
            await self.redis.get(
                f"semantic_cache:metrics:{team_id}:hits"
            ) or 0
        )

        misses = int(
            await self.redis.get(
                f"semantic_cache:metrics:{team_id}:misses"
            ) or 0
        )

        total = hits + misses

        if total == 0:
            return 0.0

        return round((hits / total) * 100, 2)


semantic_cache = SemanticCache()
