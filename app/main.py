from fastapi import FastAPI
from app.gateway.routes import router

app = FastAPI(
    title = 'Tomata API Gateway',
    version = '1.0.0'
)

app.include_router(router)

@app.get('/')
def home():
    return {
        'message': 'Welcome to Tomato API Gateway'
    }

@app.get('/health')
def health():
    return {'status': 'healthy'}

