
import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

    APP_NAME = os.getenv(
        "APP_NAME",
        "Tomato AI Gateway"
    )

    DATABASE_URL = os.getenv("DATABASE_URL")
    REDIS_URL = os.getenv("REDIS_URL")

    # M4: Semantic Cache Configuration
    CACHE_ENABLED = os.getenv(
        "CACHE_ENABLED", "True"
    ).lower() == "true"

    CACHE_TTL_SECONDS = int(
        os.getenv("CACHE_TTL_SECONDS", "3600")
    )

    CACHE_SIMILARITY_THRESHOLD = float(
        os.getenv("CACHE_SIMILARITY_THRESHOLD", "0.90")
    )


settings = Settings()
