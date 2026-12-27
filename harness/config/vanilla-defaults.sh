#!/usr/bin/env bash
# Writes vanilla's default server.properties for a version to the cache, by starting the vanilla
# server once in an empty folder (it writes server.properties and stops at the EULA check).
# The file is Mojang-derived, so it stays in ~/.cache/coagulate/config/<version>/.
set -euo pipefail
export MISE_QUIET=1

version="${1:-26.4.1}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
out="$cache/config/$version/vanilla-default.properties"
[[ -s "$out" && "${FORCE:-0}" != "1" ]] && { echo "$out"; exit 0; }

python3 "$repo/tools/vanilla/fetch-jar.py" "$version" > /dev/null
[[ -d "$cache/datagen/$version/libraries" ]] || "$repo/tools/vanilla/datagen.sh" "$version" > /dev/null
java="$(cd "$repo" && mise which java)"
work="$(mktemp -d "$cache/config-XXXXXX")"
trap 'rm -rf "$work"' EXIT
# The bundler extracts its libraries next to the jar; reuse the ones that datagen.sh extracted.
ln -s "$cache/datagen/$version/libraries" "$work/libraries"
mkdir "$work/versions"
ln -s "$cache/datagen/$version/versions/$version" "$work/versions/$version"
(cd "$work" && timeout 120 "$java" -Xmx512m -jar "$cache/jars/$version/server.jar" --nogui > server.log 2>&1 || true)
[[ -s "$work/server.properties" ]] || { echo "vanilla wrote no server.properties; see $work/server.log" >&2; exit 1; }
mkdir -p "$(dirname "$out")"
cp "$work/server.properties" "$out"
echo "$out"
