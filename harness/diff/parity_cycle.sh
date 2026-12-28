#!/usr/bin/env bash
set -euo pipefail
export MISE_QUIET=1 PYTHONDONTWRITEBYTECODE=1
export PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"
cd "$(git rev-parse --show-toplevel)"
base="$HOME/.cache/coagulate/scratch/harness/parity-cycle"
mkdir -p "$base"
exec 9>"$base/cycle.lock"
flock -n 9 || exit 75
deadline=$(($(date +%s) + 18000))
commit=$(git rev-parse --verify 'refs/heads/main^{commit}')
short=$(git rev-parse --short=8 "$commit")
stamp="$(date -u +%Y%m%dT%H%M%SZ)-$short"
run="$base/$stamp"
mkdir "$run" "$run/source"
git archive "$commit" | tar -xC "$run/source"
for module in parity_cycle parity_schedule parity_sample parity_publish; do
    cp "harness/diff/$module.py" "$run/source/harness/diff/$module.py"
done
(
    cd "$run/source"
    python3 tools/codegen/gen.py --no-datagen
    mkdir -p harness/coagulate/bin
    blood build coagulate.main -o harness/coagulate/bin/coagulate
    sha256sum harness/coagulate/bin/coagulate
) >"$run/build.log" 2>&1
tar -C "$run/source" -cf "$run/source.tar" .
checksum=$(sha256sum "$run/source.tar" | cut -d' ' -f1)
remote=".cache/coagulate/scratch/harness/parity-cycle/$stamp"
rsync --mkpath -a "$run/source.tar" "hedi@x570:$remote/"
x570-run bash -c '
    export MISE_QUIET=1 PYTHONDONTWRITEBYTECODE=1
    set -euo pipefail
    cd "$HOME/$1"
    printf "%s  source.tar\n" "$2" | sha256sum -c -
    mkdir source
    tar -xf source.tar -C source
    cd source
    lock=$(python3 -c "from harness.diff.orchestrate import lock_folder; print(lock_folder())")
    mkdir -p "$lock"
    flock "$lock/compose-coagulate-harness-edge.lock" flock "$lock/compose-coagulate-harness-spawn.lock" \
        python3 -m harness.diff.parity_cycle "$HOME/$1/results" "$3" "$4" >../lab.log 2>&1
' cycle "$remote" "$checksum" "$short" "$deadline"
rsync -a "hedi@x570:$remote/results/"{latest.json,sample.json} "$run/"
(cd "$run/source"; python3 -m harness.diff.parity_publish "$run" "$short")
