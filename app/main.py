from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.core.config import settings
from app.gateway.admin_routes import router as admin_router
from app.gateway.eval_hooks import router as eval_hooks_router
from app.gateway.router import MODEL_CATALOGUE
from app.gateway.routes import router
from app.services.token_service import estimate_input_tokens

CONSOLE = Path(__file__).resolve().parents[1] / "tomato-frontend" / "dist"

ERROR_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    429: "rate_limit_error",
}

app = FastAPI(title="Tomato AI Platform", version="1.0.0")


def openai_error(status, message, code, detail, headers=None):
    """The error shape OpenAI clients expect, plus our own detail."""
    return JSONResponse(
        status_code=status,
        headers=headers,
        content={
            "error": {
                "message": message,
                "type": ERROR_TYPES.get(status, "api_error"),
                "param": None,
                "code": code,
            },
            "detail": jsonable_encoder(detail),
        },
    )


@app.exception_handler(HTTPException)
async def on_http_error(request: Request, error: HTTPException):
    if not request.url.path.startswith("/v1/"):
        return await http_exception_handler(request, error)

    detail = error.detail if isinstance(error.detail, dict) else {"message": str(error.detail)}
    code = detail.get("error") or ("invalid_api_key" if error.status_code == 401 else None)
    return openai_error(error.status_code, detail.get("message"), code, error.detail, error.headers)


@app.exception_handler(RequestValidationError)
async def on_invalid_request(request: Request, error: RequestValidationError):
    if not request.url.path.startswith("/v1/"):
        return await request_validation_exception_handler(request, error)

    problems = [
        {"loc": list(e["loc"]), "msg": e["msg"]} for e in error.errors()
    ]
    first = problems[0]
    where = ".".join(str(part) for part in first["loc"][1:])
    return openai_error(400, f"{where}: {first['msg']}", "invalid_request", problems)


app.include_router(router)
app.include_router(admin_router)

if settings.ENABLE_EVAL_HOOKS:
    app.include_router(eval_hooks_router)


@app.get("/health")
def health():
    return {"status": "healthy"}


# Load the tokenizers now, not on the first request.
try:
    for option in MODEL_CATALOGUE:
        estimate_input_tokens([{"role": "user", "content": "Hi"}], model=option.model)
except Exception as error:
    print("TOKENIZER WARM-UP SKIPPED:", repr(error), flush=True)


# The built web console. In development, Vite serves it instead.
if CONSOLE.is_dir():
    app.mount("/", StaticFiles(directory=CONSOLE, html=True))
else:
    @app.get("/")
    def home():
        return {"message": "Welcome to Tomato AI Platform"}
