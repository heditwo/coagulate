#!/usr/bin/env bash
# Vanilla-against-vanilla check: runs every scenario with vanilla in both lanes (orchestrate --self),
# keeps the newest runs in ~/.cache/coagulate/diff/self/ (SELF_KEEP, default 3), then proves the
# normalisation rules on exactly those runs (prove_rules). Run it on the x570:
#   x570-run harness/diff/self_check.sh
# The exit status is not zero if the run or its comparison fails (vanilla differs from vanilla with all
# rules on, or a lane failed), if the run wrote no report, or if a rule is not proven.
# SELF_CHECK_ORCHESTRATE and SELF_CHECK_PROVE replace the two commands (for the harness tests).
set -uo pipefail
export MISE_QUIET=1
here="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$(dirname "$(dirname "$here")")${PYTHONPATH:+:$PYTHONPATH}"
self_dir="${COAGULATE_CACHE:-$HOME/.cache/coagulate}/diff/self"
run="$self_dir/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$self_dir"
read -r -a orchestrate <<< "${SELF_CHECK_ORCHESTRATE:-python3 -m harness.diff.orchestrate}"
read -r -a prove <<< "${SELF_CHECK_PROVE:-python3 -m harness.diff.prove_rules}"

status=0
"${orchestrate[@]}" --self --out "$run" "$@" || status=$?
if [[ ! -f "$run/report.json" ]]; then
  echo "self_check: the run wrote no report ($run/report.json)" >&2
  status=1
fi
# Keep the newest runs only: old runs may come from older scenario files.
mapfile -t runs < <(ls -1dt "$self_dir"/*/ 2>/dev/null | sed 's:/$::')
keep="${SELF_KEEP:-3}"
for old in "${runs[@]:$keep}"; do rm -rf "$old"; done
proof=0
"${prove[@]}" --json "$run/prove.json" "${runs[@]:0:$keep}" || proof=$?
(( status == 0 )) && status=$proof
exit "$status"
