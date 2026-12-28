#!/usr/bin/env bash
# Builds and runs the entity test oracle against the vanilla server jar. The vectors are vanilla
# behaviour: they go to the cache, never into Git. Golden tests skip when they are missing.
set -euo pipefail
# Run it on the x570 (no JVM on the main machine): x570-run tools/oracles/entity/oracle.sh
export MISE_QUIET=1
version="${1:-26.4.1}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../../.." && pwd)"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
work="$cache/datagen/$version"
jar="$work/versions/$version/server-$version.jar"
out="$cache/entity/vectors/$version"
classes="$cache/entity/oracle-classes-$version"
if [[ ! -f "$jar" ]]; then
  "$repo/tools/vanilla/datagen.sh" "$version"
fi
java="$(cd "$repo" && mise which java)"
javac="$(dirname "$java")/javac"
cp="$jar:$(find "$work/libraries" -name '*.jar' | sort | tr '\n' ':')"
rm -rf "$classes"
mkdir -p "$classes" "$out"
"$javac" -nowarn -d "$classes" -cp "$cp" $(find "$here/coagulate" -name '*.java' | sort)
run="$cache/entity/oracle-run-$version"
mkdir -p "$run"
(cd "$run" && "$java" -Xmx1G -cp "$classes:$cp" coagulate.oracle.Main "$out")
(cd "$run" && "$java" -Xmx512m -cp "$classes:$cp" coagulate.dragon.DragonOracle "$out/dragon_paths.jsonl")
echo "vectors in $out"
