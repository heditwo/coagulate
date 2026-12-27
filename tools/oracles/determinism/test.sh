#!/usr/bin/env bash
set -euo pipefail
export MISE_QUIET=1
here=$(cd "$(dirname "$0")" && pwd)
lab=${1:-"$HOME/.cache/coagulate/codegen-lab"}
cp="$lab/versions/26.4.1/server-26.4.1.jar:$(find "$lab/libraries" -name '*.jar' | sort | paste -sd:)"
scratch="$HOME/.cache/coagulate/scratch/testsuite"
mkdir -p "$scratch"
work=$(mktemp -d "$scratch/test.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
agent=$("$here/build.sh" "$work")
cd "$work"
javac -proc:none -cp "$cp" -d . "$here/SeedTest.java"
for run in 1 2; do
    java -Xmx256m -Xverify:all -javaagent:"$agent" -cp ".:$cp" SeedTest
done
java -Xmx256m -Xverify:all -Xbootclasspath/a:"$agent" -Dcoagulate.traceSeeds=true \
    -javaagent:"$agent"="$work" -cp ".:$cp" SeedTest
awk -F '\t' '
    NR == 2 && $1 == 1 && $6 == "2fd89ddcd351e3dc" && $7 == "SeedTest.main" { first=1 }
    $4 == "createThreadLocalInstance.explicit" && $6 == "000000000000007b" { explicit=1 }
    $4 == "createThreadLocalInstance.shared" { shared=1 }
    $4 == "createThreadLocalInstance.gameplay" && $5 == 1 && $6 == "9e3779b97f4a7c15" { gameplay=1 }
    END { exit !(first && explicit && shared && gameplay) }
' seeds-*.tsv
