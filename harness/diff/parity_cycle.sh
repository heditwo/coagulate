#!/usr/bin/env bash
# Parse the whole cycle before the build. The worktree can change during a run.
{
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
collector="$run/source/harness/diff/parity_collect.py"
if ! cmp -s harness/diff/parity_collect.py "$collector"; then
    # Keep the launcher's transfer interface outside older pinned archives.
    collector="$run/parity_collect.py"
    cp harness/diff/parity_collect.py "$collector"
fi
(
    cd "$run/source"
    python3 tools/codegen/gen.py --no-datagen
    mkdir -p harness/coagulate/bin
    binary=harness/coagulate/bin/coagulate
    for attempt in 1 2; do
        remaining=$((deadline - $(date +%s)))
        (( remaining > 0 )) || exit 124
        status=0
        timeout "$remaining" blood build coagulate.main -o "$binary" || status=$?
        if (( status == 0 )); then break; fi
        echo "Build attempt $attempt exited with status $status" >&2
        if (( status != 137 || attempt == 2 )); then exit "$status"; fi
        rm -f "$binary"
    done
    sha256sum "$binary"
) >"$run/build.log" 2>&1
tar -C "$run/source" -cf "$run/source.tar" .
checksum=$(sha256sum "$run/source.tar" | cut -d' ' -f1)
# The trace guard requires scratch. x570-run excludes build directories on return.
remote=".cache/coagulate/scratch/harness/parity-cycle/build/$stamp"
printf '%s\n' "hedi@x570:$remote" >"$run/evidence-location"
python3 "$collector" "$run" "$remote" upload "$deadline"
status=0
X570_MIRROR_SUFFIX="cycle-$stamp" x570-run bash -c '
    export MISE_QUIET=1 PYTHONDONTWRITEBYTECODE=1
    set -euo pipefail
    mirror=$(pwd -P)
    suffix="cycle-${1##*/}"
    if [[ -e "$mirror/.git" || -L "$mirror/.git" ||
          ( "$mirror" != "$HOME/Work/worktrees/coagulate/harness-$suffix" &&
            "$mirror" != "$HOME/Work/personal/coagulate-$suffix" ) ]]; then
        echo "Expected an isolated cycle mirror, got $mirror" >&2
        exit 1
    fi
    cd "$HOME"
    # The lab uses only the separately uploaded archive.
    rm -rf -- "$mirror"
    cd "$HOME/$1"
    printf "%s  source.tar\n" "$2" | sha256sum -c -
    mkdir source
    tar -xf source.tar -C source
    cd source
    lock=$(python3 -c "from harness.diff.orchestrate import lock_folder; print(lock_folder())")
    mkdir -p "$lock"
    exec 8>>"$lock/compose-coagulate-harness-edge.lock"
    exec 9>>"$lock/compose-coagulate-harness-spawn.lock"
    for fd in 8 9; do
        remaining=$(($4 - $(date +%s)))
        (( remaining > 0 )) || exit 75
        flock -E 75 -w "$remaining" "$fd"
    done
    (( $(date +%s) < $4 )) || exit 75
    exec python3 -m harness.diff.parity_cycle "$HOME/$1/results" "$3" "$4" >../lab.log 2>&1
' cycle "$remote" "$checksum" "$short" "$deadline" || status=$?
cd "$run/source"
python3 "$collector" "$run" "$remote" "$status" "$deadline"
exec python3 -m harness.diff.parity_publish "$run" "$short"
}
