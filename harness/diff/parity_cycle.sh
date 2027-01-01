#!/usr/bin/env bash
# Parse the whole cycle before the build. The worktree can change during a run.
{
set -euo pipefail
export MISE_QUIET=1 PYTHONDONTWRITEBYTECODE=1
export PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"
cd "$(git rev-parse --show-toplevel)"
repo=$(pwd -P)
kind="${PARITY_KIND:-cycle}"
workers="${COAGULATE_CYCLE_WORKERS:-3}"
[[ "$workers" =~ ^[1-3]$ ]] || { echo "COAGULATE_CYCLE_WORKERS must be 1, 2 or 3" >&2; exit 2; }
case "$kind" in
    cycle|smoke) ;;
    *) echo "PARITY_KIND must be cycle or smoke" >&2; exit 2 ;;
esac
base="$HOME/.cache/coagulate/scratch/harness/parity-$kind"
mkdir -p "$base"
exec 9>"$base/$kind.lock"
flock -n 9 || exit 75
if [[ "$kind" == smoke ]]; then
    deadline=$(($(date +%s) + 3600))
else
    deadline=$(($(date +%s) + 18000))
fi
# The smoke trigger pins the commit that it recorded; main can move in between.
commit=$(git rev-parse --verify "${PARITY_COMMIT:-refs/heads/main}^{commit}")
short=$(git rev-parse --short=8 "$commit")
stamp="$(date -u +%Y%m%dT%H%M%SZ)-$short"
run="$base/$stamp"
mkdir "$run" "$run/source"
# Bash can read the wrapper's final commands hours after it starts.
cp -- "$(type -P x570-run)" "$run/x570-run"
bash -n "$run/x570-run"
git archive "$commit" | tar -xC "$run/source"
# Three lanes of an archived scheduler without the memory check hung the x570 beside a build (2027-01-01).
if ! grep -q PARALLEL_AVAILABLE_KIB "$run/source/harness/diff/parity_cycle.py"; then
    workers=1
fi
if [[ "$kind" == smoke ]]; then
    script="$run/source/harness/diff/parity_cycle.py"
    if ! grep -q COAGULATE_CYCLE_SIZE "$script" || ! grep -q COAGULATE_CYCLE_ALLOCATION "$script"; then
        echo "Archived main has no smoke sample controls (COAGULATE_CYCLE_SIZE, COAGULATE_CYCLE_ALLOCATION); not starting a smoke run" >&2
        exit 75
    fi
fi
# Parallel batch workers finish a cycle in about a third of the time.
if [[ "$kind" == cycle ]] && grep -q COAGULATE_CYCLE_WORKERS "$run/source/harness/diff/parity_cycle.py"; then
    deadline=$(($(date +%s) + 9000))
fi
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
    # The integrator publishes the gated production build of each main; a build waits in the shared queue.
    prebuilt="$HOME/.cache/coagulate/builds/main-$short/coagulate"
    if [[ -f "$prebuilt" && ! -L "$prebuilt" && -x "$prebuilt" ]]; then
        # A gated build that is byte-identical to the build of another main with other code was not rebuilt
        # for this commit (main-494a8be1 was a copy of main-44719e45, #7308); build it here instead.
        digest=$(sha256sum -- "$prebuilt" | cut -d' ' -f1)
        stale=
        for other in "$HOME"/.cache/coagulate/builds/main-*/coagulate; do
            [[ "$other" == "$prebuilt" || -L "${other%/coagulate}" ]] && continue
            [[ "$(sha256sum -- "$other" | cut -d' ' -f1)" == "$digest" ]] || continue
            commit=${other%/coagulate}; commit=${commit##*/main-}
            if ! git -C "$repo" diff --quiet "$commit" "$short" -- pkg server workspace.blood 2>/dev/null; then
                stale=$commit
            fi
        done
        if [[ -n "$stale" ]]; then
            echo "Gated build $prebuilt equals main-$stale with other code; building instead" >&2
        else
            cp -- "$prebuilt" "$binary"
            echo "Using the gated build $prebuilt"
        fi
    fi
    for attempt in 1 2; do
        [[ -s "$binary" ]] && break
        remaining=$((deadline - $(date +%s)))
        (( remaining > 0 )) || exit 124
        status=0
        timeout "$remaining" blood build coagulate.main -o "$binary" || status=$?
        if (( status == 0 )); then break; fi
        echo "Build attempt $attempt exited with status $status" >&2
        if (( status != 137 || attempt == 2 )); then exit "$status"; fi
        rm -f "$binary"
    done
    if [[ -L "$binary" || ! -f "$binary" || ! -s "$binary" || ! -x "$binary" ]]; then
        echo "Expected a nonempty executable file at $binary (no symbolic links)" >&2
        exit 1
    fi
    sha256sum "$binary"
) >"$run/build.log" 2>&1
tar -C "$run/source" -cf "$run/source.tar" .
checksum=$(sha256sum "$run/source.tar" | cut -d' ' -f1)
# The trace guard requires scratch. x570-run excludes build directories on return.
remote=".cache/coagulate/scratch/harness/parity-$kind/build/$stamp"
printf '%s\n' "hedi@x570:$remote" >"$run/evidence-location"
python3 "$collector" "$run" "$remote" upload "$deadline"
status=0
X570_MIRROR_SUFFIX="$kind-$stamp" bash "$run/x570-run" bash -c '
    export MISE_QUIET=1 PYTHONDONTWRITEBYTECODE=1
    set -euo pipefail
    kind="${5:-cycle}"
    mirror=$(pwd -P)
    suffix="$kind-${1##*/}"
    if [[ -e "$mirror/.git" || -L "$mirror/.git" ||
          ( "$mirror" != "$HOME/Work/worktrees/coagulate/harness-$suffix" &&
            "$mirror" != "$HOME/Work/personal/coagulate-$suffix" ) ]]; then
        echo "Expected an isolated $kind mirror, got $mirror" >&2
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
    if [[ "$kind" == smoke ]]; then
        exec 8>>"$lock/compose-coagulate-harness-smoke-edge.lock"
        exec 9>>"$lock/compose-coagulate-harness-smoke-spawn.lock"
    else
        exec 8>>"$lock/compose-coagulate-harness-edge.lock"
        exec 9>>"$lock/compose-coagulate-harness-spawn.lock"
    fi
    for fd in 8 9; do
        remaining=$(($4 - $(date +%s)))
        (( remaining > 0 )) || exit 75
        flock -E 75 -w "$remaining" "$fd"
    done
    (( $(date +%s) < $4 )) || exit 75
    if [[ "$kind" == smoke ]]; then
        export COAGULATE_CYCLE_SIZE=100 COAGULATE_CYCLE_SEED=20261231
        export COAGULATE_CYCLE_ALLOCATION=equal COAGULATE_CYCLE_PROJECT_PREFIX=coagulate-harness-smoke
        export COAGULATE_CYCLE_RUNNABLE_ONLY=1
    fi
    # The launcher'"'"'s worker count; the environment of this host does not reach the x570 (reviewer #7718).
    export COAGULATE_CYCLE_WORKERS="$6"
    exec python3 -m harness.diff.parity_cycle "$HOME/$1/results" "$3" "$4" >../lab.log 2>&1
' cycle "$remote" "$checksum" "$short" "$deadline" "$kind" "$workers" || status=$?
cd "$run/source"
python3 "$collector" "$run" "$remote" "$status" "$deadline"
if [[ "$kind" == smoke ]]; then
    python3 -m harness.diff.parity_publish --smoke "$run" "$short" || exit
    exit 0
fi
python3 -m harness.diff.parity_publish "$run" "$short" || exit
# Leads start from the shared causes; a failed ranking must not withdraw the published report.
causes="$HOME/.cache/coagulate/parity/causes.json"
if ! printf '{"cycle_id":"%s","ranking":null}\n' "$stamp" >"$causes.new" || ! mv -T "$causes.new" "$causes"; then
    echo "Warning: cannot mark ranking unavailable for $stamp; check causes.json cycle_id" >&2
    exit 0
fi
if ssh -o BatchMode=yes -o ConnectTimeout=10 hedi@x570 "cd $remote/source && results=../results && sha=\$(sha256sum \$results/selection.json | cut -d' ' -f1) &&
    last= &&
    for dir in \$results/[0-9][0-9][0-9][0-9]; do
        if [ -f \"\$dir/batch.json\" ]; then last=\${dir##*/}; fi
    done &&
    for file in \$results/[0-9][0-9][0-9][0-9]-error.json; do
        if [ -f \"\$file\" ]; then slot=\${file##*/}; slot=\${slot%-error.json}; if [ -z \"\$last\" ] || [ \"\$((10#\$slot))\" -gt \"\$((10#\$last))\" ]; then last=\$slot; fi; fi
    done &&
    [ -n \"\$last\" ] &&
    timeout 1800 python3 -m harness.suite.cycle_reads \$results \$sha --through \$((10#\$last)) --top 40" \
    >"$causes.tmp" && python3 -c '
import json, sys
from harness.suite.records import read_json
report = read_json(open(sys.argv[1]).read())
if not isinstance(report, dict) or not isinstance(report.get("ranking"), list):
    raise ValueError("Invalid cycle ranking")
if report.get("cycle_id", sys.argv[3]) != sys.argv[3]:
    raise ValueError("Wrong ranking cycle")
report["cycle_id"] = sys.argv[3]
open(sys.argv[2], "w").write(json.dumps(report, indent=1) + "\n")' "$causes.tmp" "$causes.new" "$stamp" \
    && mv -T "$causes.new" "$causes"; then
    :
else
    echo "Warning: shared cause ranking unavailable for $stamp (status $?)" >&2
fi
rm -f "$causes.tmp" "$causes.new" || echo "Warning: ranking cleanup failed for $stamp" >&2
# Never read past this block: the file can change while a cycle runs.
exit 0
}
