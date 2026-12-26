
from fastapi import APIRouter, HTTPException, Depends, Header
from fastapi.responses import StreamingResponse
from app.gateway.router import select_model, MODEL_CATALOGUE
from app.gateway.schemas import ChatRequest
from app.gateway.auth import verify_api_key
from app.gateway.router import select_model
from app.gateway.execution import execute_with_fallback

router = APIRouter()


@router.post("/chat")
async def chat_completions(
    request: ChatRequest,
    team_id: str = Depends(verify_api_key),
    chaos_header: str | None = Header(
        default=None,
        alias="X-Tomato-Chaos"
    )
):
    try:
        # 1. Prepare messages
        messages = [
            message.model_dump(exclude_none=True)
            for message in request.messages
        ]

        # 2. Prepare tools
        tools = [
            tool.model_dump(exclude_none=True)
            for tool in request.tools
        ] if request.tools else None

        # 3. Identify simulated provider failure
        failed_provider = None

        if chaos_header and chaos_header.startswith("fail-provider="):
            failed_provider = chaos_header.split("=", 1)[1]

        # 4. Select model
        if request.model == "auto":
            selected_model = select_model(team_id)

        elif request.model.startswith("openai:"):
            model_name = request.model.split(":", 1)[1]

            selected_model = next(
                (
                    model for model in MODEL_CATALOGUE
                    if model.provider == "openai"
                    and model.model == model_name
                    and model.enabled
                ),
                None
            )

        elif request.model.startswith("gemini:"):
            model_name = request.model.split(":", 1)[1]

            selected_model = next(
                (
                    model for model in MODEL_CATALOGUE
                    if model.provider == "gemini"
                    and model.model == model_name
                    and model.enabled
                ),
                None
            )

        else:
            raise HTTPException(
                status_code=400,
                detail="Unknown model"
            )

        if selected_model is None:
            raise HTTPException(
                status_code=400,
                detail="Requested model is unavailable"
            )

        # 5. Execute through the execution engine
        response = await execute_with_fallback(
            selected_model=selected_model,
            messages=messages,
            stream=request.stream,
            tools=tools,
            tool_choice=request.tool_choice,
            failed_provider=failed_provider
        )

        # 6. Return streaming response
        if request.stream:

            async def generate():
                async for chunk in response:
                    yield f"data: {chunk.model_dump_json()}\n\n"

                yield "data: [DONE]\n\n"

            return StreamingResponse(
                generate(),
                media_type="text/event-stream"
            )

        # 7. Return normal response
        return response.model_dump()

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=502,
            detail="LLM provider request failed"
        )
