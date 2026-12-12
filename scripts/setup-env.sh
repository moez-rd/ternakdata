#!/bin/sh
# Creates .env from .env.example. Safe to run again.
#
#   sh scripts/setup-env.sh [--check | --force] [folder]
#
#   folder     where .env.example is and .env goes (default: the current folder)
#   --check    change nothing; exit 1 if .env is missing, lacks a key or holds a placeholder
#   --force    recreate .env from .env.example with new secrets
#
# A missing .env is copied from .env.example. Keys missing from .env are added.
# Every value starting with `change-me-` gets a random one. Other values are kept.
# Secrets are never printed. scripts/setup-env.ps1 does the same on Windows.
set -eu

mode=complete
dir=.
for arg in "$@"; do
  case $arg in
    --check) [ "$mode" = complete ] || { echo "Use --check or --force, not both" >&2; exit 2; }; mode=check ;;
    -f | --force) [ "$mode" = complete ] || { echo "Use --check or --force, not both" >&2; exit 2; }; mode=force ;;
    -h | --help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "Unknown option: $arg" >&2; exit 2 ;;
    *) dir=$arg ;;
  esac
done

example=$dir/.env.example
env=$dir/.env
[ -f "$example" ] || { echo "$example not found" >&2; exit 1; }

cr=$(printf '\r')

# 32 random bytes as 64 hex characters.
random_secret() {
  od -An -N32 -tx1 /dev/urandom | tr -d ' \n'
}

# The keys of an env file, one per line.
keys() {
  sed -n 's/^[[:space:]]*\([A-Za-z_][A-Za-z0-9_]*\)[[:space:]]*=.*/\1/p' "$1"
}

if [ "$mode" = check ]; then
  [ -f "$env" ] || { echo "$env is missing: run setup-env"; exit 1; }
  problems=0
  for key in $(keys "$example"); do
    if ! keys "$env" | grep -qx "$key"; then
      echo "  $key is missing"; problems=$((problems + 1))
    fi
  done
  for key in $(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=change-me-.*/\1/p' "$env"); do
    echo "  $key is still a placeholder"; problems=$((problems + 1))
  done
  if [ "$problems" -gt 0 ]; then
    echo "$env is incomplete: run setup-env"
    exit 1
  fi
  echo "$env is complete"
  exit 0
fi

# .env holds secrets: only its owner may read it.
umask 077
tmp=$env.tmp
trap 'rm -f "$tmp"' EXIT

if [ "$mode" = force ] || [ ! -f "$env" ]; then
  [ -f "$env" ] && echo "$env recreated from .env.example" || echo "$env created from .env.example"
  source_file=$example
else
  source_file=$env
fi

# Copy line by line, filling placeholders.
: > "$tmp"
while IFS= read -r line || [ -n "$line" ]; do
  line=${line%"$cr"}
  case $line in
    [A-Za-z_]*=change-me-*)
      key=${line%%=*}
      printf '%s=%s\n' "$key" "$(random_secret)" >> "$tmp"
      echo "  $key set to a random value"
      ;;
    *) printf '%s\n' "$line" >> "$tmp" ;;
  esac
done < "$source_file"

# Keys of .env.example that .env lacks, with the example's value (or a new secret).
if [ "$source_file" = "$env" ]; then
  present=$(keys "$tmp")
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line%"$cr"}
    case $line in
      [A-Za-z_]*=*) ;;
      *) continue ;;
    esac
    key=${line%%=*}
    printf '%s\n' "$present" | grep -qx "$key" && continue
    case $line in
      *=change-me-*) printf '%s=%s\n' "$key" "$(random_secret)" >> "$tmp" ;;
      *) printf '%s\n' "$line" >> "$tmp" ;;
    esac
    echo "  $key added"
  done < "$example"
fi

mv "$tmp" "$env"
trap - EXIT
echo "$env is complete"

if [ "$mode" = force ]; then
  echo "PostgreSQL keeps its old passwords: run \`docker compose down -v\` before starting again."
fi
