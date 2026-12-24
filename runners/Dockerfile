# The Spark image and the runner image. Build from the repository root:
#   docker build -f runners/Dockerfile --target spark .
#   docker build -f runners/Dockerfile --target runner .
#
# spark: the shared Spark Connect server, for SQL the control plane has checked.
# runner: what every run's container is made from. It holds every runner, and the same
# Spark and Java as the spark target: a dbt or Python run starts its own Spark inside its
# container.
# Environments are built from it too: uv installs a version's packages into /environment
# with its Python.

# Spark's file system for volume:// paths (runners/volume-fs), tested as it is built.
FROM maven:3.9-eclipse-temurin-21 AS volume-fs
WORKDIR /build
COPY runners/volume-fs/pom.xml ./
COPY runners/volume-fs/src ./src
RUN --mount=type=cache,target=/root/.m2 mvn -B -q verify

# The catalog without tables of a run's Spark (runners/spark-catalog), tested as it is built.
FROM maven:3.9-eclipse-temurin-21 AS spark-catalog
WORKDIR /build
COPY runners/spark-catalog/pom.xml ./
COPY runners/spark-catalog/src ./src
RUN --mount=type=cache,target=/root/.m2 mvn -B -q verify

FROM apache/spark:4.1.4 AS spark

ARG ICEBERG_VERSION=1.12.0
ARG MAVEN=https://repo1.maven.org/maven2/org/apache/iceberg

# Iceberg's Spark integration, and its AWS bundle for S3FileIO (RustFS speaks S3).
ADD --chown=spark:spark --chmod=644 \
    ${MAVEN}/iceberg-spark-runtime-4.1_2.13/${ICEBERG_VERSION}/iceberg-spark-runtime-4.1_2.13-${ICEBERG_VERSION}.jar \
    ${MAVEN}/iceberg-aws-bundle/${ICEBERG_VERSION}/iceberg-aws-bundle-${ICEBERG_VERSION}.jar \
    /opt/spark/jars/
COPY --from=volume-fs --chown=spark:spark --chmod=644 \
    /build/target/ternakdata-volume-fs.jar /opt/spark/jars/

# Spark 4.1 ships Jackson 2.21.2, which has known vulnerabilities, so these five jars are
# replaced; jackson-annotations stays. Drop this once Spark ships 2.21.7 or newer.
# The build stops when runners/volume-fs/pom.xml names another version, or when the base
# image no longer has the 2.21.2 jars.
ARG JACKSON_VERSION=2.21.7
ARG JACKSON=https://repo1.maven.org/maven2/com/fasterxml/jackson
RUN --mount=type=bind,source=runners/volume-fs/pom.xml,target=/tmp/pom.xml \
    grep -qF "<jackson.version>${JACKSON_VERSION}</jackson.version>" /tmp/pom.xml \
    || { echo "runners/volume-fs/pom.xml does not name Jackson ${JACKSON_VERSION}" >&2; exit 1; }
RUN cd /opt/spark/jars && rm \
    jackson-core-2.21.2.jar \
    jackson-databind-2.21.2.jar \
    jackson-dataformat-yaml-2.21.2.jar \
    jackson-datatype-jsr310-2.21.2.jar \
    jackson-module-scala_2.13-2.21.2.jar
ADD --chown=spark:spark --chmod=644 \
    ${JACKSON}/core/jackson-core/${JACKSON_VERSION}/jackson-core-${JACKSON_VERSION}.jar \
    ${JACKSON}/core/jackson-databind/${JACKSON_VERSION}/jackson-databind-${JACKSON_VERSION}.jar \
    ${JACKSON}/dataformat/jackson-dataformat-yaml/${JACKSON_VERSION}/jackson-dataformat-yaml-${JACKSON_VERSION}.jar \
    ${JACKSON}/datatype/jackson-datatype-jsr310/${JACKSON_VERSION}/jackson-datatype-jsr310-${JACKSON_VERSION}.jar \
    ${JACKSON}/module/jackson-module-scala_2.13/${JACKSON_VERSION}/jackson-module-scala_2.13-${JACKSON_VERSION}.jar \
    /opt/spark/jars/

# The Ternakdata version (docs/configuration.md). Last: a new commit keeps every layer above.
ARG TERNAKDATA_VERSION=local
ENV TERNAKDATA_VERSION=$TERNAKDATA_VERSION

FROM python:3.15-slim-trixie AS runners-build
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /opt/ternakdata/runners/dlt
# packages/connectors is a path dependency: installed with the code, not the dependencies.
COPY packages/connectors/pyproject.toml ../../packages/connectors/
COPY runners/dlt/pyproject.toml runners/dlt/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-install-package ternakdata-connectors --no-cache
COPY packages/connectors/src ../../packages/connectors/src
COPY runners/dlt/README.md ./
COPY runners/dlt/src ./src
RUN uv sync --frozen --no-dev --no-editable --no-cache

WORKDIR /opt/ternakdata/runners/dbt
COPY runners/dbt/pyproject.toml runners/dbt/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY runners/dbt/README.md ./
COPY runners/dbt/src ./src
RUN uv sync --frozen --no-dev --no-editable --no-cache

WORKDIR /opt/ternakdata/runners/python
COPY runners/python/pyproject.toml runners/python/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY runners/python/README.md ./
COPY runners/python/src ./src
RUN uv sync --frozen --no-dev --no-editable --no-cache

FROM python:3.15-slim-trixie AS runner
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 ternakdata \
    && useradd --system --uid 10001 --gid ternakdata --create-home --home-dir /home/ternakdata ternakdata

# Java and Spark from the spark target: only what spark-submit needs.
COPY --from=spark /opt/java/openjdk /opt/java/openjdk
COPY --from=spark /opt/spark/RELEASE /opt/spark/RELEASE
COPY --from=spark /opt/spark/bin /opt/spark/bin
COPY --from=spark /opt/spark/jars /opt/spark/jars
COPY --from=spark-catalog --chmod=644 /build/target/ternakdata-spark-catalog.jar /opt/spark/jars/
# PySpark for the Python workers that run a Python run's UDFs.
COPY --from=spark /opt/spark/python/lib /opt/spark/python/lib
ENV JAVA_HOME=/opt/java/openjdk \
    SPARK_HOME=/opt/spark \
    PATH=/opt/java/openjdk/bin:$PATH

# The orchestrator starts the runner a run names, `<name>-runner`, on the PATH.
COPY --from=runners-build /opt/ternakdata/runners/dlt/.venv /opt/ternakdata/runners/dlt/.venv
COPY --from=runners-build /opt/ternakdata/runners/dbt/.venv /opt/ternakdata/runners/dbt/.venv
COPY --from=runners-build /opt/ternakdata/runners/python/.venv /opt/ternakdata/runners/python/.venv
RUN ln -s /opt/ternakdata/runners/dlt/.venv/bin/dlt-runner /usr/local/bin/dlt-runner \
    && ln -s /opt/ternakdata/runners/dbt/.venv/bin/dbt-runner /usr/local/bin/dbt-runner \
    && ln -s /opt/ternakdata/runners/python/.venv/bin/python-runner /usr/local/bin/python-runner

# A build fills an empty volume mounted here, which takes this folder's owner.
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
RUN install -d -o ternakdata -g ternakdata /environment

USER ternakdata
WORKDIR /home/ternakdata
# -g: stopping the container stops the runner's whole process group, Spark included.
ENTRYPOINT ["/usr/bin/tini", "-g", "--"]

# The Ternakdata version (docs/configuration.md). Last: a new commit keeps every layer above.
ARG TERNAKDATA_VERSION=local
ENV TERNAKDATA_VERSION=$TERNAKDATA_VERSION
