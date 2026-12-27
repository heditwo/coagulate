#!/usr/bin/env bash
# Join test. In the isolated lab, a test client joins each server through a recording proxy:
#   client -> proxy-java-ref -> java-ref   and   client -> proxy-coagulate -> coagulate
# It prints the client report of each server and a comparison of the two packet sequences.
# Traces go to ~/.cache/coagulate/traces/<server>/ (latest.jsonl points to the newest one).
#
# The exit status is not zero if the client does not spawn on one of the servers.
#
# Environment:
#   JOIN_SERVERS   servers to test (default "java-ref coagulate")
#   JOIN_STAY      seconds to stay after spawn (default 5)
#   JOIN_LAB_READY 1 = the lab is already up and Coagulate is built (harness/run.sh sets this)
#   JOIN_FRESH     1 = recreate the servers with a new world first (for a lab that is already up)
#   KEEP_LAB       1 = do not stop the lab at the end
set -euo pipefail
export MISE_QUIET=1

harness="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$harness")"
export PYTHONPATH="$repo${PYTHONPATH:+:$PYTHONPATH}"
version="26.4.1"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
servers=(${JOIN_SERVERS:-java-ref coagulate})
stay="${JOIN_STAY:-5}"

export COAGULATE_JAR_DIR="$cache/jars/$version"
export COAGULATE_TRACE_DIR="$cache/traces"
export COAGULATE_REPORTS_DIR="$cache/datagen/$version/generated/reports"
export HOST_UID="$(id -u)" HOST_GID="$(id -g)"
mkdir -p "$COAGULATE_TRACE_DIR" "$COAGULATE_REPORTS_DIR"

cd "$harness"
if [[ -z "${COAGULATE_LAB_CONFIG:-}" ]]; then
  export LAB_PROFILE="${LAB_PROFILE:-default}"
  mkdir -p .secrets && chmod 700 .secrets
  [[ -s .secrets/rcon_password ]] || { python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' > .secrets/rcon_password; chmod 644 .secrets/rcon_password; }
  export COAGULATE_LAB_CONFIG="$(python3 -m harness.config.render "$LAB_PROFILE")"
fi
if [[ "${JOIN_LAB_READY:-0}" != "1" ]]; then
  python3 "$repo/tools/vanilla/fetch-jar.py" "$version"
  export PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"
  mkdir -p coagulate/bin
  (cd "$repo" && blood build coagulate.main -o "$harness/coagulate/bin/coagulate")
  mkdir -p .secrets
  chmod 700 .secrets
  if [[ ! -s .secrets/rcon_password ]]; then
    python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' > .secrets/rcon_password
    chmod 644 .secrets/rcon_password
  fi
  cleanup() {
    if [[ "${KEEP_LAB:-0}" != "1" ]]; then
      docker compose --profile '*' down -v
    fi
  }
  trap cleanup EXIT
  docker compose build coagulate
  docker compose up -d --wait "${servers[@]}"
fi

if [[ "${JOIN_FRESH:-0}" == "1" ]]; then
  # A new world, so that the join is a first join, as in the stored vanilla traces.
  docker compose rm -sfv java-ref coagulate > /dev/null
  docker volume rm -f "$(docker compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')_java-data" > /dev/null
  docker compose up -d --wait "${servers[@]}"
fi

# Vanilla's default server.properties has white-list=true. The mock session service must know the
# names first (online mode), or the server keeps wrong UUIDs in usercache.json.
docker compose run --rm -T --entrypoint python probe -c "import urllib.request; urllib.request.urlopen(urllib.request.Request('http://mocksession:8080/mock/players', data=b'[\"Probe\", \"Azalea\"]', method='POST', headers={'Content-Type': 'application/json'}), timeout=5)" > /dev/null 2>&1 || true
docker compose run --rm -T probe --command "whitelist add Probe" --command "whitelist add Azalea" "${servers[@]}" > /dev/null || true

proxies=()
for server in "${servers[@]}"; do proxies+=("proxy-$server"); done
docker compose --profile join up -d --wait "${proxies[@]}"

out="$(mktemp -d "${TMPDIR:-/tmp}/coagulate-join.XXXXXX")"
status=0
for server in "${servers[@]}"; do
  before="$(date +%s)"
  echo "== Join report: $server"
  if docker compose --profile join run --rm -T client \
      --host "proxy-$server" --label "$server" --stay "$stay" --sequence > "$out/$server.json"; then
    :
  else
    status=1
  fi
  python3 - "$out/$server.json" <<'EOF'
import json, sys
try:
    report = json.load(open(sys.argv[1]))
except ValueError:
    print("(the client printed no report)")
    sys.exit(0)
report.pop("sequence", None)
print(json.dumps(report, indent=2))
EOF
  # The proxy closes the trace when both sides close; wait for its end line.
  trace=""
  for _ in $(seq 1 50); do
    trace="$(find "$COAGULATE_TRACE_DIR/$server" -maxdepth 1 -name '*.jsonl' -type f -newermt "@$((before - 1))" 2>/dev/null | sort | tail -1)"
    if [[ -n "$trace" ]] && tail -1 "$trace" | grep -q '"type":"end"'; then break; fi
    sleep 0.2
  done
  if [[ -n "$trace" ]]; then
    ln -sfn "$(basename "$trace")" "$COAGULATE_TRACE_DIR/$server/latest.jsonl"
    echo "trace: $trace"
    echo "$trace" > "$out/$server.trace"
  else
    echo "trace: none (the proxy wrote no trace)"
  fi
done

# Second, independent decoder: Azalea joins each server directly (no proxy, no trace).
azalea_ok=()
if grep -q '^online-mode=true' "$COAGULATE_LAB_CONFIG/server.properties"; then
  echo "== Azalea: skipped (the lab profile uses online mode; the Azalea client has offline accounts only)"
elif [[ -x azalea/bin/azalea-join ]]; then
  docker compose --profile join build azalea > /dev/null
  for server in "${servers[@]}"; do
    echo "== Azalea report: $server"
    if docker compose --profile join run --rm -T azalea \
        --host "$server" --port 25565 --username Azalea --stay "$stay" > "$out/$server.azalea.json" 2> "$out/$server.azalea.log"; then
      azalea_ok+=("PASS azalea $server")
    else
      azalea_ok+=("FAIL azalea $server")
      status=1
      tail -20 "$out/$server.azalea.log"
    fi
    cat "$out/$server.azalea.json"; echo
  done
else
  echo "== Azalea: skipped (run harness/azalea/build.sh to build harness/azalea/bin/azalea-join)"
fi

if [[ -s "$out/java-ref.trace" && -s "$out/coagulate.trace" ]]; then
  echo
  python3 -m harness.joinkit.compare "$(<"$out/java-ref.trace")" "$(<"$out/coagulate.trace")"
fi

echo
for server in "${servers[@]}"; do
  python3 - "$server" "$out/$server.json" <<'EOF'
import json, sys
server, path = sys.argv[1], sys.argv[2]
try:
    report = json.load(open(path))
except ValueError:
    report = {"spawned": False, "errors": ["no report"]}
state = "PASS" if report.get("ok") else "FAIL"
detail = f"spawned={report.get('spawned')} time_to_spawn_ms={report.get('time_to_spawn_ms')} chunks={report.get('chunks_received')}"
if report.get("errors"):
    detail += f" error={report['errors'][0]}"
print(f"{state} join {server}: {detail}")
EOF
done
for line in "${azalea_ok[@]}"; do echo "$line"; done
rm -rf "$out"
exit "$status"
