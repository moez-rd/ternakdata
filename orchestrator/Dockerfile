# Ternakdata orchestrator. It starts each run in a container of the runner image
# (runners/Dockerfile) through the Docker Engine API.
# Build from the repository root: docker build -f orchestrator/Dockerfile .

FROM rust:1.99-slim-trixie AS orchestrator-build
WORKDIR /build
COPY orchestrator/Cargo.toml orchestrator/Cargo.lock ./
RUN mkdir src && echo "fn main() {}" > src/main.rs \
    && cargo build --release --locked \
    && rm -rf src target/release/ternakdata-orchestrator target/release/deps/ternakdata_orchestrator*
COPY orchestrator/src ./src
RUN cargo build --release --locked

FROM debian:trixie-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates tini \
    && rm -rf /var/lib/apt/lists/*

COPY --from=orchestrator-build /build/target/release/ternakdata-orchestrator /usr/local/bin/ternakdata-orchestrator

# Root, to use the Docker Engine's socket, which is owned by root (or a group whose id
# differs per host). The socket gives root on the host anyway; the orchestrator never
# runs user code: runs run in their own containers.
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/ternakdata-orchestrator"]

# The Ternakdata version (docs/configuration.md). Last: a new commit keeps every layer above.
ARG TERNAKDATA_VERSION=local
ENV TERNAKDATA_VERSION=$TERNAKDATA_VERSION
