import os

# The tests need no database, Redis or paid model.
os.environ.update(
    DATABASE_URL="postgresql://test:test@localhost/unused", REDIS_URL="redis://localhost:6379/15",
    OPENAI_API_KEY="test", GEMINI_API_KEY="test",
)
