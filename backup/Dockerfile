# The backup service: restic, PostgreSQL 17's tools and the program that runs them.
# Build from the repository root:
#   docker build -f backup/Dockerfile --target backup .
#
# backup: the published image.
# test: the same tools and program with a PostgreSQL server and the tests (tests/compose.yaml).

# restic, with the checksums of its release's SHA256SUMS, which its author signs.
FROM scratch AS restic-amd64
ADD --checksum=sha256:0ccd9fa7885074a24603b051e01bf9bd8b5e45d6a1791e9d9887e9e9372107f7 \
    https://github.com/restic/restic/releases/download/v0.20.0/restic_0.20.0_linux_amd64.bz2 /restic.bz2

FROM scratch AS restic-arm64
ADD --checksum=sha256:1188daded239bccb5952a01d2ad33e77a0d3dc34f9d9fc1e7fdda618d44938ef \
    https://github.com/restic/restic/releases/download/v0.20.0/restic_0.20.0_linux_arm64.bz2 /restic.bz2

FROM restic-${TARGETARCH} AS restic-release
ADD --checksum=sha256:6f08a01a9fab5b24e139a09f15cc24a73087c7bc09e3bacf099fdf2d767bf897 \
    https://raw.githubusercontent.com/restic/restic/v0.20.0/LICENSE /LICENSE

FROM python:3.15-slim-trixie AS backup-build
COPY --from=restic-release /restic.bz2 /tmp/restic.bz2
RUN python -c "import bz2, sys; sys.stdout.buffer.write(bz2.open('/tmp/restic.bz2').read())" > /usr/local/bin/restic \
    && chmod 755 /usr/local/bin/restic

COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /opt/ternakdata/backup
COPY backup/pyproject.toml backup/uv.lock backup/README.md ./
COPY backup/src ./src
RUN uv sync --frozen --no-dev --no-editable --no-cache

FROM python:3.15-slim-trixie AS tools
# pg_verifybackup needs pg_waldump of its own exact version, which Debian ships with the
# server: only that program is taken from the server's package.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates postgresql-client-17 tini \
    && cd /tmp \
    && apt-get download "postgresql-17=$(dpkg-query --show --showformat='${Version}' postgresql-client-17)" \
    && dpkg-deb --fsys-tarfile postgresql-17_*.deb \
        | tar --extract --directory=/ ./usr/lib/postgresql/17/bin/pg_waldump \
    && rm -rf /tmp/postgresql-17_*.deb /var/lib/apt/lists/*

COPY --from=backup-build /usr/local/bin/restic /usr/local/bin/restic
COPY --from=restic-release /LICENSE /usr/share/doc/restic/LICENSE
ENV PATH="/opt/ternakdata/backup/.venv/bin:/usr/lib/postgresql/17/bin:$PATH"

FROM tools AS backup
COPY --from=backup-build /opt/ternakdata/backup/.venv /opt/ternakdata/backup/.venv
# -g: a stop reaches restic and PostgreSQL's tools too.
ENTRYPOINT ["/usr/bin/tini", "-g", "--", "backup"]
CMD ["serve"]

# The Ternakdata version (docs/configuration.md). Last: a new commit keeps every layer above.
ARG TERNAKDATA_VERSION=local
ENV TERNAKDATA_VERSION=$TERNAKDATA_VERSION

FROM tools AS test
# A server, to start the restored copies of PostgreSQL, and none started by the install.
RUN mkdir -p /etc/postgresql-common \
    && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-17 postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
WORKDIR /opt/ternakdata/backup
COPY backup/pyproject.toml backup/uv.lock backup/README.md ./
COPY backup/src ./src
RUN UV_PYTHON_DOWNLOADS=never uv sync --frozen --no-cache --no-install-package ruff --no-install-package ty
COPY backup/tests ./tests
# Holds the policy with the least rights of an S3 key, which the tests use.
COPY docs/backup.md /docs/backup.md
ENTRYPOINT ["/usr/bin/tini", "-g", "--", "pytest"]
CMD []
