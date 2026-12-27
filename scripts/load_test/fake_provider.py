"""An OpenAI-compatible model server that costs nothing.

It streams a fixed reply at a realistic pace and reports, in the last text
chunk, how long it really took. The load test subtracts that time, so what is
left is the gateway's own overhead.
"""

import asyncio
import json
import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

FIRST_TOKEN_SECONDS = float(os.getenv("FAKE_FIRST_TOKEN_SECONDS", "0.4"))
TOKENS = int(os.getenv("FAKE_TOKENS", "40"))
TOKEN_SECONDS = float(os.getenv("FAKE_TOKEN_SECONDS", "0.04"))

app = FastAPI()


def chunk(model, text=None, usage=None):
    choices = [] if text is None else [{"index": 0, "delta": {"content": text}, "finish_reason": None}]
    body = {"id": "fake", "object": "chat.completion.chunk", "created": 1, "model": model, "choices": choices, "usage": usage}
    return f"data: {json.dumps(body)}\n\n"


@app.post("/v1/chat/completions")
async def chat(request: Request):
    received = time.perf_counter()
    model = (await request.json())["model"]

    async def stream():
        await asyncio.sleep(FIRST_TOKEN_SECONDS)
        first_ms = (time.perf_counter() - received) * 1000
        for _ in range(TOKENS):
            yield chunk(model, "word ")
            await asyncio.sleep(TOKEN_SECONDS)
        total_ms = (time.perf_counter() - received) * 1000
        yield chunk(model, f"|{first_ms}|{total_ms}")
        yield chunk(model, usage={"prompt_tokens": 40, "completion_tokens": TOKENS, "total_tokens": 40 + TOKENS})
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
