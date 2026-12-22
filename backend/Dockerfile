FROM python:3.12.16-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /workspace/backend
RUN pip install --no-cache-dir uv==0.13.12
COPY backend/pyproject.toml backend/uv.lock ./

FROM base AS dependencies
RUN uv sync --locked --no-dev

FROM python:3.12.16-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PATH="/workspace/backend/.venv/bin:$PATH" PYTHONPATH="/workspace"
WORKDIR /workspace/backend
RUN useradd --system --create-home resolveai \
    && install -d -o resolveai /telemetry /home/resolveai/.cache/huggingface \
    && install -d -m 1777 /control
COPY --from=dependencies /workspace/backend/.venv ./.venv
COPY backend/app ./app
COPY backend/alembic.ini .
COPY backend/migrations ./migrations
COPY services /workspace/services
COPY ml /workspace/ml
COPY scripts/scenario.py /workspace/run_scenario.py
COPY knowledge /workspace/knowledge
USER resolveai
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "64"]

FROM base AS knowledge-dependencies
RUN uv sync --locked --no-dev --group knowledge

FROM runtime AS knowledge
USER root
COPY --from=knowledge-dependencies /workspace/backend/.venv ./.venv
RUN install -d -o resolveai /home/resolveai/.cache/huggingface
USER resolveai

FROM base AS training-dependencies
RUN uv sync --locked --no-dev --group ml

FROM runtime AS training
USER root
COPY --from=training-dependencies /workspace/backend/.venv ./.venv
USER resolveai

FROM base AS test
ENV PATH="/workspace/backend/.venv/bin:$PATH"
RUN uv sync --locked
COPY backend/app ./app
COPY backend/alembic.ini .
COPY backend/migrations ./migrations
COPY services /workspace/services
COPY ml /workspace/ml
COPY tests /workspace/tests
COPY evaluation /workspace/evaluation
COPY knowledge /workspace/knowledge
COPY scripts /workspace/scripts
COPY .env.example /workspace/.env.example
CMD ["pytest"]
