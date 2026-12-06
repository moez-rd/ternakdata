# Spark 4.1 with Iceberg, for the Spark Connect server.
FROM apache/spark:4.1.4

ARG ICEBERG_VERSION=1.12.0
ARG MAVEN=https://repo1.maven.org/maven2/org/apache/iceberg

# Iceberg's Spark integration, and its AWS bundle for S3FileIO (RustFS speaks S3).
ADD --chown=spark:spark --chmod=644 \
    ${MAVEN}/iceberg-spark-runtime-4.1_2.13/${ICEBERG_VERSION}/iceberg-spark-runtime-4.1_2.13-${ICEBERG_VERSION}.jar \
    ${MAVEN}/iceberg-aws-bundle/${ICEBERG_VERSION}/iceberg-aws-bundle-${ICEBERG_VERSION}.jar \
    /opt/spark/jars/
