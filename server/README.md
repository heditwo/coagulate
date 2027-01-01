# coagulate (server runtime)

The Coagulate server process: network reactor, game thread, `server.properties` and the server files, Server List Ping, RCON, login and configuration, and the composition of the game packages (`world`, `light`, `blocks`, `entity`) into vanilla's tick.

## Threads

```mermaid
flowchart LR
    C[Clients] -- TCP --> R
    A[RCON clients] -- TCP --> R
    subgraph Main thread
        R[Reactor<br/>std.sys.Poll, one queue<br/>framing, compression, login, configuration]
    end
    subgraph Server thread
        T[Tick loop, 20 TPS<br/>owns the World and the players]
    end
    R -- "Channel&lt;Request&gt; (bounded, 4096): Join, Play, Leave, Command" --> T
    T -- "Channel&lt;Reply&gt; (bounded, 1024) + Waker: framed packets, command output" --> R
```

- The reactor owns every socket. It does not block. It decodes frames, runs the login and configuration state machine (`session.blood`), and forwards decoded play packets to the game thread.
- The Configuration packets that are the same for every client (34 Registry Data, Update Tags, Finish Configuration) are framed and compressed once at start-up.
- The tick thread owns all game state. It frames and compresses its own packets, so the reactor only copies bytes. The flat chunk body is encoded once; each chunk packet adds only its position.
- No request is dropped. When the request queue is full, play packets (movement included), Join, Leave and RCON commands wait in order in the reactor's backlog, and the reactor stops reading from that connection until its requests have gone to the game thread, as vanilla never drops them.

## Join flow

```mermaid
sequenceDiagram
    participant C as Client
    participant R as Reactor (session)
    participant T as Tick thread (game)
    C->>R: intention, hello
    R->>C: setup_compression, login_finished (uncompressed, options 0x02)
    C->>R: login_acknowledged (compression on from here)
    R->>C: brand, update_enabled_features, select_known_packs
    C->>R: select_known_packs
    R->>C: 34 x registry_data, update_tags, finish_configuration
    C->>R: finish_configuration
    R->>T: Join
    T->>C: login ... container_set_content (vanilla order)
    T->>C: next tick: recipe_book_add, update_advancements, entity data, health, chunk batches
    C->>T: acce## Layout

| Folder | Content |
|---|---|
| `main.blood` | Command line, start-up log sequence, EULA check, `serve` |
| `config/` | `server.properties` (all vanilla keys, rewritten at start), ops, whitelist, bans, `usercache.json`, vanilla log lines and `logs/latest.log`, Java date formats |
| `net/` | Reactor, session state machine (handshake, status, login, configuration), serverbound play decoding, packet payloads, chunk packets, player tracking (ServerEntity timing), golden tests against vanilla traces |
| `rcon/` | Source RCON codec and session, with the vanilla quirks |
| `game/` | `World` and the tick loop: join and leave, movement rules, chunk map (`game_chunks.blood`), blocks and light, entities, weather, time and tick rate, commands (moving to `pkg/commands`), random seeds (`seeds.blood`) |
| `persist/` | World save and load: chunks (full and proto, light, block entities), `level.dat` and the saved data files, player data, stats and advancements |

## Game tick

- `World.tick`: player tickets, entity requests, block changes and events to players (Light Update first, then Block Update or Section Blocks Update in fastutil ShortOpenHashSet order), then `World.advance`: game time, weather (level random), scheduled block and fluid ticks, block events, block entities, light, then the chunk tick.
- Chunk loading follows vanilla's DistanceManager and ChunkMap (`world.ChunkMap`): forced and player tickets give levels, levels give generation statuses; a new world asks for the spawn chunk at start, and that area unloads at tick 2 and is saved as proto chunks. Unloads, eager saves (20 a tick, 10 s per chunk) and saves write chunks with their light and `isLightOn`.
- Events go to players as vanilla's `PlayerList.broadcast` sends them: by distance, without the player who caused them.
- `COAGULATE_TEST_SEED=1` (lab only) gives the random sources vanilla's seeds in start-up order, as the lab's test agent does for the vanilla server.

risons with vanilla traces in `~/.cache/coagulate/traces` (skipped when absent) |

## Hooks for the game packages

Each package owner writes the wiring for its package in its own file (`server/game/<area>.blood` for game calls, `server/net/<area>_adapter.blood` for packet and event encoding) and adds one line per hook it needs. The server lead owns the hooks below and reviews changes to them.

| Hook | Where it is called | What an area adds |
|---|---|---|
| `coagulate.inbound.routed(name)` (`net/routes.blood`) | before the protocol decode of every serverbound play packet | the packet names it handles itself (`"minecraft:container_click"`); such packets arrive as `PlayIn.Raw { id, body }` |
| `World.systems_packet(i, id, body, now_ms, out)` (`game/systems.blood`) | `World.play` for `PlayIn.Raw` | a call to its packet handler for its ids |
| `World.systems_server_tick(runs_normally, out)` | `World.tick`, first, before the level advances (MinecraftServer.tickChildren) | server functions (#tick, #load) |
| `World.systems_after_fluid_ticks(li, out)` | `World.advance`, after the fluid ticks and before the chunk tick | raids |
| `World.systems_spawn_state(li)` | `World.tick_chunks`, before the spawning chunks | natural spawning state and categories (`World.natural_spawn_chunk_count`) |
| `World.systems_spawn_for_chunk(li, cx, cz)` | each spawning chunk, after its thunder, in the shuffled order | NaturalSpawner.spawnForChunk |
| `World.systems_custom_spawners(li)` | after the ticking chunks, while spawn_mobs is on | phantoms, patrols, cats, wandering traders |
| `World.systems_level_tick(advanced, out)` | `World.tick`, after block events and the chunk tick (vanilla's entity phase) | its level tick (entities, players' level ticks) |
| `World.systems_entity_management(advanced, out)` | after the block entities, at the end of the level tick | entity changes to players (entityManager.tick, sendEntityChanges); entity requests from block entities are already applied inside finish_level_tick |
| `World.systems_player_tick(i, out)` | `World.tick`, per player, after chunk sending (vanilla's connection tick) | its per-player connection tick |
| `World.systems_client_info(i, info)` | Client Information in play (after the view distance is applied) | chat mode and other client settings |
| `World.systems_init() -> Option<str>` | once at start, after settings, seeds and levels exist, before chunks load | state built from them (`World.worldgen` pipelines from `settings.generator` for a saved world, or `settings.level_type` for a new one, and the seed); a problem string stops the start |
| `World.systems_generate(cx, cz, before, now)` | the chunk map, each time a chunk's status rises, in plan order, before light | raise the chunk in the world generator and put its content (and changed neighbours) into `w.level`; answer true (false keeps the flat template) |
| `World.systems_block_changed(x, y, z, old, new)` | each block change, when the server takes the level's changes | points of interest and other block change listeners |
| `World.systems_save(dir)` / `World.systems_load(dir)` | every world save / the load of an existing world | its saved data files (raids.dat, ender_dragon_fight.dat, scoreboard, command storage) |
| `World.systems_join_scoreboard(payloads)` | the join sequence, right after the initial recipe book | teams and displayed objectives (updateEntireScoreboard) |
| `World.systems_join_bossbars(i, payloads)` | the join sequence, after the level info, before the active effects | boss bars of the player (CustomBossEvents.onPlayerConnect) |
| `World.systems_join(i, out)` | the end of the join sequence, after the others see the new player | per-player state and packets at the end of vanilla's placeNewPlayer (custom boss bars) |
| `World.systems_leave(entity_id, out)` | first in `World.leave`, while the player is still in the list | its clean-up (CustomBossEvents.onPlayerDisconnect) |
| `World.systems_before_chunk_write(cx, cz)` | before each chunk copy for unload, eager save and save | state it keeps outside the level (open containers) into the chunk |
| `World.systems_chunk_loaded(cx, cz)` | a saved chunk enters the level from disk | restore package state from the chunk (world generation: `Chunk.structures`) |
| `World.systems_chunk_extra(kind, cx, cz) -> ChunkExtra` | every save (save-all, autosave, stop) for each loaded chunk and every unload, for kind `entities` and `poi`, independent of block changes | `.Unchanged` (the package tracks its own changes), `.Write(root)` for `dimensions/minecraft/overworld/<kind>/r.X.Z.mca`, or `.Remove` |
| `World.systems_load_chunk_extra(kind, cx, cz, root, out)` | a chunk enters the level and has saved data in that folder | restore the package's chunk data |
| `World.systems_chunk_unloaded(cx, cz, out)` | a chunk leaves the level, after `systems_chunk_extra` | drop the package's live state of the chunk (its entities leave the world once) |
| `world.Event` (`level.emit`) | sent by `World.flush_changes` at the start of each tick, as vanilla's `PlayerList.broadcast` | nothing: emit level events, sounds, block destruction and block events from package code |
| `blocks.Host` layer `EntityHost` (`game/entity.blood`) | block code side effects | drops, falling blocks, block events |

Player data: `persist/playerdata.blood` reads and writes `players/data/<uuid>.dat`; ask the server lead for a load or save hook for the fields your package owns.

## Run

```sh
blood run coagulate.main -- --properties server.properties
blood run coagulate.main -- status-ping 127.0.0.1 25565
```

If the properties file does not exist, Coagulate writes one with the vanilla defaults. Coagulate reads these extra keys. Vanilla ignores them:

| Key | Default |
|---|---|
| `coagulate.max-connections` | 1024 |
| `coagulate.idle-timeout-seconds` | 30 |
| `coagulate.rcon-idle-timeout-seconds` | 600 |

## Limits

- Offline mode only. With `online-mode=true` a login gets a disconnect message.
- The world is always the flat world from `generator-settings`; `level-type` is not read yet. Nothing is saved.
- Other players are in the tab list, but they are not shown as entities.
