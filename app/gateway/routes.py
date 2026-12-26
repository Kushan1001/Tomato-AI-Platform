from fastapi import APIRouter, HTTPException
from app.gateway.schemas import ChatRequest
from app.providers import OpenAIProvider, GeminiProvider

router = APIRouter()

providers = {
    'openai': OpenAIProvider(),
    'gemini': GeminiProvider()
}


@router.post('/chat')
async def chat_completions(request: ChatRequest):
    try:
        if request.model.startswith('openai:'):
            provider_name = 'openai'
            model_name = request.model.split(':', 1)[1]

        elif request.model.startwith('gemini'):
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

        response = await provider.chat(messages = messages, 
                                       model = model_name)

        return response.model_dump()

    except Exception as e:
        raise HTTPException(status_code= 502, detail = f'LLM provider request failed {str(e)}')

