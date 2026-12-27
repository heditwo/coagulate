# 09 — Headless Clients and Proxies for Driving a Minecraft Server Under Test

*Research date: 26 December 2026. Scope: tools that can drive a Minecraft: Java Edition server in scripted end-to-end (E2E) tests. Status changes quickly during the 26.x release series.*

## Summary

- **The target is moving.** The latest Java Edition release is **26.4.1** (17 December 2026, protocol **779**); 26.4 is protocol 778. Any test stack must pin the exact protocol, not "latest".
- **Best pairing today:** **Azalea git main** (0.18.0+mc26.4.1, protocol 779) for high-level gameplay bots, plus **MCProtocolLib 26.4.1-SNAPSHOT** for wire-level protocol tests. These are two independent implementations, which reduces the risk of the client library sharing a wrong assumption with the server.
- **mineflayer 4.39.1** and **node-minecraft-protocol 1.68.0** are the most ergonomic scripting tools, but their latest releases stop at **26.1**. 26.4 and 26.4.1 support exist only in open PRs. The 26.4 gameplay PR reports passing 26.4.1 tests on Paper, but is unmerged and pins forks.
- **HeadlessMC** can run the real vanilla client without a display, but its released automation mods (HMC-Specifics and MC-Runtime-Test) stop at **26.3**. Use it for periodic real-client smoke tests, not per-commit gating yet.
- **Proxies and loggers:** **ViaProxy 3.5.1** supports 26.4.1 at both ends and can bridge a 26.1-only mineflayer to a 26.4.1 server, but translation hides protocol bugs. **SniffCraft** is the practical modern packet logger. **pakkit** (stuck at 1.20.1) and **prismarine-proxy** (WIP, open decode bug) are not suitable as 26.4.1 test infrastructure.

## Key findings

### Version baseline and support matrix

Mojang's manifest lists 26.4.1 as the latest release. MCProtocolLib's `feature/26.4` branch and Azalea's main branch both declare protocol 779 for 26.4.1; the published Azalea 0.17.0 crate for 26.4 declares 778.

Legend: **Yes** = released and usable for 26.4.1; **Partial** = supported only on a branch, snapshot, or unreleased version; **No** = not supported.

| Tool | Latest stable | Stable target | 26.4.1 support (26 Dec 2026) | Main caveat |
|---|---|---|---|---|
| mineflayer | 4.39.1 (13 Dec 2026) | MC 1.8–26.1 | **No**; open PRs #4261 and #4263 | High-level JS bot, but no released 26.2+ support |
| node-minecraft-protocol (`minecraft-protocol`) | 1.68.0 (27 Aug 2026) | MC 1.7.10–26.1 | **No**; open PRs #1560, #1567, #1561 | Raw packet library; no gameplay model |
| MCProtocolLib | 26.3-4 (Maven, 12 Nov 2026) | MC 26.3 | **Partial**; `26.4.1-SNAPSHOT` from unmerged `feature/26.4` | Low-level library; GitHub Releases page is stale |
| Azalea | 0.17.0+mc26.4 (crates.io, 13 Dec 2026) | MC 26.4 (protocol 778) | **Partial**; git main is 0.18.0+mc26.4.1 (protocol 779) | No 26.4.1 crate release; Rust nightly; API churn |
| HeadlessMC | 3.0.0-RC9 (16 Nov 2026) | Version-independent launcher | **Partial**; vanilla launch expected, not verified here; automation mods stable only to 26.3 | Heavy real-client path; automation lags |
| prismarine-proxy | 1.2.0 (30 Mar 2026) | Inherits nmp (26.1 ceiling) | **No** | WIP; one proxy class; open decode bug |
| pakkit | build 98 (26 Jun 2023) | MC 1.20.1 | **No** | Effectively dormant since 2023 |
| SniffCraft | release dated 13 Dec 2026 | MC 26.4 | **Partial**; master adds 26.4.1 on 17 Dec; release asset predates that commit | GPL-3.0; capture tool, not an assertion framework |
| ViaProxy | 3.5.1 (17 Dec 2026) | Translation proxy for clients 1.7.2–26.4.1 and servers 1.0–26.4.1 | **Yes** (translation only, not a client) | Hides native protocol defects |
| Peel | No releases; early source | MC 1.20–26.3 | **No** | Promising vanilla-diff tool; no 26.4.x |

### mineflayer and node-minecraft-protocol (JavaScript)

- **mineflayer 4.39.1** documents support for **1.8 through 26.1** and declares Node.js >=22 in its package. It provides block and entity tracking, physics and movement, inventory and crafting, digging and building, and chat. For test servers, `createBot({ host, username, auth: 'offline', version: '26.1' })` is the supported path. Pin `version`; letting it guess against a 26.4.1 server does not make 26.4.1 packets work.
- **node-minecraft-protocol** (npm package `minecraft-protocol`) **1.68.0** documents support through **26.1**. It parses and serializes packets, creates clients and servers, and handles authentication, encryption, compression, and server-list pings. It has no world model or physics; mineflayer is built on it.
- **26.4/26.4.1 work is in open PRs.** For node-minecraft-protocol: #1560 (26.4 scaffold), #1567 (26.4.1 scaffold), and #1561 (26.4 login, compression, entity movement). For mineflayer: #4261 (26.4 scaffold) and #4263 (26.4 gameplay, targeting the `pc26_4` branch). Earlier 26.2 and 26.3 support is also still in open PRs (#3926, #4124).
- **What #4263 claims:** its author reports that 18 offline gameplay packet tests pass on both 26.4 and 26.4.1, and that a live Paper 26.4 check covered chat, a teleport correction, placing and digging a barrel, taking a diamond, editing a sign, and reading an armor stand's glowing flag. The PR pins fork revisions of node-minecraft-protocol, prismarine-chunk, prismarine-item, prismarine-windows, and prismarine-physics while companion changes are reviewed. Treat this as **self-reported and unreleased**, not as support in 4.39.1.
- **Useful test assets:** mineflayer's external-test harness launches a real vanilla server for each tested version and runs scenarios such as chat, digging and building, block placement, inventory, crafting, beds, and furnaces. It also has a `TRACE=<file>` JSONL packet logger in `test/common/trace.js`. Both are test-harness code, not stable public APIs, and the harness is built around vanilla jars. Use them as a scenario catalogue and pattern to adapt, not as a Coagulate runner.

**Assessment:** if Coagulate targets 26.1, mineflayer is the best high-level scripting client. For 26.4.1, it is not usable from a stable release today.

### MCProtocolLib (Java)

- **Maven is the source of truth for versions.** The OpenCollaboration Maven metadata lists `26.3-4` as the latest release (last updated 12 November 2026). The GitHub Releases page is stale at `1.21.4-1`. Snapshot metadata lists **`26.4.1-SNAPSHOT`**, last updated 26 December 2026.
- **The snapshot comes from an unmerged branch.** `master` is on the 26.3 protocol; `feature/26.4` is 30 commits ahead and 2 behind `master` (head `763649b` at research time). It declares protocol version 779 and Minecraft version "26.4.1" in `MinecraftCodec`. Treat snapshot artifacts as mutable and pin or mirror the exact build used by CI.
- **It is a protocol library, not a bot.** It handles client and server sessions, encryption, compression, authentication, and login/configuration listeners. Offline clients can use `new MinecraftProtocol("username")`. The example is a small server plus a status/ping client, not a movement or world-simulation bot. Walking, digging, inventory clicks, and chat assertions must be written as packet sequences.
- **Best use:** wire-level tests in JUnit: status ping, handshake, login success and failure, configuration phase (registries, known packs, tags), keepalive, and representative play packets. It is also well suited to malformed or boundary packets. Keep it separate from gameplay tests driven by a high-level bot.

### Azalea (Rust)

- **Support is split between crate and git.** The latest crates.io release is **0.17.0+mc26.4** (13 December 2026), protocol **778**. The `main` branch is version **0.18.0+mc26.4.1**, declares protocol **779**, and its README states "Currently supported Minecraft version: 26.4.1". The changelog lists the 26.4.1 update under **Unreleased**, so no 26.4.1 crate exists yet. For 26.4.1, pin a git revision (main was `2eb043f` on 22 December 2026); for 26.4, the published crate is the less volatile choice.
- **Capabilities:** bot client with an ECS event model, physics, pathfinder, mining, block interaction, inventories, entity attacks, and swarms for many bots. `Account::offline("bot")` works for offline test servers. The repo includes a `packet_logger` example and a handshake proxy example, and it supports Bevy plugins.
- **Caveats:** requires Rust nightly, the README warns that many parts are unfinished and will receive breaking changes, and the project is maintained primarily by one person. There is no multi-version support by design; older-server compatibility is handled separately through ViaProxy with `azalea-viaversion`. Some physics features (entity pushing, sprint swimming) are noted as incomplete.
- **Best use:** the current best fit for scripted high-level gameplay against 26.4.1, provided CI pins a revision and accepts some upgrade churn.

### HeadlessMC (real client, headless)

- **Launcher:** HeadlessMC **3.0.0-RC9** (16 November 2026) runs on Java 25 and launches vanilla, Fabric, Forge, and NeoForge clients without a display. Launch options include `--offline`, `--headless` (`-lwjgl`), and `--server`; profiles, servers, and mods are managed from its shell. The docs state it does not depend on a specific Minecraft version, so launching vanilla 26.4.1 is expected. **Not verified:** this research did not launch a 26.4.1 client.
- **Scripted control requires an in-game mod.** HMC-Specifics provides commands from the HeadlessMC shell: `connect`, `key`, `msg`, `/`, `gui`, `click`, `text`, `close`, `respawn auto`, `metrics --json`, and `quit`. Its latest release, `26.3-latest` (6 October 2026), supports **26.1–26.3**. The repo has `version-26.4` and `version-26.4.1` branches, but no matching release.
- **CI runner support also stops at 26.3.** MC-Runtime-Test v5.1.0 (13 December 2026) runs a headless client and Minecraft GameTests in CI, but its supported-versions table lists **26.1–26.3**, not 26.4.x.
- **Operational notes:** this is a full client with assets, libraries, Java 25, and a real process lifecycle, so it is much heavier than a protocol bot. HeadlessMC's README states that offline accounts may only be used to run the game headlessly in CI/CD pipelines, and normal use requires a validated account.
- **Best use:** a periodic or nightly smoke lane for real-client behaviour that bots do not model, such as resource-pack handling, client-side state, or GUI flows. Do not make it the primary per-commit test driver yet.

### Proxies, bridges, and packet loggers

- **ViaProxy 3.5.1** (17 December 2026) is a standalone Java proxy that supports client versions 1.7.2–26.4.1 and server versions 1.0–26.4.1. It can be configured by GUI, `viaproxy.yml`, or CLI. It is the practical way to connect a 26.1-only mineflayer to a 26.4.1 Coagulate server while waiting for #4261/#4263. It translates protocols, so a passing bridged test is evidence about the 26.1-visible behaviour, not proof that Coagulate implements native 26.4.1 correctly. The specific 26.4.1-to-26.1 translation for each scenario is unverified here.
- **SniffCraft** is a C++ man-in-the-middle proxy and packet logger with a GUI or `--headless` mode. It logs packet names or full contents, supports offline and online authentication, can write session files, and can run as a pure proxy with logging disabled. Its README claims all official releases 1.8–26.4.1; a master commit on 17 December 2026 (`4385f78`) adds 26.4.1. The latest binary release is dated 13 December 2026, before that commit, so a 26.4.1 binary was not confirmed. It is GPL-3.0; invoke it as an external tool rather than linking it into Coagulate's code.
- **Library-based capture proxies:** Azalea ships a `packet_logger` example (built on its handshake proxy) that writes `.txt` logs and is on the 26.4.1 main branch. node-minecraft-protocol has an older `examples/proxy` script with a `--dump` option, tied to node-minecraft-protocol's released 26.1 ceiling. Both are starting points for a custom proxy, not complete test tools.
- **prismarine-proxy 1.2.0** (30 March 2026) is still a WIP library. It contains only `InstantConnectProxy`; its README describes a roadmap rather than a finished proxy framework. It depends on node-minecraft-protocol and minecraft-data, so its practical version ceiling is node-minecraft-protocol's. Open issue #45 reports a `cookie_request` decode failure on 1.21.4, with later confirmations. Not recommended for 26.4.1 infrastructure.
- **pakkit**'s last release is build 98 from June 2023. Its last protocol-support commit added 1.20/1.20.1 support in June 2023, and its last code commit was December 2023. Open issue #112 asks for 1.20.1+ support. It is a legacy GUI visualiser, not a 26.x tool.
- **Peel** is an early-stage packet analyser, source-only and without releases at research time. It captures offline-mode sessions for Minecraft 1.20–26.3, groups packets by client tick from 1.21.2, and diffs against vanilla reference traces with `peel diff --fail-on behaviour`; it also supports unattended capture with `peel capture -- <command>`. Its approach is a strong fit for server conformance testing, but it has no 26.4.x support yet.

### Best-fit assessment

| Test need | Best current choice | Why / constraint |
|---|---|---|
| High-level gameplay scenarios on 26.4.1 | Azalea, git main pinned | Only high-level bot found with protocol 779 in this survey; Rust nightly, API churn, no crate release |
| High-level gameplay on 26.1 | mineflayer 4.39.1 | Mature JS API and scenario suite; cannot natively speak 26.4.1 |
| Wire-level conformance, malformed packets, packet fixtures | MCProtocolLib 26.4.1-SNAPSHOT; alternatively Azalea protocol | Exact protocol 779 and low-level control; snapshot/unmerged branch, custom packet logic required |
| Packet capture and debugging | SniffCraft headless (master for 26.4.1) or Azalea `packet_logger` | Ready capture path; SniffCraft binary lags its 26.4.1 commit; capture is not assertion |
| Packet-level diff against vanilla | Peel (only through 26.3) | Automated behavioural diff; early, no 26.4.x yet |
| Temporary 26.1 bot against a 26.4.1 server | ViaProxy 3.5.1 + mineflayer | Supports both ends; translation masks native protocol defects |
| Real-client fidelity | HeadlessMC + vanilla 26.4.1 | Actual client; heavy, and automation mods are released only through 26.3 |
| Legacy visual inspection | pakkit or prismarine-proxy | Not recommended: stale or WIP |

**Confidence and caveats.** The 26.4/26.4.1 gameplay results in mineflayer #4263 are the PR author's claims and were not independently reproduced here. HeadlessMC's ability to run 26.4.1 vanilla and SniffCraft's 26.4.1 release binary were not executed or confirmed. ViaProxy's 26.4.1-to-26.1 translation was not run. None of the tools surveyed documents Blood bindings; plan on external processes or libraries in other languages.

## Resources

- [Mojang version manifest v2](https://piston-meta.mojang.com/mc/game/version_manifest_v2.json) — authoritative release list; shows 26.4.1 as the latest release on 17 December 2026.
- [mineflayer README](https://github.com/PrismarineJS/mineflayer/blob/master/docs/README.md) — supported versions (1.8–26.1) and high-level bot API overview.
- [mineflayer on npm](https://www.npmjs.com/package/mineflayer) — published version 4.39.1.
- [mineflayer PR #4261](https://github.com/PrismarineJS/mineflayer/pull/4261) — open 26.4 scaffold PR.
- [mineflayer PR #4263](https://github.com/PrismarineJS/mineflayer/pull/4263) — open 26.4 gameplay PR with self-reported 26.4.1 results.
- [mineflayer external tests](https://github.com/PrismarineJS/mineflayer/blob/master/test/externalTest.js) — harness that launches real vanilla servers and runs gameplay scenarios.
- [mineflayer trace helper](https://github.com/PrismarineJS/mineflayer/blob/master/test/common/trace.js) — JSONL packet and model trace used by the test harness.
- [node-minecraft-protocol README](https://github.com/PrismarineJS/node-minecraft-protocol/blob/master/docs/README.md) — supported versions and raw client/server documentation.
- [node-minecraft-protocol PR #1560](https://github.com/PrismarineJS/node-minecraft-protocol/pull/1560) — open 26.4 scaffold PR.
- [node-minecraft-protocol PR #1567](https://github.com/PrismarineJS/node-minecraft-protocol/pull/1567) — open 26.4.1 scaffold PR.
- [node-minecraft-protocol PR #1561](https://github.com/PrismarineJS/node-minecraft-protocol/pull/1561) — open 26.4 login, compression, and entity-movement changes.
- [node-minecraft-protocol proxy example](https://github.com/PrismarineJS/node-minecraft-protocol/tree/master/examples/proxy) — minimal proxy and packet-dump example.
- [MCProtocolLib repository](https://github.com/GeyserMC/MCProtocolLib) — README, example, and source.
- [MCProtocolLib release metadata](https://repo.opencollab.dev/main/org/geysermc/mcprotocollib/protocol/maven-metadata.xml) — latest Maven release is 26.3-4.
- [MCProtocolLib snapshot metadata](https://repo.opencollab.dev/maven-snapshots/org/geysermc/mcprotocollib/protocol/maven-metadata.xml) — includes 26.4.1-SNAPSHOT.
- [MCProtocolLib `feature/26.4` MinecraftCodec](https://github.com/GeyserMC/MCProtocolLib/blob/feature/26.4/protocol/src/main/java/org/geysermc/mcprotocollib/protocol/codec/MinecraftCodec.java) — declares protocol 779 and Minecraft 26.4.1.
- [Azalea repository](https://github.com/azalea-rs/azalea) — README, supported version, features, and plugin list.
- [Azalea on crates.io](https://crates.io/crates/azalea) — latest published crate is 0.17.0+mc26.4.
- [Azalea changelog](https://github.com/azalea-rs/azalea/blob/main/CHANGELOG.md) — 0.17.0 targets 26.4; Unreleased section updates to 26.4.1.
- [Azalea packet_logger example](https://github.com/azalea-rs/azalea/blob/main/azalea-protocol/examples/packet_logger.rs) — packet-logging proxy built with azalea-protocol.
- [HeadlessMC repository](https://github.com/headlesshq/headlessmc) — launcher README and requirements.
- [HeadlessMC documentation](https://headlesshq.github.io/headlessmc/) — installation, launch options, server management, and specifics.
- [HeadlessMC releases](https://github.com/headlesshq/headlessmc/releases) — 3.0.0-RC9 release.
- [HMC-Specifics](https://github.com/headlesshq/hmc-specifics) — in-game runtime command mod; support table 26.1–26.3.
- [MC-Runtime-Test](https://github.com/headlesshq/mc-runtime-test) — CI client and GameTest runner; support table 26.1–26.3.
- [ViaProxy repository](https://github.com/ViaVersion/ViaProxy) — supported client/server versions and configuration instructions.
- [ViaProxy v3.5.1 release](https://github.com/ViaVersion/ViaProxy/releases/tag/v3.5.1) — adds Minecraft 26.4.1 client and server support.
- [SniffCraft](https://github.com/adepierre/SniffCraft) — proxy and packet logger with headless mode and version support.
- [prismarine-proxy](https://github.com/PrismarineJS/prismarine-proxy) — WIP proxy library and roadmap.
- [prismarine-proxy issue #45](https://github.com/PrismarineJS/prismarine-proxy/issues/45) — open `cookie_request` decode failure.
- [pakkit](https://github.com/Heath123/pakkit) — legacy Electron packet monitor.
- [pakkit issue #112](https://github.com/Heath123/pakkit/issues/112) — open request for 1.20.1+ support.
- [Peel](https://github.com/PommeMC/Peel) — early-stage packet analyser, timeline viewer, and vanilla diff tool.

## Open questions

- **What Minecraft version range must Coagulate support?** A commit-only 26.4.1 target allows a pinned Azalea main plus MCProtocolLib snapshot. Supporting 26.1 through 26.4.1 multiplies client pins and may make a bridge or a second bot version necessary.
- **When will upstream releases catch up?** Specifically: will mineflayer #4261/#4263 and node-minecraft-protocol #1560/#1567/#1561 merge and ship? Will Azalea publish 0.18.0+mc26.4.1? Will MCProtocolLib merge `feature/26.4` and release 26.4.1? These determine whether a "released artifacts only" policy becomes practical.
- **Will tests need online-mode accounts?** Login, chat signing, skins, and some transfer paths differ in online mode. If those flows matter, account provisioning and CI handling become part of the test design; all simple offline bots bypass that complexity.
- **How much client fidelity is required?** If protocol and server-state checks are enough, bots and packet tests cover the critical path. If rendering, mod loading, resource packs, or Minecraft GameTests matter, HeadlessMC needs its own lane and possibly Xvfb or renderer setup.
- **What runtimes and toolchains is Coagulate willing to carry in CI?** The recommended combination adds Rust nightly, Java, and optionally Node.js. A single-runtime harness is possible but requires either accepting a less mature client (Azalea protocol only) or waiting for mineflayer 26.4.x.
- **Is in-process harness integration possible in Blood?** The surveyed clients are Rust, Java, Node.js, and C++. If Blood can call native libraries or manage subprocesses cleanly, a closer integration might be possible; otherwise plan on black-box test drivers over TCP and process exit codes.
- **Can Coagulate expose test hooks?** Console or RCON commands, a test-only state query, deterministic world generation, fixed seeds, and tick control would let tests assert server truth instead of inferring everything from client observations.
- **Are protocol extensions needed?** If Coagulate adds custom payload channels, custom registry entries, or non-vanilla packets, check how each chosen client library handles unknown packets and whether tests need Coagulate-specific packet definitions.

## Recommendations for Coagulate

As of 26 December 2026, the best test architecture for a 26.4.1 target is **Azalea git main as the gameplay driver, MCProtocolLib 26.4.1-SNAPSHOT as the wire-level harness, HeadlessMC as a periodic real-client smoke test, and a packet-capture proxy for failure triage**.

```mermaid
flowchart LR
  subgraph CI["CI scenario runner"]
    AZ["Azalea gameplay scenarios<br/>Rust, git main pinned"]
    MP["MCProtocolLib wire tests<br/>Java, 26.4.1-SNAPSHOT"]
    MF["mineflayer scenarios<br/>Node.js"]
    HM["HeadlessMC smoke<br/>real vanilla 26.4.1 client"]
  end
  VP["ViaProxy 3.5.1<br/>optional bridge"]
  SRV[("Coagulate server<br/>MC 26.4.1, protocol 779, offline mode")]
  AZ --> SRV
  MP --> SRV
  MF -->|native after 26.4.x release| SRV
  MF -->|26.1 fallback| VP
  VP --> SRV
  HM --> SRV
```

Optional capture proxies (SniffCraft headless or Azalea `packet_logger`) are inserted in any client-to-server path for failing-test reruns.

1. **Pin every layer of the test stack.** Record the Minecraft version and protocol (26.4.1 / 779), the client library version or git commit, the MCProtocolLib snapshot timestamp, and the Coagulate build in one manifest. Do not let CI resolve "latest" automatically from npm, crates.io, or Maven snapshots; 26.x releases are frequent and train/test drift will otherwise look like server regressions.

2. **Make Azalea the primary gameplay bot for 26.4.1.** Build a small Rust scenario binary outside the server code. It should start offline Azalea clients, run named scenarios, use swarms for multi-client cases, assert bot events and state, and exit non-zero on failure. Pin a main commit (for example `2eb043f`) until a 0.18.0+mc26.4.1 crate is published. If Coagulate can temporarily pin the server to 26.4, crate 0.17.0+mc26.4 is the lower-volatility option.

3. **Use MCProtocolLib 26.4.1-SNAPSHOT only for wire-level tests.** Add a separate JUnit harness covering status ping, handshake, offline login success and rejection paths, configuration (registries, known packs, tags), keepalive, and representative play packets, including malformed and boundary cases. Pin or mirror the snapshot artifact because it comes from an unmerged branch. Keeping this separate from Azalea gives an independent protocol implementation as a cross-check.

4. **Treat mineflayer as the second, high-productivity scenario layer once 26.4.x ships.** Do not gate 26.4.1 changes on its open PR branches or pinned forks. When a 26.4.x release lands, port relevant scenarios from its external-test catalogue (chat, place/dig, inventory, crafting, containers, sleep, and so on) to Coagulate-specific cases. If a temporary 26.1 mineflayer case is unavoidable, put ViaProxy 3.5.1 in front of the server, label those jobs "bridged", and do not use them as native protocol-conformance evidence.

5. **Run HeadlessMC as a separate real-client smoke lane.** Launch the actual vanilla 26.4.1 client periodically with `--offline --server <host:port>` for CI (or a legitimate account where required), and save logs and screenshots when rendering is enabled. Add HMC-Specifics commands once a 26.4.x release appears; until then, keep this lane non-blocking. It catches client-only issues that protocol bots cannot see.

6. **Capture on failure, not on every run.** On a failed scenario, rerun the same case through Azalea `packet_logger` or SniffCraft headless and attach the trace and server log. Watch Peel for 26.4.x support; its tick-time vanilla diff with `--fail-on behaviour` is the closest available approach to automated conformance against vanilla. Run SniffCraft as an external GPL-3.0 tool rather than integrating its code, and do not invest in pakkit or prismarine-proxy.

7. **Use deterministic test mechanics.** Run the server in offline mode with a fresh flat world per job, choose an isolated port, wait for readiness with a server-list ping at protocol 779 rather than a fixed sleep, enforce hard timeouts, and assert server-side state through console, RCON, or a test-only query command. Keep a fast PR smoke tier (one client, core flows) and a nightly tier (multiple bots, full scenarios, real-client smoke, packet diffs), and upload logs and traces on failure.

8. **Hide the client library behind an adapter.** Scenario definitions should call a thin client-driver interface rather than Azalea or mineflayer APIs directly. Given Azalea's breaking changes, pending mineflayer 26.4 releases, and the snapshot status of MCProtocolLib's branch, this keeps the scenario catalogue portable when the best-supported client changes.