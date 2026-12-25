#!/bin/sh
# Restores Ternakdata from a backup in a folder or in S3 storage, on a server without
# Ternakdata. Needs Docker only:
#
#   curl -fsSL https://moez-rd.github.io/ternakdata/restore.sh | sh
#
# Asks where the backups are, the recovery password and which backup, puts everything back,
# starts it without the orchestrator, so that no job runs until you say so, and names what is
# broken. Turn the old server off first. Step by step:
# https://moez-rd.github.io/ternakdata/backup#restore
#
# scripts/restore.ps1 does the same on Windows.
#
# Without a terminal, or to be asked less, give the answers beforehand:
#
#   BACKUP_FOLDER=dir              the folder of the backups
#   BACKUP_RECOVERY_PASSWORD=...
#   TERNAKDATA_FOLDER=dir          the install folder: a new or an empty one (./ternakdata)
#   TERNAKDATA_BACKUP=time         which backup, by its time in the list (the newest)
#   TERNAKDATA_REVOKE_TOKENS=1     revoke every service account token (they keep working)
#   TERNAKDATA_YES=1               ask nothing: what is not given is as in brackets above
#
# For backups in S3 storage, instead of BACKUP_FOLDER, under their names in .env:
#
#   BACKUP_S3_ENDPOINT=url         the address of the storage, without the bucket
#   BACKUP_S3_BUCKET=name
#   BACKUP_S3_FOLDER=folder        the folder in the bucket (none)
#   BACKUP_S3_ACCESS_KEY=...
#   BACKUP_S3_SECRET_KEY=...
#
# And when this server differs from the old one:
#
#   CONTROL_PLANE_PORT=8001        any port or bind address of .env, under its name there
#   COMPOSE_PROJECT_NAME=name      another compose project
#   TERNAKDATA_IMAGE_TAG=tag       the tag of images that were built on this server
set -eu
# .env holds secrets: only its owner may read the files made here.
umask 077

IMAGES=ghcr.io/moez-rd/ternakdata
DOCS=https://moez-rd.github.io/ternakdata/backup#restore
COMPOSE_MIN=2.23.1
CHECK="docker compose exec -T control-plane python -m control_plane.restore_check"
# What .env is called until all data is back: compose starts nothing from a folder without .env.
UNFINISHED=.env.restoring

say() { printf '%s\n' "$*"; }
fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }

# --- Questions: from the terminal, even when this script comes through a pipe ----------

if [ "${TERNAKDATA_YES:-}" != 1 ] && (: < /dev/tty) 2> /dev/null; then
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

# s3_setting NAME "Question" ask|ask_secret -> $answer: given beforehand under its name in .env,
# or asked for.
s3_setting() {
  eval "answer=\${$1:-}"
  [ -z "$answer" ] || return 0
  [ "$interactive" = 1 ] || fail "There is no terminal to ask on: set $1."
  $3 "$2" ""
  [ -n "$answer" ] || fail "Without $1 no backup in S3 storage can be read."
}

yes_no() { # yes_no "Question" y|n -> status 0 for yes
  ask "$1 (y/n)" "$2"
  case $answer in [Yy]*) return 0 ;; *) return 1 ;; esac
}

# --- Docker ---------------------------------------------------------------------------------

# version_at_least 2.29.1 2.23.1
version_at_least() {
  # shellcheck disable=SC2046
  set -- $(printf '%s.0.0.0\n' "${1#v}" | tr -c '0-9\n' ' ' | awk '{print $1, $2, $3}') \
    $(printf '%s\n' "$2" | tr '.' ' ')
  [ "$1" -gt "$4" ] || { [ "$1" -eq "$4" ] && { [ "$2" -gt "$5" ] || { [ "$2" -eq "$5" ] && [ "$3" -ge "$6" ]; }; }; }
}

# program "run --rm"|create STEP...: a step of a restore, in the backup image. It reads the
# backups and changes nothing on this server. The password and the key go to it through the
# environment, never as an argument.
program() {
  how=$1
  shift
  if [ -n "$s3" ]; then
    set -- -e BACKUP_S3_ENDPOINT -e BACKUP_S3_BUCKET -e BACKUP_S3_FOLDER \
      -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY "$image" restore "$@"
  else
    set -- -e BACKUP_FOLDER --mount "type=bind,\"source=$backups\",target=/destination,readonly" \
      "$image" restore "$@"
  fi
  # shellcheck disable=SC2086
  BACKUP_FOLDER=$backups BACKUP_S3_ENDPOINT=$s3_endpoint BACKUP_S3_BUCKET=$s3_bucket \
    BACKUP_S3_FOLDER=$s3_folder AWS_ACCESS_KEY_ID=$s3_key AWS_SECRET_ACCESS_KEY=$s3_secret \
    RESTIC_PASSWORD=$password docker $how -e RESTIC_PASSWORD \
    --cap-drop ALL --cap-add DAC_OVERRIDE --security-opt no-new-privileges:true "$@" < /dev/null
}

# Compose while the data is not back, in the install folder.
compose() {
  docker compose --env-file "$UNFINISHED" --profile restore "$@" < /dev/null
}

# version_of IMAGE: the Ternakdata version it was built with, or nothing when it is not here.
version_of() {
  docker image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$1" 2> /dev/null |
    sed -n 's/^TERNAKDATA_VERSION=//p'
}

# is_ready IMAGE: whether it is here. One of Ternakdata must be of the backup's version.
is_ready() {
  case $1 in
    "$IMAGES"/*) [ "$(version_of "$1")" = "$version" ] ;;
    *) docker image inspect "$1" > /dev/null 2>&1 ;;
  esac
}

# can_listen ADDRESS PORT: whether a container can listen there. If not -> $problem
can_listen() {
  problem="it was given twice"
  case " $ports " in *" $2 "*) return 1 ;; esac
  problem=$(docker run --rm -p "$1:$2:1" --entrypoint true "$image" 2>&1 < /dev/null) && return 0
  # The end of Docker's long message, such as "port is already allocated".
  problem=$(printf '%s\n' "$problem" | sed -n '/Error response from daemon: /s/^.*: //p')
  return 1
}

# --- However this ends ------------------------------------------------------------------------

stage=checks
container=
made=0
services=

finish() {
  status=$?
  # Whatever comes now, a closed terminal too, it is cleaned up.
  set +e
  trap '' HUP INT PIPE TERM
  if [ "$interactive" = 1 ]; then stty echo < /dev/tty 2> /dev/null || true; fi
  [ -z "$container" ] || docker rm -f "$container" > /dev/null 2>&1 || true
  [ "$status" -ne 0 ] || exit 0
  case $stage in
    checks) say "Nothing was changed." >&2 ;;
    restoring)
      say "" >&2
      say "The restore did not finish. Removing what it put back..." >&2
      if clean_up; then
        say "This server is as it was before. Run the restore again when the cause is gone." >&2
      else
        say "Something is left. Remove it before you run the restore again:" >&2
        how_to_clean_up >&2
      fi
      ;;
    starting)
      say "" >&2
      say "All data is back, but Ternakdata did not start. See what failed:" >&2
      say "  cd \"$dir\" && docker compose logs" >&2
      say "Then start it without the orchestrator, and go on as in $DOCS:" >&2
      say "  docker compose up -d $services" >&2
      say "And look for broken tables:" >&2
      say "  $CHECK" >&2
      ;;
    checking)
      say "" >&2
      say "All data is back, and Ternakdata runs without the orchestrator: http://$console/console/" >&2
      say "Only the look for broken tables was stopped. Start it again:" >&2
      say "  cd \"$dir\" && $CHECK" >&2
      say "Then go on as in $DOCS" >&2
      ;;
  esac
  exit "$status"
}

# Removes what this run made. There was no volume or container of this project before, and the
# folder was empty or not there.
clean_up() {
  left=$(docker ps -aq --filter "label=com.docker.compose.project=$project") || return 1
  # shellcheck disable=SC2086
  [ -z "$left" ] || docker rm -f $left > /dev/null 2>&1 || return 1
  if [ -f "$UNFINISHED" ]; then
    compose down -v --remove-orphans > /dev/null 2>&1 || return 1
  fi
  rm -rf "${dir:?}"/* "$dir"/.[!.]*
  cd /
  [ "$made" = 0 ] || rmdir "$dir"
}

how_to_clean_up() {
  say "  cd \"$dir\" && docker compose --env-file $UNFINISHED --profile restore down -v"
  say "  rm -rf \"$dir\""
}

# full_path DIR: as Docker needs it.
full_path() {
  # Git Bash on Windows gives C:/folder with -W, which no other shell has.
  (cd "$1" && { pwd -W 2> /dev/null || pwd; })
}

main() {
  # Those of this shell are of another project.
  unset COMPOSE_FILE COMPOSE_PATH_SEPARATOR COMPOSE_ENV_FILES COMPOSE_PROFILES
  # Git Bash: leave paths in a container as they are.
  export MSYS_NO_PATHCONV=1

  trap finish EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM

  command -v docker > /dev/null 2>&1 ||
    fail "Docker is not installed. Install Docker Desktop or Docker Engine: https://docs.docker.com/get-docker/"
  docker info > /dev/null 2>&1 ||
    fail "Docker is installed but not running (or you may not use it). Start Docker and run this again."
  installed=$(docker compose version --short 2> /dev/null) ||
    fail "Docker Compose v2 is missing: https://docs.docker.com/compose/install/"
  version_at_least "$installed" "$COMPOSE_MIN" ||
    fail "Docker Compose $installed is too old: $COMPOSE_MIN or later is needed. Update Docker: https://docs.docker.com/compose/install/"

  say "Restores Ternakdata from a backup. Turn the old server off first: it would go on running the same jobs."

  # --- The folders and the password ---

  dir=${TERNAKDATA_FOLDER:-}
  if [ -z "$dir" ]; then
    ask "Install folder" ./ternakdata
    dir=$answer
  fi
  case $dir in /* | ?:*) ;; *) dir=$(full_path .)/${dir#./} ;; esac
  if [ -e "$dir/$UNFINISHED" ]; then
    say "A restore into $dir stopped halfway. Remove what it left, then run this again:" >&2
    how_to_clean_up >&2
    exit 1
  fi
  if [ -e "$dir" ] && { [ ! -d "$dir" ] || [ -n "$(ls -A "$dir")" ]; }; then
    fail "$dir is not empty. Restore into a new folder."
  fi

  backups=${BACKUP_FOLDER:-}
  # Not empty: the backups are in S3 storage.
  s3=${BACKUP_S3_ENDPOINT:-}${BACKUP_S3_BUCKET:-}${BACKUP_S3_FOLDER:-}${BACKUP_S3_ACCESS_KEY:-}${BACKUP_S3_SECRET_KEY:-}
  [ -z "$backups" ] || [ -z "$s3" ] ||
    fail "BACKUP_FOLDER and BACKUP_S3_ variables are both set. Backups are in one place: unset the others."
  if [ -z "$backups$s3" ]; then
    [ "$interactive" = 1 ] ||
      fail "There is no terminal to ask on: set BACKUP_FOLDER to the folder of the backups, or the BACKUP_S3_ variables for S3 storage."
    say "The backups are in: 1) a folder  2) S3 storage"
    while :; do
      ask "Where" 1
      case $answer in 1) break ;; 2) s3=2; break ;; esac
    done
  fi
  # What the program in the backup image gets. $place: where the backups are, for the report.
  s3_endpoint='' s3_bucket='' s3_folder='' s3_key='' s3_secret=''
  if [ -z "$s3" ]; then
    if [ -z "$backups" ]; then
      ask "Folder of the backups" ""
      backups=$answer
    fi
    [ -d "$backups" ] || fail "There is no folder $backups. If it is on another disk, attach it."
    backups=$(full_path "$backups")
    place=$backups
  else
    s3_setting BACKUP_S3_ENDPOINT "Address of the S3 storage, such as https://s3.eu-central-1.amazonaws.com" ask
    s3_endpoint=$answer
    s3_setting BACKUP_S3_BUCKET "Bucket" ask
    s3_bucket=$answer
    s3_folder=${BACKUP_S3_FOLDER:-}
    if [ -z "$s3_folder" ]; then
      ask "Folder in the bucket (empty for none)" ""
      s3_folder=$answer
    fi
    s3_setting BACKUP_S3_ACCESS_KEY "Access key (not shown)" ask_secret
    s3_key=$answer
    s3_setting BACKUP_S3_SECRET_KEY "Secret key (not shown)" ask_secret
    s3_secret=$answer
    folder=${s3_folder#/}
    folder=${folder%/}
    place=${s3_endpoint%/}/$s3_bucket${folder:+/$folder}
  fi

  image=$IMAGES/backup:${TERNAKDATA_IMAGE_TAG:-latest}
  case $(version_of "$image") in
    local*) ;; # Built here.
    *)
      say "Downloading the program that reads backups..."
      problem=$(docker pull --quiet "$image" 2>&1) || [ -n "$(version_of "$image")" ] ||
        fail "Cannot download $image: $problem"
      ;;
  esac

  while :; do
    password=${BACKUP_RECOVERY_PASSWORD:-}
    if [ -z "$password" ]; then
      [ "$interactive" = 1 ] || fail "There is no terminal to ask on: set BACKUP_RECOVERY_PASSWORD."
      ask_secret "Recovery password (not shown)"
      password=$answer
      [ -n "$password" ] || fail "Without the recovery password no backup can be read."
    fi
    status=0
    list=$(program "run --rm" list) || status=$?
    [ "$status" -ne 0 ] || break
    # 3: another password, which the program has said.
    if [ "$status" -ne 3 ] || [ -n "${BACKUP_RECOVERY_PASSWORD:-}" ]; then
      [ -z "$s3" ] || [ "$status" -eq 3 ] ||
        say "In a restore, those settings are the answers above, or the variables of these names." >&2
      exit 1
    fi
  done

  # --- The backup ---

  choice=${TERNAKDATA_BACKUP:-newest}
  if [ -z "${TERNAKDATA_BACKUP:-}" ] && [ "$interactive" = 1 ]; then
    say ""
    printf '%s\n' "$list" | awk 'NR == 1 { print "     " $0; next } { printf "%3d  %s\n", NR - 1, $0 }'
    say ""
    ask "Which backup" 1
    choice=$answer
    case $choice in
      *[!0-9]*) ;;
      *)
        # By its time: a backup made meanwhile moves the numbers.
        choice=$(printf '%s\n' "$list" | awk -v number="$choice" 'NR > 1 && NR == number + 1' | cut -c 1-23)
        [ -n "$choice" ] || fail "There is no backup $answer in the list."
        ;;
    esac
  fi
  facts=$(program "run --rm" look "$choice") || exit 1
  fact() { printf '%s\n' "$facts" | sed -n "s/^$1 //p"; }
  id=$(fact id)
  time=$(fact time)
  version=$(fact version)
  tag=$(fact tag)
  project=${COMPOSE_PROJECT_NAME:-$(fact project)}
  # Images built here may have another tag than on the old server.
  case $version in local*) tag=${TERNAKDATA_IMAGE_TAG:-$tag} ;; esac
  say "Backup of $time, Ternakdata $version"

  revoke=${TERNAKDATA_REVOKE_TOKENS:-}
  if [ -z "$revoke" ] && yes_no "Revoke every service account token (tdk_...)? What uses them then needs new ones" n; then
    revoke=1
  fi
  [ "$revoke" = 1 ] || revoke=

  # --- This server ---

  held=$(
    docker volume ls --quiet --filter "label=com.docker.compose.project=$project"
    docker volume ls --quiet --filter "name=^${project}_"
    docker ps --all --filter "label=com.docker.compose.project=$project" --format '{{.Names}}'
  )
  # Environments hold packages, no data. `docker compose down -v` leaves them, as the orchestrator
  # made them. It uses them again, or removes them.
  environments=$(docker volume ls --quiet --filter label=ternakdata.environment)
  held=$(printf '%s\n' "$held" | grep -vxF "$environments" || true)
  [ -z "$held" ] ||
    fail "This server already has volumes or containers of the compose project $project, so a restore could overwrite data: $(printf '%s\n' "$held" | sort -u | tr '\n' ' ')"

  # What .env gets instead of what the old server had.
  set -- "TERNAKDATA_IMAGE_TAG=$tag"
  [ -z "${COMPOSE_PROJECT_NAME:-}" ] || set -- "$@" "COMPOSE_PROJECT_NAME=$project"
  unset TERNAKDATA_IMAGE_TAG COMPOSE_PROJECT_NAME

  say "Checking the ports..."
  ports=
  console=
  while read -r old_port old_address port_name address_name; do
    port=$old_port
    address=$old_address
    # Their names are plain: the program takes them from the compose files as such.
    [ "$port_name" = - ] || eval "port=\${$port_name:-\$port}; unset $port_name"
    [ "$address_name" = - ] || eval "address=\${$address_name:-\$address}; unset $address_name"
    until can_listen "$address" "$port"; do
      name=$port_name
      case $problem in *"assign requested address"*) name=$address_name ;; esac
      problem="Nothing can listen on $address, port $port: $problem"
      [ "$name" != - ] || fail "$problem. Free the port."
      [ "$interactive" = 1 ] || fail "$problem. Set another $name."
      say "$problem"
      if [ "$name" = "$address_name" ]; then
        ask "Another address ($name)" 127.0.0.1
        address=$answer
      else
        ask "Another port ($name)" "$((port + 1))"
        port=$answer
      fi
    done
    ports="$ports $port"
    [ "$port" = "$old_port" ] || set -- "$@" "$port_name=$port"
    [ "$address" = "$old_address" ] || set -- "$@" "$address_name=$address"
    if [ "$port_name" = CONTROL_PLANE_PORT ]; then
      case $address in 0.0.0.0) console=127.0.0.1:$port ;; *) console=$address:$port ;; esac
    fi
  done << EOF
$(fact address)
EOF

  # --- From here on something is written ---

  if [ ! -d "$dir" ]; then
    mkdir "$dir" || exit 1
    made=1
  fi
  cd "$dir"
  stage=restoring
  container=$(program create install "$id" "$@")
  docker start --attach "$container" < /dev/null
  docker cp "$container:/restored/." "$dir" > /dev/null
  docker rm "$container" > /dev/null
  container=
  # What this shell has set, such as the answers above, comes before .env for compose.
  # shellcheck disable=SC2013
  for name in $(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' "$UNFINISHED"); do
    unset "$name"
  done

  say "Looking for the images of version $version, and downloading what is not here (this can take a few minutes)..."
  # Not with compose's pull: it replaces images that were built here and are tagged latest.
  for name in $(compose config --images | sort -u); do
    is_ready "$name" && continue
    case $name:$version in
      "$IMAGES"/*:local*) ;; # No registry has it.
      *) docker pull "$name" < /dev/null && is_ready "$name" && continue ;;
    esac
    fact build >&2
    found=$(version_of "$name")
    fail "This server has no image $name of version $version${found:+, but one of $found}."
  done
  case $version in local*) say "The images that were built on this server as $version are used." ;; esac

  compose run --rm -T restore restore data "$id"
  say "Ending what the old server had going..."
  compose run --rm -T control-plane-migrate python -m control_plane.restore ${revoke:+--revoke-tokens}

  mv "$UNFINISHED" .env
  stage=starting
  say "Starting Ternakdata without the orchestrator..."
  # Compose 2.23 cannot do this with --scale orchestrator=0.
  services=$(docker compose config --services < /dev/null | grep -vx orchestrator | tr '\n' ' ')
  # shellcheck disable=SC2086
  docker compose up -d $services < /dev/null
  # Not every service: one that ends when its work is done, as an example has, fails a --wait.
  docker compose up -d --wait control-plane lakekeeper spark-connect < /dev/null

  stage=checking
  say "Looking for broken tables, views and volumes..."
  # What is broken, a line each. Whatever comes of it, all that the backup held is back.
  checked=1
  broken=$($CHECK < /dev/null) || checked=0

  # --- The report ---

  if [ -n "$revoke" ]; then
    tokens="All service account tokens are revoked: make new ones for what used them."
  else
    tokens="Service account tokens (tdk_...) keep working, those revoked since the backup too."
  fi
  cat << EOF

Ternakdata is back as it was at $time: http://$console/console/

  Folder   $dir
  Version  $version (TERNAKDATA_IMAGE_TAG=$tag in .env)

No job runs yet: the orchestrator is off, also after a restart of this server. Before you start
it:

  1. Make sure that the old server is off. It would run the same jobs.
  2. Look at the platform. What was changed after the backup is gone, and access that was taken
     away since then is back: take it away again (people, members, groups and grants).
  3. Start the orchestrator:
       cd "$dir" && docker compose up -d
     Schedules go on with their next time. What they missed is not made up for.

People and AI agents must log in again.
$tokens
New backups go to $place too, each day by the schedule in .env. To make one now:
  cd "$dir" && docker compose run --rm backup now

What a backup does not hold, and more: $DOCS
EOF
  if [ "$checked" = 0 ]; then
    say ""
    say "Whether tables are broken is not known: the check failed, as said above. Run it again:"
    say "  cd \"$dir\" && $CHECK"
  elif [ -n "$broken" ]; then
    say ""
    say "These are broken. What to do: ${DOCS%#*}#broken-tables"
    printf '%s\n' "$broken" | sed 's/^/  /'
  else
    say ""
    say "Every table and view has its files, and every volume can be listed."
  fi
}

main
