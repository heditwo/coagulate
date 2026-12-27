#!/usr/bin/env bash
# Captures vanilla's PlayerSpawnFinder candidates (harness/probe/spawn_candidates.py) for several respawn
# radii, each with a new flat world and a vanilla server with a JDWP agent, in a private Compose project.
# Run it on the x570:  x570-run harness/probe/spawn_candidates.sh
# Output: ~/.cache/coagulate/scratch/harness/spawn-candidates/radius-<r>.jsonl (one line per radius), outside
# the folders that x570-run syncs (a sync replaced the first results with older copies). Copy the files to
# ~/.cache/coagulate/traces/spawn-candidates/ on the main machine for the golden test.
set -uo pipefail
export MISE_QUIET=1
here="$(cd "$(dirname "$0")" && pwd)"
harness="$(dirname "$here")"
export PYTHONPATH="$(dirname "$harness")"
out="${COAGULATE_CACHE:-$HOME/.cache/coagulate}/scratch/harness/spawn-candidates"
mkdir -p "$out"
export COAGULATE_LAB_CONFIG="$(python3 -m harness.config.render flat)"
export COAGULATE_JAVA_EXTRA_OPTS="-agentlib:jdwp=transport=dt_socket,server=y,suspend=n,address=*:5005"
export COAGULATE_DIFF_OUT="$out" HOST_UID="$(id -u)" HOST_GID="$(id -g)"
compose() { docker compose -p coagulate-harness-spawn -f "$harness/compose.yaml" "$@"; }
status=0
for radius in ${SPAWN_RADII:-0 8 32 2147483647}; do
  compose --profile '*' down -v >/dev/null 2>&1
  rm -f "$out/radius-$radius.jsonl"
  compose up -d --wait java-ref || { echo "radius $radius: server did not start"; status=1; continue; }
  compose --profile diff run --rm --no-deps -T -v "$here:/lab/harness/probe:ro" -v "$out:/capture" \
    --entrypoint python diff-runner -m harness.probe.spawn_candidates --radius "$radius" \
    --out "/capture/radius-$radius.jsonl" || status=1
done
compose --profile '*' down -v >/dev/null 2>&1
exit "$status"
