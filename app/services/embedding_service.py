from openai import AsyncOpenAI
from app.core.config import settings


class EmbeddingService:

    def __init__(self):
        self.client = AsyncOpenAI(
            api_key=settings.OPENAI_API_KEY,
            # The cache is optional: a slow lookup must not hold up the reply.
            timeout=3.0,
            max_retries=0
        )

    async def create_embedding(self, text: str):

        response = await self.client.embeddings.create(
            model="text-embedding-3-small",
            input=text
        )

        return response.data[0].embedding


embedding_service = EmbeddingService()