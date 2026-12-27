# 11 — Prior Art: Non-Vanilla Minecraft Java Server Implementations

Checked: 26 December 2026. Research only (web sources and GitHub metadata).
Confidence note: status, versions, and latest releases come from the GitHub API and project pages on the check date. Claims from project marketing (for example benchmark or parity claims) are marked as claims, not verified facts.

## Summary

- No from-scratch implementation has reached full vanilla survival parity on a current Minecraft version. Every project either stays incomplete (Pumpkin, Minestom, SteelMC), stays a framework (Valence, ChunkEdge), or freezes on an old version (Cuberite 1.12.2, Glowstone 1.12.2, Feather 1.16.5).
- Only the patch-based servers (CraftBukkit/Spigot/Paper and forks) keep full parity, because they reuse decompiled vanilla code. That path is not available to a Blood rewrite.
- **Minestom is the best architectural model for Coagulate**: a protocol-first library, not a server; latest-version-only; generated registry data; clear world/instance abstractions; and an in-process test client library.
- **Pumpkin is the best reference for a systems-language implementation and its conformance pipeline**: generated data from vanilla reports, worldgen chunk fixtures and hashes, vanilla GameTest datapack support, and a headless client bot in CI.
- The two largest engineering traps seen in prior art are (1) the version treadmill and (2) spreading `async` through the game loop. Pumpkin published a detailed account that `async` in the tick path was its worst early decision.
- Version support is a data problem, not a protocol problem. Minestom, Pumpkin, and Valence all generate code from Mojang data reports; Cuberite and Glowstone fell behind when the block-state format changed in 1.13.
- No shared conformance suite exists. Each project tests in its own way. Vanilla's data-driven GameTest framework (data packs, since 25w03a) and external bots (mineflayer, headless protocol clients) are the most reusable test tools.
- For Coagulate: target one current version (26.4.1), make data generation and differential tests part of the architecture from day one, and use a library/engine boundary like Minestom.

## Key findings

### Landscape at a glance

| Project | Language | Status (26 Dec 2026) | MC target | Model | Main lesson |
|---|---|---|---|---|---|
| **Pumpkin** | Rust | Active, pre-1.0 (latest 0.3.1+26.4.1, 25 Dec 2026; 13.4k stars; 1.0 roadmap open) | 26.4.1 (latest); older clients via separate multiversion plugin; Bedrock WIP | Full server, Cargo workspace, WASM/WIT plugins | Strongest systems-language reference; async tick loop was a costly mistake |
| **Minestom** | Java | Active, current (26.4.1 supported on release day, 17 Dec 2026; 3.3k stars) | 26.4.1 (latest only) | Library/framework, no vanilla gameplay | Best overall architecture: protocol-first library with strong tests |
| **Valence** | Rust | Nearly stalled (targets 1.20.1 / protocol 763; recent commits are CI fixes only; 3.3k stars) | 1.20.1 | Framework on Bevy ECS, Fabric extractor mod | ECS-first framework + version stall = limited adoption |
| **ChunkEdge** | Rust | Active, early (26.3; 37 stars; not a GitHub fork of Valence) | 26.3 | Valence-style Bevy ECS framework | Community continuation of the Valence idea |
| **Feather** | Rust | Inactive (README says so; last push Apr 2024; last release v0.6.0, 2021) | 1.16.5 | ECS (hecs), libcraft crates, Quill WASM plugins | Frozen version; plugin WIT/WASM concept survived elsewhere |
| **Cuberite** | C++ | Maintained slowly (last master commit Dec 2025; 5.5k stars) | 1.8–1.12.2 (1.13/1.14 protocol code partial) | Full server, Lua plugins, own worldgen | Blocked by 1.13 block-state rewrite; multi-version support did not save it |
| **Glowstone** | Java | Effectively dead (last release 2021.8.0; 2026 commits are CI only; 2.0k stars) | 1.12.2 | Full server, Netty, Bukkit API compatible | Maintainer names vanilla data licensing and Mojang rearchitecture as blockers |
| **FerrumC** | Rust | Unmaintained (README; v2 rewrite on hold; 2.5k stars) | 1.21.8 | Server | Same treadmill outcome |
| **SteelMC** | Rust | Active, pre-alpha (v0.17.3+mc26.3, 18 Dec 2026; 1.0k stars) | 26.3 | Server | New entrant; survival incomplete |
| **Horizon** | Rust | Active, whole-game rewrite (client + launcher + server; 16k stars) | 26.4.1 | From-scratch game; uses user's game files; differential harnesses | Currently the most serious parity effort; claims not independently audited |
| **MCHPRS** | Rust | Active (v0.5.3, Nov 2026; 2.4k stars) | 1.20.4 | Creative server for redstone only | Narrow scope succeeds where broad scope stalls |
| **Paper/Spigot** | Java | Active, dominant | Current | Decompiled vanilla + patches + Bukkit API | Parity without rewriting gameplay; not available to Blood |

### Pumpkin (Rust)

- **Architecture**: Cargo workspace with hard crate boundaries: `pumpkin` (server loop), `pumpkin-protocol`, `pumpkin-world` (region I/O, worldgen, lighting), `pumpkin-data` (compile-time registries generated by `tools/pumpkin-codegen` from vanilla jars/reports), `pumpkin-auth`, `pumpkin-nbt`, `pumpkin-plugin-*` (Wasmtime/WIT WASM plugins), `pumpkin-gametest`, `pumpkin-datafix`.
- **Concurrency**: network I/O uses Tokio. CPU work (ticks, entities, worldgen) moved to synchronous code plus Rayon. Their blog post "From Async to Sync" (26 Sep 2026) says `async` in the game loop was "the single worst architectural decision": per-slot `Arc<Mutex<ItemStack>>`, tokio task-per-entity scheduling, trait-object boxing, and compile-time blowup.
- **Testing / conformance**:
  - Unit tests, doc tests, Android emulator test job, and per-package CI selection.
  - **GameTest**: implements Minecraft's built-in test format. Supports both block-based tests (test blocks and saved structures) and Rust function tests. Tests live in a datapack under `assets/tests/datapacks/pumpkin-unit-test`. CI runs `pumpkin --tests` and writes an xUnit report.
  - **Bot harness**: `pumpkin-headless-client-bot` starts a server in-process and connects headless protocol clients (join, chunk spawn, and interaction tests) on every code change.
  - **Worldgen parity fixtures**: saved `.chunk` files and JSON hashes for noise, carvers, surface, biome hashes, stage hashes, and structure starts, plus `parity_fingerprint_test`. The fixtures appear to come from vanilla.
  - Roadmap issue #449 lists protocol fuzzing, removal of `unwrap`, and 1000-player stress tests as done; I did not find a dedicated fuzz target in the repository tree, so treat "protocol fuzzing" as a claim.
- **What went wrong / limits**: async-first design (fixed); still missing redstone, combat, and complete mobs/AI (per README/roadmap, Alpha 1 not yet cut); plugin ABI is still unstable; update cadence is fast (26.4 → 26.4.1 ports within days).
- **Lessons**: strict crate boundaries and generated data scale well; a single tick loop with data-parallel workers is simpler; a vanilla-compatible GameTest and bot harness catches regressions cheaply.

### Minestom (Java)

- **Architecture**: A library, not a runnable server. It implements protocol, networking, chunks, entities, inventories, lighting, and commands without Mojang code. "Instances" replace worlds and are cheap to create and discard. Chunks run on a separate thread pool. No vanilla gameplay: a chest does nothing until user code opens an inventory.
- **Versioning**: latest MC version only (26.4.1 release 17 Dec 2026, same day as the Minecraft hotfix). Older clients require a proxy. Calendar-style versions (`2026.12.17a-26.4.1`) published to Maven Central about every two weeks.
- **Data**: `MinestomDataGenerator` (based on ArticData) extracts vanilla data and publishes `net.minestom:data`; `code-generators/` emits registries and packet code.
- **Testing / conformance**:
  - 411 test files under `src/test` (JUnit 5 integration tests: codecs, collision, inventories, events, lighting, etc.).
  - Published **integration testing library** `net.minestom:testing`: an in-process `Env`, fake `TestConnection` clients, manual tick control (`tickWhile`), event collectors, and snapshot tests for registries.
  - CI (build-main.yml): `./gradlew check`, Javadoc, and GraalVM `nativeTest` with a tracing-agent fallback; publishes snapshot metadata.
- **What went wrong / limits**: no vanilla gameplay by design; API breaks often; small ecosystem; does not suit survival servers (their docs say so directly).
- **Lessons**: the library boundary works. A fake-client test library plus manual ticking gives fast deterministic tests. Generated data plus same-day version support keeps the project relevant with a small team.

### Valence and ChunkEdge (Rust)

- **Valence**: framework built on Bevy ECS. Crates for protocol, NBT, entities, inventories, etc. A Fabric mod (`extractor/`) exports JSON (blocks, items, packets, sounds, attributes) at build time. It targets 1.20.1 (protocol 763) and has no multiple-version plan. Its FAQ says it is not a vanilla replacement.
- **Status**: last substantive feature work was 2023; commits in 2026 are test/CI fixes. The 1.21 update PR (#675) was closed in June 2026 with a note that work moved to ChunkEdge.
- **ChunkEdge** (independent repo, MIT) carries the Valence design forward: Bevy ECS, Fabric extractor, MIT, targets 26.3, active in Dec 2026. Still early.
- **Lessons**: a framework with little gameplay needs someone to build the gameplay, and nobody did. Bevy ECS makes protocol-level extensions easy but does not match vanilla's object-oriented, data-driven game logic. The Fabric extractor is a clean pattern for Coagulate's data pipeline.

### Feather (Rust)

- 2019 project; inactive since roughly 2021 (last release v0.6.0 in 2021; last push April 2024). Targets 1.16.5 only.
- **Architecture**: hecs ECS; events are ECS components; separate `libcraft` crates for reusable Minecraft types; Quill plugin API compiles Rust plugins to WASM with host-call FFI.
- **Conformance**: no automated client conformance found; README warns that worlds written by Feather may not open in vanilla.
- **Lessons**: good crate decomposition and sandboxed plugins; world persistence safety must never be a warning; the project explicitly redirected contributors to Valence, which then also stalled.

### Cuberite (C++)

- **Architecture**: long-lived C++17 codebase. `cWorld`/`cChunkMap` own chunks; separate generator and lighting threads; `cBlockArea` and paletted block areas; per-version `cProtocol_1_8` … `cProtocol_1_14` classes; Lua plugin API; own worldgen ("ComposableGenerator"); Anvil and Cubeset storage.
- **Version support**: 1.8–1.12.2 playable. 1.13+ clients can connect but are "not really playable" (2021 newsletter); source still has partial 1.13/1.14 protocol classes as of 2026, so no progress past 1.12.2 in about eight years.
- **Testing**: CTest unit tests in `tests/` (ByteBuffer, ChunkData, Noise, etc.), Jenkins/AppVeyor/GitHub Actions CI, `CuberitePluginChecker` for Lua plugins, and manual in-game testing. No automated client conformance suite found.
- **Lessons**: supporting 1.8–1.12.2 with five protocol classes was possible; the 1.13 "flattening" (global block-state IDs) broke the model. Multi-version native support is expensive and did not prevent obsolescence.

### Glowstone (Java)

- **Architecture**: from-scratch Java server, Netty network layer, Bukkit API implementation (plugins written for Bukkit/Spigot/Paper can run). Last release 2021.8.0; target 1.12.2.
- **Maintainer statement** (issue #1154, Jan 2026): the last attempt to update to 1.19 was three years earlier; they had "difficulty getting properly licensed sourcing for some Minecraft vanilla data, like sounds"; Mojang keeps re-architecting how data is sourced.
- **Testing**: JUnit tests for commands and item behaviors, fake players in command tests, and a manual test server. No conformance harness found.
- **Lessons**: clean-room parity hit a legal and data-sourcing wall, then stopped. Bukkit compatibility was a real draw but did not offset the missing updates.

### Recent entrants (2025–2026)

- **Horizon** (Rust): full game rewrite (client, launcher, server), LGPLv3, 26.4.1. Uses the user's own Minecraft files; ships no Minecraft files. Claims 326 automated "harnesses" that run the same inputs against Horizon and real Minecraft 26.4.1 and compare results; most code written by AI agents. Strongest modern example of differential testing against vanilla, but claims are not independently audited.
- **SteelMC** (Rust, AGPL-3.0): pre-alpha, targets 26.3, has an implementation tracker and CI test workflow. Survival incomplete.
- **FerrumC** (Rust): 1.21.8, unmaintained; v2 rewrite on hold.
- **MCHPRS** (Rust, MIT): redstone-focused creative server, 1.20.4, active. Shows that a narrow, well-defined target ships.
- **Paper/Folia/Spigot, Fabric/NeoForge, Velocity, ViaVersion/ViaProxy**: the practical mainstream. Paper patches decompiled vanilla code and usually updates within days of a Minecraft release; Folia explores regionized multithreading; ViaVersion/ViaBackwards/ViaProxy translate protocols so a server can be built for one version and still serve older clients.

### How implementations test conformance

| Method | Users | Strength | Weakness |
|---|---|---|---|
| Unit tests per crate/module | All | Fast, local | No cross-system guarantee |
| In-process fake client + manual ticks | Minestom (`net.minestom:testing`) | Deterministic, no sockets | Tests only your own library |
| Headless protocol bot in CI | Pumpkin | Real login/chunk/play packets | Bot must be updated per version |
| Saved worldgen fixtures and hashes from vanilla | Pumpkin | Detects subtle worldgen drift | Only covers generation |
| Vanilla GameTest data packs | Pumpkin; vanilla itself since 25w03a | Reuses Mojang's test assets, block-based and code-based | Only covers mechanics vanilla exposes as tests |
| Differential harness against real vanilla | Horizon (claimed) | Catches behavior differences directly | Needs a licensed vanilla copy and maintenance |
| Data generation from vanilla reports | Pumpkin, Minestom, Valence/ChunkEdge | Registries stay exact per version | No gameplay coverage |
| Fuzzing packet decoders | Pumpkin (claimed) | Crash resistance | No logic coverage |
| Manual testing with real clients | Cuberite, Glowstone, Feather | Finds rendering/UX bugs | Does not scale, regresses easily |

Vanilla now has a data-pack GameTest system and a `net.minecraft.gametest.Main` entry point that runs all available game tests and exits (snapshot 25w03a, Jan 2025). This is the closest thing to a reusable conformance suite.

### Cross-cutting lessons

1. **The version treadmill is the main cause of death.** Cuberite and Glowstone froze at 1.12.2; Feather at 1.16.5; Valence at 1.20.1. All four were overwhelmed by protocol and data churn. The survivors (Minestom, Pumpkin, Paper) automate data extraction and port within days.
2. **Do not make the tick loop async.** Pumpkin's post-mortem is the clearest evidence: CPU-bound simulation inside an I/O event loop causes Arc/Mutex pollution, scheduling overhead, and compile stalls. Keep async at the socket and disk boundary.
3. **ECS-first framing does not fit vanilla gameplay.** Valence and Feather both put entities in generic ECS worlds and then struggled to express vanilla mechanics. Minestom's plain object model and events have broader adoption.
4. **Do not promise vanilla parity in a from-scratch project unless it is the whole plan.** Every from-scratch server says "heavy development"; none is a survival replacement. Horizon is the only project currently claiming broad parity, with a dedicated paid-style effort and differential harnesses.
5. **Plugin compatibility is a moat.** Glowstone tried to keep Bukkit compatibility and still lost users to Paper. A plugin API for Coagulate has value only with an ecosystem; a sandboxed WASM/WIT design (Pumpkin, Feather/Quill) is the cleanest option for a new language.
6. **World and data licensing matters.** Glowstone's maintainer cites properly licensed vanilla data as a blocker. Pumpkin ships `assets/NOTICE.md` for third-party data. Horizon ships no Minecraft files and builds from the user's copy. Coagulate needs an explicit policy for generated data, assets, and fixtures.

### Which is the best architectural model for Coagulate?

**Minestom is the best overall model.** Its core decisions match a viable from-scratch project:

- a **library plus thin binary**, not a monolith: protocol, worlds/instances, entities, and inventories as separate layers;
- **protocol-first**, with no vanilla gameplay in the core, so game logic stays in Coagulate code;
- **one current version**, with older clients handled by a proxy;
- **generated registries** from vanilla reports, and generated packet code;
- **deterministic in-process tests** through a fake client library and manual tick control.

**Pumpkin is the best second reference**, specifically for the implementation techniques a systems language needs: strict crate boundaries, codegen from version jars, worldgen fixture hashes, vanilla GameTest support, a headless client bot, and the sync-tick/data-parallel split.

Recommended shape:

```mermaid
flowchart TD
    subgraph Data["Data pipeline (build time, generated)"]
        V[Vanilla version jar / reports] --> GEN[blood-codegen]
        MC[mcmeta / minecraft-data] --> GEN
        GEN --> REG[Registries, blocks, items, packet IDs]
    end

    subgraph Runtime["Runtime (Blood process)"]
        NET[Socket / Netty-like I/O layer<br/>async or worker threads] --> DEC[Packet decode / encode]
        DEC --> Q[Per-tick input queue]
        Q --> TICK[Tick loop (single owner of world state)]
        TICK --> WORLD[Worlds / Instances / Chunks]
        TICK --> ENT[Entities, players]
        WORLD <--> GENQ[Job queue]
        GENQ --> WORK[Worker pool: worldgen, lighting, chunk I/O]
        WORK --> GENQ
        WF[World format: Anvil region read/write] <--> WORLD
        OUT[Per-tick output queue] --> DEC
    end

    subgraph Verify["Verification (CI)"]
        REG --> DIFF[Data diff vs vanilla reports]
        WORLD --> FIX[Worldgen fixtures and hashes]
        TICK --> GT[Vanilla GameTest datapacks]
        Runtime --> BOT[Headless bot / mineflayer smoke tests]
        DEC --> FUZZ[Decoder fuzz + round-trip tests]
        Runtime --> HARN[Differential harness vs real vanilla<br/>(manual/nightly)]
    end
```

## Resources

- https://github.com/Pumpkin-MC/Pumpkin — Pumpkin repository (Rust server, GPLv3; workspace layout, tests).
- https://pumpkinmc.org/ — Pumpkin site (downloads, claims).
- https://docs.pumpkinmc.org/developer/architecture — detailed crate architecture.
- https://blog.pumpkinmc.org/2026-09-26-from-async-to-sync — post-mortem of async in the tick loop.
- https://github.com/Pumpkin-MC/Pumpkin/issues/449 — 1.0.0 roadmap and requirements.
- https://github.com/Pumpkin-MC/Pumpkin/blob/master/INTEGRATION_TESTING.md — GameTest authoring guide for Pumpkin.
- https://github.com/Pumpkin-MC/Pumpkin/blob/master/.github/workflows/rust.yml — CI jobs including GameTest and bot harness.
- https://github.com/Minestom/Minestom — Minestom repository (Java library, Apache-2.0).
- https://minestom.net/docs/what-is-minestom — what Minestom is and is not.
- https://minestom.net/docs/when-to-use — suitability and trade-offs.
- https://github.com/Minestom/MinestomDataGenerator — Minestom vanilla data extractor/generator.
- https://github.com/Minestom/Minestom/tree/master/testing — `net.minestom:testing` integration test library.
- https://github.com/Minestom/Minestom/tree/master/src/test — 411 test files (integration tests, codecs, collision, etc.).
- https://github.com/valence-rs/valence — Valence Rust framework (Bevy ECS, MIT; 1.20.1).
- https://github.com/valence-rs/valence/blob/main/website/content/faq.md — "not a vanilla replacement" FAQ.
- https://github.com/ChunkEdge/ChunkEdge — active Valence-style Rust framework targeting 26.3.
- https://github.com/feather-rs/feather — Feather repository (inactive; 1.16.5).
- https://github.com/feather-rs/feather/blob/main/docs/architecture.md — ECS, crates, and plugin host design.
- https://github.com/cuberite/cuberite — Cuberite repository (C++17, Lua plugins).
- https://book.cuberite.org/ — Cuberite user manual.
- https://github.com/cuberite/cuberite/tree/master/dev-docs — Cuberite internals (worldgen pipeline, object ownership, login sequence).
- https://github.com/cuberite/CuberitePluginChecker — automated Lua plugin checker.
- https://github.com/GlowstoneMC/Glowstone — Glowstone repository (Java, Bukkit-compatible, 1.12.2).
- https://glowstone.net/ — Glowstone site (features, caveats).
- https://github.com/GlowstoneMC/Glowstone/issues/1154 — maintainer statement on inactivity and data licensing.
- https://github.com/horizon-rust/horizon — Horizon full-game Rust rewrite (26.4.1, LGPLv3).
- https://playhorizon.dev/docs/how-horizon-is-built — description of its 326 differential harnesses.
- https://github.com/Steel-Foundation/SteelMC — SteelMC Rust server (pre-alpha, 26.3).
- https://github.com/ferrumc-rs/ferrumc — FerrumC repository (unmaintained, 1.21.8).
- https://github.com/MCHPR/MCHPRS — MCHPRS redstone-focused Rust server.
- https://github.com/PaperMC/Paper — Paper (decompiled vanilla plus patches model).
- https://github.com/PaperMC/Folia — Folia regionized multithreading experiment.
- https://github.com/ViaVersion/ViaVersion — protocol translation for older/newer clients.
- https://github.com/ViaVersion/ViaProxy — standalone protocol-translation proxy.
- https://minecraft.wiki/w/Java_Edition_protocol — protocol reference.
- https://minecraft.wiki/w/Protocol_version — protocol/data version table.
- https://github.com/misode/mcmeta — generated data pack for each Minecraft version (registries, tags, etc.).
- https://github.com/PrismarineJS/minecraft-data — machine-readable protocol and game data across versions.
- https://github.com/PrismarineJS/node-minecraft-protocol — JS protocol library (useful to write test clients).
- https://github.com/PrismarineJS/mineflayer — bot framework for end-to-end tests.
- https://www.minecraft.net/en-us/article/minecraft-snapshot-25w03a — vanilla GameTest data pack change.
- https://minecraftdocs.dev/systems/commands/game-tests — description of vanilla GameTest system.
- https://blood-lang.org/llms.txt — Blood overview (pre-alpha; typed effects; unaudited crypto/TLS).
- https://github.com/anomalyco/blood — Blood source repository.

## Open questions

1. **What is Coagulate's goal?** A reusable library/framework (Minestom, Valence) or a playable survival server (Pumpkin, Horizon)? The best architecture changes with the answer; this report assumes a server library with a vanilla-compatible default server.
2. **How complete is Blood's networking and crypto standard library?** Minecraft login needs RSA, AES-128-CFB8, SHA-1, and HTTPS to the session server. Blood's own docs mark cryptography and TLS as unaudited. Is using them acceptable, or must auth/TLS live behind a separate audited component?
3. **What concurrency primitives does Blood offer for a tick loop and worker pool?** It has scoped tasks (`scope`, `fork`, `race`) and typed `needs` effects. Whether these fit a 50 ms tick budget and a long-lived mutable world (without GC) needs a small prototype.
4. **Which Minecraft version should Coagulate pin first, and what update budget is acceptable?** Latest is 26.4.1 (protocol 779 per secondary sources). Vanilla now ships minor updates frequently (26.4 to 26.4.1 in days).
5. **Can Coagulate legally use generated data and vanilla GameTest fixtures?** Which policy applies: extract from the user's own game files at build time (Horizon), ship generated registries only (Pumpkin/Minestom), or write all data by hand (Cuberite)?
6. **How will vanilla be used as a test oracle without shipping Mojang code or assets?** Horizon runs harnesses on a machine that holds a copy of Minecraft; this is a licensing and CI design question.
7. **Is ECS desired for Coagulate?** It was natural in Rust prior art but correlated with stalled gameplay. Plain objects plus events match Minestom's broader success.
8. **What plugin story makes sense?** A WASM/WIT component model has prior art (Pumpkin, Feather/Quill) and works across languages. Is any compatibility with existing plugin APIs expected? (Realistically no.)
9. **Do we need native multi-version support?** Every maintained project that targets many versions is either frozen (Cuberite) or uses a proxy (Minestom, Valence, ChunkEdge, Pumpkin plugin). Assume one version plus ViaProxy.

## Recommendations for Coagulate

1. **Adopt the Minestom model as the spine.** Build a core library (protocol, networking, instances/worlds, chunks, entities, inventories, commands) and a thin server binary on top. Do not put vanilla gameplay in the core. Expose events and an explicit tick lifecycle.
2. **Pin one Minecraft version and automate version ports.** Start with 26.4.1. Write `blood-codegen` on day one to consume the version manifest, vanilla data reports, and optionally mcmeta/minecraft-data, and emit registries, block-state tables, and packet IDs. Add a golden-diff test against vanilla reports (Pumpkin/Minestom pattern). Treat every Minecraft release as a codegen plus packet-port task. Let ViaProxy/ViaBackwards handle older clients.
3. **Use one owner for world state and a worker pool for CPU jobs.** A single-threaded tick loop owns mutable game state and consumes queued input packets once per tick. Worker threads (or tasks) handle worldgen, lighting, chunk I/O, and socket framing. Communicate by message passing; no per-slot locks; no async in gameplay functions. Use Blood's `needs` effects to mark tick-pure versus I/O-capable functions and to keep the boundary visible. (Pumpkin's async post-mortem supports this.)
4. **Do not start with ECS or redstone.** Start with a working vertical slice: status ping, offline/online login, configuration, chunk send, block break/place, inventory. Add entities, mobs, redstone, and worldgen later. MCHPRS and Minestom show that narrow scope ships.
5. **Build the conformance suite before the features.**
   - Data parity test against vanilla reports/mcmeta for every generated table.
   - Packet codec round-trip tests and fuzzing of every decoder.
   - An in-process test client (Minestom `testing` style) with manual tick control, published as a testing crate.
   - A headless protocol bot in CI (Pumpkin style), or mineflayer for broader smoke tests.
   - Worldgen fixtures stored as chunk files plus hashes, compared block by block (Pumpkin style).
   - Vanilla GameTest data pack support, starting with block-based tests and structure NBT loading (Pumpkin style). This lets you run Mojang's own test format.
   - A nightly differential harness that runs representative scenarios against a real vanilla server and compares state or packets (Horizon style). Keep it out of the default CI because it needs a Minecraft copy.
6. **Make world persistence safe from the first commit.** Read and write Anvil region files; test round-trips with the vanilla server opening the result; never write worlds that vanilla cannot open (Feather's warning). Plan for DataVersion/DataFixerUpper differences: refuse or convert unknown data versions explicitly.
7. **Choose a plugin boundary early, implement late.** Use a sandboxed WASM/WIT interface (Pumpkin's `pumpkin-plugin-wit`, Feather's Quill) or out-of-process plugins. Do not promise Bukkit/Paper compatibility. Keep the plugin ABI out of the core crate so a stable core is not blocked by ABI work (Pumpkin's roadmap shows this risk).
8. **Run a Blood risk spike first.** Before committing architecture, implement one login plus one configuration packet and one chunk packet in Blood to test: network I/O model, byte-order and VarInt handling, crypto library status, build times, and test tooling. If Blood's crypto/TLS is not ready, isolate authentication behind an external helper and use offline mode in tests.
9. **Licensing policy up front.** Copy neither Mojang code nor vanilla assets. Keep generated data clearly separated and attributed (Pumpkin uses `assets/NOTICE.md`). Do not commit test fixtures derived from Mojang assets without a written policy. Decide whether the server ships only code and extracts data from user-owned game files (Horizon) or ships generated registries.
10. **Budget for parity, not for launch.** Prior art says full survival parity is a multi-year effort even for large teams with Rust/Java tooling. Define an explicit parity scoreboard (Horizon's harness table is a good template) and measure it in CI, or scope Coagulate as a framework plus demo server instead.

## Sources and verification notes

- GitHub metadata and repository trees checked 26 Dec 2026 via authenticated GitHub API.
- Pumpkin latest release tag: `0.3.1+26.4.1-26.70` (25 Dec 2026). Minestom: commit "feat: 26.4.1 (#3460)" (17 Dec 2026), release `2026.12.17a-26.4.1`.
- Valence protocol version 763 / Minecraft 1.20.1 read from `crates/valence_protocol/src/lib.rs`.
- Glowstone maintainer comment read from issue #1154.
- Current Minecraft version 26.4.1 (17 Dec 2026) and protocol 778/779 come from secondary sources (mcreference, bestminecraftservers); protocol number was not cross-checked on minecraft.wiki directly.
- No project code was run and no benchmarks were reproduced.