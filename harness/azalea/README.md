# azalea-join

`azalea-join` is a strict headless test client. It uses [Azalea](https://github.com/azalea-rs/azalea) to join a server in offline mode, waits until the player spawns, stays for a set time and then disconnects. It writes one JSON object to stdout. Logs go to stderr.

## Versions

- Azalea: git `main`, commit `2eb043fc973200e4bc363c03a0d5c30958bc65b0` (2026-12-21, version `0.18.0+mc26.4.1`, protocol 779). Cargo.toml pins it with `rev`. Cargo.lock is in Git.
- Rust: `nightly-2026-12-20` (rustc 1.103.0-nightly), pinned in `rust-toolchain.toml`. Azalea needs nightly. `build.sh` uses rustup from `~/.cargo/bin`, because the Arch `rustc` is stable and the mise `rustup` shim has no version set.

## Build

```sh
harness/azalea/build.sh
docker build -t coagulate-lab/azalea:local harness/azalea
```

`build.sh` puts the Cargo target directory in `~/.cache/coagulate/build/azalea-target` and copies the release binary to `harness/azalea/bin/azalea-join`. The image uses the same pinned Arch Linux base as `harness/coagulate/Dockerfile`, because the binary links against the host glibc. The image downloads nothing at runtime.

## Usage

```sh
azalea-join --host H --port P --username NAME --stay SECONDS [--timeout SECONDS]
```

`--timeout` is the hard limit for the full run. The default is 60 seconds.

Output example:

```json
{"client":"azalea","ok":true,"spawned":true,"spawn_position":[-6.5,-59.0,-0.5],"dimension":"minecraft:overworld","game_mode":"survival","chunks_received":117,"registries_received":34,"time_to_spawn_ms":267,"disconnect_reason":null,"errors":[]}
```

- `registries_received` is the number of `registry_data` packets in the configuration phase. It is `null` if the client got none.
- `errors` contains connection failures, the timeout, and the WARN and ERROR log events from `azalea*` targets that tell about a read, decode or parse failure. Azalea logs packet decode errors and continues, so the client reads them from the log stream.

The exit code is 0 only if the player spawned, the stay ended without a disconnect, and `errors` is empty. Otherwise the exit code is 1. A bad argument gives exit code 2.