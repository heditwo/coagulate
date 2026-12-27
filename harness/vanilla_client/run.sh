#!/usr/bin/env bash
# Real-client smoke test: an unmodified vanilla 26.4.1 client joins java-ref and coagulate in a
# private lab project, does a scripted session with X11 input, and the view screenshots of both
# servers are compared. Output: ~/.cache/coagulate/scratch/harness/client-runs/<UTC time>/ (latest is a link),
# outside the folders that x570-run syncs: a sync during a run replaced half-written traces (run
# 20261227T210606Z lost the end of both traces).
#
# Environment:
#   CLIENT_SERVERS="java-ref coagulate"   servers to test, one at a time
#   CLIENT_BUILD_COAGULATE=1              rebuild the Coagulate binary (default: build only if missing)
#   CLIENT_PROJECT=coagulate-client       compose project name (never coagulate-lab)
#   CLIENT_JVM_ARGS="-D..."             extra JVM arguments for the client (for example authlib hosts)
#   LAB_PROFILE=default                 lab profile (harness/config/<profile>.properties); with
#                                       online-mode=true the client logs in at the mock services
#   CLIENT_SELF=1                       vanilla against vanilla: java-ref twice, each with a new world
#                                       (the second as java-ref-2); proves that the compared
#                                       screenshots repeat in vanilla
#   CLIENT_TRACE=0                      connect the client directly (default: through the recording proxy,
#                                       traces in <run>/<label>/traces/*.jsonl, same format as the diff traces)
#   KEEP_LAB=1                          do not remove the private project at the end
set -euo pipefail
export MISE_QUIET=1

here="$(cd "$(dirname "$0")" && pwd)"
harness="$(dirname "$here")"
repo="$(dirname "$harness")"
export PYTHONPATH="$repo${PYTHONPATH:+:$PYTHONPATH}"
version="26.4.1"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
project="${CLIENT_PROJECT:-coagulate-client}"
servers="${CLIENT_SERVERS:-java-ref coagulate}"

if [[ "$project" == "coagulate-lab" ]]; then
  echo "CLIENT_PROJECT must not be coagulate-lab" >&2
  exit 2
fi

python3 -m harness.vanilla_client.fetch "$version"
python3 "$repo/tools/vanilla/fetch-jar.py" "$version"
export COAGULATE_JAR_DIR="$cache/jars/$version"
export COAGULATE_CLIENT_DIR="$cache/client/$version"
export HOST_UID="$(id -u)" HOST_GID="$(id -g)"

if [[ " $servers " == *" coagulate "* ]]; then
  if [[ "${CLIENT_BUILD_COAGULATE:-0}" == "1" || ! -x "$harness/coagulate/bin/coagulate" ]]; then
    export PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"
    mkdir -p "$harness/coagulate/bin"
    (cd "$repo" && blood build coagulate.main -o "$harness/coagulate/bin/coagulate")
  fi
fi

mkdir -p "$harness/.secrets"
chmod 700 "$harness/.secrets"
if [[ ! -s "$harness/.secrets/rcon_password" ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' > "$harness/.secrets/rcon_password"
  chmod 644 "$harness/.secrets/rcon_password"
fi

# Same server.properties for both servers, rendered from vanilla's defaults (harness/config/).
export LAB_PROFILE="${LAB_PROFILE:-default}"
export COAGULATE_LAB_CONFIG="$(python3 -m harness.config.render "$LAB_PROFILE")"
client_auth=()
if grep -qx 'online-mode=true' "$COAGULATE_LAB_CONFIG/server.properties"; then
  client_auth=(--discovery-url "http://mocksession:8080/minecraft/client")
fi

runs="$cache/scratch/harness/client-runs"
run_dir="$runs/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$run_dir"
ln -sfn "$run_dir" "$runs/latest"

compose() { docker compose -p "$project" -f "$harness/compose.yaml" "$@"; }
cleanup() {
  if [[ "${KEEP_LAB:-0}" != "1" ]]; then
    compose --profile '*' down -v >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

compose build vanilla-client
if [[ " $servers " == *" coagulate "* ]]; then
  compose build coagulate
fi

if [[ "${CLIENT_SELF:-0}" == "1" ]]; then
  lanes=("java-ref:java-ref" "java-ref:java-ref-2")
else
  lanes=()
  for server in $servers; do lanes+=("$server:$server"); done
fi
candidate="${lanes[-1]#*:}"

status=0
for lane in "${lanes[@]}"; do
  server="${lane%%:*}"
  label="${lane#*:}"
  out="$run_dir/$label"
  mkdir -p "$out"
  # Each lane starts with a new world.
  compose rm -sfv "$server" >/dev/null 2>&1 || true
  docker volume rm -f "${project}_java-data" >/dev/null 2>&1 || true
  # One server at a time keeps the peak memory to one server and one client.
  if (( ${#client_auth[@]} )); then
    compose up -d --wait mocksession
  fi
  compose up -d --wait "$server"
  target="$server"
  if [[ "${CLIENT_TRACE:-1}" == "1" ]]; then
    # The recording proxy (harness/joinkit/proxy.py) also ends the encryption in online mode, so the
    # traces hold the real client's serverbound packets: ground truth for the serverbound decoders.
    mkdir -p "$out/proxy"
    COAGULATE_TRACE_DIR="$out/proxy" compose up -d --wait --force-recreate "proxy-$server"
    target="proxy-$server"
  fi
  COAGULATE_CLIENT_OUT="$out" compose run --rm vanilla-client \
    --server "$target:25565" --rcon "$server:25575" --label "$label" "${client_auth[@]}" || status=1
  if [[ "$target" != "$server" ]]; then
    # The proxy writes a trace's end line when both sides have closed.
    compose stop -t 30 "proxy-$server" >/dev/null 2>&1 || true
    compose logs --no-color "proxy-$server" > "$out/proxy.log" 2>&1 || true
    compose rm -sf "proxy-$server" >/dev/null 2>&1 || true
    mkdir -p "$out/traces"
    find "$out/proxy" -name '*.jsonl' -exec mv -t "$out/traces" {} + 2>/dev/null || true
    rm -rf "$out/proxy"
    if ! compgen -G "$out/traces/*.jsonl" >/dev/null; then
      echo "no proxy trace for $label" >&2
      status=1
    fi
  fi
  compose logs --no-color "$server" > "$out/server.log" 2>&1 || true
  compose stop "$server" >/dev/null
done

# The fixed-view screenshots (session.py takes them at one fixed position and rotation after each
# step) are compared with vanilla_client/compare.py: sky and clouds masked, per-pixel and per-tile
# limits. A difference fails the run. The other screenshots are for people only.
if [[ "$candidate" != "java-ref" && -d "$run_dir/java-ref/screenshots" && -d "$run_dir/$candidate/screenshots" ]]; then
  for path in "$run_dir"/java-ref/screenshots/fixed-*.png; do
    [[ -f "$path" ]] || continue
    shot="$(basename "$path" .png)"
    if [[ ! -f "$run_dir/$candidate/screenshots/$shot.png" ]]; then
      echo "{\"similar\": false, \"missing\": \"$candidate\"}" > "$run_dir/compare-$shot.json"
      status=1
      continue
    fi
    COAGULATE_CLIENT_OUT="$run_dir" compose run --rm --no-deps --entrypoint python3 vanilla-client \
      -m harness.vanilla_client.compare "/out/java-ref/screenshots/$shot.png" "/out/$candidate/screenshots/$shot.png" \
      --diff "/out/diff-$shot.png" > "$run_dir/compare-$shot.json" || status=1
  done
fi

python3 - "$run_dir" <<'PY'
import json, sys
from pathlib import Path
run = Path(sys.argv[1])
summary = {"run": str(run), "servers": {}, "compare": {}}
for report in sorted(run.glob("*/report.json")):
    data = json.loads(report.read_text())
    summary["servers"][data["server"]] = {
        "ok": data["ok"],
        "failed_steps": [s["step"] for s in data["steps"] if not s["ok"]],
        "errors": data["errors"],
        "log_warnings": len(data.get("log", {}).get("warnings_and_errors", [])),
        "disconnects": data.get("log", {}).get("disconnect_lines", []),
        "resources": data.get("resources"),
    }
for item in sorted(run.glob("compare-*.json")):
    summary["compare"][item.stem.removeprefix("compare-")] = json.loads(item.read_text())
summary["ok"] = bool(summary["servers"]) and all(s["ok"] for s in summary["servers"].values()) \
    and all(c.get("similar") for c in summary["compare"].values())
(run / "report.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary, indent=2))
PY
exit "$status"