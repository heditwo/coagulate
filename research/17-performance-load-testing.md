# 17. Performance Benchmarking and Load Testing

*Research date: 26 December 2026. Topic: fair benchmarking of a Java Minecraft server against a Blood-based server, including load generators, metrics, profilers, JVM flags, and published benchmarks.*

## Summary

A fair Java-vs-Blood comparison needs more than a TPS number. It needs the same Minecraft version and comparable game behaviour, the same world and config, bot load generators that are not themselves the bottleneck, both self-reported tick times and externally measured CPU time, separate cold-start and warmed steady-state results, memory reported with and without JVM heap pre-touching, and repeated runs interleaved on the same machine with host noise recorded.

Published results strongly favour native servers on startup, idle memory, chunk generation, join throughput, and large player counts: Pumpkin, Calcite, and the Blood-based Sanguinite all report large wins over Paper/Folia/Vanilla in at least some of those dimensions. Java's advantages are ecosystem maturity, complete mechanics, and (with Folia or ZGC/compact headers) some headroom on particular workloads. The evidence quality differs a lot: Pumpkin and Calcite publish harnesses and raw data, Sanguinite publishes a full server-vs-server methodology, while Valence and Minestom have claims or microbenchmarks rather than comparable end-to-end numbers.

For Coagulate, the Blood project Sanguinite is the closest precedent (a separate Blood Minecraft server, not Coagulate). Its benchmark harness, metrics, and explicit "what is not comparable" section are the best template to copy. Blood's own language benchmarks (`anomalyco/blood-benchmarks`, blood-lang.org, HTTP Arena) are rigorous in design but mostly microbenchmark or exploratory; they show the toolchain can be competitive but do not prove Minecraft-server performance.

## Key findings

### 1. Metrics to collect

TPS and MSPT alone hide tail lag and understate native-versus-JVM differences. Collect all of the following.

| Metric | Definition / how it is measured | Pitfalls |
| :--- | :--- | :--- |
| **TPS** | Ticks completed per second; target 20, i.e. a 50 ms budget per tick. Java exposes it through `/spark tps` or `/tick query`; Minestom exposes `TickMonitor`. Vanilla/Sanguinite exposes `tick query`. | 20.0 TPS can still hide spikes up to 50 ms. Client-side estimates from the `worldAge` counter are a trend only. Folia has per-region TPS, not one global TPS. |
| **MSPT** | Mean milliseconds per tick, with median, P95, P99, max, and share of ticks over 50 ms. Spark uses a rolling window; Pumpkin samples 100 ticks. | Self-reported tick time may cover only the tick thread, not all server threads. Measure both the server's report and external process CPU time per tick. |
| **CPU time** | External CPU time per tick for all threads (user+sys from `/proc/<pid>/stat`), as % of one core and % of allocated vCPUs; plus PMU `instructions` and `cycles` where available. | Multithreaded servers can have low tick latency while consuming more than one core. Pinning and chip topology change the result. |
| **Memory** | RSS, PSS, `RssAnon`, `VmHWM` peak, and swap. Sample idle (no players), after join peak, steady state, and after players leave. | JVM `-XX:+AlwaysPreTouch` inflates idle RSS to the whole heap (Pumpkin measured about 10.8 GiB idle with Aikar's 10G flags vs 1.6-2.5 GiB with a dynamic heap). Native allocators may retain freed pages; Sanguinite added an opt-in "idle memory to disk" setting. Swap makes results invalid. |
| **Chunk generation throughput** | Chunks per second, CPU-ms per chunk, KB sent per chunk, and peak memory while one player loads new terrain (for example view distance 32). Define a "settled" condition (all view chunks received and no new chunk for 1.5 s). | New terrain, pre-generated terrain, and flat worlds measure different things. Count finished chunks consistently: Sanguinite notes a view-32 circle is 3,725 chunks while the finished square is 4,761. |
| **Latency** | (a) status-ping answer time vs "world ready / player can join" time; (b) login to spawn; (c) login to all view chunks; (d) server-reported ping RTT; (e) bot action to server confirmation. | "Started" can mean the port opened, not that players can play. Sanguinite reports both separately. A client cannot cleanly self-probe in-play RTT, so use status ping and the server's own ping report. |
| **Network** | KB/s and packets/s per bot, bytes per chunk, with compression threshold and level recorded. | Compression level changes both CPU and bytes. Pumpkin's default compression level was 4 while other servers used their own defaults. High player counts can be bandwidth-bound rather than CPU-bound. |
| **Work actually done and errors** | Connected vs requested bots, login failures, kick reasons, and counts of actions the server confirmed. Sanguinite refuses runs where too many players did less than the minimum work. | A server that falls behind looks cheap. Sanguinite's tables exclude throughput figures below 19 TPS for this reason. |
| **Bot fleet health** | Bot CPU (%) and bot tick lateness (P99). Sanguinite publishes a "Were the bots the limit?" table. | If the bot machine is saturated, the test measures the swarm, not the server. Put bots on separate cores or another machine. |

Useful anchor values from the SoulFire guide: under 40 ms MSPT is healthy headroom, 40-50 ms is at the limit, above 50 ms starts to lose TPS (roughly `TPS ≈ 1000 / MSPT` past 50 ms). A server at 45 ms MSPT still shows 20 TPS with almost no headroom. This is why P95/P99 matter more than a single average.

### 2. Load generators and bot swarms

There are three kinds of generators: **real Minecraft clients**, **raw protocol bots**, and **server-side fake players**. They trade realism against scale and cost.

| Tool | Type / model | Strengths | Limits | Use for Coagulate |
| :--- | :--- | :--- | :--- | :--- |
| **SoulFire** ([repo](https://github.com/soulfiremc-com/SoulFire), [stress guide](https://soulfiremc.com/blog/stress-testing-minecraft-servers), [load-test docs](https://soulfiremc.com/docs/testing/load-test)) | Bots run real Minecraft client code on Fabric, with many versions via ViaFabricPlus. Managed server with staged tests. | Highest protocol realism; Anti-AFK / random jump / scripts; documented baseline, 1-bot, then batches (e.g. 1, 5, 10, 20); stop condition and recovery phase; results/cleanup guidance. | Heavy per bot; needs its own machine or cores; online-mode servers need real accounts. Docs warn to raise join delay or disable Paper's `connection-throttle`. | Acceptance testing and realistic workload validation. |
| **MC-Stress** (OnlyDehBest, [repo](https://github.com/OnlyDehBest/MC-Stress)) | Rust/tokio raw-protocol bots; protocols 1.20.2 to 26.4.1; seven bot models from parked to sprinting explorer. | Single binary; low bot overhead; pathing, mining, building, join/quit churn, teleports, creative flight, projectiles; live dashboard with CSV export; automatic breaking-point detection. | Not a full client; workload fidelity depends on the models; raw protocol assumptions must match server. | High-count sweeps, breaking-point search, CI runs. |
| **minecraft-stress-tester** (dodoflix, [repo](https://github.com/dodoflix/minecraft-stress-tester), [metrics](https://github.com/dodoflix/minecraft-stress-tester/blob/master/docs/metrics.md)) | Node.js + Mineflayer swarm across processes. | Scales to thousands of bots; reports TPS estimate from the `update_time` `worldAge` counter, preflight RTT and server-perceived ping, connection funnel (connect/login/spawn), throughput, kick histogram; programmable bots; JSON/CSV/HTML reports. | TPS is a client-side estimate and can be skewed by proxies/forks; Mineflayer is not the vanilla client; bot CPU matters at scale. | Large bot-count sweeps and quick diagnostics where exact client behaviour is secondary. |
| **ServerStressTest** (Claniel, [repo](https://github.com/Claniel/minecraft-server-stress-test)) | Paper/Purpur plugin with server-side fake players. | No external bot host; profiles `idle`, `explore`, `elytra`, `build`, etc.; reports MSPT, TPS, chunks, entities, memory, slowest plugins, plus spark numbers; Markdown/JSON reports. | Paper/Purpur only, so it cannot test Coagulate. Fake players may not exercise the network/protocol path like external clients. | Reproducible Java-baseline runs and comparison against external swarms. |
| **Mineflayer** ([repo](https://github.com/PrismarineJS/mineflayer)) | JavaScript bot library. | Mature ecosystem; custom behaviour; used in the 84-run Java GC benchmark (at most 50 bots per process, mixed walk/jump/dig/place/swing). | Protocol abstraction is not the vanilla client; CPU-heavy at high counts. | Custom mixed workloads if SoulFire's built-in behaviour is insufficient. |
| **Carpet fake players** (Fabric mod) | Server-side fake players spawned by a Java mod. | Simple; used with `forceload` in the brucethemoose benchmark harness to hold load constant. | Chunk-loading/fake-player shortcuts; not real network clients; Java/Fabric only. | Java reference runs with fixed chunks. |
| **Custom swarm** (cf. Sanguinite's `tools/bench/swarm.mjs`) | Project-owned bots that speak the server's protocol, read frame lengths, unpack only what they must answer, and record bot CPU and tick lateness. | Can match a custom protocol and measure bot-side capacity; no dependency on third-party protocol updates. | Costs engineering time; bot fidelity risks; needs its own validation against a real client. | Primary high-scale and CI load generator for Coagulate. |

Practical recommendation from the docs and examples: use **two tiers**. A lightweight raw-protocol swarm for scale and frequent runs, plus real-client bots (SoulFire) or at least a real vanilla client check for acceptance, because raw bots can miss chunk acknowledgements, resource packs, teleports, reconfiguration, etc.

SoulFire's test discipline is worth copying: record a baseline with no bots; connect one bot and verify it becomes usable; add batches and hold each stage for 10-15 minutes; stop when MSPT passes 50 ms (or when bots start failing); profile at each level; run a recovery observation after stopping; change one variable at a time. For spike tests, connect a burst (for example 50 bots at once) and measure drop depth and recovery time. For endurance, run 50-75% of target load for 4-8 hours and watch for creeping memory or MSPT.

MC-Stress's breaking-point rule is one concrete example: flag the load when TPS stays below 18, or ping exceeds `2 × baseline + 60 ms`, for 12 seconds, or bots are kicked/lost. Use a written stop rule before running.

### 3. Profilers and measurement instrumentation

```mermaid
flowchart LR
  subgraph HOST["Benchmark host (or two hosts)"]
    subgraph SRV["Server cores, e.g. 0-3"]
      A["Paper / Folia / Vanilla<br/>JVM + Aikar G1 or ZGC"]
      B["Coagulate<br/>Blood release build"]
      C["Pumpkin / Calcite<br/>native peers"]
    end
    subgraph BOTS["Bot cores, e.g. 4-7"]
      D["Bot swarm<br/>SoulFire | MC-Stress | Mineflayer | custom"]
    end
    E["Metric collectors"]
  end
  D -->|"Minecraft protocol"| A
  D -->|"Minecraft protocol"| B
  D -->|"Minecraft protocol"| C
  A -->|"spark, /tick query, GC log"| E
  B -->|"perf / samply, tick metric, /proc RSS/PSS"| E
  C -->|"perf, tick metric, /proc RSS/PSS"| E
  E --> F["Raw JSON per run<br/>plus bot health and host noise"]
  F --> G["Interleaved ABBA analysis<br/>median, range, P95/P99, ratios"]
```

**Java side.**

- **Spark** is the standard Minecraft profiler. It offers a sampling CPU profiler, allocation profiling, heap summary/dump, GC monitoring, TPS/MSPT, health report, ping, and per-tick monitoring. Its native/async engine uses async-profiler (Linux and macOS only); the Java engine uses `ThreadMXBean`. Default sampling interval is 4 ms. It is described as lightweight enough for production but less numerically precise than instrumentation.
- Useful commands (from the [Spark command docs](https://spark.lucko.me/docs/Command-Usage) and [lag-spike guide](https://spark.lucko.me/docs/guides/Finding-lag-spikes)): `/spark tps`, `/spark health`, `/spark profiler start --timeout 120`, `/spark profiler start --thread *`, `/spark profiler start --alloc`, `/spark tickmonitor --threshold-tick 50`, and `/spark profiler start --only-ticks-over 150` to profile only laggy ticks. `/spark profiler stop` then opens the report.
- For Java 25+ also collect GC logs (`-Xlog:gc*:logs/gc.log:time,uptime:filecount=5,filesize=1M`) and use `/spark gc`. Paper documents spark and Timings in its [profiling guide](https://docs.papermc.io/paper/profiling).
- Paper and Pumpkin support `/tick query`; Folia removes the global world tick and reports per-region health via `/tps` instead. Minestom exposes `TickMonitor` (tick time and acquisition time).

**Native (Blood) side.**

- Linux `perf` is the baseline: `perf record -F 99 -g -p <pid> -- sleep 60`, then `perf script` and FlameGraph's `stackcollapse-perf.pl` + `flamegraph.pl`, or use `flamegraph -- <binary>` from the Rust `flamegraph` tool (which drives perf on Linux).
- **samply** (`samply record ./server`) uses perf events on Linux and gives a Firefox Profiler UI; it is on-CPU only on Linux. `kernel.perf_event_paranoid` must allow access (commonly 1 or lower for user-space profiling).
- Use `perf stat -e cycles:u,instructions:u` (or the broad `perf stat`) for hardware counters. Blood's benchmark suite already treats `instructions:u` as its deterministic primary metric, which is a good model for removal of noisy-neighbour effects.
- Build the server with symbols for profiling. The `flamegraph` README warns that binaries linked with lld or mold need `--no-rosegment`, otherwise perf cannot produce accurate stack traces.
- Blood has no JVM, so there is no JFR/GC log; use the OS tooling above plus any internal instrumentation. Sanguinite's harness is a useful precedent: `tools/size/sample` (sampling call stacks, `CALLERS=1`) and `tools/size/live.c` (allocation tracking) for profiles, `tools/bench/noise.c` to measure the host's tick-lateness floor, `tools/bench/noise` and `tools/bench/start-check`/`tick-check` style baseline checks.
- Compare profiler **shares within each server**, not frame times across JVM and native code. JIT inlining, interpreter frames, and safepoints make cross-runtime profile comparison misleading.

### 4. JVM flags and a fair Java baseline

The Java baseline must be given good-faith tuning. Beating a default vanilla server is not a meaningful result.

**Aikar's flags** (official PaperMC recommendation) are the standard G1GC setup. The current documented command is:

```sh
java -Xms10G -Xmx10G -XX:+AlwaysPreTouch -XX:+DisableExplicitGC \
  -XX:+PerfDisableSharedMem -XX:+UnlockExperimentalVMOptions -XX:+UseG1GC \
  -XX:G1HeapRegionSize=8M -XX:G1MaxNewSizePercent=40 \
  -XX:G1MixedGCCountTarget=4 -XX:G1MixedGCLiveThresholdPercent=90 \
  -XX:G1NewSizePercent=30 -XX:G1RSetUpdatingPauseTimePercent=5 \
  -XX:G1ReservePercent=20 -XX:InitiatingHeapOccupancyPercent=15 \
  -XX:MaxTenuringThreshold=1 -XX:SurvivorRatio=32 \
  -XX:+UseCompactObjectHeaders -Dusing.aikars.flags=https://mcflags.emc.gs \
  -Daikars.new.flags=true -jar server.jar --nogui
```

Paper recommends 6-10 GB even for small player counts and leaving about 1000-1500 MB for the OS and non-heap JVM memory. Two consequences for benchmarking:

1. **`-XX:+AlwaysPreTouch` makes memory comparisons tricky.** With a 10 GB pre-touched heap, Paper/Folia idle at about 10.8 GiB RSS, versus about 1.6-2.5 GiB with `-Xms512M -Xmx10G` and no pre-touch in Pumpkin's tests. Report both configurations or fix a common heap policy and state it.
2. **The JVM needs warm-up for steady-state results.** Sanguinite restarts servers for each run and explicitly notes Java's compiler has little time to warm up in its "Against Mojang's own server" table. The community Paper GC benchmark uses 10 minutes warm-up plus 10 minutes measurement for exactly this reason. Report cold-start separately from warmed results.

**G1 vs ZGC and Java 25.** SoulFire's guide recommends ZGC for servers with 8+ cores on Java 25, and Aikar's G1GC for older Java, fewer than 8 cores, or under 6 GB RAM. It argues ZGC pauses usually stay under 1 ms, at the cost of higher CPU use; `JEP 439` (JDK 21) gives generational ZGC the goal of sub-millisecond pauses. `JEP 519` made Compact Object Headers a product feature (still enabled with `-XX:+UseCompactObjectHeaders`, which Aikar's flags already include); JEP 519 cites one SPECjbb2015 setting with 22% less heap and 8% less CPU. The 84-run Paper 26.2 benchmark (Java 25, 16 GB heap, 25-150 Mineflayer bots) found all configurations under 50 ms average MSPT up to 100 players; at 150 players everything was overloaded, but Shenandoah and ZGC were about 58-59 ms vs 78-96 ms for the G1 configurations and 113 ms for Parallel. GC choice matters under overload, but it does not replace reducing tick work.

**brucethemoose's benchmarked flags** are a useful supplement, not the default baseline. They test flags individually and warn that gains are modest (mostly reduced stutter) and cost more RAM/CPU. They recommend ZGC on powerful servers and G1 on lower-RAM/fewer-core systems, and report Shenandoah hurt server throughput in their tests.

Suggested Java baselines for Coagulate comparisons (pick a common machine and heap budget, then document every flag):

| Baseline | Configuration | Why include it |
| :--- | :--- | :--- |
| **J1: Paper/Folia + Aikar G1** | Latest Paper (and optionally Folia with several region threads), Java 25, same heap size in `-Xms/-Xmx`, `-XX:+AlwaysPreTouch`, compact object headers. | Gives Java its best commonly recommended G1 configuration and a fair memory baseline. |
| **J2: Paper/Folia + dynamic heap** | Same, but small initial heap (`-Xms512M -Xmx10G`, no pre-touch). | Shows host-friendly memory use and real GC/commit cost; mirrors typical rented-server configs. |
| **J3: Paper + Java 25 ZGC** | Generational ZGC, compact object headers, same heap budget. | Modern low-pause Java; required if Coagulate's pitch is "no GC pauses". |
| **J4: Mojang vanilla** | Official server with default flags and a recorded heap size. | Purity/completeness reference and cold-start comparison. |
| **J5: native peers (optional)** | Pumpkin and Calcite at same protocol version, same build flags, same bot fleet. | Native-to-native calibration; shows how much of a difference is Blood-specific vs "native vs JVM". |
| **Folia** | Multi-region configuration on the multi-core host, using per-region TPS/MSPT. | Tests whether Java can compensate for a single global tick thread with region threads. Report it separately; it does not produce one global MSPT. |

### 5. Published benchmarks and what they actually show

| Project | Published data | Headline results | Caveats |
| :--- | :--- | :--- | :--- |
| **Sanguinite / bmc** (Blood) | [README](https://github.com/magndotcc/sanguinite) and [docs/BENCHMARKS.md](https://github.com/magndotcc/sanguinite/blob/main/docs/BENCHMARKS.md), 25-26 Dec 2026, harness `tools/bench/run`, bots `swarm.mjs`. | vs Pumpkin and Calcite on rented 4-server-core + 4-bot-core EPYC, MC 26.4.1, offline, flat world, view/sim 10, compression from 256 bytes. 200 bots joining: 655 joins/s (Pumpkin 144, Calcite 280). New terrain view 32: 615 chunks/s at 5.79 CPU-ms/chunk (Calcite 531 at 5.51; Pumpkin 144 at 15.3). 1,000 cows: 4.60 ms/tick (Calcite 8.10, Pumpkin 11.1). 500 bots walking apart: 11.1 ms/tick (Calcite 17.7). 48 players in three live towns: P50 46.5 ms, P95 58.8 ms, 148% of one core, 1.19 GB RSS. Against Mojang's server on an i7-9700: 47 MB idle vs 1,030 MB, playable in 1.45 s vs 12.5 s, 401 vs 42 chunks/s, cows 14.9 vs 21.7 ms. | bmc was behind Calcite in CPU per chunk by 3-8%, memory with 1-50 walking players (135 vs 101 MB at 1 bot), and 200-join drain time (1.36 s vs 1.14 s). Few runs (some single), host stole 0.03-11.4% of CPU, Pumpkin walking-bot rows could not be rerun because its pinned nightly vanished, self-reported tick time is each server's own, and generated terrain correctness was not checked in the speed tables. |
| **Pumpkin docs** ([benchmarks](https://docs.pumpkinmc.org/about/benchmarks)) | Pumpkin 0.2.1+26.3 vs Paper 26.3 build 244 and Folia 26.3 build 6, Ryzen 9 9950X, 2/8/16 vCPU tiers, bot workers pinned to CCD1. | Boot/TCP-ready 9.6-12.9 ms vs 3.7-4.9 s. Idle 60 MiB vs 1.6-2.5 GiB (dynamic heap) or 10.8 GiB (Aikar 10G). Tier 1 (2 vCPU): 250 players at 20 TPS vs 150 for Paper/Folia. Tier 2 (8 vCPU): 700+ vs 300. Tier 3 multi-region: 600 vs 100 on Paper. | Docs warn Pumpkin does not implement every vanilla mechanic, which can reduce baseline overhead. Bots are raw protocol clients moving in a small circle with `SetPlayerPositionAndRotation` + `SwingArm` at 20 Hz, not full client behaviour. World was pre-warmed. The server was pinned to CCD0 and measurements used Pumpkin's built-in 100-tick sample; verify mechanics parity before quoting ratios. |
| **Calcite** ([benchmarks](https://calcitemc.com/benchmarks), written in Calx) | i9-13900K, 24 cores/32 threads, 47 GiB; worldgen across 1-32 threads; join/fly test with real client; pregen and light tests. | Vanilla worldgen (Calcite 5,539 / Pumpkin 1,346 / C2ME 1,265 / Paper 797 / Vanilla 253 chunks/s at 32 threads; 1 thread: 599 / 129 / 83 / 90 / 63). Join to 95% of view in 3.07 s; all view chunks 3.21 s. Flying at 25x vanilla speed keeps 98.4% mean view; at 100x it drops to 8.1% and 598 chunks/s. One player view 32: 791 MiB; idle 176 MiB; peak 1,365 MiB. | Self-published. Java worldgen baselines run JDK 25, C2ME flags and a 16 GiB pre-touched heap (so memory is not compared), and Java baselines are MC 26.3 while Calcite/Pumpkin are 26.4.x. It is a high-end desktop, not a rented server. |
| **Valence** (Rust framework) | [README](https://github.com/valence-rs/valence) claims "thousands" of players without lag assuming bandwidth; [benches/many_players.rs](https://github.com/valence-rs/valence/blob/main/benches/many_players.rs) is a divan benchmark with 3,000 mock clients (16-chunk view) or 3,000 spread over 200-block world, compressed packets, random movement. | No published measured numbers found in the README. The benchmark is a reproducible in-process path. | The 3,000-client benchmark uses mock in-process clients (`create_mock_client`) and pre-loaded empty chunks; it measures framework tick/encoding cost, not network, login, login-world-gen, or real client behaviour. Treat "thousands of players" as a claim, not a benchmark. |
| **Minestom** (Java) | No official server-vs-server benchmark found on minestom.net or the repo as of 26 Dec 2026 (search-based; completeness not guaranteed). Site claims "large numbers of players"; repo has [jmh-benchmarks](https://github.com/Minestom/Minestom/tree/master/jmh-benchmarks) for codecs, collision, commands, coordinates, events, instances, network, registries, tags, threads, timers; `TickMonitor` API. Third-party [EscapeFromCraftov benchmark](https://github.com/Inf-Network/EscapeFromCraftov/blob/main/docs/benchmarks/README.md): Paper lobby vs Minestom test shell, Apple M4 Max, 8 idle Mineflayer bots, once each. | Third-party run: Minestom shell 330-331 MiB RSS, 4.8% CPU, ~147 ms login-to-spawn; Paper 3,033-3,066 MiB, 15.5% CPU, ~296 ms; empty server 330 vs 3,033 MiB. | The third-party authors explicitly say it is not generalisable: one run each, Paper loaded full lobby plugins while Minestom ran a migration test shell, different heaps, resource packs and chunk handling, no matches/combat/soak. |
| **Paper 26.2 JVM/GC benchmark** ([lwzhenglittle](https://github.com/lwzhenglittle/mcserver-jvm-benchmark)) | 7 Java/GC configurations × 4 bot counts × 3 repeats = 84 runs, Ryzen 7 5700X, WSL2, Paper 26.2, Java 25, 16 GB fixed heap, Mineflayer `mixed` bots in 50-bot processes, 10 min warmup + 10 min measure. | At 25/50/100 players, every config averages under 50 ms (8.4-9.8 / 10.6-12.7 / 18.1-20.3 ms). At 150 all overloaded: Shenandoah 58.25 ms, ZGC 59.21 ms; G1 variants 78-96 ms; Parallel 113 ms. | WSL2 and host scheduling are not controlled; bots are Mineflayer; results are hardware/settings-specific. Still a good example of warmup, world restoration, random ordering, CPU pinning, and repeat count. |

**Blood's own published benchmarks.**

- **`anomalyco/blood-benchmarks`** is the main reproducible suite. It separates strict 1:1, idiomatic-safe, and unchecked tiers; matches CPU target and allocator; checks parity (stdout hashes) before timing; runs ABBA-interleaved with at least 10 runs and load limit; records PMU `instructions:u`, cycles, wall time with CI, peak RSS, and binary size in JSON receipts. The README is candid about limits: the displayed v0.0.17 receipts came from a shared 8-vCPU VM and are tagged exploratory; only 1 of 6 measured suites is A/A-qualified; 564 of 887 command rows were marked `NOISY`; 10 of 41 Blood rows were slower than a rival. Sample rows: PNG decode 3.24× vs libpng, zlib 1.27× (direction-consistent), JSON 1.03× (inconclusive), LZ4 0.94× (inconclusive), compile-scale 6.95× (provisional). Its discipline is a good template even where individual numbers are not yet publishable.
- **blood-lang.org** makes headline claims of 2.37× ripgrep on a 50 MB regex search (36.3 vs 86.2 ms), 15× jq on a 15 MB JSON file, 1.42× simdjson, 1.38× libdeflate, 1.40× fast_float, 1.23× libjpeg-turbo, and a WebAssembly module 1.36× smaller than Rust. The [WASM benchmark README](https://github.com/anomalyco/blood/blob/dev/bench/wasm/README.md) says speed numbers are omitted until re-measured; the size result is what remains there. These are microbenchmarks and do not transfer automatically to server workloads.
- **HTTP Arena** lists Blood HTTP engines at composite 6763 (`blood-http`) and 6773 (`blood-http-tuned`), 4th of 55 on the HTTP/1.1 leaderboard; the baseline-connection profile reports 4,152,477 req/s, P99 1.42 ms, 71 MiB. This shows the networking/TLS path can be competitive in another domain; it is not evidence about chunk ticking, entity AI, or a Minecraft protocol stack.
- **Sanguinite's server benchmark** is the most relevant Blood-level evidence: it is a real Minecraft-protocol workload measured turn-by-turn against native peers and Mojang's server, with raw methodology and admitted losses. Even so, it uses few runs, one rented machine class, and is produced by the same project; treat it as a strong starting baseline, not an independent verdict.
- There is a **name collision**: `nearbycoder/bloodcraft` is a different Blood project (a sandbox game, not a Minecraft server). Its [SERVER.md](https://github.com/nearbycoder/bloodcraft/blob/main/docs/SERVER.md) reports numbers such as ~20 MB empty server and 128 players at ~27% of a core on a Ryzen AI Max+ 395, but these are not Minecraft-compatible results and should not be cited as such.

### 6. Fairness pitfalls checklist

1. **Same version and parity.** Pin the exact Minecraft/protocol version for every server. State missing mechanics (Pumpkin's docs explicitly warn that unimplemented vanilla mechanics can reduce baseline overhead). Sanguinite compares three servers on 26.4.1/protocol 779 and still warns the generated terrain was not validated in speed tables.
2. **Same configuration.** Same seed, view distance, simulation distance, online-mode, compression threshold *and level*, natural spawning/gamerules, plugins/data packs. Sanguinite set natural spawning off because servers filled flat worlds differently, then forced equal mob load with 1,000 summoned cows.
3. **Separate new terrain from pre-generated terrain.** Pre-warm/pregenerate worlds when testing steady-state ticks; test new terrain in its own workload. Sanguinite's main tables use a flat world, with terrain measured separately at view 32 and a specific seed.
4. **Cold start vs warm steady state.** Java needs JIT warmup and, with `-XX:+AlwaysPreTouch`, pre-touch time; native needs none of that. Report "cold to playable" and "warmed 10+ minutes" separately. Sanguinite also distinguishes "answers a status ping" from "players can join" for its server.
5. **Bot capacity must be proven, not assumed.** Pin server and bots to disjoint cores or separate machines; record bot CPU and lateness; if bots are late or saturated, discard the run. SoulFire's docs tell you to separate the two machines.
6. **Self-reported tick time is not enough.** Record both the server's own tick duration and external CPU time of all threads. Sanguinite reports both; Folia requires per-region TPS/MSPT.
7. **Host noise must be measured.** Record stolen CPU/time; interleave servers within each run (A/B/B/A) and compare only on the same machine. Sanguinite measures a noise floor (its `noise.c` 4 ms workload had a P99 of 7.1 ms on one day) and says small overlapping differences mean little. Pumpkin and Sanguinite both report host steal; the 84-run JVM benchmark pinned cores.
8. **Keep the builds you measured.** Nightly builds disappear: Sanguinite could not re-measure Pumpkin's walking-bot rows because the pinned Pumpkin nightly was no longer downloadable. Pin downloads by SHA-256 and commit hashes, and keep raw JSON receipts.
9. **Don't count throughput from a server that cannot keep up.** Exclude or flag figures below 19 TPS; a starving server can look "cheaper per unit work".
10. **Use an A/A or repeat control.** Blood-benchmarks gates headline suites with A/A runs and reports intervals and `NOISY` rows. Even a simple same-server-repeat control shows whether your harness can resolve the differences you intend to claim.
11. **Do not compare a tuned native server with a default Java server.** Give Java Aikar's flags, a modern JDK (25), compact object headers, and optionally ZGC; give Blood its best build flags (`blood --release --lto=thin`, and whatever full-LTO / x86-64-v3 option the project supports), and record all of them.
12. **Run-to-run variance.** More than one run is mandatory: Sanguinite uses three where possible, the GC benchmark uses three repeats, and blood-benchmarks demands at least 10 for microbenchmarks. Report median plus min-max range, not a single best value.

## Resources

**Blood and Blood server examples**

- **Blood homepage** — <https://blood-lang.org/> — headline performance claims (bgrep, JSON, zlib, images, WASM size) and language features.
- **Blood repository** — <https://github.com/anomalyco/blood> — source, docs, release information, and bench directory.
- **blood-benchmarks repo** — <https://github.com/anomalyco/blood-benchmarks> — reproducible comparison suite with receipts, tiers, scoreboards, and admitted losses.
- **blood-benchmarks methodology** — <https://github.com/anomalyco/blood-benchmarks/blob/main/METHODOLOGY.md> — conformance, fairness contract, metrics, ABBA/receipt rules.
- **blood-benchmarks README** — <https://github.com/anomalyco/blood-benchmarks/blob/main/README.md> — per-suite numbers, noise/unqualified disclosures, harness details.
- **Blood WASM benchmark README** — <https://github.com/anomalyco/blood/blob/dev/bench/wasm/README.md> — six-workload WASM duel, reproduction steps, size results.
- **HTTP Arena: Blood** — <https://http-arena.com/frameworks/blood> — third-party HTTP benchmark entries and profiles for Blood engines.
- **Sanguinite repo** — <https://github.com/magndotcc/sanguinite> — Blood-written Minecraft server (internal name `bmc`), README summary numbers and feature status.
- **Sanguinite BENCHMARKS.md** — <https://github.com/magndotcc/sanguinite/blob/main/docs/BENCHMARKS.md> — full server-vs-Pumpkin/Calcite/Mojang methodology, results, profiles, and "what is not comparable".
- **nearbycoder/bloodcraft SERVER.md** — <https://github.com/nearbycoder/bloodcraft/blob/main/docs/SERVER.md> — same-name, unrelated Blood game's server measurements; useful only as a contrast and name-collision warning.

**Published server benchmarks and methodology**

- **Pumpkin benchmarks docs** — <https://docs.pumpkinmc.org/about/benchmarks> — Pumpkin vs Paper/Folia tiers, hardware, metrics definitions, config files, caveats.
- **Pumpkin repo** — <https://github.com/Pumpkin-MC/Pumpkin> — Rust Minecraft server source.
- **Calcite benchmarks** — <https://calcitemc.com/benchmarks> — worldgen, joining, flying, pregen, light benchmarks across Calcite/Pumpkin/C2ME/Paper/Vanilla.
- **Calcite repo** — <https://github.com/ellipog/calcite> — Calcite server source.
- **Valence repo/README** — <https://github.com/valence-rs/valence> — Rust server framework; "thousands of players" claim and current status.
- **Valence many_players benchmark** — <https://github.com/valence-rs/valence/blob/main/benches/many_players.rs> — divan benchmark with 3,000 mock clients.
- **Minestom: when to use** — <https://minestom.net/docs/when-to-use> — Minestom design goals, advantages and limitations.
- **Minestom JMH benchmarks** — <https://github.com/Minestom/Minestom/tree/master/jmh-benchmarks> — microbenchmark module (codecs, collision, commands, network, threads, timers, etc.).
- **Minestom TickMonitor Javadoc** — <https://javadoc.minestom.net/net.minestom.server/net/minestom/server/monitoring/TickMonitor.html> — Minestom tick/acquisition time metric API.
- **EscapeFromCraftov Paper-vs-Minestom benchmark** — <https://github.com/Inf-Network/EscapeFromCraftov/blob/main/docs/benchmarks/README.md> — third-party, small, explicitly non-generalisable lobby benchmark (Chinese text).
- **PaperMC Aikar's flags** — <https://docs.papermc.io/paper/aikars-flags> — official recommended G1 flags, memory advice, GC logging, explanations.
- **PaperMC profiling guide** — <https://docs.papermc.io/paper/profiling> — Paper's guidance on spark and Timings.
- **brucethemoose flags benchmarks** — <https://github.com/brucethemoose/Minecraft-Performance-Flags-Benchmarks> — individually benchmarked JVM flags for Minecraft, ZGC/G1/Shenandoah notes.
- **brucethemoose benchmark harness notes** — <https://github.com/brucethemoose/Minecraft-Performance-Flags-Benchmarks/blob/main/Benchmarks.md> — Benchmark.py workflow, fake players/forceload, setup notes.
- **mcserver-jvm-benchmark** — <https://github.com/lwzhenglittle/mcserver-jvm-benchmark> — 84-run Paper 26.2 Java 25 GC/runtime benchmark with Mineflayer bots and reproducibility scripts.
- **JEP 519: Compact Object Headers** — <https://openjdk.org/jeps/519> — JDK 25 product feature; SPECjbb2015 figures and flag details.
- **JEP 439: Generational ZGC** — <https://openjdk.org/jeps/439> — JDK 21 generational ZGC goals (sub-millisecond pauses, low overhead).

**Load-testing tools and guides**

- **SoulFire stress-testing guide** — <https://soulfiremc.com/blog/stress-testing-minecraft-servers> — TPS/MSPT thresholds, staged bots, Spark commands, JVM GC/flags, test phases, SoulFire usage.
- **SoulFire: increase load in stages** — <https://soulfiremc.com/docs/testing/load-test> — baseline, one bot, batches, stop condition, recovery steps.
- **SoulFire: test overview** — <https://soulfiremc.com/docs/testing> — workload selection, separate machines for target and load generator.
- **SoulFire: record results** — <https://soulfiremc.com/docs/testing/results> — what to record, repeating runs, cleanup.
- **SoulFire repo** — <https://github.com/soulfiremc-com/SoulFire> — real-client bot software source and releases.
- **MC-Stress repo** — <https://github.com/OnlyDehBest/MC-Stress> — Rust raw-protocol swarm with dashboard and breaking-point detection.
- **minecraft-stress-tester repo** — <https://github.com/dodoflix/minecraft-stress-tester> — Node/Mineflayer swarm and CLI/GUI.
- **minecraft-stress-tester metrics docs** — <https://github.com/dodoflix/minecraft-stress-tester/blob/master/docs/metrics.md> — formulas/caveats for TPS estimate, latency, connection funnel, throughput, kicks.
- **ServerStressTest repo** — <https://github.com/Claniel/minecraft-server-stress-test> — Paper/Purpur fake-player stress plugin and sample reports.
- **Mineflayer repo** — <https://github.com/PrismarineJS/mineflayer> — JavaScript bot API.

**Profilers**

- **Spark command usage** — <https://spark.lucko.me/docs/Command-Usage> — profiler, allocation profiling, health, ping, TPS commands and flags.
- **Spark: TPS and MSPT** — <https://spark.lucko.me/docs/guides/TPS-and-MSPT> — definitions of TPS, MSPT, min/max/median/P95.
- **Spark: finding lag spikes** — <https://spark.lucko.me/docs/guides/Finding-lag-spikes> — `/spark tickmonitor` and `--only-ticks-over`.
- **Spark vs other tools** — <https://spark.lucko.me/docs/misc/spark-vs-others> — sampling vs instrumentation, comparison with Timings/WarmRoast.
- **Spark repo** — <https://github.com/lucko/spark> — async-profiler (native) and Java engine descriptions, heap/GC/health features.
- **FlameGraph repo** — <https://github.com/brendangregg/FlameGraph> — perf record/script and flamegraph generation workflow.
- **flamegraph-rs** — <https://github.com/flamegraph-rs/flamegraph> — one-command flamegraph generation; lld/mold `--no-rosegment` caveat.
- **samply** — <https://github.com/mstange/samply> — CPU sampling profiler with Firefox Profiler UI; perf event permissions.

## Open questions

- **What Minecraft version and protocol will Coagulate target, and when can third-party bots connect?** Sanguinite targets 26.4.1/protocol 779; MC-Stress covers 1.20.2-26.4.1; SoulFire uses Fabric + ViaFabricPlus. Coagulate's target version determines which off-the-shelf tools work without patches.
- **Will Coagulate expose a tick metric and a `/tick query` equivalent early?** Without it, benchmarks must rely on external CPU sampling or client-side estimates, which are weaker.
- **What is Coagulate's threading model?** Single global tick thread like Vanilla/Paper, or region threads like Folia/Pumpkin? This decides whether benchmarks should include multi-region workloads and how "MSPT" is defined (global vs per-region).
- **What is the full set of Blood build options and their effect?** Sanguinite uses `BMC_LTO=full` and says builds without it can be up to a fifth slower; Blood's public benchmarks mention `blood --release` (LLVM -O3) and `--release --lto=thin`. Does Blood support full LTO, PGO, or symbol builds in the same way? [Unverified for Coagulate's setup.]
- **Does Blood have built-in profiling or DWARF/perf-map support?** Sanguinite built its own sampling tool (`tools/size/sample`). Whether Coagulate can rely on `perf`/`samply` out of the box, or needs a similar custom profiler, is unknown.
- **Which Java baseline will reviewers accept as "fair"?** Aikar G1 with pre-touched heap, dynamic heap, or Java 25 + ZGC? Recommend reporting J1/J2/J3 side by side; the choice of memory policy changes the story substantially.
- **How do we compare against feature-incomplete servers without misleading readers?** Sanguinite/Pumpkin both warn that missing mechanics reduce overhead. Should Coagulate publish a parity matrix per workload and mark workload N/A where a server lacks the mechanic?
- **Can we get a truly independent benchmark?** All prominent server comparisons so far are self-published or project-adjacent. An external run by a third party (or at least an adversarial reproduction by someone else) would carry more weight.
- **Does Coagulate need a custom swarm, or is adapting MC-Stress/mineflayer enough?** This depends on protocol compatibility and how much behaviour Coagulate supports (chunk acknowledgements, teleports, resource packs, reconfiguration, etc.).
- **What soak-test duration is needed?** SoulFire recommends 4-8 hours at 50-75% load for endurance; Sanguinite's multi-hour soak of its experimental idle-memory-to-disk setting saw one unreproduced 29 s standstill. Coagulate should budget an overnight or longer run before making memory claims.
- **Name collision resolution:** this project is "Coagulate" (Minecraft server rewrite), distinct from `nearbycoder/bloodcraft` (Blood sandbox game). Avoid citing that project's server numbers for Minecraft claims.

## Recommendations for Coagulate

1. **Make benchmarking a first-class project tool from day one.** Create `tools/bench/` with a `run` command, pinned server downloads (SHA-256), bot swarm, scenario definitions, raw JSON receipts, and generated Markdown tables. Copy the structure of Sanguinite (`tools/bench/run`, `swarm.mjs`, `start-check`, `tick-check`, `noise.c`) and the receipt discipline of `anomalyco/blood-benchmarks` (commit, compiler version, flags, machine, kernel, raw samples, noise markers).
2. **Instrument Coagulate for self- and external measurement.**
   - Track tick duration (P50/P95/P99/max and ticks over 50 ms) in the server and expose it through an admin command/status file (equivalent of `/tick query`).
   - Ensure the process is easy to measure externally: /proc RSS/PSS, CPU time, and symbols for `perf`/`samply`.
   - Add a startup log line that clearly means "world ready and players can join", separate from "port open/listening".
3. **Use a two-tier bot strategy.**
   - **Tier 1 (CI/scale):** a raw-protocol swarm modeled on Sanguinite's `swarm.mjs`, or MC-Stress once the protocol matches. Bots should parse frame lengths, decode only what they must answer, and measure their own CPU and tick lateness.
   - **Tier 2 (acceptance):** real-client bots (SoulFire with an appropriate version, or actual vanilla clients for smoke tests) on a separate machine. Use it to validate that tier-1 findings match real client behaviour.
   - Until Coagulate speaks the vanilla protocol, build a minimal in-repo bot client and clearly label results "internal probe, not vanilla-client validated".
4. **Adopt this initial workload matrix.**

| Priority | Workload | Main metrics | Notes |
| :--- | :--- | :--- | :--- |
| **P0 (every perf-relevant PR)** | Idle 15 s; 10 and 50 bots walking in mixed directions; 1,000 cows around one player; 200 simultaneous joins; one player in new terrain at view 32; 200 bots + mobs walking. | Tick P50/P99, external CPU/tick, RSS/PSS, chunks/s and CPU/chunk, joins/s, bots' CPU/lateness. | Short (~seconds to a minute each); compare to a stored baseline by turns; fail on a threshold (cf. Sanguinite's 25% tick regression gate). |
| **P1 (release)** | Full matrix vs Paper/Folia (J1/J2/J3), vanilla (J4), Pumpkin and Calcite (J5): all P0 workloads plus 50/200/500 bots spread and crowded, 48-player three-town scene, flying at 25x/100x, pre-generated vs new world, memory soak. | All metrics in section 1; medians and ranges over at least 3 runs; per-workload parity notes. | Run interleaved A/B/B/A per server pair; throw out runs with high host steal or bot saturation. |
| **P2 (deep-dive)** | Breaking-point sweeps (MC-Stress), 4-8 h endurance, GC/JIT comparison (cold vs 10 min warmup vs 30 min), network bandwidth caps, protocol/network profiling, crash-safety tests. | Memory slope over time, GC pauses, tail latency, kick/reconnect behaviour, recovery time. | Schedule before launches; keep raw profiler outputs. |
| **Out of scope for speed claims** | Feature-incomplete scenes, correctness-only comparisons, microbenchmarks (JSON/NBT/compression) isolated from server work. | — | Keep microbenchmarks separate and report them as such. |

5. **Fix the Java reference configurations now and never re-litigate silently.** Publish exact Paper/Folia versions, Java vendor/version, heap (`-Xms`/`-Xmx`), whether `-XX:+AlwaysPreTouch` is on, GC flags, and compact-headers state. Include at least **Aikar G1 with pre-touched heap (J1)**, **dynamic heap (J2)** and **Java 25 ZGC (J3)**; report Vanilla (J4) separately for cold start and parity. Never compare Coagulate's tuned build with a default-flag Paper server.
6. **Report cold and warm results separately.** For native servers "cold" is nearly the whole story; for Java, publish both "fresh start to playable" and "after 10 minutes of warm-up + 10 minutes measurement". This protects Coagulate from the criticism that JVM numbers are unfair to Java, and is the honest reading of Sanguinite's own caveat.
7. **Adopt Spark's tick-tail discipline as the standard for lag claims.** For every "no lag" claim, require P99 MSPT, percentage of ticks over 50 ms, and a profiled root cause for outliers. For Java use `/spark tickmonitor` and `--only-ticks-over`; for Coagulate add equivalent tail-only sampling or a tick threshold log.
8. **Profile every tier with native tooling, and keep profiles alongside numbers.** For Coagulate: `perf record -F 99 -g` + FlameGraph or `samply record`; `perf stat -e cycles:u,instructions:u`; plus internal sample stacks if available. Compare function shares within Coagulate over time, not against Java frames. For Java: Spark reports and GC logs. Publish the profile command and the workload with each result.
9. **Use an explicit parity and validity gate for each run.** Before timing, assert server version, view/sim distance, compression level and threshold, world seed and pregeneration, gamerules, plugin/mod list, and bot success. During measurement, check bot CPU/lateness, login failures, kicks, host steal, and whether bots completed the intended work. Mark or discard invalid runs; never hide them.
10. **Set statistical rules and stick to them.** Three to five interleaved runs per comparison (more for micro decisions), report median and range, and require non-overlapping ranges or a paired analysis before claiming a win. Keep an A/A control once per release. Record host noise on every run. Do not publish single-run differences as findings.
11. **Publish a "what is not comparable" section with every public benchmark.** Borrow Sanguinite's headings: missing mechanics, self-reported tick semantics, start vs playable, under-loaded servers looking cheap, terrain correctness not checked, and which builds vanished. This is how the strongest public Blood benchmark earns trust despite small runs and noise.
12. **Plan a regression budget.** Sanguinite's full run is about 80 minutes; short runs (`--runs 1 --bots 50 --seconds 10`) give a first idea in minutes. Structure Coagulate the same way: quick smoke/regression suite for commits, full suite for releases, long soak for milestones. Keep all three in the same harness so failures are comparable.

```mermaid
flowchart TD
  A["Pin builds and SHA-256<br/>same MC version and config"] --> B["Parity smoke tests<br/>(jars/bots, seed, mechanics)"]
  B --> C{"World fixture:<br/>pre-generated or new terrain?"}
  C -->|steady-state| D["Reset pre-generated world"]
  C -->|chunk-gen| E["Fresh world, fixed seed"]
  D --> F["Cold start record + Java warm-up<br/>(10 min) or native short stabilization"]
  E --> F
  F --> G["Staged bot load<br/>0, 1, 10, 25, 50, 100, 200, 500<br/>hold each 10-15 min"]
  G --> H["Collect: tick P50/P95/P99, external CPU/tick,<br/>RSS/PSS, throughput, kicks, bot health, host noise"]
  H --> I["2-min profile per stage<br/>(Spark on Java; perf/samply on Blood)"]
  I --> J{"Any invalid run?<br/>bot saturation, host steal, missing work"}
  J -->|yes| K["Record and discard or retry"]
  J -->|no| L["Interleaved ABBA repeats<br/>(3-5 runs per server)"]
  L --> M["Report median + range + caveats"]
```