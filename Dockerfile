# 1. Build the web console
FROM node:22-slim AS console
WORKDIR /console
COPY tomato-frontend/package.json tomato-frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY tomato-frontend/ ./
RUN npm run build

# 2. The gateway, with the console inside it
FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_LINK_MODE=copy \
    TIKTOKEN_CACHE_DIR=/app/.tiktoken PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
# Download the tokenizers now, so that starting needs no network.
RUN python -c "import tiktoken; tiktoken.get_encoding('o200k_base'); tiktoken.get_encoding('cl100k_base')"

COPY . .
COPY --from=console /console/dist ./tomato-frontend/dist
RUN useradd --no-create-home tomato
USER tomato
CMD ["sh", "scripts/start.sh"]
