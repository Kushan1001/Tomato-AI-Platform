
import asyncio
from openai import APIStatusError, APIConnectionError

from app.providers.gemini_provider import GeminiProvider


async def main():

    provider = GeminiProvider()

    try:
        response = await provider.chat(
            messages=[
                {
                    "role": "user",
                    "content": "Explain Python in two sentences."
                }
            ],
            model="gemini-3.5-flash-lite",
            stream=True
        )

        print("\n--- Gemini Streaming Response ---\n")

        async for chunk in response:
            print(chunk.model_dump())

            if chunk.usage:
                print("\n--- USAGE FOUND ---")
                print("Input tokens:", chunk.usage.prompt_tokens)
                print("Output tokens:", chunk.usage.completion_tokens)
                print("Total tokens:", chunk.usage.total_tokens)

    except APIStatusError as error:
        print("HTTP status:", error.status_code)
        print("API error:", error.message)
        print("Response body:", error.response.text)

    except APIConnectionError as error:
        print("Connection error:", str(error))

    except Exception as error:
        print("Unexpected error:", repr(error))


asyncio.run(main())
