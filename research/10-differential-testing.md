# 10. Differential and Oracle Testing: Coagulate vs. the Java Server

*Research date: 2026-12-26. Scope: differential/oracle testing of a Minecraft Java Edition server reimplementation, with emphasis on record-and-replay packet traces, normalized packet diffing, deterministic seeds and tick control, and world-state snapshot comparison. This report is based on public documentation and repositories; no Coagulate code was written or run. Items marked **unverified** were not confirmed from a primary source.*

## Summary

- **This is no longer hypothetical for Minecraft.** Several 2026 Java server reimplementations already run oracle rigs against vanilla: Soulshale (Rust), Calcite (Calx), Ghast (Rust), mc-go (Go), Workercraft, and mcrs. Their rigs combine committed goldens generated from vanilla's own code, live tick-by-tick comparison with the official server, protocol-coverage checks, shrinking fuzz scenarios, and world save round-trips [R18–R36].
- **Use two oracles, not one.** (1) A running vanilla server is the behavioural oracle; (2) Mojang's own codecs, data generators, and pure game-code functions are the bit-level golden oracle. Strong rigs record vanilla results once as golden vectors or hashes and let implementation tests replay them without Java; the live-server rig is reserved for integration, stateful, and long-run tests [R20, R25, R27, R31].
- **`/tick freeze` and `/tick step` are necessary but not sufficient.** Freeze suppresses normal world simulation, but the server tick, network/keep-alive handling, and chunk loading/sending/unloading continue, and players and entities they ride still tick [R1, R12]. Entity/tile-entity tick order, chunk load order, weather/timers, and RNG state need explicit control or a known-differences registry [R15, R23].
- **Normalize after decoding, never on compressed bytes.** Mandatory normalizations include Keep Alive IDs, teleport/confirm IDs, entity IDs and random UUIDs, ping and container/transaction IDs, wall-clock timestamps, chunk send order, and collections whose order vanilla itself does not fix. Tick-aligned fields such as World Age must still be compared, not blindly stripped [R6, R28, R29].
- **Record-and-replay needs token awareness.** A raw recorded clientbound trace is a good baseline vector, but replaying raw serverbound bytes against another server breaks when that server issues different teleport, keep-alive, window, or entity IDs. Use closed-loop semantic scenario scripts with per-server token mapping, or replay raw frames only for codec tests [R6, R19, R28, R29].
- **JVM math configuration is part of the oracle identity.** HotSpot intrinsics differ from `StrictMath` by 1–2 ULP on up to 10% of inputs, so the same seed can produce different numbers; Calcite therefore records a `strict-math` JVM configuration as its reference and tracks the intrinsics configuration separately [R27, R28]. Soulshale likewise reports rare block differences caused by Java's sine/cosine [R25].
- **World snapshots should be canonical Anvil diffs, not file byte diffs.** Parse region and entity files plus `level.dat`, ignore region timestamp tables and session metadata, hash per chunk, and diff at NBT paths. Round-trip tests (vanilla-made world → Blood → vanilla, and reverse) are high-value [R7, R22, R28].
- **Blood's test model fits the unit/golden layer.** `blood test`, compile-time services with `provide`, property tests with seeds and shrinking, `--replay`, deterministic task/time services, and model checking give Coagulate good tools for codec, RNG, and state-machine goldens [R40]. Keep the Java-vs-Blood integration harness as an external sidecar at first.

## Key findings

### 1. Define the equivalence contract before building the harness

Every mature project surveyed compares at more than one level:

- **Bit/field level:** vanilla's own codecs decode, encode, and produce deterministic values; Calcite records floats as raw bits so "a near miss is a failure" [R27, R28]. Workercraft's conformance test decodes the server's packets using the packet code from Mojang's server jar, so a bad packet fails as the real game would fail it [R35].
- **Wire/behaviour level:** Soulshale runs "the same small situation on the real Vanilla server and on Soulshale, tick by tick" and compares client view, packet streams, and command feedback [R19]. mc-go runs scripted protocol clients against both servers and diffs observable behaviour, including packet contents, ordering, and game-tick rules visible to clients [R33].
- **World-state level:** Soulshale and Calcite compare saved worlds, upgrades, and round-trips record by record or block by block [R22, R28].

A useful contract for Coagulate has these classes:

| Class | Meaning | Examples |
|---|---|---|
| **Exact codec** | Decode and re-encode to identical bytes, where vanilla fixes the bytes | Most clientbound packets, chunk sections, NBT payloads, item stacks |
| **Normalized exact** | Decoded packet sequence and semantic fields match after explicit volatile-field rules | Login/config, block updates, inventory contents, entity positions |
| **Order-insensitive** | Same set/multiset, order not semantically fixed by vanilla | Registry/tag maps where iteration order is HashMap-driven; concurrent packet batches inside a tick |
| **Known difference** | Deliberate or documented deviation, registered with first differing tick and cause | Documented non-vanilla behaviour, math-library ULP differences, engine-specific limits |
| **Out of contract** | Not compared | Wall-clock latency, compression ratio, heap layout, thread names |

Two practices make the contract trustworthy:

1. **Do not let the implementation's own client validate the implementation.** Calcite's PacketCheck says a test client built from Calcite's code "agrees with Calcite on every mistake; this doesn't" — it uses vanilla's own codecs instead [R29]. Ghast similarly uses a Java harness that calls real vanilla code and commits the resulting golden vectors [R29, R31]. For Coagulate, decode/encode reference packets with vanilla codecs or a real Mojang client, at least when recording goldens.
2. **Prove the harness can fail.** Soulshale runs one scenario with stale blocks on purpose and requires its packets to differ, so a passing byte-for-byte multi-thread test is meaningful [R24]. Generated/random scenarios fail unless a difference is already registered with its first differing tick and cause [R21]. Build negative controls into CI.

### 2. Tick control in Java Edition: what `/tick` gives and does not give

The `/tick` command was added in 23w43a (Java 1.20.3) [R1].

| Command | Behaviour (Mojang changelog) | Harness use |
|---|---|---|
| `/tick freeze` | "Freezes all gameplay elements, except for players and any entity a player is riding." | Put both servers into a controlled state before issuing scripted actions |
| `/tick step <time>` | Only works while frozen. Runs the game for N ticks, then freezes again. | Step N = 1 or a scenario-defined batch; wait for completion before comparing |
| `/tick step stop` | Stops the current stepping process and re-freezes | Abort a run |
| `/tick unfreeze` | Resumes normal gameplay ticking | Real-time/soak tests only |
| `/tick sprint <time>` | Runs N ticks while ignoring the tick-rate target; then resumes the previous target and prints tick-time info | Large deterministic runs when the world is already stable |
| `/tick rate <rate>` | Sets target TPS, > 1.0 and < 10000.0; rates below 20 simulate players at 20 TPS | Target-specific tests only |
| `/tick query` | Reports target rate and tick-time information | Controller barrier/logging |

Important limits, all relevant to differential tests:

- **Frozen is not static.** A frozen world "still loads, sends and unloads chunks — and stops expiring its tickets" [R12]. The server tick and network handling continue, so Keep Alive still flows and chunk loading can continue. In tick order, `ServerLevel.tick` is still called per dimension; entities are skipped only when `TickRateManager.isEntityFrozen` says so (and frozen does not apply to a player or something carrying one) [R12].
- **Player and rider ticking continues while frozen.** Scripted bots should not move during frozen comparison windows unless player movement is the thing under test. Prefer server-console/RCON commands for scenario triggers.
- **Tick order is not canonical in vanilla.** MC-300015 documents entity collection and ticking order being scrambled on chunk reload, including passengers being added in chunk-section order (bottom to top); Mojang closed it as Invalid and triage treats it as a feature rather than a bug [R15]. MC-143979 reports tile-entity processing order changing after reload [R16]. Order-dependent contraptions depend on vanilla's incidental order, so tests must either pin load/order or register the quirk.
- **What Soulshale's recorder fixes to make vanilla repeatable** is a concrete checklist [R23]: loading speed, dimension order, villagers' bed/job-site order, weather timers, server tick counter (starts at 0 on both sides), order of a creature's active effects, and the order in which chunks that start entity-ticking together start their entities (by x, then z). Their recorder also fails loudly if a Minecraft update moves the code it patches, so a version change cannot silently reintroduce flakiness [R23].
- **Keep-alive timeouts matter during long freezes or debugger pauses.** The server kicks a client that does not answer a Keep Alive within 15 s; a client disconnects if no Keep Alive arrives for 20 s [R6]. The bot or proxy must answer these even while the controller is stepping slowly.
- **Use the console/RCON, not in-game chat, for controller commands.** This avoids coupling scripted command timing to player input handling and avoids chat-signature/ordering side effects.

### 3. Deterministic seeds, RNG, math, and world generation

- **Pin the complete version tuple.** At the time of research, protocol documentation identified current Java Edition as 26.3 / protocol 777 [R6], while other projects in December 2026 tracked 26.2/776 (mc-go), 26.4/26.4.1 (Soulshale, Calcite), and 26.3/777 (mcrs, Workercraft) [R25, R27, R33, R35]. Mojang dropped the 1.x.y version scheme in favour of 26.x [R9]. Pick one target and store: Minecraft version, protocol number, data-pack version, world format version, JVM vendor/version/flags, OS/CPU, server jar hash, harness git commit, fixture hashes.
- **World generation is deterministic for a fixed seed and version, with caveats.** Soulshale's docs say every chunk depends only on seed and position for its generator, and that its terrain matches vanilla block for block, with rare differences caused by Java's sine/cosine differing from the platform math library [R25]. Calcite reports that some blocks differ according to "the order chunks are decorated in, which vanilla doesn't fix either" [R27]. It also has an `orders` probe specifically to ask whether vanilla's decorations depend on their order [R28]. Compare per-chunk hashes, not generation order, unless order is part of the test.
- **JVM flags change same-seed results.** Calcite's rig records vanilla in two JVM configurations [R28]:
  - `strict-math`: `-XX:+UnlockDiagnosticVMOptions -XX:-UseLibmIntrinsic` — the reference, where `Math` equals `StrictMath`.
  - `intrinsics`: HotSpot defaults — differs from `StrictMath` by 1–2 ULP on up to 10% of inputs. In 26.3 this affected 30 math cases, 17 RNG cases (via `nextGaussian` calling `Math.log`), and 2 `Mth` cases (via `atan2`'s cosine table). Calcite says matching HotSpot intrinsics would require copying GPL code into its MIT project [R28].
  - For Coagulate: decide whether bit-exact Java `StrictMath`/fdlibm behaviour is a goal, whether intrinsics parity is out of scope, and which JVM configuration the oracle uses. Record the choice in every golden's metadata.
- **Randomness in simulation is a separate problem from world seed.** Soulshale's tests make vanilla randomness repeatable so mobs can be compared tick by tick "random numbers included"; its long-run recorder also mentions the level's random numbers differing in a village run [R19, R23]. If Coagulate does not want a patched oracle for RNG-heavy scenarios, split the suite:
  - **Deterministic lane:** redstone, block updates, block entities, inventory/containers, commands/data packs, worldgen fixed seed, save/load. Use exact normalized comparison.
  - **Stochastic lane:** mob AI, natural spawning, random ticks, weather. Use distribution/invariant tests, or a separately pinned instrumented recorder (Soulshale-style) and document it as a non-pristine oracle.
- **Tiny golden tests for RNG and math are cheap and valuable.** Calcite's rig includes direct probes for `rng`, `math`, `mth`, `block_state`, `collections`, `registries`, `nbt`, and more [R28]. Ghast's oracle generates per-tick movement, collision, raycast, and click vectors from real vanilla code [R31]. Coagulate should do the same before testing whole servers: VarInt/long encodings, NBT round-trip/limits, Java RNG streams (`Random`, `LegacyRandomSource`, `XoroshiroRandomSource`, `nextGaussian`), StrictMath functions, block-state property tables, collision shapes, loot-table rolls, and item component codecs.

### 4. Packet capture, record/replay, and normalization

**Capture point.** A decoding TCP proxy between the test bot and each server is the most portable capture point: it sees the handshake, login, configuration, and play states, handles framing and compression, and can be the same program for both lanes. Vanilla supports offline mode with optional encryption; offline player UUIDs are UUID v3 derived from `"OfflinePlayer:" + name` (UTF-8, case-sensitive) [R6]. **Unverified:** whether the selected vanilla build skips encryption automatically in offline mode; the protocol page lists offline-mode-with-encryption as a valid mode, so verify the target configuration and plan for decoding after encryption if needed.

**Do not compare raw compressed frames.** After `Set Compression`, packets use zlib and packet IDs are local to (protocol state, direction) and change between versions; the docs explicitly discourage hardcoding them [R6]. Decode to named packets using a schema pinned to the protocol version (the server's built-in data generator or a versioned protocol library) and compare decoded values. Compression size/timing can be recorded as a metric, not a pass/fail field.

**Record/replay architecture choices:**

- **Raw frame capture** is right for codec conformance: record real server bytes, then require every packet to decode strictly, leave no bytes over, and re-encode to the same bytes, with explicit exceptions for packets whose bytes vanilla itself does not fix [R29]. Ghast keeps captured vanilla packets and golden vectors this way [R29, R31].
- **Raw serverbound replay against another server is brittle.** Client actions depend on server-issued state: teleport IDs to confirm, keep-alive payloads, entity IDs used in interactions, window/container state IDs, sequence numbers, and inventory contents. A trace from vanilla will not be valid input to Blood if Blood assigns different IDs or order. Use either a token-remapping replay bot or, better, a **closed-loop semantic scenario runner**: the scenario says "move to (x,y,z)", "break block at ...", "click slot ...", and the bot implementation translates that action using each server's own state.
- **Serverbound-to-serverbound mapping is still useful for regression:** store both the semantic actions and the raw frames. Replay semantic actions against the new build; keep raw frames for debugging and codec tests.
- **Tick-tagged traces:** packets do not carry a tick number on the wire. Add the tick/barrier ID from the controller (e.g., proxy records all frames received between "step N completed" events) so the differ can align by tick. If exact tick boundaries are needed, mark them with a controller event or an out-of-band timestamp from the same process.
- **Prior art for record/replay:** MC-Replay is a Java Minecraft packet capture/replay system inspired by Hypixel Atlas (plugin/recording/replay modules, Apache-2.0) [R38]. Calcite's lockstep test records a session on many server threads and replays it on one thread, requiring the same packets and lines [R28]. Ghast's oracle tests include read-back replay to prove golden determinism [R31].

**Normalization rules.** Normalize both lanes with the same versioned rule table. Unknown fields should default to strict comparison, not be dropped.

| Packet / field | Vanilla behaviour / reason it varies | Normalization rule |
|---|---|---|
| Keep Alive ID, both directions | Server sends random ID, vanilla derives it from system-dependent milliseconds; response required within 15 s; client times out after 20 s without a keep-alive [R6] | Proxy/bot echoes each server's own payload; diff drops the raw ID and verifies presence, direction, and request/response pairing |
| Update Time / Set Time: World Age, clock Time, fractional time, rate | World Age is not changed by server commands; clocks live in the world clock registry [R6] | Align tick 0 and world start time. If both worlds begin identically and receive the same tick steps, compare World Age/time deltas exactly (a mismatch is a tick-count bug). Only strip a known startup offset, with the offset recorded |
| Synchronize Player Position and Confirm Teleportation | Carries a Teleport ID; server ignores movement until matching confirmation; in 26.3 the confirmation also reports resulting X, Y, Z, yaw, pitch [R6] | Remap Teleport IDs per connection; the bot confirms using each server's ID; compare target coordinates, flags, and echoed result fields |
| Entity ID in spawn, move, data, effect, remove packets | Server-assigned; docs conflict on scope/reuse: current protocol page says globally unique while running and not preserved across restarts; older/other specs say unique per world and reused after despawn [R6, R10, R11] | Never compare raw IDs. Assign a symbolic handle at the spawn event (provenance: typed spawn index or scenario tag) and rewrite every occurrence in the trace. Keep the mapping consistent within a connection |
| Entity UUID | Random for normal spawned entities; offline player UUID is deterministic UUID v3 [R6] | Remap non-player UUIDs together with their Entity ID handle. Compare offline player UUIDs exactly |
| Player Info latency / ping | Reflects client connection | Drop the latency value; compare gamemode, listed status, display name, and other session fields |
| Container/window state IDs, transaction IDs, sequence numbers | Server-generated counters and request IDs | Remap per connection; compare container contents, slot changes, and acknowledgement/correction behaviour semantically |
| Chunk Data and Update Light order/batching | Depends on view distance, chunk load completion, server threads, player position | Key chunks by chunk coordinates and compare per-chunk payloads. Only compare batch order in a scenario that explicitly pins view distance, preloads the area, and waits for quiescence |
| Registries, tags, some NBT compounds where order is not fixed | Calcite's PacketCheck marks tags as unordered because vanilla uses identity-hashed maps and grows tag maps, so vanilla neither fixes the order nor re-encodes the bytes it read [R29] | Decode and compare as unordered keyed collections (sort by key before hashing). Keep a separate codec test for wire validity |
| Floats and doubles | Raw bit patterns are the strongest comparison; Java math libraries/platform math can differ by ULP [R27, R28] | Compare raw bits for behavioural fields. For libm-sensitive computations, use the strict-math oracle configuration or register a known difference with evidence |
| Compression and flush | zlib output depends on library/level; compressed packets below threshold are rejected by vanilla server [R6] | Decode before diffing. Track packet/frame sizes as metrics only |

**Harness self-tests.** Before trusting a diff, feed it synthetic traces with a single kept difference and verify it fails; test every normalization rule with a pair of traces that differ only in the ignored field and a pair that differs in a kept field. Keep the known-differences file reviewed like code: each entry needs a scenario, first differing tick/field, cause, and an owner. Soulshale registers differences with first differing tick and cause [R21]; Calcite uses a differences registry and a quarantine list for non-repeatable cases [R28].

### 5. World-state snapshot comparison

**Do not binary-diff `.mca` files.** A region file consists of 4 KiB sectors with two 1024-entry header tables: location data and last-update timestamps; chunk payloads are compressed and padded, and timestamps change even when world content does not [R7]. Two equivalent worlds can have completely different region bytes.

A practical canonicalization pipeline for Coagulate:

1. **Save and quiesce.** Run `/save-all flush` (or the target version's equivalent), then stop cleanly; copy the entire world directory for each lane. Use fresh copies of the same fixture world for each run.
2. **Parse, don't hash raw files.** Read `level.dat`, `region/` and `entities/` region files (modern versions store entities separately), chunk NBT, block entities, scheduled block/fluid ticks, post-processing, structures, heightmaps, biomes, and light. Tooling exists in PrismarineJS: `prismarine-nbt`, `prismarine-provider-anvil`, `prismarine-chunk` [R43–R45].
3. **Canonicalize volatile metadata.**
   - Ignore region header timestamp tables, file mtimes, sector padding, `session.lock`, `uid.dat`, `level.dat_old`.
   - Ignore `LastPlayed`; consider `LastUpdate`, `InhabitedTime`, and player play-time fields volatile unless join/load timing is pinned.
   - Sort map/list structures where order is not semantically meaningful; preserve list order where it is (e.g., inventory slots).
   - For entities, replace random UUIDs with stable handles derived from scenario provenance; keep positions, motion, rotation, data, and inventory contents. Compare offline player UUIDs exactly.
   - Keep `block_ticks`, `fluid_ticks`, block entities, post-processing, structures, biomes, heightmaps, and light in checks; these often reveal stale-state bugs that packets do not show immediately.
4. **Hash per chunk and per key.** Build a map `chunk_coord -> canonical_hash`. Diff the maps first (missing/extra/changed chunks), then diff NBT paths for changed chunks. Add world-level keys (`level.dat`, saved data, player files) to the same report. This localizes failures and scales better than dumping full worlds.
5. **Compare round-trips.** Soulshale compares folders, `level.dat`, saved data, chunks, entities, points of interest, and player files after letting vanilla and Soulshale load/save the same worlds, with a small reviewed list of allowed layout differences [R22]. Calcite loads a vanilla-made world in Calcite, saves it, and reads it back in vanilla [R27]. Workercraft tests persistence across restarts [R35]. Add the reverse direction (Blood-made world loaded/saved by vanilla) so format bugs are not hidden by self-consistency.

**Tick-level state checks versus black-box snapshots.** Saving Anvil after every tick is too slow. Soulshale's long-run method keeps a short state checksum per tick for vanilla, compares every tick in the implementation, and at the first mismatch reruns vanilla to that tick and produces a full state diff report [R23]. For Coagulate, there are two options:

- **Black-box:** packet trace gives per-tick visibility; save canonical world snapshots at scenario checkpoints (start, after N ticks, end).
- **Instrumented oracle/debug hook:** a test-only Java agent/Fabric probe on the oracle and a test-only `debug state` command in Coagulate produce canonical state hashes per tick. This is more invasive and must be kept out of the behavioural contract, but makes first-divergence debugging much faster. If used, the debug path must not alter tick scheduling or RNG.

### 6. Prior art in the Minecraft ecosystem

| Project | Stack / target | Oracle and test approach | Takeaway for Coagulate |
|---|---|---|---|
| **Soulshale** | Rust server; docs around Minecraft 26.4 / 26.4.1 [R18, R25] | Goldens generated by a Java program running vanilla's own code, tied to exact version + server file; reference scenarios run on vanilla and Soulshale, compared tick by tick (client view, packet streams, command feedback); random/generated scenarios with shrinking; known-differences with first tick + cause; long-run per-tick checksums with full state diff at first mismatch; world round-trips; multi-thread vs single-thread packet equality plus negative control [R19–R25] | Closest overall blueprint: goldens + tick-by-tick scenarios + state checksum + known-differences + shrinking |
| **Calcite** | Calx server, Minecraft 26.4.1 [R26, R27] | Oracle rig runs probes through vanilla's server code and Calcite adapters and compares bit for bit; committed expected hashes; strict-math vs intrinsics JVM configs; quarantine for non-repeatable cases; `unordered` flag for compounds vanilla does not order; difference registry; protocol bot packet-by-packet; real Mojang client smoke; lockstep record/replay; worldgen with packs; round-trips [R26–R29] | Best reference for oracle hygiene: JVM config, unordered data, quarantine, packet codec validation with vanilla code |
| **Ghast** | Rust client/physics protocol crates; versions 1.8.9 → 26.4 [R30, R31] | Java oracle harness runs real vanilla client movement code headless and writes JSONL golden vectors; Rust tests replay and report first differing tick/field; vanilla jar downloaded from Mojang with SHA-1, remapped with Legacy Yarn; committed vectors mean `cargo test` needs no Java; self-test (two runs, reverse order, read-back replay); fuzz/seed replay [R31] | Great model for pure functions (physics, collision, inventories, codecs): golden generator in Java, committed vectors, fast implementation-side replay |
| **mc-go** | Go clean-room server; target 26.2 / protocol 776 [R33] | Blackbox tests run scripted protocol clients against mc-go and the real Mojang server and diff observable behaviour; sources are the running vanilla jar as blackbox oracle, public protocol docs, official reports/data packs, plus `javap` for constants/order [R33] | Strong statement of "every behaviour change is proven by a blackbox test" with the live jar as oracle |
| **mcrs** | Rust server; 26.3 / protocol 777, world format 5023 [R34] | README claims worldgen/lighting checked bit for bit against official `server.jar` for same seed and fixed decoration order; unmodified vanilla and Fabric clients join | Shows version pinning and fixed decoration order as an explicit worldgen-test condition |
| **Workercraft** | TypeScript/Node server; 26.3 / protocol 777 [R35] | Packet IDs, registries, tags, block states, collision generated from Mojang's server jar; tests decode server output with Mojang's own packet code and build registries/chunks like the game | Conformance testing with the game's own decoder; useful for protocol and data-generation tests |
| **Pumpkin** | Rust server [R36] | Has its own GameTest implementation and a headless client bot tester suite (login, configuration, play, movement, gametests); runs both suites against a locally started server | A reimplementation can adopt vanilla's GameTest format plus a headless protocol bot |
| **Cuberite** | C++ server [R37] | Unit-test tree covers block registry, buffers, chunk data, FastRandom, generating, network, UUID, etc. (ctest); public docs emphasise manual in-game testing | Unit tests alone do not close behavioural parity |
| **MC-Replay** | Java plugin/modules, Apache-2.0 [R38] | "Minecraft network packet capture and replay system inspired by Hypixel Atlas"; recording/replay modules | Prior art for capture/replay tooling, not a differential oracle |
| **mc-gameplay-bench** | Python protocol bots; compares vanilla, Paper, Pumpkin, PEX [R39] | Same world and seeded 8-bot session schedule across servers; notes that vanilla-style servers confirm block breaks with a different packet than Pumpkin and that Paper throttles reconnects | Scripted cross-server play sessions are practical; compare within protocol family and define which packet-level differences are behavioural |

**Vanilla's own GameTest system.** Since 25w03a/1.21.5, GameTest is accessible via data packs and a new `test` command [R2, R3]. The server jar has `net.minecraft.gametest.Main`, which starts a server, runs tests, then exits. Options include `--packs`, `--report` (JUnit-like XML), `--tests` (wildcard selection), `--universe` (test world, default `gametestserver`), and `--verify` (runs selected tests 100 times for each 90-degree rotation step) [R2]. Tests use test blocks (start, log, fail, accept) and `test_instance`/test environment registries [R2, R3]. Fabric documents two testing routes: Fabric Loader JUnit unit tests and Minecraft's GameTest framework for tests that spin up a real client/server [R4]. This is a natural source of shared gameplay scenarios and a possible later compatibility feature; it is not a replacement for vanilla-vs-Blood differential comparison.

**Gap:** I found no public, generic Java-vs-reimplementation differential harness. The projects above build project-specific rigs. Results are search-limited, not a systematic survey of all private bots.

### 7. Prior art beyond Minecraft

- **Lockstep differential testing of CPU/emulator implementations.**
  - XiangShan's **DiffTest** is a co-simulation framework that runs a design-under-test in lockstep with a reference model and compares architectural state [R46]. It is the same pattern as tick-aligned Java-vs-Blood comparison: same input, step, compare state, stop at first mismatch.
  - **ProcessorTests** (now under SingleStepTests) provides per-instruction golden records with full processor and memory state before and after, generated to aid reimplementation [R47]. This is the model for Coagulate's unit-level golden vectors: small, committed, executable by implementation tests without the oracle runtime.
- **Deterministic game replays and desync debugging.**
  - **OpenTTD** logs client actions/commands to a file so a whole game can be replayed from a fixed save and desync can be reproduced; it has debug levels that dump commands, check vehicle caches, and save periodically, and documents comparing savegames to locate desyncs [R48, R49].
  - **Factorio** uses deterministic lockstep; a desync report includes both the server's and client's save and log at desync time so the two game states can be compared [R50]. The Minecraft analogue is Soulshale's "first differing tick → rerun vanilla → dump both full states" workflow [R23].
- **Record-and-replay for protocol fuzzing.**
  - **AFLNet** is seeded with a corpus of recorded client–server message exchanges, replays and mutates these sequences, and uses state feedback; no protocol specification is required [R51, R52]. The AFLNet retrospective explicitly frames recording and replay as the base capability for mutational protocol fuzzing [R52]. This supports making Coagulate's recorded traces a reusable corpus for generated scenarios.
  - **A Survey of Protocol Fuzzing** catalogues stateful protocol fuzzing techniques and input generation [R53]. **Differential black-box testing of TLS implementations** ("Exploiting Dissent") shows differential fuzzing of protocol implementations as a conformance/compatibility oracle [R54]. (The latter was not read in full; title/abstract-level.) A 2025 dissertation also covers syntax-aware differential fuzzing of black-box protocol implementations [R55].
- **Lessons that transfer:** pin and version the oracle; store compact golden vectors/state traces; replay from recorded inputs; at first divergence, dump full state; shrink failing scenarios; keep a known-differences registry; run negative controls so "equal" is evidence, not silence.

### 8. Proposed Java-vs-Blood comparison harness

```mermaid
flowchart TB
  subgraph FX["Pinned fixtures - identical for both lanes"]
    W["Fixture world copy<br/>fixed seed, base state, data packs, server.properties"]
    SC["Scenario script<br/>semantic client actions + tick schedule"]
    VP["Version pin<br/>MC version, protocol, JDK and JVM flags, harness commit"]
  end

  CTL["Controller<br/>start servers, RCON barriers, freeze/step, save, collect artifacts"]
  VP --> CTL
  W --> JSRV
  W --> BSRV
  SC --> BOT

  BOT["Closed-loop scenario bot<br/>replays semantic actions; maps server-issued tokens per lane"]

  subgraph JL["Java oracle lane"]
    JSRV["Vanilla server.jar<br/>oracle JVM, pinned flags"]
    JPXY["Recording proxy<br/>frame decode, decompress, tick-tag packets"]
    JSRV <-->|"raw TCP frames"| JPXY
  end

  subgraph BL["Blood lane"]
    BSRV["Coagulate server<br/>test build, same fixture world"]
    BPXY["Recording proxy<br/>same harness code as Java lane"]
    BSRV <-->|"raw TCP frames"| BPXY
  end

  BOT -->|"serverbound actions"| JPXY
  BOT -->|"serverbound actions"| BPXY
  JPXY -->|"clientbound replies"| BOT
  BPXY -->|"clientbound replies"| BOT

  CTL -->|"console / RCON: freeze, step N, commands"| JSRV
  CTL -->|"console / RCON: freeze, step N, commands"| BSRV

  JPXY --> TRJ["Decoded trace + tick/barrier tags"]
  BPXY --> TRB["Decoded trace + tick/barrier tags"]
  TRJ --> CAN["Canonicalizer<br/>shared versioned rules: remap volatile IDs,<br/>sort unordered sets, key chunks by coordinates"]
  TRB --> CAN
  CAN --> DIFF["Tick-aligned differ<br/>exact sequences + unordered windows; first divergence"]
  DIFF --> REP["Report + CI gate<br/>JSON diff, JUnit-like XML, known-difference allowlist"]

  CTL -->|"/save-all flush, clean stop"| SNAP["Save snapshot + canonicalize Anvil<br/>region files, entities, level.dat; ignore timestamps and session data"]
  JSRV --> SNAP
  BSRV --> SNAP
  SNAP --> WDIFF["World-state differ<br/>per-chunk hash map + NBT path diff + round-trip checks"]
  WDIFF --> REP
```

**How one scenario flows through the harness:**

1. **Prepare fixtures once.** Clone a pinned world (prebuilt superflat/test world) into both server directories. Set identical `server.properties`, data packs, view/simulation distance, gamerules, difficulty, weather/time, and online/offline/auth settings. Store the hashes of world, scenario, server jar, config, and harness.
2. **Start and join.** Start both servers; wait for readiness. Run the same closed-loop test bot through each recording proxy, with fixed player names. Wait until login/configuration finishes and initial chunks are delivered; answer Keep Alive throughout.
3. **Freeze and step.** Controller calls `/tick freeze` on both, then aligns checkpoint 0. Issue the same console commands on both, then `/tick step N` and wait for completion. The bot sends semantic actions at defined barrier points; proxies tag all packets with the current tick/barrier.
4. **Decode and canonicalize.** Each proxy decodes frames to named packets (protocol schema pinned to the version) and writes raw frames plus decoded JSONL. A shared canonicalizer applies the rule table and emits tick-keyed semantic sequences.
5. **Compare.** The differ aligns by tick/barrier and compares exact fields, unordered sets/windows, and known-difference entries. On mismatch it reports packets before/after the first difference, field paths, byte-level decoded hex if useful, and the scenario step.
6. **Save and compare world state.** Controller runs `/save-all flush` (or stops cleanly), stops both servers, copies worlds, and runs the same Anvil canonicalizer/parser on both. Compare chunk maps, then NBT paths for differing chunks; run cross-load round-trips periodically.
7. **Minimize and register.** Re-run to the failing tick with extra logging or optional debug hashes. Shrink the scenario to the smallest action list that still differs. Either fix Coagulate or add a reviewed known-difference entry (scenario, first tick/field, cause). If a known difference stops reproducing, fail the test so the allowlist stays clean.
8. **Negative control.** Periodically run a deliberately divergent mutation (stale block, one extra tick, wrong slot, changed RNG draw) through the same pipeline and require a detection. This guards against a normalizer, bot, or comparator that silently stops observing anything.

**Two execution tiers share the oracle:**

- **Golden tier (fast, no Java at test time):** a Java oracle adapter calls vanilla code or a captured vanilla run, emits compact golden vectors/hashes, and commits them. Blood tests replay the vectors with `blood test`. Calcite and Ghast do exactly this [R28, R31].
- **Live differential tier (slower):** the diagram above runs both servers and compares traces and world snapshots. Run narrow deterministic scenarios in PR CI, broad generated and soak scenarios nightly [R21].

## Resources

### Minecraft official and protocol references

- **[R1]** [Minecraft Snapshot 23w43a (Mojang)](https://www.minecraft.net/en-us/article/minecraft-snapshot-23w43a) — Introduces `/tick` (freeze, step, unfreeze, sprint, rate, query) and states its exact behaviour and limits.
- **[R2]** [Minecraft Java Edition 1.21.5 release notes (Mojang)](https://www.minecraft.net/en-us/article/minecraft-java-edition-1-21-5) — Documents `net.minecraft.gametest.Main`, `--packs`, `--report`, `--tests`, `--universe`, `--verify`, test blocks, `test` command, and `test_instance` fields.
- **[R3]** [Minecraft Snapshot 25w03a (Mojang)](https://www.minecraft.net/en-us/article/minecraft-snapshot-25w03a) — GameTest becomes accessible through data packs and the `test` command.
- **[R4]** [Automated Testing (Fabric Documentation)](https://docs.fabricmc.net/develop/automatic-testing) — Contrasts Fabric Loader JUnit unit tests with Minecraft GameTest tests that spin up a real client/server.
- **[R5]** [Java Edition protocol/Packets (Minecraft Wiki)](https://minecraft.wiki/w/Java_Edition_protocol/Packets) — Canonical packet reference; automated fetch was blocked, so current-page facts were cross-checked through the SAS Gaming mirror [R6] and search snippets (current page reportedly describes 26.3 / protocol 777).
- **[R6]** [Minecraft: Java Edition protocol/Packets (SAS Gaming mirror)](https://wiki.sasgaming.net/wiki/Minecraft:Java_Edition_protocol/Packets) — Current protocol 777 packet reference: framing, compression, Keep Alive, Update Time, Synchronize Player Position, Confirm Teleportation, entity IDs, offline UUIDs.
- **[R7]** [Region file format (SAS Gaming mirror)](https://wiki.sasgaming.net/wiki/Minecraft:Region_file_format) — Anvil region layout: 4 KiB sectors, 1024-entry location and timestamp tables, padded compressed chunks.
- **[R8]** [Chunk format (SAS Gaming mirror)](https://wiki.sasgaming.net/wiki/Minecraft:Chunk_format) and [Java Edition level format](https://wiki.sasgaming.net/wiki/Minecraft:Java_Edition_level_format) — Saved chunk sections, block entities, ticks, structures, and world directory layout.
- **[R9]** [Protocol 26.1.2 overview (VoidMC)](https://voidminecraft.github.io/VoidMC/reference/protocol-specs/v26.1.2/) — Independent protocol specification covering handshake/status/login/configuration/play and packet families; notes the 26.x versioning scheme.
- **[R10]** [Entities (VoidMC protocol 26.1.2)](https://voidminecraft.github.io/VoidMC/reference/protocol-specs/v26.1.2/entities.html) — Entity ID/UUID semantics; example of spec disagreement with current wiki docs on ID reuse.
- **[R11]** [Protocol (wiki.vg mirror)](https://c4k3.github.io/wiki.vg/Protocol.html) — Older protocol reference with Keep Alive and teleport confirmation explanations; useful history but not current packet IDs.
- **[R12]** [The server tick (minecraftdocs.dev)](https://minecraftdocs.dev/systems/server/server-level-tick) — Source-derived walkthrough of `ServerLevel.tick`, tick phases, freeze behaviour, chunk/network activity while frozen, entity gating.
- **[R13]** [Scheduled ticks (minecraftdocs.dev)](https://minecraftdocs.dev/systems/world/scheduled-ticks) — Scheduled-tick queues, dedup rules, priorities, and the difference from random ticks.
- **[R14]** [Commands/tick (Minecraft Wiki)](https://minecraft.wiki/w/Commands/tick) — Command syntax and permission/behaviour notes; direct fetch blocked, search snippets used.
- **[R15]** [MC-300015 (Mojira via mojira.dev)](https://mojira.dev/MC-300015) — Entity collection and ticking order scrambled on chunk reload; confirmed, closed Invalid, treated by triage as a feature.
- **[R16]** [MC-143979 (Mojira via mojira.dev)](https://mojira.dev/MC-143979) — Tile-entity processing order changes after reloading; search-result-level evidence only.
- **[R17]** [GameTest (Minecraft Wiki)](https://minecraft.wiki/w/GameTest) — Test instance definitions and GameTest command reference; direct fetch blocked, search snippets used.

### Reimplementation prior art

- **[R18]** [Soulshale repository](https://github.com/hthoene/soulshale) — Rust Minecraft server aiming to play like vanilla; README describes nightly random-scene comparison against vanilla.
- **[R19]** [Soulshale — How we test gameplay](https://docs.soulshale.org/vanilla-parity/parity-tests) — Overview of goldens, reference scenarios, generated scenarios, world round-trips, long runs/replays, repeatable packets, and rules for test tools.
- **[R20]** [Soulshale — Goldens and scenarios](https://docs.soulshale.org/vanilla-parity/parity-tests/goldens-and-scenarios) — Goldens are vanilla results recorded by a Java program using vanilla code and tied to exact version/server file; reference scenarios are compared tick by tick.
- **[R21]** [Soulshale — Random and generated scenarios](https://docs.soulshale.org/vanilla-parity/parity-tests/random-and-generated-scenarios) — Seeded scenario generator, shrinking, known-differences registration with first differing tick and cause.
- **[R22]** [Soulshale — World round trips and real worlds](https://docs.soulshale.org/vanilla-parity/parity-tests/world-round-trips-and-real-worlds) — Real worlds/machines compared tick by tick; save round-trips compare folders, `level.dat`, chunks, entities, POI, player files; old-world upgrades.
- **[R23]** [Soulshale — Long runs and replays](https://docs.soulshale.org/vanilla-parity/parity-tests/long-runs-and-replays) — Per-tick checksums over tens of thousands of ticks; rerun vanilla and dump full state at first mismatch; exact list of nondeterminism fixed by recorder.
- **[R24]** [Soulshale — Repeatable packets](https://docs.soulshale.org/vanilla-parity/parity-tests/same-packets-with-many-threads) — One-thread vs multi-thread runs must produce byte-identical packets per connection; deliberate stale-block run must differ.
- **[R25]** [Soulshale — World generation](https://docs.soulshale.org/how-soulshale-works/world-generation) — Chunk generation from seed and position, JVM math-library caveat, thread/order independence, lighting.
- **[R26]** [Calcite repository](https://github.com/ellipog/calcite) — Calx Minecraft 26.4.1 server; README links MIT license, rig, oracle adapter, and evidence sources.
- **[R27]** [Calcite — Worlds and vanilla](https://calcitemc.com/docs/vanilla) — Summary of bit-for-bit oracle rig coverage: worldgen, light, protocol, saves, lockstep.
- **[R28]** [Calcite — Oracle rig README](https://raw.githubusercontent.com/ellipog/calcite/master/rig/README.md) — Detailed rig design: cases/expected hashes/goldens/quarantine, strict-math vs intrinsics, unordered cases, self-checks, protocol sessions, lockstep, round-trip, worldgen, lock files.
- **[R29]** [Calcite PacketCheck.java](https://github.com/ellipog/calcite/blob/main/oracle/vanilla-adapter/src/calcite/rig/vanilla/PacketCheck.java) — Validates packets with vanilla's own codecs as a 26.3 client; documents packets whose bytes vanilla does not fix (unordered tags/registries).
- **[R30]** [Ghast repository](https://github.com/Crefax/Ghast) — Rust Minecraft protocol/physics/client workspace; README covers oracle harness and deterministic test design.
- **[R31]** [Ghast — Oracle README](https://raw.githubusercontent.com/Crefax/Ghast/main/oracle/README.md) — Java harness runs real vanilla movement/collision/click code headless; writes JSONL golden vectors; deterministic self-test and version coverage.
- **[R32]** [Ghast — ARCHITECTURE.md](https://raw.githubusercontent.com/Crefax/Ghast/main/ARCHITECTURE.md) — Pure deterministic physics, fixed 50 ms bot tick, golden vectors, versioned codegen, oracle usage.
- **[R33]** [mc-go repository](https://github.com/bn4t/mc-go) and [ARCHITECTURE.md](https://raw.githubusercontent.com/bn4t/mc-go/master/ARCHITECTURE.md) — Go clean-room server target 26.2/776; blackbox scripted-client comparisons against the real Mojang server; evidence boundaries.
- **[R34]** [mcrs / minecraft-server-rust-rewrite](https://github.com/riyadmondol2006/minecraft-server-rust-rewrite) — Rust server targeting 26.3/777 and world format 5023; README claims bit-exact worldgen/lighting vs official server under fixed decoration order.
- **[R35]** [Workercraft](https://github.com/joaobnobre/workercraft) — TypeScript/Node Java server; generated version data from Mojang jar; tests decode server output with Mojang's own packet code.
- **[R36]** [Pumpkin INTEGRATION_TESTING.md](https://github.com/Pumpkin-MC/Pumpkin/blob/master/INTEGRATION_TESTING.md) — Pumpkin's GameTest system and test runner; [headless bot tester overview](https://deepwiki.com/Pumpkin-MC/Pumpkin/7.5-headless-bot-tester) documents the bot test suite.
- **[R37]** [Cuberite tests](https://github.com/cuberite/cuberite/tree/master/tests) — C++ unit-test suite contents (Network, ChunkData, Generating, FastRandom, etc.).
- **[R38]** [MC-Replay](https://github.com/MC-Replay/MC-Replay) — Apache-2.0 Minecraft packet capture and replay system inspired by Hypixel Atlas; prior art for capture/replay infrastructure.
- **[R39]** [mc-gameplay-bench](https://github.com/Conman1533/mc-gameplay-bench) — Repeatable 8-bot play-session benchmark across vanilla/Paper/Pumpkin/PEX; notes protocol-family differences and timing confounds.
- **[R40]** [Blood repository](https://github.com/anomalyco/blood) / [blood-lang.org](https://blood-lang.org) — Blood README documents `blood test`, services/testing with `provide`, property tests with seeds/shrinking/`--replay`, deterministic task service, and `verify` model checking.

### Tooling references

- **[R41]** [node-minecraft-protocol (PrismarineJS)](https://github.com/PrismarineJS/node-minecraft-protocol) — Parse/serialize Minecraft packets and build clients, servers, and proxies across versions.
- **[R42]** [minecraft-data (PrismarineJS)](https://github.com/PrismarineJS/minecraft-data) — Versioned protocol and game data schemas (packet IDs, block states, registries) for many Java versions.
- **[R43]** [prismarine-nbt](https://github.com/PrismarineJS/prismarine-nbt) — NBT parser/serializer with big, little, and little-varint formats plus equality helpers.
- **[R44]** [prismarine-provider-anvil](https://github.com/PrismarineJS/prismarine-provider-anvil) — Anvil region read/write, raw chunk access, `level.dat` reading/writing; supports many Java versions.
- **[R45]** [prismarine-chunk](https://github.com/PrismarineJS/prismarine-chunk) — Chunk column representation and API used for block/palette/entity inspection and generated chunk tests.

### Non-Minecraft prior art

- **[R46]** [DiffTest (OpenXiangShan)](https://github.com/OpenXiangShan/difftest) — Lockstep co-simulation framework comparing a processor design against a reference model.
- **[R47]** [ProcessorTests (Tom Harte)](https://github.com/TomHarte/ProcessorTests) — Per-instruction JSON tests with full processor and memory state before and after, built to aid reimplementation; continued at SingleStepTests.
- **[R48]** [OpenTTD — debugging desyncs](https://github.com/OpenTTD/OpenTTD/blob/master/docs/debugging_desyncs.md) — Logs all actions/commands so a game can be replayed; debug levels dump commands, cache checks, and periodic saves.
- **[R49]** [OpenTTD — desync explanation](https://github.com/OpenTTD/OpenTTD/blob/master/docs/desync.md) — Deterministic lockstep, command replay, comparing savegames and cache state.
- **[R50]** [Factorio Wiki — Desynchronization](https://wiki.factorio.com/Desynchronization) — Deterministic lockstep; desync reports contain server and client save files and logs for state comparison.
- **[R51]** [AFLNet](https://github.com/aflnet/aflnet) — Greybox protocol fuzzer seeded with recorded client-server message exchanges; replays/mutates message sequences with state feedback ([paper DOI](https://doi.org/10.1109/icst46399.2020.00062)).
- **[R52]** [AFLNet Five Years Later (TSE 2025)](https://abhikrc.com/pdf/TSE25.pdf) — Retrospective that discusses recording and replay for protocol fuzzing corpora.
- **[R53]** [A Survey of Protocol Fuzzing (arXiv:2401.01568)](https://arxiv.org/abs/2401.01568) — Survey of stateful protocol fuzzing challenges, input generation, and techniques.
- **[R54]** [Exploiting Dissent: Fuzzing-Based Differential Black-Box Testing of TLS Implementations](https://doi.org/10.1109/TDSC.2017.2763947) — Differential black-box testing of protocol implementations; abstract-level reference only.
- **[R55]** [Syntax-aware differential fuzzing of black-box network protocol implementations (2025 dissertation)](https://doi.org/10.6094/unifr/263662) — Differential fuzzing of protocol implementations; not read in full.

*Note on source access: minecraft.wiki pages returned HTTP 403 to automated fetches; their facts were checked only through search snippets and mirrors. Project details for Soulshale, Calcite, Ghast, mc-go, mcrs, Workercraft, and Pumpkin come from their documentation, READMEs, or source files as cited. License statements are reported from the projects' own READMEs and were not independently audited.*

## Open questions

1. **Which exact Minecraft version is Coagulate's target?** Documentation in December 2026 references 26.2/776, 26.3/777, and 26.4/26.4.1. The rig, protocol schemas, data generator, fixtures, and goldens all pin to this choice; version drift is the largest maintenance cost.
2. **What is the fidelity contract for floating point and math?** Does Coagulate aim for bit-exact Java `StrictMath`/fdlibm behaviour, semantic parity within tolerance, or parity with HotSpot intrinsics? That decides whether strict-math goldens are the reference and how math/RNG-sensitive scenarios are classified [R27, R28].
3. **Is instrumenting the vanilla oracle acceptable?** Soulshale's repeatable recordings rely on fixing/replacing parts of vanilla's behaviour (timers, order, RNG). Keeping the oracle pristine black-box restricts exact comparison to deterministic mechanics unless a test-only recorder/probe is allowed. Which does Coagulate want?
4. **How should Coagulate treat vanilla's incidental order quirks?** Matching entity/tick/tile-entity order after chunk reload [R15, R16] may require reproducing Java map/section iteration order. Alternatively, declare stable order a deliberate difference and let the differential harness quarantine those scenarios. This needs a policy per subsystem.
5. **How much EULA/licensing risk is there in CI?** Running the official server jar and downloading vanilla assets at golden-generation time is normal in these projects, but redistributing jars, assets, world dumps, or large traces may not be. What can be committed (hashes, numbers, generated snapshots) versus fetched and cached?
6. **Can game-test data packs and test worlds be reused directly?** Vanilla GameTest/block-based tests and `test_instance` data packs could become a shared scenario corpus if Coagulate adopts or interprets them. Is GameTest compatibility in scope, or only an oracle-side test source?
7. **How should RNG-heavy behaviour be tested without a patched oracle?** Options: instrumented oracle (Soulshale-style), statistical/invariant tests, or restricting exact tests to deterministic mechanics initially. Each has different cost and evidence strength.
8. **What is the tick-level state-hash interface?** Can Coagulate expose a test-only deterministic state hash/snapshot at tick boundaries without changing simulation? Should release builds contain that code path, and how do we prove test and release builds have identical behaviour?
9. **How is multi-player concurrency tested?** Join order, chunk unload/reload timing, and per-player packet interleaving are major nondeterminism sources; Calcite and Soulshale test multi-thread/single-thread equivalence, but cross-server multi-player deterministic scripts need a fixed join/leave schedule and many barriers.
10. **How far must worldgen match under different chunk decoration orders?** Vanilla may not fix decoration order; should Coagulate match a chosen order, be order-independent, or both? Calcite's `orders` probe and Soulshale's per-chunk generator represent two different positions.
11. **What protocol/library stack should the harness use?** Calcite/Soulshale/Ghast use Java oracle adapters and/or custom bots; PrismarineJS is convenient but may lag the target protocol version and has its own bugs. Who owns keeping the schema pinned and validated against vanilla codecs?
12. **How will Blood's pre-alpha evolution affect the harness?** If `blood test`, services, or property-test APIs change, the golden replay layer may be churny. Is it better to prototype the harness in TypeScript/Java first and port only stable pieces into Blood?
13. **What are the CI budgets?** Running both servers, saving worlds, and parsing Anvil is expensive; selecting the PR smoke subset, nightly random/soak volume, artifact retention, and trace size needs an explicit budget.

## Recommendations for Coagulate

### P0 — decisions and cheap goldens before the first full server run

1. **Write a one-page fidelity contract and version pin.** Fix target version/protocol/data-pack/world-format, JVM vendor/version/flags (including whether strict-math is the oracle reference), OS/arch, oracle jar hash, and harness commit. Decide which classes (exact codec, normalized exact, unordered, known difference, out of contract) are CI-blocking. Store that metadata with every golden and trace.
2. **Do not hardcode packet IDs or shapes.** Generate packet tables and registry/block-state data from the official server jar or a pinned versioned schema, and record the generator hash. The current protocol docs explicitly say IDs move between versions [R6, R42].
3. **Stand up a Java golden generator using Mojang's own code.** Model it on Calcite/Ghast/Workercraft [R27, R31, R35]:
   - Generate compact unit goldens for VarInt/VarLong, strings, NBT, text components, slots/item components, chunk sections, packet encode/decode round-trips, registry/tag payloads, block states, collision shapes, RNG streams, `nextGaussian`, `StrictMath` functions, and core pure game functions.
   - Where vanilla itself does not fix bytes (unordered tags/registries, maps), record both the decoded semantic value and the allowed byte variants; mark those goldens `unordered` [R28, R29].
   - Commit only derived numbers/vectors/hashes, not Mojang jars or assets; have the generator download official artifacts at record time with hash verification [R31]. Check licenses before adapting any rig code.
   - Run the generator's self-check (record twice, reverse order, read back) as Ghast and Calcite do [R28, R31].
4. **Make Blood's unit layer replay the goldens without Java.** Use `blood test` for golden vector replay; use property tests for codec round-trip invariants, NBT/list limits, and encoder/decoder edge cases; use `verify` model checking for finite protocol-state and container-state machines. Put clock, RNG, filesystem, network, and tick scheduling behind services so tests can inject deterministic implementations with `provide` [R40].
5. **Build the Anvil canonicalizer early.** Make a small standalone tool (Node/TypeScript using PrismarineJS or your preferred language) that parses region/entity files, `level.dat`, and saved data into canonical JSON/hashes and diffs NBT paths. Use it both for golden snapshots and for round-trip tests. This is independent of Coagulate code and immediately useful for fixtures.

### P1 — minimum live differential harness

6. **Implement the harness as an external controller + proxy + bot**, using the diagram in section 8. Keep it in the repo's test/tooling area, not inside the Blood server. Start with offline-mode/no-encryption if the target build supports it; otherwise terminate encryption in the bot/proxy.
7. **Drive scenarios with closed-loop semantic scripts.** The scenario runner should issue actions by meaning (move, look, break, place, click slot, use item, chat/command) and translate them using each server's own state. Record both semantic actions and raw frames. Use a shared token-mapping layer for Keep Alive, teleport IDs, container/state IDs, and entity IDs/UUIDs.
8. **Add tick barriers via RCON/console.** For each scenario: wait for join/chunk quiescence → `/tick freeze` → issue setup commands → `/tick step N` → collect → repeat → save/stop. The bot/proxy must answer Keep Alives even during pauses. Never rely on fixed real-time sleeps for ordering.
9. **Ship the first deterministic scenario set in PR CI:**
   - login → configuration → play, including registry/tag data and feature flags;
   - server list ping and status;
   - fixed-seed chunk generation and chunk send for a small, preloaded area;
   - block place/break, block updates, neighbour updates, scheduled ticks, redstone repeater/piston/observer basics;
   - block entities (chest, furnace, hopper, sign), inventory clicks, shift-clicks, drops, item pickup;
   - chat, a small command set, `/tick` commands themselves;
   - clean stop, save, canonical snapshot diff, and cross-load round-trip.
   Freeze/disable of random ticks, weather, daylight cycle, and natural spawning for this set.
10. **Build the normalizer and differ with tests first.** Encode the table from section 4 as versioned rules. Include synthetic self-tests and negative controls. Compare per tick; use unordered windows only for explicitly concurrent/concurrent-like batches; never drop a field silently. On mismatch, emit the nearest decoded packets before/after, direction, state, tick, field paths, and the scenario step that preceded it.
11. **Adopt a known-differences ledger immediately.** Every allowed difference gets scenario, exact first differing tick/field, vanilla evidence, cause, owner, and review date. Fail when an entry no longer reproduces. Follow Calcite's `differences/` + quarantine pattern for genuinely non-repeatable cases [R28].
12. **Run world-snapshot comparison and packet comparison as separate lanes.** Packets catch client-visible timing/content; world snapshots catch hidden state, scheduled ticks, block entities, and persistence bugs. For long runs, use per-tick short checksums where possible; otherwise packet traces plus periodic snapshots. Always add round-trip tests: vanilla world → Blood → vanilla, and Blood world → vanilla → Blood [R22, R27].

### P2 — scale, randomness, and long-run confidence

13. **Add generated scenarios and shrinking.** Start from a small grammar of actions (towers/pools/loose blocks, player movement, inventory clicks, redstone triggers) and seed it; on failure, shrink to the smallest action list that still shows the difference, then register it [R21]. Keep a fluid/redstone-heavy generator similar in spirit to Soulshale's fluid fuzzer and random redstone scenes [R21].
14. **Quarantine nondeterminism explicitly.** Measure vanilla repeatability first: run the same scenario twice and discard/hold out cases that do not repeat, as Calcite does with quarantine [R28]. For deterministic lanes, fix tick zero, timers, load order, and chunk order. For stochastic lanes, either use an instrumented oracle recorder or move assertions to distributions/invariants. Document which oracle configuration each golden used.
15. **Test multi-thread/single-thread equivalence with a negative control.** Once Coagulate has parallel tick phases or chunk generation, run the same scenario single-threaded and multi-threaded and require identical normalized packets (and, where feasible, byte-identical packets) per connection; prove the test can detect a deliberate stale-block/wrong-order mutation, as Soulshale does [R24].
16. **Reuse vanilla GameTest assets where practical.** Keep GameTest as an oracle-side generator and later as an optional compatibility test format. Run `net.minecraft.gametest.Main` with data packs in nightly goldens to confirm vanilla's own tests still pass and to extract block-based scenario definitions [R2, R3]. Consider borrowing the test instance/environment registry concepts rather than inventing a separate structure format.
17. **Nightly tiers and platform coverage.** PR tier: unit goldens + deterministic smoke diff. Nightly tier: generated scenarios, long-run checksums, multi-player joins/leaves, worldgen over a seed grid, save round-trips, old-world upgrades later, and cross-platform (x86-64/arm64) goldens. Keep the Java oracle optional for contributors by committing compact goldens.

### Things not to do

- Do not validate Coagulate with a bot or codec generated only from Coagulate's own code: it will agree with its own bugs [R29].
- Do not compare compressed bytes, raw entity IDs, Keep Alive IDs, or absolute wall-clock timings.
- Do not assume `/tick freeze` stops server/network/chunk activity or player ticking [R1, R12].
- Do not let a normalizer erase a real difference without a named rule, a synthetic test, and a negative control.
- Do not treat every vanilla order quirk as a bug in Coagulate, or every vanilla quirk as a requirement, without recording the policy decision.
- Do not commit Mojang jars/assets. Download official artifacts from Mojang at golden-generation time, verify hashes, and check each project's license before reusing rig code.