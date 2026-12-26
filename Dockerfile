FROM node:22-bookworm-slim AS frontend
WORKDIR /app/web
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
WORKDIR /service
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project && useradd --create-home twiggy
ENV PYTHONPATH=/service/backend PATH="/service/.venv/bin:$PATH" PORT=8000
COPY --from=frontend /app/web/dist ./web/dist
COPY backend/ backend/
COPY alembic.ini ./
COPY twiggy_genie_v1/ twiggy_genie_v1/
USER twiggy
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\""]
