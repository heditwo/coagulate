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
    *" load-runner --server "*)
      while [[ "$1" != --server ]]; do shift; done
      local server=$2
      if [[ "$server" == "${MISSING:-}" ]]; then return 0; fi
      local sample='{"bots":1,"alive":1,"late_ticks":0,"tick":{"mean_ms":3,"p99_ms":5}}'
      local missed='{"bots":1,"alive":1,"late_ticks":0,"tick":null,"tick_reply":"Unknown command"}'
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
        dropped) stages="${stages/\"alive\":1/\"alive\":0}" ;;
      esac
      printf '{"server":"%s","joins":[{"bot":"load000","ms":5}],"stages":%s,"errors":%s}\n' \
        "${IDENTITY:-$server}" "$stages" "${ERRORS:-[]}" > "$COAGULATE_LOAD_OUT/$server.json" ;;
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
grep -q '"late_ticks": 7' "$root/stdout"
ERRORS='["join failed"]' check 1
grep -q 'join failed' "$root/stdout"
LOAD_STAGES=1,2 check 1
LOAD_STAGES=2 check 1
LOAD_SERVERS="java-ref java-ref" check 2
test ! -s "$root/calls"
LOAD_SERVERS=unknown check 2
test ! -s "$root/calls"
