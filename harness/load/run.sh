#!/usr/bin/env bash
# Load test: the same seeded swarm of test clients joins java-ref and then coagulate (one server at a
# time, flat lab profile) in stages and walks; RCON 'tick query' and 'docker stats' are sampled.
# Run it on the x570: x570-run harness/load/run.sh
# Output: ~/.cache/coagulate/scratch/harness/load/<UTC time>/ (<server>.json, <server>-stats.txt,
# summary.json). The folder is under scratch/, which x570-run does not sync.
#
# Environment:
#   LOAD_SERVERS="java-ref coagulate"   servers, one at a time
#   LOAD_STAGES=1,5,10,20               bot counts
#   LOAD_HOLD=60                        seconds per stage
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
out="$cache/scratch/harness/load/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$out"
export COAGULATE_JAR_DIR="$cache/jars/26.4.1" COAGULATE_LOAD_OUT="$out" HOST_UID="$(id -u)" HOST_GID="$(id -g)"
export COAGULATE_LAB_CONFIG="$(python3 -m harness.config.render flat)"
compose() { docker compose -p "$project" -f "$harness/compose.yaml" "$@"; }
trap 'compose --profile "*" down -v >/dev/null 2>&1 || true' EXIT

status=0
for server in ${LOAD_SERVERS:-java-ref coagulate}; do
  compose rm -sfv "$server" >/dev/null 2>&1 || true
  docker volume rm -f "${project}_java-data" >/dev/null 2>&1 || true
  compose up -d --wait "$server"
  container="$(compose ps -q "$server")"
  ( while docker stats --no-stream --format '{{.CPUPerc}} {{.MemUsage}}' "$container" >> "$out/$server-stats.txt" 2>/dev/null; do
      sleep 5; done ) &
  sampler=$!
  compose --profile load run --rm -T load-runner --server "$server" --out "/out/$server.json" \
    --stages "${LOAD_STAGES:-1,5,10,20}" --hold "${LOAD_HOLD:-60}" || status=1
  kill "$sampler" 2>/dev/null || true
  compose logs --no-color "$server" > "$out/$server.log" 2>&1 || true
  compose stop "$server" >/dev/null
done
python3 - "$out" <<'PY'
import json, sys, pathlib
out = pathlib.Path(sys.argv[1])
summary = {}
for report in sorted(out.glob("*.json")):
    if report.name == "summary.json":
        continue
    data = json.loads(report.read_text())
    summary[data["server"]] = [{"bots": s["bots"],
                                "mean_ms": [x["tick"]["mean_ms"] for x in s["samples"] if x["tick"]],
                                "p99_ms": [x["tick"]["p99_ms"] for x in s["samples"] if x["tick"]],
                                "alive": [x["alive"] for x in s["samples"]], "late_ticks": s["samples"][-1]["late_ticks"] if s["samples"] else None}
                               for s in data["stages"]]
    summary[data["server"] + "_errors"] = data["errors"]
(out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
print(json.dumps(summary, indent=1))
PY
exit "$status"
