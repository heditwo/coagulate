#!/usr/bin/env bash
set -euo pipefail
export MISE_QUIET=1 PYTHONDONTWRITEBYTECODE=1
here="$(cd "$(dirname "$0")" && pwd)"
root="$(mktemp -d "${TMPDIR:-/tmp}/load-test.XXXXXX")"
trap 'rm -rf "$root"' EXIT
export COAGULATE_CACHE="$root" COAGULATE_LOCK_DIR="$root/locks" LOAD_PROJECT=load-test
export LOAD_SERVERS=java-ref LOAD_TIMEOUT_SECONDS=1 LOAD_STAGES=1
mkdir "$COAGULATE_LOCK_DIR"
lock="$COAGULATE_LOCK_DIR/compose-$LOAD_PROJECT.lock"

python3() {
  if [[ "$1" == -m && "$2" == harness.config.render ]]; then
    echo "$COAGULATE_CACHE"
    return "${RENDER_STATUS:-0}"
  fi
  "$REAL_PYTHON" "$@"
}
docker() {
  if [[ "$1" == stats ]]; then return 1; fi
  echo "$*" >> "$COAGULATE_CACHE/calls"
  if flock -n "$COAGULATE_LOCK_DIR/compose-$LOAD_PROJECT.lock" true; then
    touch "$COAGULATE_CACHE/unlocked"
  fi
  case "$*" in
    *" down -v") return "${DOWN_STATUS:-0}" ;;
    *" rm -sfv "*) return "${RM_STATUS:-0}" ;;
    "volume rm "*) return "${VOLUME_STATUS:-0}" ;;
    *" ps -q "*) echo fake ;;
    *" stop "*) if [[ "${STOP_FAIL:-}" == "${!#}" ]]; then return 7; fi ;;
    *" logs --no-color "*)
      local server=${!#}
      grep -q " stop $server$" "$COAGULATE_CACHE/calls" || return 8
      if [[ "${EMPTY_LOG:-}" == "$server" ]]; then return 0; fi
      case "${LOG_MODE:-}" in
        warning) echo "WARN[0000] Compose warning" >&2; return 0 ;;
        blank) printf ' \t\n'; return 0 ;;
        prefix) printf '%s-1  |   \t\n' "$server"; return 0 ;;
        other) echo "mocksession-1  | output"; return 0 ;;
        stderr) echo "$server-1  | output from $server" >&2; return 0 ;;
        mixed) echo "WARN[0000] Compose warning" >&2 ;;
      esac
      echo "$server-1  | output from $server"
      if [[ "${LOG_FAIL:-}" == "$server" ]]; then return 9; fi ;;
    *" load-runner --server "*)
      while [[ "$1" != --server ]]; do shift; done
      local server=$2
      local code=0
      if [[ "$server" == "${FAILED_SERVER:-}" ]]; then code=$RUNNER_STATUS; fi
      echo "$COAGULATE_LOAD_OUT" > "$COAGULATE_CACHE/output"
      if [[ "$server" == "${MISSING:-}" ]]; then return "$code"; fi
      local sample='{"bots":1,"alive":1,"moves":10,"late_ticks":0,"tick":{"mean_ms":3,"p99_ms":5}}'
      local missed='{"bots":1,"alive":1,"moves":10,"late_ticks":0,"tick":null,"tick_reply":"Unknown command"}'
      local stages="[{\"bots\":1,\"samples\":[$sample]}]"
      case "${REPORT:-}" in
        empty) stages='[]' ;;
        untimed) stages="[{\"bots\":1,\"samples\":[$missed]}]" ;;
        mixed) stages="[{\"bots\":1,\"samples\":[$missed,$sample]}]" ;;
        last_untimed) stages="[{\"bots\":1,\"samples\":[$sample]},{\"bots\":1,\"samples\":[$missed]}]" ;;
        invalid) stages="${stages/\"p99_ms\":5/\"p99_ms\":false}" ;;
        duplicate) stages="${stages/\"alive\":1/\"alive\":0,\"alive\":1}" ;;
        overflow) stages="${stages/\"late_ticks\":0/\"late_ticks\":1e999}" ;;
        late) stages="${stages/\"late_ticks\":0/\"late_ticks\":$LATE}" ;;
        reset|stage_reset|steady)
          local previous="${sample/\"late_ticks\":0/\"late_ticks\":7}"
          case "$REPORT" in
            reset) stages="[{\"bots\":1,\"samples\":[$previous,$sample]}]" ;;
            stage_reset) stages="[{\"bots\":1,\"samples\":[$previous]},{\"bots\":1,\"samples\":[$sample]}]" ;;
            steady) stages="[{\"bots\":1,\"samples\":[$sample,$previous,$previous]}]" ;;
          esac ;;
        dropped) stages="${stages/\"alive\":1/\"alive\":0}" ;;
      esac
      printf '{"server":"%s","joins":[{"bot":"load000","ms":%s}],"stages":%s,"errors":%s}\n' \
        "${IDENTITY:-$server}" "${JOIN_MS:-5}" "$stages" "${ERRORS:-[]}" > "$COAGULATE_LOAD_OUT/$server.json"
      return "$code" ;;
  esac
}
date() { echo 20261229T030000Z; }
for name in python3 docker date; do
  {
    echo '#!/usr/bin/env bash'
    declare -f "$name"
    echo "$name" '"$@"'
  } > "$root/$name"
  chmod +x "$root/$name"
done
export REAL_PYTHON="$(type -P python3)"
export PATH="$root:$PATH"

check() {
  local expected=$1 result=0
  : > "$root/calls"
  bash "$here/run.sh" > "$root/stdout" 2> "$root/stderr" || result=$?
  if [[ $result != "$expected" ]]; then
    cat "$root/stderr" >&2
    echo "Expected exit $expected, got $result" >&2
    exit 1
  fi
  test ! -e "$root/unlocked"
}

exec 8>>"$lock"
flock -n 8
check 75
test ! -s "$root/calls"
flock -u 8
RENDER_STATUS=3 check 3
test ! -s "$root/calls"
RM_STATUS=4 check 4
test "$(wc -l < "$root/calls")" = 2
grep -q ' down -v' "$root/calls"
VOLUME_STATUS=5 DOWN_STATUS=6 check 5
grep -q '^volume rm -f load-test_java-data' "$root/calls"
test "$(grep -c ' up ' "$root/calls")" = 0
grep -q 'Could not shut down' "$root/stderr"
DOWN_STATUS=6 check 1
LOAD_SERVERS=coagulate check 0
test "$(grep -c '^volume ' "$root/calls")" = 0
check 0
grep -q ' up -d --wait java-ref' "$root/calls"
grep -q ' down -v' "$root/calls"
flock -n "$lock" true
test "$(find "$root/scratch" -name summary.json | wc -l)" = 3
grep -q '"java-ref":' "$root/stdout"
LOAD_SERVERS="java-ref coagulate" check 0
grep -q '"coagulate":' "$root/stdout"
for server in java-ref coagulate; do
  other=java-ref
  if [[ "$server" == java-ref ]]; then other=coagulate; fi
  for mode in warning blank prefix other; do
    LOAD_SERVERS="$server" LOG_MODE="$mode" check 1
    out="$(cat "$root/output")"
    test -f "$out/$server.log.incomplete"
    grep -q "Incomplete server log: $server.log" "$out/summary.json"
    if [[ "$mode" == warning ]]; then grep -q "Compose warning" "$out/$server.log"; fi
  done
  for mode in stderr mixed; do
    LOAD_SERVERS="$server" LOG_MODE="$mode" check 0
    out="$(cat "$root/output")"
    test ! -e "$out/$server.log.incomplete"
    grep -q "output from $server" "$out/$server.log"
    if [[ "$mode" == mixed ]]; then grep -q "Compose warning" "$out/$server.log"; fi
  done
  LOAD_SERVERS="java-ref coagulate" LOG_FAIL="$server" check 1
  out="$(cat "$root/output")"
  grep -q "output from $server" "$out/$server.log"
  grep -q "Incomplete server log: $server.log" "$out/summary.json"
  grep -Fq "\"${other}_errors\": []" "$out/summary.json"
  grep -q "\"$server\":" "$out/summary.json"
  LOAD_SERVERS="java-ref coagulate" EMPTY_LOG="$server" check 1
  grep -q "Incomplete server log: $server.log" "$root/stdout"
  for code in 124 137; do
    LOAD_SERVERS="java-ref coagulate" FAILED_SERVER="$server" RUNNER_STATUS="$code" check 1
    out="$(cat "$root/output")"
    test "$(cat "$out/$server.exit")" = "$code"
    test "$(cat "$out/$other.exit")" = 0
    grep -q "$server: Load runner exited with code $code" "$root/stderr"
    grep -q "Load runner exited with code $code" "$out/summary.json"
    grep -Fq "\"${other}_errors\": []" "$out/summary.json"
  done
done
LOAD_SERVERS="java-ref coagulate" STOP_FAIL=java-ref check 7
grep -q ' stop java-ref' "$root/calls"
grep -q ' logs --no-color java-ref' "$root/calls"
test "$(grep -c ' up ' "$root/calls")" = 1
grep -q ' down -v' "$root/calls"
grep -q 'Incomplete server log: java-ref.log' "$root/stdout"
FAILED_SERVER=java-ref RUNNER_STATUS=124 LOG_FAIL=java-ref check 1
grep -q 'Load runner exited with code 124' "$root/stdout"
grep -q 'Incomplete server log: java-ref.log' "$root/stdout"
MISSING=java-ref FAILED_SERVER=java-ref RUNNER_STATUS=124 check 1
grep -q 'Load runner exited with code 124' "$root/stdout"
grep -q 'java-ref.json' "$root/stdout"
LOAD_SERVERS="java-ref coagulate" MISSING=coagulate check 1
grep -q '"java-ref":' "$root/stdout"
grep -q '"coagulate_errors":' "$root/stdout"
IDENTITY=coagulate check 1
REPORT=empty check 1
REPORT=dropped check 1
REPORT=untimed check 1
grep -q 'No usable tick measurements in stage 1' "$root/stderr"
grep -q 'Unknown command' "$root"/scratch/harness/load/*/java-ref.json
REPORT=mixed check 0
REPORT=last_untimed LOAD_STAGES=1,1 check 1
grep -q 'No usable tick measurements in stage 2' "$root/stderr"
REPORT=invalid check 1
grep -q 'Invalid tick measurement' "$root/stderr"
REPORT=duplicate check 1
grep -q 'Duplicate field' "$root/stderr"
REPORT=overflow check 1
grep -q 'Non-finite number' "$root/stderr"
for value in false -1 '"lost"' null '{}' 1.25; do
  REPORT=late LATE="$value" check 1
  grep -q 'Invalid late_ticks' "$root/stderr"
done
REPORT=late LATE=7 check 0
grep -q '"moves": 10' "$root/stdout"
grep -q '"late_ticks": 7' "$root/stdout"
REPORT=late LATE=11 check 1
grep -q 'late_ticks exceeded moves' "$root/stderr"
REPORT=reset check 1
grep -q 'late_ticks decreased in stage 1' "$root/stderr"
REPORT=stage_reset LOAD_STAGES=1,1 check 1
grep -q 'late_ticks decreased in stage 2' "$root/stderr"
REPORT=steady check 0
grep -q '"late_ticks": 7' "$root/stdout"
JOIN_MS=false check 1
grep -q 'Invalid join duration for load000' "$root/stderr"
JOIN_MS=0 check 0
ERRORS='["join failed"]' check 1
grep -q 'join failed' "$root/stdout"
LOAD_STAGES=1,2 check 1
LOAD_STAGES=2 check 1
LOAD_SERVERS="java-ref java-ref" check 2
test ! -s "$root/calls"
LOAD_SERVERS=unknown check 2
test ! -s "$root/calls"
LOAD_STAGES=2,1 check 2
grep -q 'LOAD_STAGES' "$root/stderr"
test ! -s "$root/calls"
for hold in 0 -1 NaN inf 1e999 1e-999 invalid; do
  LOAD_HOLD="$hold" check 2
  grep -q 'LOAD_HOLD' "$root/stderr"
  test ! -s "$root/calls"
done
LOAD_HOLD=0.25 check 0
grep -q -- '--hold 0.25' "$root/calls"
