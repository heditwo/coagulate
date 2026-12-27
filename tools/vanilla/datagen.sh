#!/usr/bin/env bash
# Runs the vanilla data generator. Output stays in the cache because it is Mojang-derived data.
set -euo pipefail
export MISE_QUIET=1

version="${1:-26.4.1}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
jar="$cache/jars/$version/server.jar"
work="$cache/datagen/$version"

python3 "$repo/tools/vanilla/fetch-jar.py" "$version"
java="$(cd "$repo" && mise which java)"
rm -rf "$work"
mkdir -p "$work"
cd "$work"
"$java" -DbundlerMainClass=net.minecraft.data.Main -jar "$jar" --reports --server --output "$work/generated"
echo "data written to $work/generated"