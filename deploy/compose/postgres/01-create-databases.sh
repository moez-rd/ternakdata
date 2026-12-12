#!/bin/sh
# Creates one role and one database per application. Each role owns its own
# database and cannot connect to the others. The superuser (POSTGRES_USER) is
# kept for administration only.
#   lakekeeper → Lakekeeper metadata (the catalog server)
#   ternakdata → console metadata (control plane)
#   openfga    → grants on catalogs (Lakekeeper's authorization)
#
# Only runs while the postgres-data volume is still empty. A shell script is
# used instead of plain SQL because SQL files cannot read environment variables.

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v lakekeeper_password="${LAKEKEEPER_DB_PASSWORD:?missing}" \
  -v ternakdata_password="${CONTROL_PLANE_DB_PASSWORD:?missing}" \
  -v openfga_password="${OPENFGA_DB_PASSWORD:?missing}" <<'SQL'
CREATE ROLE lakekeeper LOGIN PASSWORD :'lakekeeper_password';
CREATE DATABASE lakekeeper OWNER lakekeeper;
REVOKE CONNECT, TEMPORARY ON DATABASE lakekeeper FROM PUBLIC;

CREATE ROLE ternakdata LOGIN PASSWORD :'ternakdata_password';
CREATE DATABASE ternakdata OWNER ternakdata;
REVOKE CONNECT, TEMPORARY ON DATABASE ternakdata FROM PUBLIC;

CREATE ROLE openfga LOGIN PASSWORD :'openfga_password';
CREATE DATABASE openfga OWNER openfga;
REVOKE CONNECT, TEMPORARY ON DATABASE openfga FROM PUBLIC;
SQL
