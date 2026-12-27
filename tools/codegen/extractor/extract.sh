#!/usr/bin/env bash
# Builds and runs the vanilla data extractor. It loads the vanilla server jar in a JVM and writes
# JSON to the cache. The output is Mojang-derived: it stays in the cache, never in Git.
set -euo pipefail
export MISE_QUIET=1

version="${1:-26.4.1}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../../.." && pwd)"
cache="${COAGULATE_CACHE:-$HOME/.cache/coagulate}"
work="$cache/datagen/$version"
jar="$work/versions/$version/server-$version.jar"
out="${2:-$cache/extract/$version}"
# x570-run syncs the cache, but never its tmp folder: build files stay private to this run.
mkdir -p "$cache/tmp"
build="$(mktemp -d "$cache/tmp/extract.XXXXXX")"
trap 'rm -rf "$build"' EXIT
classes="$build/classes"

if [[ ! -f "$jar" ]]; then
  "$repo/tools/vanilla/datagen.sh" "$version"
fi
java="$(cd "$repo" && mise which java)"
javac="$(dirname "$java")/javac"
cp="$jar:$(find "$work/libraries" -name '*.jar' | sort | tr '\n' ':')"

rm -rf "$classes"
mkdir -p "$classes" "$out"
"$javac" -nowarn -d "$classes" -cp "$cp" $(find "$here" -name '*.java' | sort)
run="$build/run"
mkdir -p "$run"
(cd "$run" && "$java" -Xmx1G -cp "$classes:$cp" coagulate.extract.Extract "$out" "$work/generated/data/minecraft")
echo "extracted to $out"