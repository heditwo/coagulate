# Harness

Isolated Docker lab that compares Coagulate with the vanilla Java server 26.4.1 (protocol 779).

## Folder map

`harness/` is one Python package (`harness`, standard library only, `pyproject.toml`). Run its tools as modules from the repository root: `python3 -m harness.<folder>.<module>`. The shell scripts set `PYTHONPATH` themselves. The lab containers mount only the subpackages that they need at `/lab/harness/` and run `python -m` there.

| Path | Content |
|---|---|
| `pyproject.toml`, `__init__.py` | The `harness` package |
| `compose.yaml` | The lab. All services are on the network `lab` (`internal: true`). No port is published. |
| `run.sh` | Builds Coagulate, starts the lab, runs the probes, `join.sh`, the rule self-tests and all differential scenarios |
| `join.sh` | Join test: client → recording proxy → server, for `java-ref` and `coagulate` |
| `config/` | `harness.config`: lab profiles. Both servers get the same `server.properties` (vanilla's defaults plus the profile's keys) |
| `diff/` | `harness.diff`: differential harness. `snbt` (SNBT reader for RCON output, also used by the test suite), `orchestrate` (runs scenarios), `runner` (scenario steps, in the lab), `canon` (decoding and normalisation rules), `compare_runs`, `worlddiff` and `anvil` (saved worlds), `prove_rules` and `self_check.sh` (vanilla against vanilla), `gen_survival` (seeded survival scenarios), `test_rules` (rule self-tests) |
| `joinkit/` | `harness.joinkit`: test client (`client`, `bot`), packet decoders (`wire`, `decoders`, `extra`, `recipes`), recording proxy (`proxy`), online login with 26.4 encryption (`logincrypto`, `online`), trace comparison (`compare`), tests |
| `mocksession/` | `harness.mocksession`: mock of the Mojang discovery, session, player and profile services for online mode (see its README) |
| `load/` | `harness.load`: load test. `swarm` (seeded test clients join in stages and walk; RCON `tick query` samples), `run.sh` (java-ref, then coagulate, one at a time, with `docker stats`) |
| `probe/` | `harness.probe`: status ping and RCON probes |
| `vanilla_client/` | `harness.vanilla_client`: the real, unmodified vanilla 26.4.1 client, headless in the lab (see its README). `compare` needs Pillow and runs in the client image only. |
| `coagulate/` | Runtime image for the Coagulate binary (built on the host) |
| `azalea/` | Second test client, built with Azalea (Rust), pinned to a 26.4.1 commit |
| `scenarios/` | Differential scenarios (JSON). `scenarios/suite/` belongs to the test suite. |
| `known-differences.json` | Must stay empty (parity rule) |

## Where to run

Lab jobs are heavy (vanilla JVMs, Docker, the real client). Run them on the x570 with `x570-run` from inside the repository, never on the main machine (`AGENTS.md`). `x570-run` copies the repository and `~/.cache/coagulate` to the x570 and the cache back afterwards. Use your own compose project (`COMPOSE_PROJECT_NAME=coagulate-<area>`); `coagulate-lab` belongs to the harness lead. The Python tests are light and run anywhere.

## Main commands

```sh
# Light (any machine, from the repository root)
python3 -m unittest discover -s harness -p 'test_*.py'            # all harness tests (tools/check.sh runs this)
COAGULATE_ALLOW_JVM=1 python3 -m unittest harness.mocksession.test_mocksession   # with the authlib JVM test (x570 and CI only)
python3 -m harness.diff.test_rules                                # rule self-tests and negative controls, with a summary
python3 -m harness.joinkit.client --check-trace FILE              # decode every clientbound frame of a trace
python3 -m harness.joinkit.compare REF.jsonl CANDIDATE.jsonl      # compare two join traces
python3 -m harness.diff.compare_runs RUN_FOLDER                  # compare a run again (for example after a rule change)
python3 -m harness.diff.gen_survival 4 5                          # write scenarios/survival-4.json and -5.json
python3 -m harness.config.render default                          # render a lab profile

# Heavy (x570 only)
x570-run harness/run.sh                                           # everything; SKIP_BUILD=1, SKIP_JOIN=1, SKIP_DIFF=1, CLIENT_SMOKE=1, KEEP_LAB=1
x570-run python3 -m harness.diff.orchestrate harness/scenarios/blocks.json   # one or more scenarios
x570-run harness/diff/self_check.sh                               # vanilla against vanilla, then the rule proof (run it regularly)
x570-run harness/probe/spawn_candidates.sh                       # vanilla PlayerSpawnFinder candidates per respawn radius (JDWP), into scratch/harness/spawn-candidates
x570-run harness/join.sh                                          # join test only; JOIN_SERVERS=java-ref for one server
x570-run harness/load/run.sh                                      # load test: same swarm on both servers; LOAD_STAGES, LOAD_HOLD
x570-run harness/vanilla_client/run.sh                            # real client: session on both servers, fixed-view screenshots compared
CLIENT_SELF=1 x570-run harness/vanilla_client/run.sh              # real client vanilla against vanilla (proof for the screenshot check)
harness/azalea/build.sh                                           # build the Azalea client (needs network the first time)
```

`join.sh` gives exit status 1 if one client does not spawn on one server. If `harness/azalea/bin/azalea-join` does not exist, `join.sh` skips the Azalea client and tells you.

## Lab configuration

Both servers get the same `server.properties`. `config/vanilla-defaults.sh` starts the vanilla jar once in an empty folder in the cache and keeps the default `server.properties` that it writes. `config/render.py <profile>` copies it and changes only the keys in `config/<profile>.properties`, and writes `harness/.lab/<profile>/server.properties`. Compose mounts that file at `/config/server.properties` in both servers (`COAGULATE_LAB_CONFIG`): itzg copies it to `/data` (`SKIP_SERVER_PROPERTIES`), and `coagulate/entrypoint.sh` copies it to `/data` and accepts the EULA.

| Profile | Changes from vanilla's defaults |
|---|---|
| `default` | The baseline: `level-seed`, `enable-rcon`, `rcon.password`. Online mode: both servers use the mock Mojang services (`mocksession` service; vanilla reads `-Dminecraft.api.discovery.host`). |
| `default-offline` | As `default`, plus `online-mode=false` and `enforce-secure-profile=false`. For offline-only tools. |
| `village` | As `default` with `level-seed=12345`: the worldgen oracle seed, with a village and a cat at chunk 10,55 (structure entity evidence for the test suite). |
| `flat-online` | As `flat` with online mode on (vanilla's default): login, profile lookup and chat signing through the mock session server in a small world. |
| `flat` | A small superflat world for fast, focused scenarios. |

`run.sh` and `join.sh` use `LAB_PROFILE` (default `default`: online mode with the mock session service, harness/mocksession). The Azalea client has offline accounts only, so `join.sh` skips it in online profiles. Each differential scenario names its profile (`"profile"`). Vanilla's defaults have `white-list=true`, so the harness runs `whitelist add <name>` before each join.

## Differential harness

The differential harness runs the same closed-loop scenario on java-ref and on coagulate, each with a new world, and compares what happened by meaning.

```sh
python3 -m harness.diff.orchestrate                   # all scenarios; the lab must have the images (run.sh builds them)
python3 -m harness.diff.orchestrate --self --out NEW_FOLDER   # vanilla in both lanes: must give no difference (self_check.sh does this)
```

One run at a time uses a Compose project: `orchestrate` takes a lock for the project (in `~/.local/state/coagulate/locks/`, or `COAGULATE_LOCK_DIR`) before it resets any server and keeps it until the comparison ends. A second run on the same project stops with exit status 3 and changes nothing. `self_check.sh` also locks its runs folder, so that its retention and proof never run at the same time as another self check.

`--self` runs vanilla as both java-ref and coagulate, without known differences. It shows that the harness does not report vanilla's own run-to-run changes. Each rule that exists because vanilla is not repeatable (chunk order, attribute order, advancement order, item drop jitter) was found this way.

```mermaid
flowchart LR
    O[orchestrate<br/>host] -->|new world| J[java-ref]
    O -->|new world| B[coagulate]
    O --> R[diff-runner<br/>runner]
    R -->|players| PJ[diff-proxy-java-ref] --> J
    R -->|players| PB[diff-proxy-coagulate] --> B
    R -->|RCON| J
    R -->|RCON| B
    PJ -.trace.-> T[(run folder)]
    PB -.trace.-> T
    O -.saved world.-> T
    T --> C[compare_runs<br/>canon, worlddiff]
    K[known-differences.json] --> C
    C --> S[summary + report.json]
```

**Scenarios** (`harness/scenarios/*.json`) are lists of steps: `rcon`, `join`, `leave`, `move`, `dig`, `place`, `sleep`, `wait_ticks`, `client_block` (the block state that a player's client sees), `client` (position, game mode, chunks, dimension) and `save`. The step kinds are described at the top of `diff/runner.py`.

| Scenario | What it does |
|---|---|
| `join.json` | One player joins, client observations, `list`, leaves |
| `blocks.json` | setblock, fill (replace, outline), execute if block(s), data get block, limits, destroy, with a player that receives the block updates |
| `time.json` | tick freeze and step, time set, add and query, a game rule, then a join and unfreeze |
| `two-players.json` | Two players see each other join, move and leave |
| `player-actions.json` | A creative player places blocks (Use Item On) and breaks blocks (Player Action) |
| `persistence.json` | Block changes in force-loaded chunks, then `save-all flush` and a saved-world comparison |
| `negative-control.json` | Wrong expectations on purpose: must be detected on both servers |
| `keepalive.json` | A player stays 35 s: Keep Alive round trips and `tick query` (proof for the keep_alive_id and rcon_timing rules) |
| `coverage-*.json` | Many commands and client actions, for packet coverage (titles, boss bars, scores, teams, world border, sounds, effects, entities, chat, books, signs, villagers) |
| `default-*.json` | Scenarios in the default profile (normal world generation, online mode) |
| `survival-<seed>.json` | Seeded survival play sessions made by `python3 -m harness.diff.gen_survival <seed>`: walking, looking, hotbar, placing, digging, chat | A step can have `expect`: the normalised output must be equal to it on both servers. The runner first runs a prelude that makes both worlds deterministic: `time query gametime` (base for game time), `gamerule spawn_mobs false`, `gamerule respawn_radius 0`, `gamerule advance_weather false`, `gamerule random_tick_speed 0`. Scenario `negative-control.json` has wrong expectations on purpose (`"negative_control": true`): the run fails if the harness does not detect them on both servers.

**What is compared** for each scenario:

1. Step outputs (RCON output and client observations), after the RCON rules.
2. Every frame of every player, decoded and canonicalised (`diff/canon.py`), per step: frames are tagged with the step that was running when they arrived. Events are compared as a multiset per step and packet; the order of the first occurrence of each clientbound packet type is also compared. A packet that the harness cannot decode keeps all its bytes, so unknown fields are compared strictly.
3. Trace checks in each trace: Keep Alive, Pong and Accept Teleportation must answer IDs that the server sent; no decode errors.
4. Saved worlds, if the scenario saves (`diff/worlddiff.py`, `diff/anvil.py`): chunks with status `minecraft:full`, per field (block states after the palette is resolved, biomes, block entities, heightmaps, ticks, light and the rest), and `level.dat`. Region bytes are never compared.

**Rules.** Only normalisations for things that vanilla itself does not repeat between two runs are allowed (parity rule in `AGENTS.md`). `canon.RULES` lists them with their reasons. `python3 -m harness.diff.prove_rules` proves them: on the vanilla-vs-vanilla runs in `~/.cache/coagulate/scratch/harness/runs/self/`, all rules on must give no difference, and each rule switched off must give differences; a rule that is not proven must be removed. A new rule starts on hold (`canon.HELD`): it is self-tested but not applied, and `prove_rules.py` turns it on and lists, as diagnostics in `prove.json` (`held`), the baseline mismatches that are completely gone with it (a mismatch that only changes is not gone). Held rules never decide the exit status; approval needs an empty baseline and evidence for every active rule. A held rule leaves hold only by a reviewed change after a run shows such evidence. Every rule has two self-test pairs in `diff/test_rules.py`: one that differs only in the ignored field (must pass) and one that differs in a kept field (must fail). A test fails if a rule in `canon.RULES` has no self-test.

**Vanilla that does not repeat itself.** Some behaviour changes between two vanilla runs with the same input. A scenario handles it in one of three ways:
- A rule in `canon.RULES` when the random field is known (the sound seed, item drop offsets, and others). Each random field has its own rule, so that `prove_rules.py` proves each one separately: `sound_seed` and `sound_pitch`; `login_key` (server Key packet), `client_key`, `chat_session` and `unsigned_chat_time` (the server's wall-clock timestamp in unsigned Player Chat; signed timestamps and every other byte are compared, and all recipients of one message must get the same timestamp). A sound pitch is left out only for the sound events in `canon.RANDOM_PITCH_SOUNDS`; `prove_rules.py` proves each entry and lists random pitches that are not in the set. A pitch that a `playsound` command sets is always compared, also for a sound in that set. The proof counts only matched occurrences: the same scenario, player and step, the same non-random fields and the same number of occurrences in both vanilla runs; negative controls and capture-only scenarios do not count.
- `"reference_runs": N` runs vanilla N times (`java-ref`, `java-ref-2`, ...). A difference is reported as "unstable in vanilla" and does not fail (rule `vanilla_unstable`) only at the exact places (block position, chunk packet, or whole value) where vanilla runs also differ, and only if Coagulate's value there is one of the vanilla values. A remaining cell where vanilla varies is listed under `third_values` with the vanilla values (and the chunk for a block), for a check with the per-chunk oracle. The report lists every masked cell under `masked_in_vanilla` with its vanilla evidence (place, the two values, and the vanilla run that shows them). Nothing is report-only: every other difference fails. The worldgen scenarios use 3 runs. A changed stable block next to a varying block still fails. Trace checks and decode errors are never masked. The default-profile scenarios use this, because vanilla's normal world generation does not repeat near chunk borders (trees, falling blocks, fluid ticks, light), even with `-Dmax.bg.threads=1`.
- `"strict_rules": ["entity_spawn_jitter", "item_entity_motion"]` switches these rules off for one scenario, so that its fields are compared exactly. Use it only when the scenario removes the random part (for example summoned items with a fixed `Motion` and `Rotation`). The self-check proves it: if vanilla does not repeat the scenario, the baseline is not empty.
- `"capture_only": true`: the scenario only makes vanilla traces for codec golden tests and is not compared (for example explosions).

**Tracked gaps.** Scenarios with `"capture_only": true` cover behaviour that vanilla itself does not repeat; they make vanilla traces (codec golden tests) and are not compared. Each one is a gap until a seeded test mode or an oracle can check it:

| Scenario | Why vanilla does not repeat |
|---|---|
| `coverage-explosion` | Explosion rays, block drops and knockback use random numbers |
| `entities-mob-ai` | Mob AI: random wandering targets, look directions, idle sounds |
| `entities-mob-drops` | Loot counts, experience orb sizes and drop motion are random |
| `default-locate` | Not a comparison: finds biomes near spawn for the default seed |

**Known differences.** `known-differences.json` must stay empty (parity rule): every difference between java-ref and coagulate fails the run until it is fixed. The file format (`id`, `scenario`, `kind`, `key`, `field`, `first`, `cause`, `owner`) and the stale-entry check stay in `compare_runs.py` for its self-tests.

**Output.** `~/.cache/coagulate/scratch/harness/runs/<UTC time>/` (`latest` links to the newest; `COAGULATE_RUNS` changes the folder). The folder is under `scratch/`, which `x570-run` does not sync: a cache sync from another machine during a run replaced trace files that the proxy was still writing. Read results on the x570 or copy them yourself. Contents: `report.json`, and per scenario `scenario.json`, `<server>/result.json`, `<server>/traces/<player>.jsonl`, `<server>/world/`. These files contain vanilla data: they stay in the cache.

## Join test

```mermaid
flowchart LR
    C[client<br/>harness.joinkit.client] --> PJ[proxy-java-ref] --> J[java-ref<br/>vanilla 26.4.1]
    C --> PC[proxy-coagulate] --> B[coagulate]
    A[azalea] --> J
    A --> B
    PJ -. trace .-> T[(~/.cache/coagulate/traces)]
    PC -. trace .-> T
```

The joinkit client does the vanilla join steps in offline mode:

1. Handshake (intent 2), Hello (name, offline UUID).
2. Setup Compression only gives the threshold. Login Finished (options bit `0x02`) turns on compression. The client sends Login Acknowledged without compression. After that packet, both directions use compression.
3. Configuration: brand `vanilla`, an empty `minecraft:mod_list`, Client Information, Known Packs reply (the same packs that the server sent), Keep Alive, Ping, Code of Conduct, Finish Configuration.
4. Play: Accept Teleportation (26.4.1 adds the position and rotation to this packet), Chunk Batch Received, Keep Alive, Pong, Player Loaded when the chunk under the player has arrived.
5. It stays for `JOIN_STAY` seconds (default 5) and prints a JSON report.

The client decodes the packets that are necessary for a join and checks that each decoder reads all bytes: Login Finished, registries, tags, Login (play), positions, chunks (with palettes, biomes, heightmaps and light), border, time, spawn point and others. An unknown packet ID, a decode error or a disconnect makes the report fail. The report lists the packet types that the client did not decode (`undecoded`).

Report fields: `ok`, `spawned`, `time_to_spawn_ms`, `spawn_position`, `dimension`, `dimension_type`, `game_mode`, `is_flat`, `compression_threshold`, `registries_received`, `registry_entries`, `tag_registries`, `tag_count`, `chunks_received`, `chunk_batches`, `game_events`, `disconnect_reason`, `errors`, `packet_counts`, `undecoded`.

The comparison prints a count table per state, direction and packet, and a diff of the packet sequence. Entity, time and keep-alive packets change from run to run, so the sequence diff does not include them (`compare.py --ignore`).

## Traces

The proxies write one file per connection to `~/.cache/coagulate/traces/<server>/<UTC time>-<n>.jsonl`. `latest.jsonl` is a link to the newest trace. Traces contain data from the vanilla server: they stay in the cache and must not go into Git.

Format (JSON Lines, `format: 1`):

| Line | Fields |
|---|---|
| First | `type: "header"`, `server`, `peer`, `started`, `protocol`, `version`, `format` |
| Each frame | `type: "frame"`, `seq`, `t` (seconds after connect), `dir` (`c2s` or `s2c`), `state` (`handshake`, `status`, `login`, `configuration`, `play`), `id`, `name` (from the vanilla `packets.json`, without `minecraft:`), `len` (bytes of packet ID and data), `wire` (bytes on the wire, with the length prefix), `hex` (packet ID and data, decompressed) |
| Frame that cannot be decoded | `error`, `raw` (first 4096 bytes of the frame) instead of `id`, `name`, `hex` |
| Last | `type: "end"`, `frames`, `closed_by`, `errors` |

Read a frame in Python: `body = bytes.fromhex(record["hex"])`. Tests that read traces must skip when the folder does not exist.

Named vanilla traces in `~/.cache/coagulate/traces/java-ref/` (links to trace files):

| Name | Content |
|---|---|
| `first-join.jsonl` (and `first-join.txt`, a readable dump) | First join in a new world, 20 s stay, with the first keep-alive. `server/net/golden_tests.blood` reads it. `join.sh` does not change this link; replace it only with another first join into a new world (`JOIN_FRESH=1`). |
| `known-packs-core.jsonl` | Client confirms `minecraft:core 26.4.1`: registries without NBT |
| `known-packs-none.jsonl` | Client confirms no pack (`client.py --known-packs none`): registries with full NBT |
| `op0.jsonl`, `op4.jsonl` | Play Commands packet at op level 0 and at op level 4 |
| `bin/*.bin` | Raw packet ID and data of the Registry Data, Update Tags and Commands packets of these traces |

## Decisions

- **Two clients.** The Python client is the main client: it shows each step and gives exact decode errors. Azalea is a second, independent decoder, so that a mistake in one client does not hide a server bug.
- **The Azalea client connects without the proxy.** One trace per join keeps `latest.jsonl` clear.
- **Layouts come from the vanilla server.** The wiki documents 26.3. The 26.4.1 layouts in `joinkit/decoders.py` were checked with `javap` on the server jar and with vanilla traces. No Mojang code is in the repository.
- **No Move Player after a teleport.** In 26.4.1, Accept Teleportation carries the position, so the client sends no Move Player packet. It is not known if the vanilla client still sends one.
- **Lab isolation.** The proxies and the client use the local `python:3.13-slim` image (`pull_policy: never`). The Azalea and Coagulate binaries are built on the host. Nothing is downloaded while the lab runs.
- **Volumes.** The proxies run as the host user (`HOST_UID`, `HOST_GID`), so that trace files belong to you.

## Known differences in vanilla runs

- Vanilla adds animals to new chunks in the flat world, so entity packets (`add_entity`, `move_entity_*`, `set_entity_data`) appear in vanilla traces.
- A second join of the same name in the same lab gets saved player data. `run.sh` and `join.sh` remove the volumes at the end (unless `KEEP_LAB=1`), so each run starts with a new world.
