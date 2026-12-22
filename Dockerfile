# syntax=docker/dockerfile:1.7
# Multi-stage build: dependencies are resolved from uv.lock in a builder stage,
# and the runtime image holds only the virtualenv and the app, run as non-root.

ARG PYTHON_VERSION=3.12

FROM python:${PYTHON_VERSION}-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so code edits don't invalidate this layer.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:${PYTHON_VERSION}-slim AS runtime
LABEL org.opencontainers.image.title="jobintel" \
      org.opencontainers.image.description="Verified job leads in, honest human-approved outreach out"
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /home/app --create-home app \
 && mkdir -p /data /profile && chown app:app /data
COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app examples /app/examples
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    JOBINTEL_DATA_DIR=/data \
    JOBINTEL_PROFILE_DIR=/profile
WORKDIR /app
USER app
VOLUME ["/data"]
ENTRYPOINT ["jobintel"]
CMD ["doctor"]
