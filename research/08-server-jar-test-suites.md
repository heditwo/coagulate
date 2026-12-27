# 08 — Existing tests for the vanilla server jar and black-box reuse

**Research date:** 2026-12-26  
**Project:** Coagulate (non-Java Minecraft: Java Edition server in Blood)  
**Scope:** Mojang GameTest, Fabric/NeoForge/Forge GameTest, Paper/Spigot/Folia and Sponge tests, and community conformance suites. This report asks which parts can test a server that is not written in Java.

**Terms used here**

- **Black-box** means the test talks to the server only through interfaces a client or data pack can use: the Minecraft protocol, commands, data packs, world files, and real clients. The test does not link to server code or run inside the server process.
- **White-box** means the test runs inside the server JVM and calls internal classes and registries.
- Minecraft's current release is **26.4.1** (released 2026-12-17). The 26.x line changes names and formats often. Check all details against the version that Coagulate targets.

## Summary

- **Mojang does not ship its GameTest suite in the server jar.** I inspected the official 26.4.1 server jar. It contains one test instance (`minecraft:always_pass`), one test environment (`minecraft:default`), and one built-in test function (`minecraft:always_pass`). It contains no real behavior tests. The main GameTest code is in `net.minecraft.gametest.framework`; `net.minecraft.gametest.Main` is the headless entry point.
- **Most vanilla GameTests are white-box Java tests.** A function test is a Java `Consumer<GameTestHelper>` registered in `Registries.TEST_FUNCTION`. It reads and changes server state from inside the JVM. It cannot run against Coagulate unless Coagulate implements the same function in Blood or the test is rewritten as an external scenario.
- **One part is portable data:** `block_based` test instances. They are JSON files plus structure NBT files that contain redstone and test blocks. A server written in any language can run them if it implements the GameTest runner and test blocks. Coagulate does not have that runner today.
- **The mod-loader GameTest APIs are Java-only.** Fabric, NeoForge, and Forge wrap the vanilla framework and add their own annotations and Gradle run configurations. They are useful as design references, not as test suites for Coagulate.
- **Paper, Spigot, and Folia have no reusable conformance suite.** Paper has many JUnit tests of its API and internals. Paper has no supported GameTest API, and two feature requests for one remain open. Sponge has its own Java GameTest runner on SpongeVanilla. None of these run against a non-Java server.
- **The most reusable black-box tools are protocol-level.** `mc-go` has a portable Go conformance runner (`mc-conformance`) that connects to any Minecraft-compatible TCP endpoint. It covers login, configuration, registry shape, and an initial chunk window for protocol 775/776 (26.1/26.2). It is a smoke profile, not a gameplay parity suite. The same repository has a much larger differential suite that can target an external server with `MCGO_TARGET=host:port`, but no license file was found, and some cases expect mc-go internals.
- **Peel** can diff packet traces against vanilla reference traces. It is a conformance oracle, not a ready test suite.
- **Proofstone and Anvil are not usable as black-box suites for a non-Java server.** Both place an agent inside a Java server and support only Java server platforms.

**Bottom line:** No existing suite can be pointed at Coagulate and give broad vanilla behavior coverage out of the box. Reuse `mc-conformance` now for protocol smoke tests. Reuse the mc-go differential scenarios and Peel as models or with permission. Implement the vanilla GameTest runner only if Coagulate wants parity with `/test` and block-based test packs. Do not count on Mojang's internal GameTest suite.

## Key findings

### 1. What is inside the official 26.4.1 server jar

I downloaded the official 26.4.1 server jar from Mojang's version manifest and listed its GameTest-related entries. This is direct evidence for the shipping artifact, not a secondary description.

| Item | Finding in 26.4.1 server jar |
|---|---|
| Test instances | Only `data/minecraft/test_instance/always_pass.json` |
| Test environments | Only `data/minecraft/test_environment/default.json` |
| Test functions | `BuiltinTestFunctions` registers only `minecraft:always_pass` |
| Registered test instances | `GameTestInstances` declares only `ALWAYS_PASS` |
| Registered environments | `GameTestEnvironments` declares only `DEFAULT` (empty `all_of`) |
| GameTest class files | 80 `.class` files (82 zip entries including directories) under `net/minecraft/gametest`, all in `Main` or the `framework` package except `package-info` |
| Test suite | No `net/minecraft/gametest/tests` package and no test-instance definitions beyond `always_pass` |
| Main class | `net.minecraft.server.Main`; the test entry point is invoked with `-DbundlerMainClass=net.minecraft.gametest.Main` |

The complete `always_pass.json` is small and is a smoke test, not a behavior test:

~~~json
{
  "type": "minecraft:function",
  "environment": "minecraft:default",
  "function": "minecraft:always_pass",
  "max_ticks": 1,
  "required": false,
  "setup_ticks": 1,
  "structure": "minecraft:empty"
}
~~~

The third-party source [MinecraftDocs: Game tests](https://minecraftdocs.dev/systems/commands/game-tests) says the real suite lives in Mojang's internal test sources. The jar inspection agrees with that statement. I found no official Mojang test pack that contains the suite. Treat "Mojang's suite is internal" as likely true, but not confirmed by a Mojang statement that I found.

**What this means for reuse:** There is nothing in the vanilla jar to download and run as a conformance suite. The single `always_pass` instance is useful only to smoke-test a `/test` implementation.

### 2. How vanilla GameTest works

The framework changed in snapshot 25w03a (released with 1.21.5). Before that change, GameTest was mostly annotation-driven Java code. Since 25w03a it is data-driven:

- A **test instance** is a JSON file in `data/<namespace>/test_instance/`. It names an environment, a structure, a type (`block_based` or `function`), a tick budget, rotation, retry counts, and related options.
- A **test environment** is a JSON file in `data/<namespace>/test_environment/`. It sets game rules, weather, time, difficulty, functions, or other environments for the test batch. The default environment is empty.
- A **test function** is Java code in the `test_function` registry. It is named by the `function` field of a `function` test instance.
- A **test structure** is an `.nbt` structure file under `data/<namespace>/structure/`.

~~~mermaid
flowchart LR
  subgraph DP["Data pack: portable assets"]
    TI["test_instance JSON<br/>type, environment, structure, ticks"]
    TE["test_environment JSON<br/>rules, weather, time, difficulty"]
    ST["structure NBT<br/>blocks, entities, test_block modes"]
  end
  subgraph JV["Java server process: not portable"]
    RUN["/test command<br/>GameTestRunner"]
    REG["test_function registry<br/>Consumer&lt;GameTestHelper&gt;"]
    FN["Function test body<br/>(Java code)"]
    BLK["BlockBasedTestInstance<br/>(redstone + test blocks)"]
    OUT["JUnit-like XML report<br/>+ exit code"]
  end
  TI --> RUN
  TE --> RUN
  ST --> RUN
  TI -. "type = function" .-> REG
  REG --> FN
  FN --> RUN
  TI -. "type = block_based" .-> BLK
  ST --> BLK
  BLK --> RUN
  RUN --> OUT
~~~

The diagram shows the key boundary. The JSON and NBT are neutral data. The function body and the `GameTestHelper` API are Java code that runs inside the server.

#### Block-based tests

Block-based tests use the vanilla `minecraft:test_block` block in four modes:

- **start**: emits a redstone pulse when the test starts.
- **log**: writes a message when powered.
- **accept**: marks the test as passed when powered.
- **fail**: marks the test as failed when powered.

The structure must contain at least one start block and one accept block. The circuit itself proves the behavior: if the expected result powers the accept block before the tick limit, the test passes. No Java test body is needed. This is the only form of vanilla GameTest that is fully described by a data pack.

#### Function tests

Function tests use `GameTestHelper` methods for coordinates, blocks, entities, assertions, and sequences. For example, the 1.21.5 release notes show this test:

~~~java
public void furnaceSmeltsItem(final GameTestHelper helper) {
    helper.setBlock(0, 4, 0, Blocks.AIR);
    helper.succeedWhen(() -> helper.assertContainerContainsSingle(
        new BlockPos(0, 0, 0), Items.COOKED_COD));
}
~~~

The server must have that Java method registered under a `test_function` ID. An external client cannot supply the assertion. Therefore, function tests are not reusable as black-box tests against Coagulate. Their test IDs and names can be reused as a checklist of behaviors to implement as native Coagulate tests.

#### `/test` and the headless runner

- `/test` is available on normal servers at permission level 2, not only in development environments. It supports `run`, `runmultiple`, `runfailed`, `verify`, `stop`, `create`, `reset`, `clear`, and `locate` subcommands. The selector syntax accepts wildcards.
- `net.minecraft.gametest.Main` starts a dedicated GameTest server, runs tests, writes a JUnit-like XML report with `--report <path>`, and exits. Options include `--packs`, `--tests`, `--universe`, and `--verify`.
- Tests run in a superflat world. The test area is cleared, replaced with stone, and enclosed in barrier blocks. `sky_access` opens the top.
- `/test verify` repeats tests across 90-degree rotations. This is a useful pattern for Coagulate's own harness: repeat each scenario with rotation and multiple seeds.

Command example from the official 1.21.5 release notes:

~~~bash
java -DbundlerMainClass="net.minecraft.gametest.Main" -jar server.jar --packs mytestpacks
~~~

The documented exit code is 0 when all tests pass and the number of failed tests when any fail. The wiki adds -1 for a server that shuts down before tests start and 1 for a crash. Treat the non-zero failure count as the important contract.

#### Format drift

The format is not stable across 26.x releases. The wiki pages still list older fields and older environment types. The 26.4.1 jar shows `TestData` with `dimension` and `padding`, and environment classes for `difficulty` and `timelines` in addition to the earlier types. Fabric's 26.4 `@GameTest` annotation lists the same `TestData` fields. Always generate or validate test packs against the exact target version.

### 3. Mod-loader GameTest APIs

| Framework | How tests are written and run | Can it run against Coagulate? |
|---|---|---|
| Fabric GameTest API (`fabric-gametest-api-v1`) | Methods annotated with `@net.fabricmc.fabric.api.gametest.v1.GameTest`, registered through the `fabric-gametest` entry point. Values map to vanilla `TestData`. Run with Fabric Loom `fabricApi.configureTests()` or `-Dfabric-api.gametest`; XML report with `-Dfabric-api.gametest.report-file`. | No. It needs Fabric Loader, Fabric API, and a JVM. The test body still uses `GameTestHelper`. |
| Fabric client GameTest API | Entry point `fabric-client-gametest`. Starts a real client and test world. Can simulate input and take screenshots. | Not directly. It is a client-side test framework for mods. It is useful as a model for real-client tests. |
| NeoForge GameTest | Uses the vanilla data-driven test instances and functions. `runGameTestServer` starts `GameTestServer`. Properties: `neoforge.enabledGameTestNamespaces`, `neoforge.enableGameTest`. | No. It depends on NeoForge and the JVM. |
| Forge GameTest | Older annotation and registry API. Gradle `runGameTestServer`. Properties: `forge.enableGameTestNamespaces`, `forge.enableGameTest`. | No. It is tied to Forge and Java. |
| Sponge / SpongeGradle | `sponge { gameTests() }` runs `@GameTestGroup` / `@GameTest` methods on a headless SpongeVanilla server. Test names are `<plugin id>.<group>.<method>`. | No. It needs SpongeVanilla and Java. |

**Fabric details that matter:**

- `@GameTest` defaults: `environment = minecraft:default`, `dimension = minecraft:overworld`, `structure = fabric-gametest-api-v1:empty` (8x8 empty structure), `maxTicks = 20`, `setupTicks = 0`, `required = true`, `rotation = NONE`, `maxAttempts = 1`, `requiredSuccesses = 1`, `skyAccess = false`, `padding = 1`.
- Test methods must be public, non-static, return `void`, and take one `GameTestHelper`.
- Fabric API `configureTests()` creates a server test run and a client test run. Server tests run during the Gradle `build` task.
- Fabric Loader JUnit runs JUnit tests in the JVM with Minecraft classes loaded. It is for code units and Mixin checks. It does not test gameplay in a running server.

**Why these are not portable:** The common pattern is an in-process test method that receives `GameTestHelper`. The loader only supplies registration, lifecycle, and reporting. None of the loader code can serve a non-Java server.

### 4. Paper, Spigot, and Folia

- **Paper** has no supported GameTest API for plugins. Issue [#12575 "GameTest Framework Support"](https://github.com/PaperMC/Paper/issues/12575) is open since 2025-05-20 and has `status: needs triage`. Issue [#12331 "Provide mechanism to bootstrap Paper for unit testing"](https://github.com/PaperMC/Paper/issues/12331) is also open. The first issue asks for test environments, test instances, and code test functions through Paper APIs.
- **Paper carries the vanilla classes and patches them.** The source tree has GameTest patch files for `GameTestServer`, `GameTestInfo`, `StructureUtils`, and `TestEnvironmentDefinition`. These adapt vanilla code to Paper internals. This is not a documented test framework for plugin authors, and it does not help a non-Java server.
- **Paper's own tests are unit tests.** On 2026-12-26 the `main` tree had 255 files under paths containing `/src/test/`. They cover the Bukkit/Paper API, serialization, configuration, plugin loading, registries, recipes, and internals. They are tied to Paper classes and are not a published vanilla conformance suite.
- **`test-plugin` is a test fixture.** Paper's `test-plugin` module is a small plugin used by Paper's plugin-loader tests. `paperweight-test-plugin` is a development example. Neither is a reusable conformance runner.
- **Folia** is a Paper fork. It inherits Paper's test setup. One Folia patch disables at least one Paper permission test ("Fix tests by removing them"). It has no separate portable conformance suite that I found.
- **Spigot/CraftBukkit** has server unit tests, but I found no first-party conformance suite that targets vanilla behavior. **MockBukkit** mocks the Bukkit API. It is not a Minecraft server and does not test vanilla mechanics.

**Can Paper/Spigot/Folia tests test Coagulate?** No, except as a source of expected values for Bukkit/Paper APIs if Coagulate plans to support plugins.

### 5. Sponge

The Sponge ecosystem has a real, active GameTest integration, but it is Java and Sponge-specific:

- SpongeGradle has a `gameTests()` configuration. It adds the platform's gametest module, boots Sponge before JUnit discovery, and loads the plugin under test.
- The Sponge plugin template says tests are annotated with `@GameTestGroup` and `@GameTest`, take a `GameTestHelper`, and run on a headless SpongeVanilla server. Tests live under `src/gametest` and `src/test`.
- The `org.spongepowered:spongevanilla-gametest` module is described as running Minecraft gametests on SpongeVanilla: "the game test server's Sponge lifecycle, and `/test` in a world."
- McTester is an older Sponge-oriented integration runner. It drives a real single-player client from JUnit and a Sponge plugin. It is not a portable suite.

These tools show how a Java server can expose the vanilla test system to plugins. They do not provide a test suite that can run over the network against Coagulate.

### 6. Community and third-party suites

#### mc-go

[mc-go](https://github.com/bn4t/mc-go) is a clean-room Go server that targets vanilla 26.2 / protocol 776. It has two relevant pieces:

1. **`mc-conformance` portable profile.** This is a Go package and CLI that connects to any Minecraft Java TCP endpoint. It depends only on the Go standard library. It has profiles for protocol 775 (26.1) and 776 (26.2). Capabilities:
   - `status` and `ping` by default.
   - `offline-login`: offline UUID, name echo, login properties, and version-specific login tail.
   - `configuration`: known-pack negotiation, registry NBT structure, tags, feature flags, and order.
   - `malformed`: checks that the server rejects bad handshake state and impossible frame lengths.
   - `play-chunks`: optional initial chunk-window fixture with strict bounds and framing checks.

   It returns a JSON report with per-scenario status (`pass`, `fail`, `unsupported`, `infrastructure`) and raw packet transcripts. Exit codes are 0 for pass, 1 for protocol failure, and 2 for infrastructure or configuration failure. It does not require operator access and does not change server settings.

   **Limits:** It is a smoke profile. It does not check gameplay, block contents, persistence, or plugin behavior. Its newest measured profile is 26.2, while the current release is 26.4.1.

2. **`tests/blackbox` differential suite.** This suite boots mc-go and a vanilla oracle and compares wire behavior using scripted clients. The tree has about 1,600 `_test.go` files under `tests/blackbox`. The README says `MCGO_TARGET=host:port` runs the same suite against a pre-started external server. Some fixtures still need the embedded server, for example cases that seed player files or change server properties.

   **Limits:** It is written for mc-go's server and its protocol version. Some tests use `internal/server` directly. More importantly, **the repository has no license file in its root**. Do not copy code without permission from the author. Its scenario list and test design are still valuable as a reference.

   Examples of relevant cases in the suite: `testinstance_pack_test.go`, `testinstance_runtime_test.go`, `testinstance_environment_test.go`, `testinstance_clock_test.go`, `testblock_edit_test.go`, and `test_block_wire_test.go`. These show that `/test`, test instance blocks, and environment actions are visible on the wire and can be tested through a protocol client.

#### Peel

[PommeMC/Peel](https://github.com/PommeMC/Peel) is an early-stage Rust packet recorder and diff tool. It sits between a client and an offline-mode server, records packets by client tick, and compares a trace with vanilla reference traces. `peel diff --fail-on behaviour` can gate CI. It covers Java 1.20 through 26.3 and has reference traces for 26.3.

**Use:** This is a differential oracle for scenarios you script. It is not a test suite. It requires an offline-mode server, a scripted client, and a reference trace. It can show that Coagulate's packets differ from vanilla, but it does not say which behavior is correct by itself.

#### Proofstone and Anvil

Both are Java plugin/mod end-to-end frameworks:

- [Proofstone](https://github.com/H7KZ/Proofstone) starts a real server (Paper, Folia, Spigot, Purpur, Velocity, Fabric, NeoForge), loads the plugin or mod, connects a real protocol client, and checks both the client view and the server's own state through an **in-server agent**. It is Apache-2.0 and pre-1.0.
- [Anvil](https://github.com/whereareiam/anvil) uses a JUnit/Gradle model. It starts real Paper, Spigot, or NeoForge servers or proxies and puts its own agent inside each process. It supports simulated players over MCProtocolLib. It is Apache-2.0.

**Why they do not fit Coagulate:** Their platform providers and agents assume a Java server and a Java plugin/mod model. Their second oracle (server state) comes from code inside the server. Without a Coagulate agent and platform provider, they cannot test it. Their client-side capabilities are useful design examples, not a reusable conformance suite.

#### CCBlueX gametest

[CCBlueX/gametest](https://github.com/CCBlueX/gametest) runs Fabric client game tests against a real Paper server. Each test gets its own bot, world, and anticheat checks. It supports another server through `GAMETEST_SERVER_ADDRESS`, but its Paper plugin provides session isolation, worlds, and control commands. It is GPL-3.0 and targets Minecraft 26.3.

**Use:** It is a strong blueprint for real-client tests against Coagulate. It is not a drop-in suite, because it assumes the Paper control plugin and a Fabric client.

#### Pumpkin (non-Java reference)

[Pumpkin](https://github.com/Pumpkin-MC/Pumpkin) is a Rust server that implements the vanilla GameTest format. Its `INTEGRATION_TESTING.md` explains block-based tests, native "function tests" in Rust, a datapack with `test_instance` JSON and structures, and `--tests` / `/test run` selection. It is not a conformance suite, but it is the closest example of how a non-Java server can adopt this format.

### 7. Reuse matrix

| Source | Interface boundary | Reusable against Coagulate? | Main caveat |
|---|---|---|---|
| Vanilla GameTest function tests | Runs inside Java server; `GameTestHelper` | **No** | The real suite is not shipped; test bodies are Java code. |
| Vanilla `block_based` test instances | Data pack JSON + structure NBT + test blocks | **Conditional** | Coagulate must implement the GameTest runner, test blocks, and test command. |
| Vanilla `net.minecraft.gametest.Main` | JVM entry point and local world | **No** | Starts its own Java server. Useful only as a vanilla oracle. |
| Fabric server GameTest | Fabric GameTest entry point + Gradle | **No** | Needs Fabric and JVM; still uses `GameTestHelper`. |
| Fabric client GameTest | Real client + in-process test world/server | **Partially** | It launches its own server, not a remote server. CCBlueX extends this pattern to join an external server. |
| NeoForge / Forge GameTest | Loader run config + JVM | **No** | Platform-specific and Java-only. |
| Paper / Spigot / Folia tests | JUnit, server internals | **No** | Not a conformance suite; Paper has no supported GameTest API. |
| Sponge `gameTests` | SpongeVanilla + JVM | **No** | Sponge-specific plugin tests. |
| Proofstone / Anvil | Java server + in-server agent + protocol client | **No** | Not black-box and not for non-Java servers. |
| mc-go `mc-conformance` | TCP protocol | **Yes** | Smoke coverage only; protocol 775/776. |
| mc-go `tests/blackbox` | Scripted protocol clients + optional vanilla oracle | **Partially** | Huge and useful; no license found; external target support is partial; target version 26.2. |
| Peel | Offline-mode proxy trace + vanilla reference | **Yes, as an oracle** | Needs scripted scenarios and reference traces; no built-in suite. |
| CCBlueX gametest | Fabric client + Paper control plugin | **Partially** | Blueprint for real-client tests; GPL-3.0; Paper-specific control layer. |
| Pumpkin GameTest | Native Rust implementation | **Reference only** | Tests belong to Pumpkin; the format is the reusable part. |

~~~mermaid
flowchart TD
  A["Existing test source"] --> B{"Runs code inside a Java server?"}
  B -- Yes --> C["Not black-box for Coagulate<br/>Vanilla function tests, Fabric, NeoForge, Sponge,<br/>Paper internals, Proofstone, Anvil"]
  B -- No --> D{"What interface does it use?"}
  D -- TCP protocol --> E["mc-conformance: use now<br/>mc-go blackbox: adapt with permission<br/>Peel: trace-diff oracle"]
  D -- Data pack --> F["block_based test_instance + structure NBT"]
  F --> G["Needs a GameTest runner in Coagulate"]
  D -- Real client --> H["Fabric client GameTest / CCBlueX<br/>use as a real-client test blueprint"]
~~~

## Resources

### Mojang and vanilla

- [Minecraft Java Edition 1.21.5 release notes](https://www.minecraft.net/en-us/article/minecraft-java-edition-1-21-5) — Official description of Game Tests, test instances, environments, test blocks, `/test`, and `net.minecraft.gametest.Main`.
- [Minecraft Snapshot 25w03a](https://www.minecraft.net/en-us/article/minecraft-snapshot-25w03a) — Original announcement of the data-driven GameTest overhaul and headless entry point.
- [Minecraft 26.4.1 version manifest](https://piston-meta.mojang.com/mc/game/version_manifest_v2.json) — Mojang's version list; links to the 26.4.1 server jar inspected for this report.
- [Minecraft Wiki: GameTest](https://minecraft.wiki/w/GameTest) — Overview of test instances, environments, `/test`, and the server jar entry point; includes Bedrock details.
- [Minecraft Wiki: `/test`](https://minecraft.wiki/w/Commands/test) — Command syntax, arguments, permissions, and history.
- [Minecraft Wiki: Test instance definition](https://minecraft.wiki/w/Test_instance_definition) — JSON format for `test_instance` files; may lag the current jar.
- [Minecraft Wiki: Test environment definition](https://minecraft.wiki/w/Test_environment_definition) — JSON format for `test_environment` files; may lag the current jar.
- [MinecraftDocs: Game tests](https://minecraftdocs.dev/systems/commands/game-tests) — Secondary, detailed walkthrough of the current framework; says the real suite lives in Mojang's internal test sources.

### Mod loaders

- [Fabric: Automated Testing](https://docs.fabricmc.net/develop/automatic-testing) — Official Fabric guide for Fabric Loader JUnit and server/client GameTests.
- [Fabric Loom: Fabric API tests](https://docs.fabricmc.net/develop/loom/fabric-api#tests) — Official `configureTests()` options for server and client game test runs.
- [Fabric 1.21.5 blog: GameTest section](https://fabricmc.net/2025/03/24/1215.html) — Explains Fabric's `@GameTest` wrapper after the vanilla GameTest refactor.
- [Fabric API `GameTest` annotation source (26.4)](https://github.com/FabricMC/fabric-api/blob/26.4/fabric-gametest-api-v1/src/main/java/net/fabricmc/fabric/api/gametest/v1/GameTest.java) — Current annotation fields and defaults.
- [Fabric API `gametest.v1` package summary (26.4)](https://maven.fabricmc.net/docs/fabric-api-0.169.2+26.4/net/fabricmc/fabric/api/gametest/v1/package-summary.html) — Official API docs and GameTest overview.
- [NeoForge: Game Tests](https://docs.neoforged.net/docs/misc/gametest/) — Current data-driven GameTest guide, function and block tests, and `runGameTestServer`.
- [NeoForge MDK 26.3 build.gradle](https://github.com/NeoForgeMDKs/MDK-26.3-ModDevGradle/blob/main/build.gradle) — Example `gameTestServer` run and `neoforge.enabledGameTestNamespaces`.
- [Forge: Game Tests](https://docs.minecraftforge.net/en/latest/misc/gametest/) — Older annotation-driven GameTest guide with `forge.enableGameTest` and `runGameTestServer`.

### Paper, Spigot, Folia, and Sponge

- [Paper issue #12575: GameTest Framework Support](https://github.com/PaperMC/Paper/issues/12575) — Open feature request; shows the current gap in Paper's GameTest API.
- [Paper issue #12331: Bootstrap Paper for unit testing](https://github.com/PaperMC/Paper/issues/12331) — Open feature request for a supported in-JVM test bootstrap.
- [Paper server tests](https://github.com/PaperMC/Paper/tree/main/paper-server/src/test/java/io/papermc/paper) — Paper's internal JUnit tests; not a vanilla conformance suite.
- [Paper `test-plugin`](https://github.com/PaperMC/Paper/tree/main/test-plugin) — Fixture plugin for Paper's plugin-loader tests, not a general test harness.
- [Folia test-removal patch](https://github.com/PaperMC/Folia/blob/62dc0f25/folia-server/paper-patches/features/0004-Fix-tests-by-removing-them.patch) — Example of a Paper test disabled in the Folia fork.
- [MockBukkit](https://github.com/MockBukkit/MockBukkit) — Bukkit/Paper API mocking library for plugin unit tests; not a server implementation.
- [Sponge plugin template](https://github.com/SpongePowered/sponge-plugin-template) — Shows `sponge { gameTests() }`, `@GameTestGroup`, `@GameTest`, and the headless SpongeVanilla test run.
- [SpongeGradle `GameTestConfiguration` API](https://jd.spongepowered.org/spongegradle/plugin-development/2.5.1/org/spongepowered/gradle/plugin/config/GameTestConfiguration.html) — Details of Sponge's gametest suite, source set, launch target, and working directory.
- [SpongeVanilla GameTest artifact](https://mvnrepository.com/artifact/org.spongepowered/spongevanilla-gametest) — Secondary listing for the module that runs gametests on SpongeVanilla.
- [SpongePowered/McTester](https://github.com/SpongePowered/McTester) — Older Sponge-oriented client/server integration test runner.

### Community conformance and end-to-end tools

- [mc-go](https://github.com/bn4t/mc-go) — Clean-room Go server targeting vanilla 26.2 / protocol 776; home of the portable conformance profile and large differential suite.
- [mc-go `conformance/README.md`](https://github.com/bn4t/mc-go/blob/master/conformance/README.md) — Usage, capabilities, status model, report format, and limits of the portable TCP runner.
- [Pumpkin `INTEGRATION_TESTING.md`](https://github.com/Pumpkin-MC/Pumpkin/blob/master/INTEGRATION_TESTING.md) — Non-Java server's guide to vanilla-format block and function GameTests.
- [Proofstone](https://github.com/H7KZ/Proofstone) — Real-server plugin/mod E2E framework with a Java server agent and protocol client; Apache-2.0.
- [Anvil](https://github.com/whereareiam/anvil) — JUnit/Gradle E2E framework for Java servers and proxies with in-server agents; Apache-2.0.
- [CCBlueX gametest](https://github.com/CCBlueX/gametest) — Fabric client GameTest library that joins a real Paper server or a configured external address; GPL-3.0.
- [Peel](https://github.com/PommeMC/Peel) — Early packet recorder and vanilla trace diff tool for offline-mode servers; supports 1.20 through 26.3.
- [headlesshq/mc-runtime-test](https://github.com/headlesshq/mc-runtime-test) — Launches a real Minecraft client in CI; useful for later client-driven tests, not a conformance suite.

## Open questions

1. **Which Minecraft version and protocol will Coagulate target?** The useful external tools are pinned to specific versions: mc-conformance to 775/776 (26.1/26.2), Peel to 26.3, and CCBlueX to 26.3. The current release is 26.4.1. This choice controls which tools are usable without changes.
2. **Does Coagulate plan to implement `/test` and data-pack GameTest instances?** If not, block-based test packs and the data-driven GameTest format cannot be used.
3. **Is there a public copy of Mojang's vanilla test suite?** I found none. A Mojang source distribution or an official test pack may exist outside the release jar; I could not confirm one.
4. **What is the license of mc-go?** No license file was found in the repository root on 2026-12-26. Code reuse needs the author's permission. The same question applies to any copied scenario code.
5. **How much vanilla behavior is covered by block-based tests?** Unknown. Many vanilla behaviors likely need Java test functions because they need custom assertions, entity checks, or state inspection. This limits the value of block-based tests alone.
6. **How will Coagulate test client-visible behavior?** Protocol tests can check packets, but not rendering, inventory UI, or client prediction. A real-client harness may be needed for those.
7. **Can mc-go's differential suite run meaningfully against a server that is not mc-go?** The README says `MCGO_TARGET` supports external servers, but some fixtures require the embedded server. The exact subset that works externally is not documented in the material I read.

## Recommendations for Coagulate

1. **Do not plan around a downloadable vanilla GameTest suite.** The 26.4.1 jar has only `always_pass`. Treat Mojang's real suite as unavailable unless a public source is found.
2. **Start with a protocol-level black-box suite.** Use mc-go's `mc-conformance` approach for:
   - status and ping;
   - offline login and UUID generation;
   - configuration phase, registry NBT, tags, and feature flags;
   - frame limits and malformed input rejection;
   - an initial play/login and chunk-window smoke test.

   If Coagulate targets 26.4.1, plan to update the version profiles. Because mc-go has no license file, either get permission, or write an independent implementation from the public protocol docs and use the runner only as a behavioral reference.
3. **Build a Coagulate-native scenario harness.** Make a small test client that can join, run commands, step ticks, read chat, inspect blocks and entities, open containers, and check the packets it receives. Use flat, fixed-seed worlds and command-based setup. Assert on both the client view and command results. Report results as JUnit XML or JSON so CI can consume them.
4. **Use vanilla as a differential oracle.** For each scenario, run the same scripted client against a pinned vanilla server and Coagulate. Compare observable packets, chat and command results, block states, entity state, and save data. Peel can help with packet-level diffs. Keep only assertions that are stable across seeds and timings.
5. **Adopt a native GameTest layer only if `/test` parity is a goal.** Implement the data pack pieces first: `test_instance` and `test_environment` loading, test blocks, structure placement, barriers, retry/verify options, and the `/test` command. Block-based test instances then become portable assets.
6. **Keep function-test compatibility out of the black-box suite.** If Coagulate adds a test-function registry, implement a small set of native functions for your own tests. Do not promise compatibility with Java `Consumer<GameTestHelper>` test bodies.
7. **Port useful scenarios from mc-go, Pumpkin, and Fabric API tests.** Use them as a behavior checklist, not as code to copy. High-value areas: commands, block updates, redstone, inventories, entity metadata, chunk packets, save/restart behavior, and `/test` itself.
8. **Add real-client smoke tests later.** When the protocol is stable, adapt the CCBlueX approach (or extend Fabric client GameTests) to connect a real vanilla-compatible client to Coagulate. Use this for GUI, rendering, prediction, and feel.
9. **Do not adopt Proofstone, Anvil, or MockBukkit as the primary conformance layer.** They test Java plugins or mocks. Their client and reporting ideas are useful, but their server-side agents cannot see inside Coagulate.
10. **Pin the target version in every test artifact.** Data pack formats, test instance fields, protocol IDs, and registry payloads change each release. A conformance result is only valid for the exact Minecraft version, protocol number, and test runner version recorded with it.
