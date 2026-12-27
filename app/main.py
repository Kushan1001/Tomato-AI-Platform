
from contextlib import asynccontextmanager

from fastapi import FastAPI
from app.gateway.routes import router
from app.gateway.admin_routes import router as admin_router
from app.gateway.router import MODEL_CATALOGUE
from app.services.pii_service import pii_service
from app.services.token_service import estimate_input_tokens


@asynccontextmanager
async def lifespan(app):
    """Load the language model and tokenizers now, not on the first request."""

    try:
        messages = pii_service.redact_messages(
            [{"role": "user", "content": "Hi, I am Asha from Pune."}]
        )
        for model in MODEL_CATALOGUE:
            estimate_input_tokens(messages, model=model.model)

    except Exception as error:
        # The gateway still works, the first request is just slower.
        print("WARM-UP SKIPPED:", repr(error), flush=True)

    yield


app = FastAPI(
    title="Tomato API Gateway",
    version="1.0.0",
    lifespan=lifespan
)

app.include_router(router)
app.include_router(admin_router)


@app.get("/")
def home():
    return {
        "message": "Welcome to Tomato API Gateway"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}
