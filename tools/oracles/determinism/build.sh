#!/usr/bin/env bash
set -euo pipefail
export MISE_QUIET=1
cd "$(dirname "$0")"
out="${1:-$HOME/.cache/coagulate/suite}"
mkdir -p "$out"
work=$(mktemp -d "$out/agent.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
javac --release 25 -d "$work/classes" DeterminismAgent.java SeedTrace.java
printf 'Premain-Class: coagulate.oracle.DeterminismAgent\n' > "$work/manifest"
jar --create --file "$work/agent.jar" --manifest "$work/manifest" -C "$work/classes" .
mv "$work/agent.jar" "$out/agent.jar"
echo "$out/agent.jar"
