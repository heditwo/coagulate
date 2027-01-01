#!/usr/bin/env bash
# Starts the smoke parity run when local main has a commit not yet run.
# Parse the whole trigger before it runs: the file can change while a smoke run goes on.
{
set -euo pipefail
export MISE_QUIET=1 PYTHONDONTWRITEBYTECODE=1
export PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"
here="$(cd "$(dirname "$0")" && pwd)"
cd "$(git -C "$here" rev-parse --show-toplevel)"
commit=$(git rev-parse --verify 'refs/heads/main^{commit}')
record="$HOME/.cache/coagulate/parity/smoke-commit"
previous=""
if [[ -f "$record" ]]; then
    previous=$(cat "$record")
fi
if [[ "$previous" == "$commit" ]]; then
    exit 0
fi
# grep reads to the end: with -q it can close the pipe early, and pipefail then sees git's SIGPIPE.
# A main without the smoke knobs would only make an archive every ten minutes.
if ! git show "$commit:harness/diff/parity_cycle.py" | grep COAGULATE_CYCLE_ALLOCATION >/dev/null; then
    exit 0
fi
# Before this runner, every Coagulate lane of a smoke run failed its freeze (#6680).
if ! git show "$commit:harness/diff/runner.py" | grep 'No tick sprint in progress' >/dev/null; then
    exit 0
fi
base="$HOME/.cache/coagulate/scratch/harness/parity-smoke"
mkdir -p "$base" "$(dirname "$record")"
# One trigger at a time, held through the run: the record changes only after the run returns.
exec 8>>"$base/trigger.lock"
flock -n 8 || exit 0
status=0
PARITY_COMMIT="$commit" PARITY_KIND=smoke bash harness/diff/parity_cycle.sh || status=$?
(( status == 75 )) && exit 75
# A failed run is tried again on the next timer, at most three times for one commit.
attempts="$record.attempts"
tries=1
if [[ "$(head -1 "$attempts" 2>/dev/null)" == "$commit" ]]; then
    tries=$(( $(sed -n 2p "$attempts") + 1 ))
fi
printf '%s\n%s\n' "$commit" "$tries" > "$attempts"
if (( status == 0 || tries >= 3 )); then
    printf '%s\n' "$commit" > "$record"
fi
exit "$status"
}
