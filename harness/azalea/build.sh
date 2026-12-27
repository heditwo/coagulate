#!/usr/bin/env bash
# Builds azalea-join on the host and copies it to harness/azalea/bin/.
# The target directory is outside the repository.
set -euo pipefail
export MISE_QUIET=1
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$HOME/.cache/coagulate/build/azalea-target}"

# rust-toolchain.toml pins the nightly; rustup must come before the Arch and mise shims.
if [[ -x "$HOME/.cargo/bin/rustup" ]]; then
  export PATH="$HOME/.cargo/bin:$PATH"
fi
command -v rustup >/dev/null || { echo "rustup not found" >&2; exit 1; }

cd "$here"
toolchain="$(sed -n 's/^channel *= *"\(.*\)"/\1/p' rust-toolchain.toml)"
rustup run "$toolchain" rustc --version >/dev/null 2>&1 || rustup toolchain install "$toolchain" --profile minimal
cargo build --release --locked
mkdir -p bin
install -m 0755 "$CARGO_TARGET_DIR/release/azalea-join" bin/azalea-join
echo "built $here/bin/azalea-join" >&2