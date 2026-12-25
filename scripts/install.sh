#!/bin/sh
# Installs Ternakdata to try it, with Docker only:
#
#   curl -fsSL https://moez-rd.github.io/ternakdata/install.sh | sh
#
# Asks a few questions (every one has a default), downloads the compose files into a folder,
# creates .env with random secrets and starts the stack. Run it again to upgrade, keeping the
# data, or to reinstall, wiping it. Not for production. scripts/install.ps1 does the same on
# Windows.
#
#   TERNAKDATA_YES=1        take every default, ask nothing (as when there is no terminal)
#   TERNAKDATA_SOURCE=dir   copy the files from a clone of the repository instead (tests). Images
#                           with another tag than latest are then pulled only when not here
set -eu
# .env holds secrets: only its owner may read the files made here.
umask 077

SITE=https://moez-rd.github.io/ternakdata
FILES=$SITE/install
COMPOSE_MIN=2.23.1

say() { printf '%s\n' "$*"; }
fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }

# --- Questions: from the terminal, even when this script comes through a pipe ----------

if [ "${TERNAKDATA_YES:-}" != 1 ] && (: < /dev/tty) 2>/dev/null; then
  interactive=1
else
  interactive=0
fi

# ask "Question" default -> $answer
ask() {
  answer=$2
  [ "$interactive" = 1 ] || return 0
  if [ -n "$2" ]; then printf '%s [%s]: ' "$1" "$2"; else printf '%s: ' "$1"; fi > /dev/tty
  IFS= read -r reply < /dev/tty || reply=
  [ -n "$reply" ] && answer=$reply
  return 0
}

# ask_secret "Question" -> $answer, not echoed
ask_secret() {
  answer=
  [ "$interactive" = 1 ] || return 0
  printf '%s: ' "$1" > /dev/tty
  stty -echo < /dev/tty
  IFS= read -r answer < /dev/tty || answer=
  stty echo < /dev/tty
  printf '\n' > /dev/tty
}

yes_no() { # yes_no "Question" y|n -> status 0 for yes
  ask "$1 (y/n)" "$2"
  case $answer in [Yy]*) return 0 ;; *) return 1 ;; esac
}

# --- Prerequisites ------------------------------------------------------------------------

command -v docker > /dev/null 2>&1 ||
  fail "Docker is not installed. Install Docker Desktop or Docker Engine: https://docs.docker.com/get-docker/"
docker info > /dev/null 2>&1 ||
  fail "Docker is installed but not running (or you may not use it). Start Docker and run this again."
compose=$(docker compose version --short 2> /dev/null) ||
  fail "Docker Compose v2 is missing: https://docs.docker.com/compose/install/"

# version_at_least 2.29.1 2.23.1
version_at_least() {
  # shellcheck disable=SC2046
  set -- $(printf '%s.0.0.0\n' "${1#v}" | tr -c '0-9\n' ' ' | awk '{print $1, $2, $3}') \
    $(printf '%s\n' "$2" | tr '.' ' ')
  [ "$1" -gt "$4" ] || { [ "$1" -eq "$4" ] && { [ "$2" -gt "$5" ] || { [ "$2" -eq "$5" ] && [ "$3" -ge "$6" ]; }; }; }
}
version_at_least "$compose" "$COMPOSE_MIN" ||
  fail "Docker Compose $compose is too old: $COMPOSE_MIN or later is needed. Update Docker: https://docs.docker.com/compose/install/"

if command -v curl > /dev/null 2>&1; then
  fetch() { curl -fsSL "$1" -o "$2"; }
  get() { curl -fsSL --max-time 10 "$1"; }
elif command -v wget > /dev/null 2>&1; then
  fetch() { wget -qO "$2" "$1"; }
  get() { wget -qO- -T 10 "$1"; }
else
  fail "curl or wget is needed to download the files."
fi

# A port is taken when something on this machine accepts a connection on it (curl exits
# with 7 when nothing does). Without curl, ports are taken as free.
port_taken() {
  command -v curl > /dev/null 2>&1 || return 1
  status=0
  curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$1/" || status=$?
  [ "$status" -ne 7 ]
}

# free_port "Question" default -> $answer: asks only when the default is taken.
free_port() {
  answer=$2
  while port_taken "$answer"; do
    [ "$interactive" = 1 ] || fail "Port $answer is taken. Free it, or run this in a terminal to choose another."
    ask "Port $answer is taken. $1" "$((answer + 1))"
  done
}

# --- The install folder ----------------------------------------------------------------------

if [ -n "${TERNAKDATA_SOURCE:-}" ]; then
  TERNAKDATA_SOURCE=$(cd "$TERNAKDATA_SOURCE" && pwd)
fi

say "Ternakdata installer (for trying it, not for production)"
ask "Install folder" ./ternakdata
dir=$answer
mkdir -p "$dir"
dir=$(cd "$dir" && pwd)
cd "$dir"

# env_get KEY: the value of KEY in .env, without quotes.
env_get() {
  sed -n "s/^$1=//p" .env 2> /dev/null | tail -n 1 | sed "s/^['\"]//; s/['\"]\$//"
}

# env_set KEY VALUE: replaces or adds KEY in .env, single-quoted so Compose takes it as is.
env_set() {
  case $2 in *"'"*) fail "$1 may not contain a single quote." ;; esac
  KEY=$1 VALUE="'$2'" awk '
    BEGIN { done = 0 }
    index($0, ENVIRON["KEY"] "=") == 1 { print ENVIRON["KEY"] "=" ENVIRON["VALUE"]; done = 1; next }
    { print }
    END { if (!done) print ENVIRON["KEY"] "=" ENVIRON["VALUE"] }
  ' .env > .env.tmp
  cat .env.tmp > .env
  rm -f .env.tmp
}

mode=new
if [ -f .env ] && [ -f compose.yaml ]; then
  say "Ternakdata is already installed in $dir."
  ask "Upgrade, keeping the data (u), or reinstall, wiping it (r)?" u
  case $answer in
    [Rr]*)
      say "Removing the containers and their data..."
      docker compose down -v --remove-orphans || true
      rm -f .env example-shop.yaml example-keycloak.yaml
      ;;
    *) mode=upgrade ;;
  esac
fi

# --- Choices: asked for a new install, read from .env for an upgrade ------------------------

if [ "$mode" = upgrade ]; then
  case ",$(env_get COMPOSE_FILE)," in *,example-shop.yaml,*) shop=1 ;; *) shop=0 ;; esac
  case ",$(env_get COMPOSE_FILE)," in *,example-keycloak.yaml,*) login=keycloak ;; *) login=kept ;; esac
else
  if yes_no "Include the example shop database, to try ingestion?" y; then shop=1; else shop=0; fi
  say "Login: 1) none, everyone is an admin  2) example Keycloak  3) your own OpenID Connect IdP"
  ask "Login" 1
  case $answer in
    2) login=keycloak ;;
    3) login=oidc ;;
    *) login=none ;;
  esac

  free_port "Control plane port" 8000
  port=$answer
  if [ "$login" = keycloak ]; then
    free_port "Keycloak port" 8180
    keycloak_port=$answer
  fi

  if [ "$login" = oidc ]; then
    [ "$interactive" = 1 ] || fail "Your own IdP needs answers: run this in a terminal."
    while :; do
      ask "Issuer URL (e.g. https://idp.example.com/realms/main)" ""
      issuer=${answer%/}
      if [ -n "$issuer" ] && get "$issuer/.well-known/openid-configuration" | grep -q '"issuer"'; then
        break
      fi
      say "No OpenID Connect discovery at $issuer/.well-known/openid-configuration. Check the URL."
    done
    ask "Client ID" ternakdata
    client_id=$answer
    ask_secret "Client secret"
    client_secret=$answer
    ask "Platform admin emails, comma-separated (verified by the IdP)" ""
    admins=$answer
  fi
fi

# --- Files ----------------------------------------------------------------------------------

# download NAME TARGET: a file of the install set, from the docs site or a clone.
download() {
  if [ -n "${TERNAKDATA_SOURCE:-}" ]; then
    case $1 in
      compose.yaml) from=compose.yaml ;;
      example-shop.yaml) from=examples/source-postgres/compose.yaml ;;
      example-keycloak.yaml) from=examples/idp-keycloak/compose.yaml ;;
      env.example) from=.env.example ;;
      setup-env.sh) from=scripts/setup-env.sh ;;
    esac
    cat "$TERNAKDATA_SOURCE/$from" > "$2"
  else
    fetch "$FILES/$1" "$2" || fail "Cannot download $FILES/$1"
  fi
}

say "Downloading the compose files..."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"; rm -f "$dir/.env.example"' EXIT
download compose.yaml compose.yaml
compose_file=compose.yaml
if [ "$shop" = 1 ]; then
  download example-shop.yaml example-shop.yaml
  compose_file=$compose_file,example-shop.yaml
fi
if [ "$login" = keycloak ]; then
  download example-keycloak.yaml example-keycloak.yaml
  compose_file=$compose_file,example-keycloak.yaml
fi

# .env: setup-env completes it from .env.example, never touching a secret already there.
download env.example .env.example
download setup-env.sh "$tmp/setup-env.sh"
sh "$tmp/setup-env.sh" . > /dev/null
rm -f .env.example

env_set COMPOSE_PATH_SEPARATOR ,
env_set COMPOSE_FILE "$compose_file"
if [ "$mode" = new ]; then
  env_set CONTROL_PLANE_PORT "$port"
  [ "$login" = keycloak ] && env_set KEYCLOAK_PORT "$keycloak_port"
  if [ "$login" = oidc ]; then
    env_set OIDC_ISSUER "$issuer"
    env_set OIDC_CLIENT_ID "$client_id"
    env_set OIDC_CLIENT_SECRET "$client_secret"
    env_set PLATFORM_ADMINS "$admins"
  fi
fi
port=$(env_get CONTROL_PLANE_PORT)
port=${port:-8000}

# --- Start ----------------------------------------------------------------------------------

say "Pulling the images (the first time takes a few minutes)..."
started=1
# shellcheck disable=SC2086
docker compose pull ${TERNAKDATA_SOURCE:+--policy missing} || started=0
if [ "$started" = 1 ]; then
  say "Starting Ternakdata..."
  docker compose up -d --wait || started=0
fi
if [ "$started" = 0 ]; then
  say ""
  say "Ternakdata did not start. See what failed: cd \"$dir\" && docker compose logs"
  [ "$mode" = upgrade ] &&
    say "An upgrade can meet data from an older version: run this installer again and choose reinstall (r), which wipes the data."
  exit 1
fi

console=http://127.0.0.1:$port/console/
say ""
say "Ternakdata is running: $console"
say ""
say "  Folder     $dir"
say "  Start      cd \"$dir\" && docker compose up -d"
say "  Stop       cd \"$dir\" && docker compose stop"
say "  Logs       cd \"$dir\" && docker compose logs -f"
say "  Uninstall  cd \"$dir\" && docker compose down -v, then delete the folder"
say "  Upgrade    run the installer again"
say ""
say "Next: $SITE/quickstart"

if [ "$login" = keycloak ]; then
  kc=$(env_get KEYCLOAK_PORT)
  say ""
  say "Example Keycloak: log in as alice/alice (platform admin) or bob/bob."
  say "Keycloak admin console: http://127.0.0.1:${kc:-8180} (admin/admin)."
  say "Every example credential is public: do not put real data behind it."
fi
if [ "$mode" = new ] && [ "$login" = oidc ]; then
  say ""
  say "Register these at your IdP for client $client_id:"
  say "  Redirect URI      http://127.0.0.1:$port/auth/callback"
  say "  Post-logout URI   http://127.0.0.1:$port/console/login"
fi
