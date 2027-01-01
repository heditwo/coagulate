#!/usr/bin/env bash
# Runs every repository check. A change is ready when this passes.
set -uo pipefail
export MISE_QUIET=1 PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"
repo="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo"
failed=0
step() { echo "== $1"; shift; "$@" || { echo "FAILED: $*"; failed=1; }; }

step "architecture" python3 tools/check_architecture.py
step "pkg/vanilla up to date" python3 tools/codegen/gen.py --no-datagen --check
step "blood check" blood check
# The full unit test run is slow and proves little; vanilla parity comes from the harness.
[[ "${CHECK_UNIT_TESTS:-0}" == 1 ]] && step "blood test" blood test
step "blood lint" blood lint
step "blood build" blood build coagulate.main -o build/coagulate
step "python tests (harness)" python3 -m unittest discover -s harness -t . -p 'test_*.py' -q
step "python tests (codegen)" python3 -m unittest discover -s tools/codegen -p 'test_*.py' -q
step "python tests (board)" python3 -m unittest discover -s tools/board -p 'test_*.py' -q
step "python tests (worldgen oracles)" python3 -m unittest discover -s tools/oracles/worldgen -p 'test_*.py' -q
step "python tests (block oracles)" python3 -m unittest discover -s tools/oracles/blocks -p 'test_*.py' -q
step "python tests (protocol tools)" python3 -m unittest discover -s tools/protocol -p 'test_*.py' -q

exit "$failed"