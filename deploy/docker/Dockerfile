# FlowForge host image. The host supplies its own FastAPI app module via
# FLOWFORGE_APP_MODULE (for example "my_host.app:app").
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    FLOWFORGE_APP_MODULE=my_host.app:app

WORKDIR /app
RUN pip install --no-cache-dir uv
COPY . .
RUN uv sync --frozen --no-dev

EXPOSE 8000
CMD ["sh", "-c", "exec uv run uvicorn \"$FLOWFORGE_APP_MODULE\" --host 0.0.0.0 --port 8000"]
