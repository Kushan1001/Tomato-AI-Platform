from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from app.gateway.schemas import ChatRequest
from app.providers import OpenAIProvider, GeminiProvider
from app.gateway.auth import verify_api_key

router = APIRouter()

providers = {
    'openai': OpenAIProvider(),
    'gemini': GeminiProvider()
}


@router.post('/chat')
async def chat_completions(request: ChatRequest, 
                           team_id: str =  Depends(verify_api_key)):
    try:
        if request.model.startswith('openai:'):
            provider_name = 'openai'
            model_name = request.model.split(':', 1)[1]

        elif request.model.startswith('gemini:'):
            provider_name = 'gemini'
            model_name = request.model.split(':', 1)[1]

        else:
            raise HTTPException(
                status_code= 400,
                detail = 'Unknown provider. Use OpenAI or Gemini'
            )

        provider = providers[provider_name]

        messages = [
            message.model_dump() for message in request.messages
        ]

        tools = [tool.model_dump() for tool in request.tools] if request.tools else None

        response = await provider.chat(messages = messages, 
                                       model = model_name,
                                       stream = request.stream,
                                       tools = tools,
                                       tool_choice = request.tool_choice
                                       )

        if request.stream:
            async def generate():
                async for chunk in response:
                    yield f"data: {chunk.model_dump_json()}\n\n"

                yield "data: [DONE]\n\n"

            return StreamingResponse(
                generate(),
                media_type="text/event-stream"
            )

        return response.model_dump()

    except HTTPException:
        raise

    except Exception as e:
        raise HTTPException(status_code= 502, detail = f'LLM provider request failed {str(e)}')

