#!/usr/bin/env bash
# Compiles and runs the worldgen oracle against the vanilla server classes.
set -euo pipefail
export MISE_QUIET=1
here="$(cd "$(dirname "$0")" && pwd)"
base="$HOME/.cache/coagulate/datagen/26.4.1"
jar="$base/versions/26.4.1/server-26.4.1.jar"
# One class folder per checkout: worktrees share the cache, and their oracle sources can differ.
out="$HOME/.cache/coagulate/worldgen-oracle/$(printf %s "$here" | sha1sum | cut -c1-12)"
vectors="$HOME/.cache/coagulate/worldgen-vectors"
mkdir -p "$out" "$vectors"
cp="$jar:$(find "$base/libraries" -name '*.jar' | sort | tr '\n' ':')"
stamp="$out/.stamp"
if [ ! -f "$stamp" ] || [ -n "$(find "$here" -name '*.java' -newer "$stamp")" ]; then
    javac -nowarn -d "$out" -cp "$cp" "$here"/*.java
    touch "$stamp"
fi
cd "$vectors"
# ORACLE_MAIN selects another main class in this folder (default: Oracle).
exec java -Xmx1500m -cp "$out:$cp" "${ORACLE_MAIN:-Oracle}" "$@"
