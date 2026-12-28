# Coagulate architecture

This document is the map of the code base and the rules that keep it in order. Read it before you add a package, a dependency or a top-level folder. `tools/check_architecture.py` enforces the rules that a machine can check.

## Goals

1. **Parity:** behaviour identical to the vanilla 26.4.1 server (see `AGENTS.md` and `docs/parity.md`).
2. **Clear ownership:** each concept has one home. No second copy of a codec, parser or table.
3. **Testable layers:** game logic is pure and runs in tests without sockets, files or a server.
4. **One direction of dependencies:** lower layers never know about higher layers.

## Layers

```mermaid
flowchart BT
    subgraph L0["L0 Foundation"]
        core[core: Uuid, Identifier, BlockPos, ChunkPos, Vec3]
        nbt[nbt]
        crypto[crypto]
    end
    subgraph L1["L1 Vanilla data"]
        vanilla[vanilla: generated tables]
    end
    subgraph L2["L2 Formats"]
        component[component: data component values and stack codecs]
        protocol[protocol: wire codec and packets]
        anvil[anvil: region files, level.dat]
    end
    subgraph L3["L3 Game model"]
        world[world: chunks, block access, entity storage, ticks]
        item[item: stacks and data components]
    end
    subgraph L4["L4 Game systems"]
        chat[chat: sessions, signed messages, acknowledgements and decoration]
        light[light]
        loot[loot: loot tables, predicates, number providers]
        blocks[blocks: block behaviour, fluids, redstone]
        worldgen[worldgen]
        gameplay[gameplay: inventory, menus, crafting, combat, survival]
        entity[entity: physics, mobs, AI, spawning]
        portal[portal: portals, dimension travel, End fight state]
        combat[combat: damage, effects, enchantment effects, death]
        progress[progress: advancement criteria, statistics, scoreboard]
        datapack[datapack: pack loading, functions, /reload]
        gametest[gametest: test instances, test runner, /test]
        commands[commands: dispatcher and all commands]
    end
    subgraph L5["L5 Application"]
        server[server: package coagulate]
    end
    L1 --> L0
    L2 --> L1
    L3 --> L1
    chat --> core
    chat --> crypto
    L4 --> L3
    L5 --> L4
    L5 --> L2
```

| Layer | Packages | May depend on | Must not depend on |
|---|---|---|---|
| L0 Foundation | `core`, `nbt`, `crypto` | `std` only | everything else |
| L1 Vanilla data | `vanilla` (generated, gitignored) | L0 | L2 and up |
| L2 Formats | `component`, `protocol`, `anvil` | L0, L1, and `component` (for `protocol` and `anvil`) | L3 and up |
| L3 Game model | `world`, `item` | L0, L1, L2 `component` | `protocol`, `anvil`, L4, L5 |
| L4 Game systems | `chat`, `light`, `loot`, `blocks`, `worldgen`, `combat`, `progress`, `gameplay`, `entity`, `portal`, `commands`, `datapack`, `gametest` | L0, L1, L2 `component`, L3, and earlier L4 packages in this order: `chat` < `light` < `loot` < `blocks` < `worldgen` < `combat` < `progress` < `gameplay` < `entity` < `portal` < `commands` < `datapack` < `gametest` | `protocol`, `anvil`, later L4 packages, L5 |
| L5 Application | `server` (package `coagulate`) | everything | nothing depends on it |

`chat` depends only on `core` and `crypto`. The server converts chat packets to domain inputs and maps the results to packets in `server/net/`.

### Why game systems do not import `protocol` or `anvil`

Game systems describe what happens in the game. They change the model and emit **domain events** (block changed, entity moved, slot changed, sound played, chat message). The server is the only place that turns events into packets and turns packets into game actions. The same applies to storage: systems produce and read model values, and the server maps them to `anvil` and NBT files.

This gives three benefits:
- Game logic tests do not build packets or files.
- A packet layout change touches `protocol` and one adapter in `server/net/`, not every system.
- The model has one representation. Wire types (`protocol.Slot`, `protocol.EntDataValue`) are not game state.

Item stacks are special: packets carry them, and their wire form has no length prefix, so `protocol` must decode them fully. `component` holds the data component values, schemas and the stack codecs (wire, NBT, hash). It sits in L2 so that `protocol`, `anvil` and `item` all use the same single codec. `item` (L3) holds stack behaviour on top of it.

Shared primitives that both sides need (UUID, identifier, block position, chunk position, vectors) live in `core`, not in `protocol`.

`pkg/vanilla` is generated: the size and README rules do not apply to it. Its documentation is `tools/codegen/README.md`.

## Package layout

Every Blood package follows the same shape:

```text
pkg/<name>/
  package.blood        name, caps, deps (caps: [] unless the package really does IO)
  README.md            purpose, public API overview, decisions, known gaps
  <concept>.blood      one concept per file, named after the concept
  <concept>_tests.blood
  <concept>/           sub-folder when a concept has three or more files (Blood style guide)
```

Rules:
- **One concept per file.** Split a file when it passes about 800 lines or holds unrelated concepts.
- **No tooling inside packages.** Oracles, Java helpers, Python scripts, lab scenarios and captured data go under `tools/` or `harness/`, never under `pkg/`.
- **No duplicates.** Before you write a codec, parser or table, search the other packages. Extend the owner package instead (for example SNBT belongs to `nbt`, item stacks to `item`).
- **Public API is small.** Mark helpers `priv`. Other packages use only what the README documents.
- **Names:** package names are singular nouns (`block`, `command`, `entity`, `item`). Exceptions must be justified in the README.
- **Errors:** decoders return typed failures and never trap on outside input.
- **Tests** sit next to the code (`*_tests.blood`). Golden tests that read `~/.cache/coagulate` skip cleanly when the cache is absent.

## Repository layout

```text
AGENTS.md            rules for agents
README.md            entry point for humans
workspace.blood      Blood workspace (toolchain pin, members)
docs/
  architecture.md    this file
  parity.md          parity tracker
research/            research notes from the start of the project
server/              application package `coagulate`, split into folders by concern
pkg/                 library packages, one per concept, layered as above
harness/             differential test lab: Python package, scenarios, Dockerfiles
tools/
  check.sh           runs every check (architecture, Blood, Python)
  check_architecture.py
  vanilla/           fetch the jar, run the data generator
  codegen/           generate pkg/vanilla, extractor
  oracles/           small programs that ask the vanilla jar for ground truth (worldgen, entity, blocks)
  vectors/           test vector generators
versions/            lock files for Minecraft versions
```

### `server/` layout (target)

| Folder | Content |
|---|---|
| `main.blood` | entry point and command line |
| `config/` | `server.properties`, server files (ops, whitelist, bans, usercache, eula) |
| `net/` | reactor, connections, session state machine, packet adapters (packets to actions, events to packets) |
| `rcon/` | RCON protocol |
| `game/` | tick loop and composition of the L4 systems |
| `persist/` | mapping between the model and `anvil` (worlds, player data, stats) |

## Generated and vanilla-derived data

- `pkg/vanilla/` is generated by `tools/codegen/gen.py` and is gitignored.
- Vanilla jars, reports, traces, worlds and decompiled sources live in `~/.cache/coagulate/`.
- Generators are deterministic: the same input gives byte-identical output.

## Checks

`tools/check.sh` is the single entry point. It runs:
1. `tools/check_architecture.py`: layer and dependency rules, tooling inside packages, file size limits, gitignored data not tracked.
2. `blood check`, `blood test`, `blood lint` for the workspace.
3. Python tests for `harness/` and `tools/`.

A change is ready when `tools/check.sh` passes.

## Adding a package

1. Pick the layer. If it needs a higher layer, the design is wrong: move the shared part down or emit an event.
2. Add it to the layer table in this file and in `tools/check_architecture.py`.
3. Create `package.blood` with `caps: []`, a README and tests.
