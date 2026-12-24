# Ternakdata control plane, bundled with the built web console.
# Build from the repository root: docker build -f control-plane/Dockerfile .

FROM oven/bun:1.4-slim AS console-build
WORKDIR /build
COPY package.json bun.lock ./
COPY console/package.json ./console/
COPY website/package.json ./website/
RUN bun install --frozen-lockfile
COPY console ./console
RUN bun run --cwd console build

FROM python:3.15-slim-trixie AS control-plane-build
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /opt/ternakdata/control-plane
# Dependencies first, so code changes reuse their layer. packages/connectors is a path
# dependency: installed with the code, not the dependencies.
COPY packages/connectors/pyproject.toml ../packages/connectors/
COPY control-plane/pyproject.toml control-plane/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-install-package ternakdata-connectors --no-cache
COPY packages/connectors/src ../packages/connectors/src
COPY control-plane/README.md ./
COPY control-plane/src ./src
RUN uv sync --frozen --no-dev --no-editable --no-cache

FROM python:3.15-slim-trixie
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 ternakdata \
    && useradd --system --uid 10001 --gid ternakdata --create-home --home-dir /home/ternakdata ternakdata

COPY --from=control-plane-build /opt/ternakdata/control-plane/.venv /opt/ternakdata/control-plane/.venv
COPY control-plane/alembic.ini /opt/ternakdata/control-plane/alembic.ini
COPY control-plane/migrations /opt/ternakdata/control-plane/migrations
COPY --from=console-build /build/console/dist /opt/ternakdata/console

ENV PATH="/opt/ternakdata/control-plane/.venv/bin:$PATH" \
    CONSOLE_DIR=/opt/ternakdata/console

EXPOSE 8000
USER ternakdata
WORKDIR /opt/ternakdata/control-plane
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "--factory", "control_plane.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

# The Ternakdata version (docs/configuration.md). Last: a new commit keeps every layer above.
ARG TERNAKDATA_VERSION=local
ENV TERNAKDATA_VERSION=$TERNAKDATA_VERSION
