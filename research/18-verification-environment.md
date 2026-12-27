# 18. Verification Environment: Java vs Blood Side by Side

Research date: 2026-12-26. Scope: the local and CI environment needed to run a Java Edition reference server and a Coagulate server side by side, drive both with RCON, and compare results deterministically. Research only: no software was installed, no containers were pulled or started, and no repository files were changed except this report. Host observations come from read-only commands. Web facts are from the sources listed under [Resources](#resources); items that still need a smoke test are marked **unverified**.

## Summary

- **Minecraft target:** Latest Java Edition release is **26.4.1** (released 2026-12-17). Its official version JSON requires **Java 25** (`javaVersion.majorVersion = 25`), not Java 21 or 27. Java 21 belongs to older 1.21.x targets; the 26.x line moved to Java 25.
- **Host Java mismatch:** This host has Temurin **27.0.1.1** as the active JDK (plus 26.0.2 and 27.0.0 through mise). It has **no Java 25**. Pin Java 25 for the project with mise (`java = "temurin-25"`), or let the pinned `itzg/minecraft-server:2026.12.1-java25` image supply it inside the reference container.
- **Blood toolchain:** Latest Blood release is **v0.0.24** (published 2026-12-26). Blood is a native compiler and is **not in the mise registry**; use the official installer or release archive with checksum verification. The host already has `~/.blood/toolchains/v0.0.19` as the default and `blood` is not on `PATH`, so the host would currently run the wrong, older compiler.
- **Reference server:** Use a pinned itzg image, not `:latest`. As observed, `itzg/minecraft-server:2026.12.1-java25` has digest `sha256:d71916ce6996a920963e385a9b48fb1888a96ca1c430e9a2290404f094d234c1` and bundles Java 25. Vanilla 26.4.1 server JAR: 64,187,408 bytes, SHA-1 `20079a472e74225dc17f924ae69eb7710b372f58`.
- **Control surfaces:** Use **Server List Ping (SLP)** on TCP 25565 for readiness/version and **RCON** on TCP 25575 for commands. Both exist in the vanilla reference and are small enough to implement early in Coagulate. Do not wait for a full gameplay bot.
- **Bot support lags 26.4.1:** Protocol is **779**, data version **5141** (PrismarineJS data). `mineflayer` and `node-minecraft-protocol` 26.4 support is still in open PRs as of 2026-12-20. Python `mcstatus` 15.0.1 covers status queries; `mcrcon` 0.7.0 is available for RCON. Rust `azalea` 0.17.0+mc26.4 targets 26.4, not confirmed for 26.4.1. A Python stdlib SLP+RCON probe is the lowest-risk first runner.
- **Isolation and determinism:** Run both servers and the probe on a Docker Compose `internal: true` network with no published ports, a generated per-run RCON secret, and an explicit bootstrap profile for the one-time server JAR download. Use `ONLINE_MODE=false`, flat world with fixed seed and explicit generator settings, `SPAWN_PROTECTION=0`, `ENABLE_RCON=TRUE`, `PAUSE_WHEN_EMPTY_SECONDS=0`, and `ENFORCE_SECURE_PROFILE=false`. Freeze time/weather/mob randomness with RCON only for fixture tests, not for broad parity tests.
- **CI:** GitHub-hosted `ubuntu-24.04` (matches Blood's documented Linux test platform; `ubuntu-latest` is currently 26.04), pinned action SHAs, pinned Docker digest, bootstrap-then-internal-network test, normalized diff output as artifact, and `docker compose down -v` in `always()`.

## Key findings

### 1. Java version and installation

| Item | Finding | Source |
| --- | --- | --- |
| Latest release | **26.4.1**, release time 2026-12-17T14:36:40Z; snapshot equals release in the manifest | Mojang version manifest and 26.4.1 version JSON |
| Required JDK | **Java 25**, `javaVersion: { component: "java-runtime-epsilon", majorVersion: 25 }` | 26.4.1 version JSON |
| Official confirmation | Minecraft 26.1 article: the game now requires Java 25, and the bundled runtime is the Microsoft build of OpenJDK 25 | minecraft.net 26.1 article |
| mise install | `mise use java@temurin-25` selects the newest Temurin 25 build; `mise lock` records the exact build. Host's `mise ls-remote java` currently lists up to `temurin-25.0.5.1+2.0.LTS` | mise Java guide; host command |
| Reference container | itzg docs list `java25` and `latest` as Java 25. Pin a dated tag plus digest instead of `latest` | itzg Java versions docs; Docker Hub tags API |
| Alternative target | If Coagulate instead pins to 1.21.x, that line requires Java 21. Do not run a 26.x server on Java 21, and do not assume Java 27 is supported just because it is newer | Secondary compatibility table; official 26.1 change |

Practical mise setup for the repository (not run here):

```toml
# mise.toml
[tools]
java = "temurin-25"
```

Then `mise install` and `mise exec -- java -version`. The project pin overrides the host's global Java 27. The Docker reference server does not need host Java 25 because the `java25` image contains its own JDK. A host-run vanilla JAR or a Java-side test client does need the mise pin.

### 2. Blood compiler installation and pinning

- **Current release:** `v0.0.24`, published 2026-12-26T19:17:25Z, with Linux x86-64, Linux arm64, macOS arm64, and Windows x86-64 assets plus `SHA256SUMS.txt`.
- **Supported path:** Official installer at `tools/install/install.sh`. It installs under `~/.blood`, verifies the archive against `SHA256SUMS.txt` before extracting, and updates the `default` symlink. The README's quick start downloads the installer from `HEAD`; for reproducible CI, pin the installer URL to the `v0.0.24` tag (or record its SHA-256) and pass `--version 0.0.24`. Use `--root` for a non-home install prefix if needed.
- **Not available through mise:** `mise ls-remote blood` returns "blood not found in mise tool registry". Use the installer; optionally add a mise task that wraps it.
- **Build prerequisites (Linux x86-64):** glibc 2.27+, Clang 16+, and an Intel Haswell or AMD Zen CPU or newer. WebAssembly builds additionally need `wasm-ld`. The host satisfies these requirements with Clang 23.1.3, glibc 2.44, AVX2, and `wasm-ld`.
- **Pin the compiler in the repo:** `toolchain: "0.0.24"` (no leading `v`) in `workspace.blood`, or in `package.blood` when there is no workspace. `BLOOD_TOOLCHAIN=0.0.24` overrides the pin. In CI there is no terminal, so a missing compiler does not auto-install unless `BLOOD_TOOLCHAIN_AUTO=1` is set; the safer pattern is to preinstall the exact version before running Blood commands.
- **Moving target:** Blood is early pre-alpha with no backward-compatibility promise before 1.0. Release notes for v0.0.24 show ownership, toolchain, and standard-library changes. Treat the compiler version as a pinned dependency and expect periodic migration work. Blood's crypto/TLS are explicitly unaudited; the verification harness should keep RCON on a private network rather than relying on transport security.

### 3. Test clients and bots

| Client | Version observed | 26.4.1 support | Fit for this harness |
| --- | --- | --- | --- |
| Python stdlib (custom SLP + RCON) | Python 3.15.2 on host; use Python 3.12+ in container | Version-agnostic for SLP handshake/status; Source RCON is stable | **Recommended first runner.** No dependencies to break with protocol updates. |
| `mcstatus` (Python) | 15.0.1 on PyPI | Status query only; verify against 26.4.1 | Good optional readiness/version check; not a gameplay bot. |
| `mcrcon` (Python) | 0.7.0 on PyPI | Source RCON is old and stable; test against vanilla 26.4.1 | Optional, or reuse the container's own RCON probe. |
| `minecraft-protocol` (Node) | 1.68.0 on npm | 26.4 PR #1561 is **open** as of 2026-12-10 | Not reliable for a required CI gate yet. |
| `mineflayer` (Node) | 4.39.1 on npm | 26.4 PR #4261 is **open** as of 2026-12-20 | Optional gameplay bot later; pin a merged release or commit. |
| `azalea` (Rust) | 0.17.0+mc26.4 on crates.io | Targets 26.4; 26.4.1 compatibility **unverified** | Optional; useful if Coagulate needs a typed Rust bot later, but overkill now. |

SLP is enough to assert server version/protocol and readiness without completing a login. RCON with permission level 4 (server console) can run `seed`, `execute if block`, `data get`, `time query`, `setblock`, `fill`, and `gamerule` commands. That covers a large first parity suite without any third-party bot. Add real player login/chat/movement only after a bot library supports protocol 779, or implement a minimal login client as its own validated test asset.

### 4. Reference server image

- **Image:** `itzg/minecraft-server:2026.12.1-java25@sha256:d71916ce6996a920963e385a9b48fb1888a96ca1c430e9a2290404f094d234c1`. Tag and digest were read from the Docker Hub tags API on 2026-12-26. The floating `latest` tag currently points to a different Java 25 digest (updated 2026-12-25), so use the dated tag and digest.
- **Server version:** Set `VERSION=26.4.1` and `TYPE=VANILLA`. Avoid `LATEST` because it changes without a Coagulate commit.
- **Healthcheck:** The image contains `mc-monitor` and `mc-health`. Override Compose timing with `test: mc-health`, `start_period: 60s`, `interval: 5s`, `retries: 20`. The runner should also perform its own SLP and RCON polling because the Blood container needs equivalent checks.
- **Bootstrap without runtime egress:** itzg documents `SETUP_ONLY=true` (setup server files and stop before launching). Run a one-shot `java-seed` service on an egress-enabled bootstrap network with `SETUP_ONLY=true`, `VERSION=26.4.1`, and the shared `java-data` volume. Then run `java-ref` from the same volume on the internal test network with `pull_policy: never`. **Unverified:** confirm that a 26.4.1 runtime container does not attempt any download when restarted offline. If it does, switch to `TYPE=CUSTOM` and mount a pre-downloaded JAR verified against the Mojang SHA-1.
- **Java 25 image variant:** itzg docs list `java25` as Ubuntu + Hotspot Java 25, which matches the Minecraft 26.x requirement. No host Java is involved.

### 5. RCON and deterministic configuration

**RCON facts (Minecraft Wiki; Source RCON protocol):**

- Minecraft RCON is a TCP implementation of the Source RCON protocol. Packet integers are little-endian, unlike the main Minecraft protocol. Packet fields are length, request ID, type, payload (null-terminated). Types used: `3` login/auth, `2` command, `0` response. Successful responses echo the request ID; an authentication failure returns ID `-1`.
- Default port is **25575**; enable with `enable-rcon=true` and a non-empty `rcon.password`. `broadcast-rcon-to-ops=false` keeps command output out of operator chat.
- RCON is **unencrypted** and dangerous to expose to the internet. In this design it is reachable only on the internal Docker network. Do not publish 25575 to `0.0.0.0`.
- Vanilla 26.x also has an optional management server (`management-server-enabled=false` by default, localhost/port 0 defaults, secret/TLS settings). It is not needed for the first harness; RCON and SLP are the compatibility targets.
- **Unverified:** exact 26.4.1 auth response packet ordering (some Source RCON servers send an extra empty response packet); validate the probe against the vanilla oracle and record its captured exchange.

**Baseline settings.** itzg accepts the environment variable in the middle column and writes the corresponding `server.properties` key. For Coagulate, implement the key shown in the left column so it can read a Java-compatible properties file.

| `server.properties` key | Proposed value | itzg environment | Why |
| --- | --- | --- | --- |
| `online-mode` | `false` | `ONLINE_MODE=FALSE` | No Microsoft authentication on the private test network. |
| `enforce-secure-profile` | `false` | `ENFORCE_SECURE_PROFILE=FALSE` | Avoid secure-profile/chat-signing requirements for offline test clients. |
| `level-type` | `minecraft:flat` | `LEVEL_TYPE=FLAT` | Removes terrain variation from baseline scenarios. |
| `generator-settings` | Explicit layers JSON (below) | `GENERATOR_SETTINGS=...` | Fixes layer blocks and biome instead of relying on defaults. |
| `level-seed` | Fixed 64-bit value, e.g. `123456789` | `SEED="123456789"` | Prevents random seed selection. |
| `generate-structures` | `false` | `GENERATE_STRUCTURES=FALSE` | Removes structure placement randomness for baseline tests. |
| `spawn-protection` | `0` | `SPAWN_PROTECTION=0` | No protected spawn radius. |
| `enable-rcon` | `true` | `ENABLE_RCON=TRUE` | Required control channel. itzg enables it by default, but set it explicitly. |
| `rcon.port` | `25575` | `RCON_PORT=25575` | Keep default and do not override `rcon.port` directly in itzg. |
| `rcon.password` | Generated per-run secret | `RCON_PASSWORD_FILE=/run/secrets/rcon_password` | Avoid passwords in files or logs; Docker secret mount. |
| `broadcast-rcon-to-ops` | `false` | `BROADCAST_RCON_TO_OPS=FALSE` | Reduces log noise and leaked command output. |
| `pause-when-empty-seconds` | `0` | `PAUSE_WHEN_EMPTY_SECONDS=0` | Vanilla default is 60; otherwise an empty server pauses ticks during RCON-only tests. |
| `difficulty` | `peaceful` | `DIFFICULTY=peaceful` | No hostile-mob randomness in baseline. |
| `spawn-monsters` / `spawn-animals` / `spawn-npcs` | `false` | `SPAWN_MONSTERS=FALSE`, `SPAWN_ANIMALS=FALSE`, `SPAWN_NPCS=FALSE` | Keep baseline empty of random entities. Enable per scenario as needed. |
| `hardcore` / `pvp` | `false` / `false` | `HARDCORE=FALSE`, `PVP=FALSE` | Simple survival baseline. |
| `view-distance` / `simulation-distance` | `4` / `4` | `VIEW_DISTANCE=4`, `SIMULATION_DISTANCE=4` | Lower memory and tick cost in CI. |
| `enable-status` | `true` | `ENABLE_STATUS=TRUE` | SLP readiness/version probe. |
| `motd` | `coagulate-java-ref-26.4.1` | `MOTD=...` | Distinguishes reference from Blood in logs and SLP output; keep ASCII to avoid formatting-code differences. |
| `max-tick-time` | `-1` or generous value | `MAX_TICK_TIME=-1` | Prevents CI watchdog kills on slow runners; verify itzg passes `-1` through. Optional. |
| `network-compression-threshold` | `-1` only for packet-level tests | `NETWORK_COMPRESSION_THRESHOLD=-1` | Simplifies raw packet inspection; leave default when testing normal client behavior. Optional. |
| `white-list` | `false` | (verify itzg variable) | Test server is private by network, not by whitelist. |
| `enable-query` / `management-server-enabled` | `false` / `false` | defaults | No extra UDP/management listeners. |

Illustrative generator settings (validate against the 26.4.1 oracle before freezing the fixture):

```json
{"layers":[{"block":"minecraft:bedrock","height":1},{"block":"minecraft:stone","height":2},{"block":"minecraft:dirt","height":1},{"block":"minecraft:grass_block","height":1}],"biome":"minecraft:plains"}
```

Raw `server.properties` equivalents for Coagulate's parser should follow Java properties escaping (for example `level-type=minecraft\:flat` as written by vanilla) and must never contain the RCON password in a committed file. A generated test file should read the secret from the environment or a mounted secret and keep permissions restricted.

**Runtime fixture steps via RCON (after readiness):**

1. Authenticate with the per-run secret. Query `seed` and compare the oracle's response format.
2. For scenarios that need a frozen world: `gamerule doDaylightCycle false`, `time set 0`, `weather clear`, `gamerule doWeatherCycle false`, `gamerule doMobSpawning false`, and optionally `gamerule randomTickSpeed 0`, `gamerule doFireTick false`, `gamerule doPatrolSpawning false`, `gamerule doTraderSpawning false`. Do **not** freeze random ticks in scenarios that test growth, fire, or other random-tick behavior.
3. Build deterministic fixtures with RCON commands such as `fill`, `setblock`, and `forceload add` at fixed coordinates. Do not assume a surface Y from prose; read the first block positions from the vanilla oracle and record them in the fixture.
4. Observe state with RCON queries (`execute if block ...`, `data get block ...`, `time query gametime`, scoreboard/entity queries) rather than comparing raw region files. If disk persistence is under test, use `save-off` during the scenario, `save-all flush` before snapshotting, and `save-on` when finished. Raw region files contain compression, timestamps, and ordering differences and are not byte-comparable.
5. Normalize every observed string: strip Minecraft formatting codes, collapse whitespace, normalize coordinates/quoting, and record known variable fields separately. Golden outputs must be generated by the pinned Java oracle, not hand-written.
6. Stop with RCON `stop` or `docker compose stop`; allow the container's stop grace period to elapse and still assert graceful exit and logs. RCON `stop` may close the socket without a normal response.

### 6. Network isolation and secrets

- Put `java-ref`, `blood-server`, and `runner` on a named network with `internal: true`. Containers can resolve each other by service name and talk on 25565/25575, but have no default route to the internet.
- Use a separate `bootstrap` network with egress only for `java-seed` (image pull happens on the Docker daemon outside container networking) and for building images during the CI setup phase. Runtime services use `pull_policy: never` and `restart: "no"`.
- Do not publish 25565 or 25575 in the base Compose file. For local Minecraft-client testing, a separate override may bind `127.0.0.1:25565:25565` and `127.0.0.1:25575:25575` only; never bind `0.0.0.0` and never publish RCON on a shared network. RCON has no TLS.
- Create the RCON password per run with a cryptographic random generator and write it without a trailing newline (or make both sides agree on trimming). Mount it as a Compose secret at `/run/secrets/rcon_password` and point itzg at `RCON_PASSWORD_FILE`; pass the same secret path to Coagulate and the runner. Do not commit it, print it in CI, or leave it in artifacts.
- Start with Docker's default capabilities; optional hardening such as `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, read-only root filesystems, and CPU/memory limits should be added only after verifying itzg's startup and volume permissions. Memory limits around 1–2 GiB for the Java reference and a similar ceiling for Coagulate are reasonable for flat-world tests.
- Use a fresh Compose project name per CI run (`-p coagulate-${{ github.run_id }}`) to avoid network/volume collisions, and always tear down with `down -v`.

### 7. CI runner and actions

- GitHub's runner-images README currently lists `ubuntu-latest` / `ubuntu-26.04` and `ubuntu-24.04`. Pin **`ubuntu-24.04`** for now: Blood's target docs say Linux x86-64 is tested in CI on Ubuntu 24.04, and Ubuntu 24.04 is a stable runner image. Revisit 26.04 after Coagulate's container build is validated there.
- GitHub-hosted Ubuntu runners include Docker and the Compose plugin; confirm the preinstalled Compose version supports profiles, secrets, `pull_policy`, and `--wait` on the first CI run. If not, install the Compose plugin in a dedicated step.
- Action versions observed in release feeds on 2026-12-26 (pin full commit SHAs in the workflow): `actions/checkout` v7.0.1, `jdx/mise-action` v5.7.1, `actions/setup-python` v7.1.0, `actions/setup-node` v7.2.0, `actions/upload-artifact` v7.0.2. A container-based runner does not need `setup-python`; use `setup-node` only for Node bots.
- Separate fast unit checks from the differential harness. Do not make unmerged bot libraries a required check. Add an optional scheduled "drift" job that reports new Minecraft releases, itzg tags, and Blood versions without changing the pins automatically.

## Current host state

Observed with read-only commands on 2026-12-26 (Omarchy Linux, x86_64):

| Component | State | Relevance |
| --- | --- | --- |
| OS / kernel | Linux 7.2.15-4-omarchy x86_64 | Docker and native builds supported |
| CPU / memory / disk | AVX2 + SSE4.2 flags; 15 GiB RAM (about 7.4 GiB available); 147 GiB free on `/home` | Enough for two small server containers plus image layers |
| Active Java | OpenJDK **27.0.1.1+4** (Temurin); `javac 27.0.1.1`; `JAVA_HOME=~/.local/share/mise/installs/java/27.0.1.1+4` | **Not the required Java 25** for Minecraft 26.4.1 |
| mise-managed Java | `26.0.2`, `27.0.0`, `27.0.1.1+4`; no 25.x installed | Run `mise use java@temurin-25` in the repo |
| Java 25 availability | `mise ls-remote java` lists Temurin 25 builds through `25.0.5.1+2.0.LTS` | Installable through mise |
| mise | 2026.11.14 linux-x64; Java, Node, Python, Rust and many tools installed | Blood is absent from the mise registry |
| Blood | `~/.blood/toolchains/v0.0.19` is the `default` symlink and its binary reports `0.0.19`; `blood` is **not on `PATH`** | Stale toolchain; install v0.0.24 and add `~/.blood/bin` to `PATH` |
| Blood build prerequisites | clang 23.1.3, glibc 2.44, AVX2, `wasm-ld` present | Meets README requirements (Clang 16+, glibc 2.27+, Haswell/Zen or newer) |
| Docker | Docker 29.9.2, Compose 5.6.1; daemon reachable | Ready for the harness; no Minecraft/Blood images pulled yet |
| Ports | Nothing listening on 25565 or 25575 | No local conflict |
| Test-client runtimes | Node 26.15.1 / npm 11.21.3; Python 3.15.2; Rust 1.99.1 / Cargo 1.99.1; git 2.56.0 | Available for host-side tools; container runner recommended for CI parity |
| RCON clients | No `rcon-cli`, `mcrcon`, or `mcstatus` binary/module installed | Bring the probe in the runner container or pin packages |

**Gaps to close before verification can run:** install and pin Temurin 25 for host work; install Blood v0.0.24 and fix `PATH`; pull the pinned itzg image digest; build the Blood server image; add the Python runner and Compose lab; generate the RCON secret and validate the offline restart behavior.

## Resources

Primary sources and references consulted:

- [Mojang version manifest](https://piston-meta.mojang.com/mc/game/version_manifest_v2.json) — current latest release and snapshot IDs.
- [Minecraft 26.4.1 version JSON](https://piston-meta.mojang.com/v1/packages/2e78ccd27d8b41f8450ba452a9d47689ee544578/26.4.1.json) — Java 25 requirement, server JAR URL, SHA-1, and size.
- [Minecraft Java Edition 26.1 article](https://www.minecraft.net/en-us/article/minecraft-java-edition-26-1) — official statement that Java 25 is required since 26.1.
- [Minecraft Wiki: Server.properties](https://minecraft.wiki/w/Server.properties) — current property list and defaults, including pause, RCON, secure-profile, and management-server keys.
- [Minecraft Wiki: RCON](https://minecraft.wiki/w/RCON) — Minecraft RCON package format, default port, and security warning.
- [Minecraft Wiki: Server List Ping](https://minecraft.wiki/w/Java_Edition_protocol/Server_List_Ping) — SLP handshake and status exchange.
- [Valve Developer Wiki: Source RCON Protocol](https://developer.valvesoftware.com/wiki/Source_RCON_Protocol) — base protocol definition.
- [itzg Docker Minecraft Server intro](https://docker-minecraft-server.readthedocs.io/en/latest/) — Compose quick start and EULA requirement.
- [itzg server properties](https://docker-minecraft-server.readthedocs.io/en/latest/configuration/server-properties/) — environment-variable mapping, RCON, seed, flat generator settings.
- [itzg healthcheck](https://docker-minecraft-server.readthedocs.io/en/latest/misc/healthcheck/) — built-in `mc-monitor`/`mc-health` behavior.
- [itzg sending commands](https://docker-minecraft-server.readthedocs.io/en/latest/sending-commands/commands/) — `rcon-cli` inside the container.
- [itzg misc options](https://docker-minecraft-server.readthedocs.io/en/latest/configuration/misc-options/) — `SETUP_ONLY`, custom server JAR, shutdown options.
- [itzg Java versions](https://docker-minecraft-server.readthedocs.io/en/latest/versions/java/) — image tags and Java 25 variants.
- [Docker Hub itzg/minecraft-server tags API](https://hub.docker.com/v2/repositories/itzg/minecraft-server/tags?page_size=30&ordering=last_updated) — observed dated tags and digests.
- [Blood README](https://github.com/anomalyco/blood) — install steps, platform requirements, pre-alpha warnings.
- [Blood website](https://blood-lang.org/) — quick-start commands and project positioning.
- [Blood releases](https://github.com/anomalyco/blood/releases) — v0.0.24 assets and release notes.
- [Blood installer](https://github.com/anomalyco/blood/blob/HEAD/tools/install/install.sh) — checksum-verified install behavior and options.
- [Blood package and toolchain guide](https://github.com/anomalyco/blood/blob/HEAD/docs/guide/packages.md) — workspace layout, `toolchain` pin, CI download environment variables.
- [mise Java guide](https://mise.jdx.dev/lang/java.html) — `mise use java@temurin-25`, lockfile behavior.
- [actions/runner-images README](https://github.com/actions/runner-images) — available Ubuntu runner labels.
- [PrismarineJS protocol versions](https://github.com/PrismarineJS/minecraft-data/blob/master/data/pc/common/protocolVersions.json) — 26.4.1 is protocol 779, data version 5141.
- [mineflayer PR #4261](https://github.com/PrismarineJS/mineflayer/pull/4261) and [node-minecraft-protocol PR #1561](https://github.com/PrismarineJS/node-minecraft-protocol/pull/1561) — open 26.4 bot support at research time.
- [mcstatus on PyPI](https://pypi.org/project/mcstatus/), [mcrcon on PyPI](https://pypi.org/project/mcrcon/), [azalea on crates.io](https://crates.io/crates/azalea) — observed client versions.

## Open questions

1. **Offline runtime restart:** Does `itzg/minecraft-server:2026.12.1-java25` with `VERSION=26.4.1` start fully after `SETUP_ONLY` seeding while attached only to an `internal: true` network? If it attempts version checks or downloads, switch to a SHA-1-verified `TYPE=CUSTOM` JAR.
2. **Healthcheck for Blood:** Will Coagulate expose SLP early enough to use an SLP-based Compose healthcheck? If not, `--wait` must be replaced by explicit polling in the runner; RCON-only healthchecks can report ready before SLP is available.
3. **RCON details:** What exact auth response sequence and command response framing does vanilla 26.4.1 produce (including multi-packet responses and `stop`)? Capture a reference transcript before freezing Coagulate's implementation.
4. **Generator settings:** Does the proposed flat `generator-settings` JSON parse unchanged on 26.4.1, and what are the exact surface Y coordinates? Verify with the oracle and then freeze fixture coordinates.
5. **Pause behavior:** Confirm that `pause-when-empty-seconds=0` prevents tick suspension on an empty 26.4.1 server; otherwise RCON-only scenarios will stall after the default 60 seconds.
6. **Bot login on 26.4.1:** Will offline mode with `enforce-secure-profile=false` allow a merged 26.4 bot library to log in and chat on 26.4.1? Decide whether to wait for protocol 779 support or temporarily pin an additional compatibility reference at 26.4 (protocol 778) for gameplay-bot tests only.
7. **Blood v0.0.24 reproducibility:** Verify the toolchain pin syntax and installer behavior at tag `v0.0.24`, and whether CI should run with `BLOOD_TOOLCHAIN_AUTO=1` or always preinstall. Avoid relying on unverified build flags; use commands shown in the v0.0.24 docs.
8. **Runner image drift:** Confirm Ubuntu 24.04 runner availability and its preinstalled Docker Compose version over time; keep a fallback setup step for the Compose plugin.
9. **Secret handling:** Decide whether Coagulate reads `RCON_PASSWORD_FILE` natively (recommended, matching itzg) or only an environment variable. Do not store the secret in `server.properties` in the repository.
10. **Scope of parity:** Decide which comparisons are in scope for this environment: RCON command-output parity and SLP metadata first, then world/block state via queries, and only later region-file/NBT or full client-protocol parity. Raw region-file byte equality should not be a goal.

## Recommendations for Coagulate

1. **Freeze the target triple:** Minecraft Java **26.4.1**, protocol **779**, data version **5141**, Java **25**, and Blood **0.0.24**. Record these pins in one repository file and use the same values in local docs, Compose, and CI.
2. **Fix local toolchains:** Add a project `mise.toml` with `java = "temurin-25"` and commit `mise.lock`. Install Blood v0.0.24 with the checksum-verifying installer, pin `toolchain: "0.0.24"` in `workspace.blood`, add `~/.blood/bin` to `PATH`, and verify `blood --version` before any build. Record that the existing v0.0.19 default is stale.
3. **Make SLP and RCON the first server surfaces:** Implement enough of both to let the harness start and interrogate Coagulate. Keep SLP simple (status JSON with version/protocol, players, description) and implement Source RCON over TCP with secret-from-file support. This unlocks differential testing long before a full client protocol exists.
4. **Use a two-service Compose lab with a private network:** `java-ref` is the pinned itzg image; `blood-server` is built from the Coagulate server image; `runner` is a dependency-light probe container. Attach all three only to `lab` with `internal: true`, and use a separate `bootstrap` profile/network only to seed the Java server JAR. Never publish RCON.
5. **Use a Python stdlib SLP/RCON probe first:** Keep `harness/runner` dependency-light so protocol 779 does not block it. Pinned `mcstatus` can be added for extra status checks. Add Node `mineflayer`/`minecraft-protocol` or Rust `azalea` bots behind an optional CI job only after 26.4.1 support is merged and validated.
6. **Drive determinism from one fixture source:** Define baseline properties once, render both itzg environment variables and Coagulate config from it, and keep secrets out of that source. Start with fixed flat world, fixed seed, no structures/entities, spawn protection off, pause disabled, RCON on. Use RCON gamerules and explicit block fixtures for scenarios that need extra freezing; keep separate scenarios for normal random ticks, mobs, and weather so parity coverage is not accidentally weakened.
7. **Compare normalized observations generated from the oracle:** Store scenario definitions and expected results derived from the pinned Java run. Compare SLP fields, RCON command outputs, query results, logs, and eventually normalized NBT. Strip volatile fields and never compare raw region files.
8. **Build the Blood server image on Ubuntu 24.04:** Match the documented Linux test platform. Install Clang 16+ and Blood v0.0.24 in a builder stage, compile the server, and run on a compatible glibc runtime stage. Pin the base image and add an SLP healthcheck. Do not put Java in the Coagulate runtime image.
9. **Adopt the repository layout and CI flow below:** Keep harness files separate from server source; pin all actions by SHA and Docker images by digest; bootstrap artifacts before entering the isolated network; collect logs and normalized traces on failure; always tear down with `down -v`.
10. **Treat version bumps as reviewed changes:** Update Minecraft, itzg, and Blood pins through explicit PRs. Run the differential suite against both the old and new pin when practical, and keep a non-blocking scheduled job that only reports upstream releases.

### Proposed verification architecture

```mermaid
flowchart TB
  CI["CI job / developer shell"]
  subgraph Compose["Docker Compose project (fresh name per run)"]
    subgraph Boot["bootstrap profile (egress allowed)"]
      Seed["java-seed<br/>itzg image + SETUP_ONLY=true"]
    end
    subgraph Lab["network lab (internal: true, no egress)"]
      Java["java-ref<br/>MC 26.4.1 / Java 25<br/>SLP 25565 + RCON 25575"]
      Blood["blood-server<br/>Blood 0.0.24 native<br/>SLP 25565 + RCON 25575"]
      Probe["runner<br/>Python stdlib SLP + RCON probes"]
    end
    Vol[("java-data volume")]
    Sec["secret: rcon_password"]
  end
  Art["CI artifacts: logs, traces, normalized diffs"]

  CI -->|"bootstrap: seed server JAR"| Seed
  Seed -->|"populates /data once"| Vol
  Vol --> Java
  CI -->|"pull + up -d --build"| Java
  CI --> Blood
  CI -->|"run --rm runner"| Probe
  Probe -->|"SLP + RCON"| Java
  Probe -->|"SLP + RCON"| Blood
  Sec -.-> Java
  Sec -.-> Blood
  Sec -.-> Probe
  Probe -->|"normalized observations"| Art
  CI -.->|"collect on failure"| Art
```

### Proposed repository layout

```text
coagulate/
├── mise.toml                       # java = "temurin-25"; Node/Python only if used on host
├── mise.lock
├── workspace.blood                 # members + toolchain: "0.0.24"
├── server/                         # Blood server package
│   ├── package.blood               # entry, deps, capabilities
│   └── ...                         # SLP, RCON, server loop, world, commands
├── tests/                          # Blood unit/integration tests
├── harness/
│   ├── compose.yaml                # java-ref, blood-server, runner, java-seed, lab network
│   ├── compose.dev.yaml            # optional loopback-only port override
│   ├── blood/
│   │   └── Dockerfile              # Ubuntu 24.04 build + runtime, no Java
│   ├── runner/
│   │   ├── Dockerfile              # Python container; probe listens on lab network
│   │   ├── pyproject.toml          # stdlib only at first; pin optional deps
│   │   └── suite/                  # SLP/RCON client, fixtures, scenario runner
│   ├── fixtures/
│   │   ├── baseline.toml           # single source for properties and env mapping
│   │   └── scenarios/              # commands and normalizers
│   └── expected/
│       └── java-26.4.1/            # oracle-generated golden observations
├── scripts/
│   ├── install-blood.sh            # pinned installer version + checksum verification
│   ├── render-config.py            # baseline fixture -> itzg env / blood properties
│   └── run-differential.sh         # local wrapper around compose workflow
├── .github/
│   └── workflows/
│       └── ci.yml                  # unit job + differential job + artifact upload
└── research/
    └── 18-verification-environment.md
```

Generated secrets, world data, logs, and downloaded server JARs belong in ignored paths or named volumes, never in Git. A Compose service should mount only the fixture config it needs; the runner should read fixtures and the RCON secret read-only.

### Compose shape (illustrative)

```yaml
services:
  java-seed:
    profiles: ["bootstrap"]
    image: itzg/minecraft-server:2026.12.1-java25@sha256:d71916ce6996a920963e385a9b48fb1888a96ca1c430e9a2290404f094d234c1
    environment:
      EULA: "TRUE"
      TYPE: "VANILLA"
      VERSION: "26.4.1"
      SETUP_ONLY: "true"
    volumes:
      - java-data:/data
    networks: [bootstrap]

  java-ref:
    image: itzg/minecraft-server:2026.12.1-java25@sha256:d71916ce6996a920963e385a9b48fb1888a96ca1c430e9a2290404f094d234c1
    pull_policy: never
    environment:
      EULA: "TRUE"
      TYPE: "VANILLA"
      VERSION: "26.4.1"
      ONLINE_MODE: "FALSE"
      ENFORCE_SECURE_PROFILE: "FALSE"
      LEVEL_TYPE: "FLAT"
      SEED: "123456789"
      SPAWN_PROTECTION: "0"
      ENABLE_RCON: "TRUE"
      RCON_PORT: "25575"
      RCON_PASSWORD_FILE: /run/secrets/rcon_password
      BROADCAST_RCON_TO_OPS: "FALSE"
      PAUSE_WHEN_EMPTY_SECONDS: "0"
      ENABLE_STATUS: "TRUE"
      MEMORY: "1G"
    volumes:
      - java-data:/data
    secrets: [rcon_password]
    networks: [lab]
    expose: ["25565", "25575"]
    stop_grace_period: 60s

  blood-server:
    build: ./blood
    pull_policy: never
    secrets: [rcon_password]
    networks: [lab]
    expose: ["25565", "25575"]
    stop_grace_period: 30s

  runner:
    profiles: ["test"]
    build: ./runner
    depends_on: [java-ref, blood-server]
    secrets: [rcon_password]
    networks: [lab]

networks:
  lab:
    internal: true
  bootstrap: {}

volumes:
  java-data:

secrets:
  rcon_password:
    file: ../.secrets/rcon_password
```

The generator settings, spawn/entity flags, and healthcheck details from the tables above are omitted from this short sketch for readability; put them in the committed Compose file or render them from the fixture. For local interactive use, create the secret file outside Git, run the bootstrap service once, then bring up the isolated lab.

### CI workflow outline

```yaml
name: ci
on: [push, pull_request]
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
jobs:
  unit:
    runs-on: ubuntu-24.04
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@<commit-sha>          # v7.0.1
      - uses: jdx/mise-action@<commit-sha>           # v5.7.1
      - run: ./scripts/install-blood.sh 0.0.24
      - run: echo "$HOME/.blood/bin" >> "$GITHUB_PATH"
      - run: blood --version && blood check && blood test

  differential:
    runs-on: ubuntu-24.04
    timeout-minutes: 25
    env:
      COMPOSE_PROJECT_NAME: coagulate-${{ github.run_id }}
    steps:
      - uses: actions/checkout@<commit-sha>
      - run: ./scripts/prepare-harness-secret.sh
      - run: docker compose --profile bootstrap run --rm java-seed
      - run: docker compose up -d --build --wait java-ref blood-server
      - run: docker compose --profile test run --rm runner
      - if: always()
        run: docker compose logs --no-color > compose.log
      - if: always()
        uses: actions/upload-artifact@<commit-sha>   # v7.0.2
        with:
          name: differential-${{ github.run_id }}
          path: |
            compose.log
            harness/out/
      - if: always()
        run: docker compose down -v --remove-orphans
```

Use commit SHAs for every action. The Blood installer step should verify a pinned installer/archive checksum, and the runner should fail if SLP reports a version or protocol other than 26.4.1/779 on the reference. In the differential job, build the Blood server before isolating the runtime network, or let Compose build it during setup while internet access is still available on the host; runtime containers must not need egress.