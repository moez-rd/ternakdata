#!/bin/sh
# Proves a restore with a real stack, as CI does: installs this checkout, loads tables, breaks one,
# makes a backup, removes everything, restores, and looks at what came back.
#
#   TERNAKDATA_IMAGE_TAG=<tag> sh scripts/restore.test.sh
#
# Uses the images with that tag on this machine, built from this checkout. Needs curl, jq, the
# default ports and a Docker without Ternakdata: it removes what it installed at the end.
set -eu

repo=$(cd "$(dirname "$0")/.." && pwd)
api=http://127.0.0.1:8000/api/v1
# Without a login, a caller without a token is the local admin.
authorization=
export TERNAKDATA_YES=1 TERNAKDATA_SOURCE="$repo"
backup_image=ghcr.io/moez-rd/ternakdata/backup:${TERNAKDATA_IMAGE_TAG:-latest}

step() { printf '\n--- %s (%s s)\n' "$*" "$(($(date +%s) - started))"; }
fail() { printf 'FAILED: %s\n' "$*" >&2; exit 1; }
expect() { # expect WHAT ACTUAL EXPECTED
  [ "$2" = "$3" ] || fail "$1: '$2', not '$3'"
  printf 'ok: %s: %s\n' "$1" "$2"
}

# What Docker holds of Ternakdata.
held() {
  docker volume ls --quiet --filter "name=^ternakdata_"
  docker ps --all --quiet --filter "label=com.docker.compose.project=ternakdata"
}

[ -z "$(held)" ] || fail "This Docker holds a Ternakdata, which this test would remove."
started=$(date +%s)
work=$(mktemp -d)
cd "$work"

finish() {
  status=$?
  for folder in ternakdata restored; do
    [ -f "$work/$folder/.env" ] || continue
    cd "$work/$folder"
    [ "$status" = 0 ] || docker compose logs --tail 40
    docker compose down -v --remove-orphans > /dev/null 2>&1
  done
  cd /
  # The files in backups belong to root, as the container that wrote them ran as root.
  docker run --rm -v "$work:/work" --entrypoint find "$backup_image" /work -mindepth 1 -delete
  rm -rf "$work"
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT TERM

# call METHOD PATH [BODY] -> the answer
call() {
  curl -sS --fail-with-body -X "$1" -H "Authorization: $authorization" \
    -H "Content-Type: application/json" -d "${3:-}" "$api$2"
}

# create PATH BODY -> its id
create() { call POST "$1" "$2" | jq -er .id; }

# What the loaded table holds, read through Spark.
orders() {
  call POST "/projects/$project/query" \
    '{"sql": "SELECT count(*), sum(customer_id), max(ordered_at) FROM lab.shop_raw.orders"}' |
    jq -ec .rows
}

# ended RUN: waits for its end -> its status
ended() {
  seconds=0
  while [ "$seconds" -lt 300 ]; do
    status=$(call GET "/projects/$project/runs/$1" | jq -er .status)
    case $status in queued | running) ;; *) break ;; esac
    sleep 2
    seconds=$((seconds + 2))
  done
  echo "$status"
}

step "Install"
sh "$repo/scripts/install.sh"

step "Load tables"
project=$(create /projects '{"display_name": "sales"}')
etl=$(create "/projects/$project/service-accounts" '{"name": "etl"}')
token=$(call POST "/projects/$project/service-accounts/$etl/tokens" '{"name": "test"}' | jq -er .token)
create "/projects/$project/catalogs" '{"display_name": "lab", "sql_name": "lab"}' > /dev/null
call PUT "/projects/$project/grants" '{
  "receiver": {"kind": "service_account", "id": "'"$etl"'"},
  "object": {"catalog": "lab", "namespace": ["shop_raw"]},
  "access": "write"
}' > /dev/null
shop=$(create "/projects/$project/connections" '{
  "display_name": "shop",
  "kind": "postgres",
  "settings": {"host": "source-postgres", "database": "shop", "user": "shop_reader"},
  "secret": "shop-reader-example"
}')
ingestion=$(create "/projects/$project/ingestions" '{
  "display_name": "shop",
  "connection_id": "'"$shop"'",
  "catalog": "lab",
  "namespace": "shop_raw",
  "run_as_id": "'"$etl"'",
  "source": {"kind": "postgres", "tables": [
    {"name": "orders", "mode": "replace"}, {"name": "customers", "mode": "replace"}
  ]}
}')
run=$(create "/projects/$project/ingestions/$ingestion/runs" '{}')
expect "the run" "$(ended "$run")" succeeded
before=$(orders)
# A backup holds a table without a file when that is made and deleted while the backup is made.
customers=$(call GET "/projects/$project/catalogs/lab/tables/customers?namespace=shop_raw" | jq -er .location)
(cd ternakdata && docker compose exec -T rustfs rm -r "/data/${customers#s3://}/data")

step "Back up"
mkdir backups
printf "BACKUP_FOLDER='%s'\n" "$work/backups" >> ternakdata/.env
password=$(sed -n 's/^BACKUP_RECOVERY_PASSWORD=//p' ternakdata/.env)
(cd ternakdata && docker compose run --rm -T backup now)

step "Remove everything"
(cd ternakdata && docker compose down -v)
rm -rf ternakdata
export BACKUP_FOLDER=backups TERNAKDATA_FOLDER=restored

step "Refuse a wrong password"
if BACKUP_RECOVERY_PASSWORD=wrong sh "$repo/scripts/restore.sh"; then
  fail "a wrong password was accepted"
fi
expect "what it left" "$(held; ls)" backups

step "Restore"
BACKUP_RECOVERY_PASSWORD=$password sh "$repo/scripts/restore.sh" > report
cat report
# Of the two tables, the one without its file.
expect "what is broken" "$(sed -n 's/^  \(project .*\): data file .* is missing$/\1/p' report)" \
  "project sales, table lab.shop_raw.customers"

step "Look at what came back"
cd restored
# From here on the version and the folder are those in .env.
unset TERNAKDATA_IMAGE_TAG BACKUP_FOLDER
expect "the orchestrator" "$(docker compose ps --all --services | grep -c orchestrator || true)" 0
expect "the table" "$(orders)" "$before"
authorization="Bearer $token"
expect "the table, with a token from before" "$(orders)" "$before"
authorization=

step "Go on"
run=$(create "/projects/$project/ingestions/$ingestion/runs" '{"full_refresh": true}')
docker compose up -d --wait
expect "a new run, with the connection's saved password" "$(ended "$run")" succeeded
expect "the table" "$(orders)" "$before"
expect "what is broken after it" "$(docker compose exec -T control-plane python -m control_plane.restore_check)" ""
docker compose run --rm -T backup now
expect "installations that made backups there" \
  "$(docker compose run --rm -T backup list | awk 'NR > 1 { print $5 }' | sort -u | wc -l | tr -d ' ')" 2
step "All as expected"
