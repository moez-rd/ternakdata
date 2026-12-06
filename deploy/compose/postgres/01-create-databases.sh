#!/bin/sh
# Creates one role and one database per application. Each role owns its own
# database and cannot connect to the others. The superuser (POSTGRES_USER) is
# kept for administration only.
#   lakekeeper → Lakekeeper metadata (the catalog server)
#   ternakdata → console metadata (control plane)
#
# Only runs while the postgres-data volume is still empty. A shell script is
# used instead of plain SQL because SQL files cannot read environment variables.

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v lakekeeper_password="${LAKEKEEPER_DB_PASSWORD:?missing}" \
  -v ternakdata_password="${CONTROL_PLANE_DB_PASSWORD:?missing}" <<'SQL'
CREATE ROLE lakekeeper LOGIN PASSWORD :'lakekeeper_password';
CREATE DATABASE lakekeeper OWNER lakekeeper;
REVOKE CONNECT, TEMPORARY ON DATABASE lakekeeper FROM PUBLIC;

CREATE ROLE ternakdata LOGIN PASSWORD :'ternakdata_password';
CREATE DATABASE ternakdata OWNER ternakdata;
REVOKE CONNECT, TEMPORARY ON DATABASE ternakdata FROM PUBLIC;
SQL
