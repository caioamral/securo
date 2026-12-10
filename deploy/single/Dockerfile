# syntax=docker/dockerfile:1
#
# One image for a host that runs a single service (ADR 0093): the API, the
# frontend it serves itself (FRONTEND_DIST_PATH, ADR 0004) and the Celery worker
# with its beat, all started by deploy/single/entrypoint.sh.
#
# Build from the repository root, the build needs backend/ and frontend/:
#   docker build -f deploy/single/Dockerfile -t securo-single .
#
# The Compose files keep their own images (backend/Dockerfile and
# frontend/Dockerfile); nothing there changes.

# ---- the frontend build (the same steps as frontend/Dockerfile) -------------
FROM node:22-slim AS frontend

WORKDIR /app

ARG VITE_APP_VERSION
ENV VITE_APP_VERSION=$VITE_APP_VERSION

COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ---- the Python environment (the same steps as backend/Dockerfile) ----------
FROM python:3.14-slim AS builder

# renovate: datasource=pypi depName=uv
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=backend/uv.lock,target=uv.lock \
    --mount=type=bind,source=backend/pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project

# ---- the runtime image -------------------------------------------------------
FROM python:3.14-slim

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app \
    FRONTEND_DIST_PATH=/app/frontend-dist

WORKDIR /app
COPY backend/ .
COPY --from=frontend /app/dist /app/frontend-dist
COPY --chmod=755 deploy/single/entrypoint.sh /usr/local/bin/securo-single

EXPOSE 8000

CMD ["securo-single"]
