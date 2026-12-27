# Research summary

This file combines the 20 research reports in this folder (`01` to `20`). Research date: 2026-12-26.

## Main facts

| Topic | Fact | Report |
|---|---|---|
| Blood | Pre-alpha. Latest release v0.0.24 (2026-12-26). Compiler and `std` source are public. Releases break code often. Pin the toolchain. | 01 |
| Blood IO | No `async`/`await`. The task pool is limited to approx. 254–510 tasks. Thousands of connections need our own `std.sys.Poll` reactor. Use `pkg/http` as the model. | 02 |
| Blood traps | Overflow, bounds and UTF-8 errors stop the full process (exit 101). All decoders must be defensive and fuzzed. | 02 |
| Blood tests | Unit tests, property tests with shrink and replay tokens, `pkg/verify` model checks, `blood bench`, `blood profile --compare`, official GitHub Action. | 03 |
| Blood libraries | Has DEFLATE/zlib, SHA-1, JSON, UUID, X25519, HKDF, HMAC. Has no AES-CFB8 and no RSA. C FFI is possible through a declared `ffi` package. | 02, 04, 14 |
| Target version | Latest release: Minecraft 26.4.1, protocol 779, data version 5141, Java 25. The wiki documents 26.3 (777) only. Verify 26.4 changes against the jar. | 05 |
| Login in 26.4 | RSA is replaced by X25519 + HKDF-SHA256. AES-CFB8 is still the stream cipher. | 05, 14 |
| Server jar | Download through Mojang's version manifest with SHA-1 checks. Not obfuscated since 26.1, but still proprietary. | 07 |
| Legal | Mojang sent 20 DMCA notices on GitHub in Oct 2026. Never commit jars, mappings, decompiled code, generated vanilla data or assets. | 07 |
| Data | The jar data generator gives blocks (37,840 states), 97 registries, packet IDs, commands, approx. 8,800 data pack files. No packet field layouts, hardness, drops or shapes. | 06 |
| Join path | Configuration: feature flags → known packs → 34 registry packets → tags → finish. Then position, center chunk, game event 13, chunk batch, `Player Loaded`. | 19 |
| Official tests | The jar ships no real GameTest suite. Fabric/Paper/NeoForge tests are JVM-bound. Black-box options: `mc-conformance` (mc-go, protocols 775/776), Peel. | 08 |
| Bots | Azalea (git main) is the only high-level bot with 26.4.1 support. mineflayer stops at 26.1 (ViaProxy can bridge). SniffCraft for packet capture. | 09 |
| Differential tests | Compare decoded packets, not bytes. Normalize IDs, keep-alives, teleport IDs. Use closed-loop scripts, not raw replay. `/tick freeze` and `/tick step` help but do not fix all non-determinism. | 10 |
| Prior work | No rewrite has full parity. Minestom is the best architecture model. Pumpkin is the best test model. Pumpkin moved from async to sync for the tick loop. | 11 |
| World format | 26.1 changed the world folder. 26.3 changed palettes. 26.4 has per-block biomes. No public 26.4 region fixture. Do not port DataFixerUpper. | 12 |
| Worldgen | Use a parity ladder (RNG → noise → density → biomes → terrain → features). Vanilla features are not fully deterministic. Blood float semantics are not confirmed. | 13 |
| Tick logic | Tick phase order, scheduled ticks and redstone update order are documented. Tickwright traces are the best regression model. | 16 |
| Performance | Compare on the same hardware, interleaved, pinned cores. Record P99 tick time and external CPU time. | 17 |
| Host | Java 27 only (need 25). Blood v0.0.19 in `~/.blood`, not on `PATH`. Docker, Clang 23, Node, Python, Rust are present. | 18 |
| Commands | Brigadier is MIT and has a test suite. 26.4 rebuilt the argument type registry. Compare raw Commands packets per op level. | 20 |

## Related projects (verified on GitHub)

| Project | What it is | Note |
|---|---|---|
| [magndotcc/sanguinite](https://github.com/magndotcc/sanguinite) | Minecraft 26.4.1 server in Blood. GPL-3.0. Created 2026-12-23. | Same goal as Coagulate. Has a benchmark harness. |
| [nearbycoder/bloodcraft](https://github.com/nearbycoder/bloodcraft) | Block sandbox game in Blood (not Minecraft). MIT. | Not related. This project was renamed from Bloodcraft to Coagulate. |

## Conflicts between reports

- **Target version:** reports 05, 14, 18 and 19 recommend 26.4.1. Report 16 recommends 26.3 (full wiki docs, more test tools).
- **Crypto:** report 04 assumes RSA-1024. Reports 05 and 14 show that 26.4 uses X25519. With 26.4.1 we need only AES-CFB8.

## Decisions

- Name: Coagulate.
- Target: Minecraft 26.4.1, protocol 779.
- Independent implementation. Sanguinite is a reference only.

## Proposed execution plan

```mermaid
flowchart LR
    P0[Phase 0<br/>Environment and harness] --> P1[Phase 1<br/>Codec and status ping]
    P1 --> P2[Phase 2<br/>Offline join, flat world]
    P2 --> P3[Phase 3<br/>Differential harness, Anvil]
    P3 --> P4[Phase 4<br/>Online mode, commands, chat]
    P4 --> P5[Phase 5<br/>Game logic, worldgen, performance]
```

### Phase 0: Environment and harness

- Install Blood v0.0.24 and pin it in `package.blood`. Install Java 25 with mise.
- Jar fetcher with a hash lock file. Store jars and generated data outside Git (`.gitignore`).
- Reference server: `itzg/minecraft-server` (Java 25) on an internal Docker network. Offline mode, flat world, fixed seed, RCON on.
- First probe: Python script for status ping and RCON.

### Phase 1: Codec and status ping

- VarInt, VarLong, strings, framing, compression limits, network NBT.
- Property tests and fuzz tests with the vectors from report 15.
- Status ping and legacy ping. Compare with Java.

### Phase 2: Offline join to a flat world

- Login (offline UUID), configuration phase, registry and tag data generated at build time from the user's jar.
- Spawn in a flat world. End-to-end test with Azalea against Java and Blood.

### Phase 3: Differential harness and world storage

- Decoded packet normalization, known-differences file, harness self-tests.
- Anvil region read/write with the corpora from report 12.

### Phase 4: Online mode, commands and chat

- X25519 + HKDF from `std`. AES-CFB8 through a small FFI package or pure Blood.
- Mock session server (Drasl). Brigadier command tree. Chat signing. RCON.

### Phase 5: Game logic, worldgen and performance

- Tick phases, scheduled ticks, redstone with Tickwright-style traces.
- Worldgen parity ladder.
- Benchmark harness under `tools/bench/`.