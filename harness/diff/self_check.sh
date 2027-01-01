#!/usr/bin/env bash
# Vanilla-against-vanilla check: runs every scenario with vanilla in both lanes (orchestrate --self),
# proves the normalisation rules on the newest reported runs (SELF_KEEP, default 3).
# Only a successful proof retires older reported runs. Run it on the x570:
#   x570-run harness/diff/self_check.sh
# Exit status 3: another self check or another run on the same Compose project is active (nothing done).
# The exit status is not zero if the run or its comparison fails (vanilla differs from vanilla with all
# rules on, or a lane failed), if the run wrote no report, or if a rule is not proven.
# SELF_CHECK_ORCHESTRATE and SELF_CHECK_PROVE replace the two commands (for the harness tests).
set -uo pipefail
export MISE_QUIET=1
here="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$(dirname "$(dirname "$here")")${PYTHONPATH:+:$PYTHONPATH}"
# Under scratch/, which x570-run does not sync (see harness.diff.plan.runs_folder).
self_dir="${COAGULATE_RUNS:-${COAGULATE_CACHE:-$HOME/.cache/coagulate}/scratch/harness/runs}/self"
keep="${SELF_KEEP:-3}"
# Three digits at most, so that Bash arithmetic cannot wrap.
if ! [[ "$keep" =~ ^[1-9][0-9]{0,2}$ ]]; then
  echo "self_check: SELF_KEEP must be an integer from 1 to 999 (got '$keep')" >&2
  exit 2
fi
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
run="$self_dir/$stamp"
mkdir -p "$self_dir"
# One self check at a time per runs folder: retention and proof must not run while another self check
# writes or reads its run. (orchestrate also locks the Compose project.)
exec 9>>"$self_dir/.self_check.lock"
if ! flock -n 9; then
  echo "self_check: another self check uses $self_dir" >&2
  exit 3
fi
read -r -a orchestrate <<< "${SELF_CHECK_ORCHESTRATE:-python3 -m harness.diff.orchestrate}"
read -r -a prove <<< "${SELF_CHECK_PROVE:-python3 -m harness.diff.prove_rules}"

if [[ -e "$run" ]]; then
  # A folder from another run (for example one started in the same second) is never reused or proved.
  echo "self_check: $run exists already" >&2
  exit 2
fi

status=0
"${orchestrate[@]}" --self --out "$run" "$@" || status=$?
if (( status == 3 )); then
  echo "self_check: the Compose project is in use by another run; nothing was done" >&2
  exit 3
fi
if [[ ! -f "$run/report.json" ]]; then
  # Nothing to prove and nothing may be pruned: the earlier captures stay as they are.
  echo "self_check: the run wrote no report ($run/report.json)" >&2
  exit 1
fi
# Keep the newest runs only: old runs may come from older scenario files. Only run folders that this
# script makes (named by their UTC start time) are kept or removed, and never the current run.
mapfile -t runs < <(cd "$self_dir" && ls -1dt -- */ 2>/dev/null | sed 's:/$::' \
  | grep -E '^[0-9]{8}T[0-9]{6}Z$' | grep -vx "$stamp")
kept=("$run")
expired=()
for name in "${runs[@]}"; do
  # Interrupted captures remain available for diagnosis outside the retention limit.
  [[ -f "$self_dir/$name/report.json" && ! -L "$self_dir/$name" ]] || continue
  if (( ${#kept[@]} < keep )); then
    kept+=("$self_dir/$name")
  else
    expired+=("$self_dir/$name")
  fi
done
proof=0
"${prove[@]}" --json "$run/prove.json" "${kept[@]}" || proof=$?
(( status == 0 )) && status=$proof
if (( status == 0 )); then
  for folder in "${expired[@]}"; do
    [[ -f "$folder/report.json" && ! -L "$folder" ]] || continue
    rm -rf -- "$folder" || exit 1
  done
fi
exit "$status"
