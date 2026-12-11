# Ternakdata orchestrator, bundled with the ingest and dbt runners.
# Build from the repository root: docker build -f orchestrator/Dockerfile .

FROM rust:1.99-slim-trixie AS orchestrator-build
WORKDIR /build
COPY orchestrator/Cargo.toml orchestrator/Cargo.lock ./
RUN mkdir src && echo "fn main() {}" > src/main.rs \
    && cargo build --release --locked \
    && rm -rf src target/release/ternakdata-orchestrator target/release/deps/ternakdata_orchestrator*
COPY orchestrator/src ./src
RUN cargo build --release --locked

FROM python:3.15-slim-trixie AS runners-build
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /opt/ternakdata/runners/ingest
# packages/connectors is a path dependency: installed with the code, not the dependencies.
COPY packages/connectors/pyproject.toml ../../packages/connectors/
COPY runners/ingest/pyproject.toml runners/ingest/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-install-package ternakdata-connectors --no-cache
COPY packages/connectors/src ../../packages/connectors/src
COPY runners/ingest/README.md ./
COPY runners/ingest/src ./src
RUN uv sync --frozen --no-dev --no-editable --no-cache

WORKDIR /opt/ternakdata/runners/dbt
COPY runners/dbt/pyproject.toml runners/dbt/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY runners/dbt/README.md ./
COPY runners/dbt/src ./src
RUN uv sync --frozen --no-dev --no-editable --no-cache

FROM python:3.15-slim-trixie
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 ternakdata \
    && useradd --system --uid 10001 --gid ternakdata --create-home --home-dir /home/ternakdata ternakdata

COPY --from=orchestrator-build /build/target/release/ternakdata-orchestrator /usr/local/bin/ternakdata-orchestrator
COPY --from=runners-build /opt/ternakdata/runners/ingest/.venv /opt/ternakdata/runners/ingest/.venv
COPY --from=runners-build /opt/ternakdata/runners/dbt/.venv /opt/ternakdata/runners/dbt/.venv

ENV INGEST_RUNNER_COMMAND=/opt/ternakdata/runners/ingest/.venv/bin/ingest-runner \
    DBT_RUNNER_COMMAND=/opt/ternakdata/runners/dbt/.venv/bin/dbt-runner

USER ternakdata
WORKDIR /home/ternakdata
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/ternakdata-orchestrator"]
