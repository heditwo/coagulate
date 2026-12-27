#!/usr/bin/env bash
# Builds and runs the vector generator. It loads the vanilla server jar in a JVM and writes JSON
# Lines files to the cache. The output is Mojang-derived: it stays in the cache, never in Git.
set -euo pipefail
export MISE_QUIET=1

version="${1:-26.4.1}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
work="$cache/datagen/$version"
jar="$work/versions/$version/server-$version.jar"
out="$cache/vectors/$version"
classes="$cache/vectors/classes-$version"

if [[ ! -f "$jar" ]]; then
  "$repo/tools/vanilla/datagen.sh" "$version"
fi
java="$(cd "$repo" && mise which java)"
javac="$(dirname "$java")/javac"
cp="$jar:$(find "$work/libraries" -name '*.jar' | sort | tr '\n' ':')"

rm -rf "$classes"
mkdir -p "$classes" "$out"
"$javac" -nowarn -d "$classes" -cp "$cp" $(find "$here/generator" -name '*.java' | sort)
run="$cache/vectors/run-$version"
mkdir -p "$run"
(cd "$run" && "$java" -Xmx2G ${COAGULATE_VECTORS_JAVA_OPTS:-} -cp "$classes:$cp" coagulate.vectors.Vectors "$out" "$here/samples.snbt")
echo "vectors written to $out"