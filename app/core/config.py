import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
    GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')

    APP_NAME = os.getenv(
        'APP_NAME', 'Tomato AI Gateway'
    )

settings = Settings()