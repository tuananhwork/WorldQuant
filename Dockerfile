FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.8.17 /uv /uvx /bin/

WORKDIR /app
# UV_NO_CACHE keeps the multi-GB wheel cache (torch + CUDA) out of the image layers.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

COPY main.py .
COPY migrations ./migrations
COPY alembic.ini .

EXPOSE 8000
CMD ["sh", "-c", "uv run alembic upgrade head && exec uv run uvicorn brain_research.api:app --host 0.0.0.0 --port 8000"]
