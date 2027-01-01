#!/usr/bin/env bash
# Load test: the same seeded swarm of test clients joins java-ref and then coagulate (one server at a
# time, flat lab profile) in stages and walks; RCON 'tick query' and 'docker stats' are sampled.
# Run it on the x570: x570-run harness/load/run.sh
# Output: ~/.cache/coagulate/scratch/harness/load/<UTC time>-<suffix>/ (<server>.json, <server>-stats.txt,
# <server>.exit, summary.json). The folder is under scratch/, which x570-run does not sync.
#
# Environment:
#   LOAD_SERVERS="java-ref coagulate"   servers, one at a time
#   LOAD_STAGES=1,5,10,20               bot counts
#   LOAD_HOLD=60                        seconds per stage
#   LOAD_TIMEOUT_SECONDS=3600           time limit per server, including joins
#   LOAD_PROJECT=coagulate-load         compose project name (never coagulate-lab)
set -euo pipefail
export MISE_QUIET=1
here="$(cd "$(dirname "$0")" && pwd)"
harness="$(dirname "$here")"
repo="$(dirname "$harness")"
export PYTHONPATH="$repo${PYTHONPATH:+:$PYTHONPATH}"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
project="${LOAD_PROJECT:-coagulate-load}"
[[ "$project" != "coagulate-lab" ]] || { echo "LOAD_PROJECT must not be coagulate-lab" >&2; exit 2; }
export LOAD_TIMEOUT_SECONDS="${LOAD_TIMEOUT_SECONDS:-3600}"
[[ "$LOAD_TIMEOUT_SECONDS" =~ ^[1-9][0-9]*$ ]] || { echo "LOAD_TIMEOUT_SECONDS must be a positive integer" >&2; exit 2; }
[[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "Invalid LOAD_PROJECT" >&2; exit 2; }
requested="${LOAD_SERVERS:-java-ref coagulate}"
read -ra servers <<< "${requested//$'\n'/ }"
case "${servers[*]}" in
  java-ref|coagulate|"java-ref coagulate"|"coagulate java-ref") ;;
  *) echo "Expected java-ref or coagulate once each" >&2; exit 2 ;;
esac
stages="${LOAD_STAGES:-1,5,10,20}"
hold="${LOAD_HOLD:-60}"
python3 - "$stages" "$hold" <<'PY'
import sys
from harness.load.report import positive_seconds, stage_counts

for name, parse, value in (("LOAD_STAGES", stage_counts, sys.argv[1]), ("LOAD_HOLD", positive_seconds, sys.argv[2])):
    try:
        parse(value)
    except ValueError as error:
        print(f"Invalid {name}: {error}", file=sys.stderr)
        sys.exit(2)
PY
lock_dir="$(python3 -c 'from harness.project_lock import lock_folder; print(lock_folder())')"
mkdir -p "$lock_dir"
lock="$lock_dir/compose-$project.lock"
exec 9>>"$lock"
flock -n 9 || { echo "Compose project $project is in use" >&2; exit 75; }
printf 'pid %s since %s\n' "$$" "$(date -u -Iseconds)" > "$lock"
mkdir -p "$cache/scratch/harness/load"
out="$(mktemp -d "$cache/scratch/harness/load/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")"
export COAGULATE_JAR_DIR="$cache/jars/26.4.1" COAGULATE_LOAD_OUT="$out" HOST_UID="$(id -u)" HOST_GID="$(id -g)"
COAGULATE_LAB_CONFIG="$(python3 -m harness.config.render flat)"
export COAGULATE_LAB_CONFIG
compose() { docker compose -p "$project" -f "$harness/compose.yaml" "$@"; }
cleanup() {
  local result=$?
  if ! compose --profile "*" down -v >/dev/null; then
    echo "Could not shut down Compose project $project" >&2
    if (( result == 0 )); then result=1; fi
  fi
  exit "$result"
}
trap cleanup EXIT

status=0
for server in "${servers[@]}"; do
  compose rm -sfv "$server" >/dev/null
  if [[ "$server" == java-ref ]]; then
    docker volume rm -f "${project}_java-data" >/dev/null
  fi
  compose up -d --wait "$server"
  container="$(compose ps -q "$server")"
  ( while docker stats --no-stream --format '{{.CPUPerc}} {{.MemUsage}}' "$container" >> "$out/$server-stats.txt" 2>/dev/null; do
      sleep 5; done ) 9>&- &
  sampler=$!
  runner_status=0
  compose --profile load run --rm -T load-runner --server "$server" --out "/out/$server.json" \
    --stages "$stages" --hold "$hold" || runner_status=$?
  kill "$sampler" 2>/dev/null || true
  printf '%s\n' "$runner_status" > "$out/$server.exit"
  if (( runner_status != 0 )); then status=1; fi
  stop_status=0
  touch "$out/$server.log.incomplete"
  compose stop "$server" >/dev/null || stop_status=$?
  if compose logs --no-color "$server" > "$out/$server.log" 2>&1 &&
      (( stop_status == 0 )) &&
      python3 -m harness.compose_log "$out/$server.log" "$server"; then
    rm "$out/$server.log.incomplete"
  fi
  if (( stop_status != 0 )); then
    status=$stop_status
    break
  fi
done
if ! python3 -m harness.load.report "$out" "$stages" "${servers[@]}" && (( status == 0 )); then
  status=1
fi
exit "$status"
