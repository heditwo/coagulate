# coagulate (server runtime)

The Coagulate server process: network reactor, game thread, `server.properties`, Server List Ping, RCON, offline-mode login, configuration and the join into a flat world.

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
- Movement packets are dropped when the request queue is full (the next one carries a newer position). Join and Leave are never dropped.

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
    C->>T: accept_teleportation, chunk_batch_received, player_loaded, movement, keep_alive
```

## Files

| File | Content |
|---|---|
| `main.blood` | Command line, start-up, `serve` |
| `reactor.blood` | Poll loop, accept, read, write, idle timeouts, connection limit, requests to the game thread |
| `session.blood` | Game port state machine: handshake, status, legacy ping, login, configuration |
| `inbound.blood` | Serverbound play packets that the game thread uses |
| `packets.blood` | Packet payloads: pkg/protocol encoders, plus the ones pkg/protocol does not model |
| `game.blood` | `World`: players, join sequence, chunk sending, keep alive, commands |
| `chunk.blood` | Flat chunk body (26.4.1 wire form), view distance rule |
| `flat.blood` | `generator-settings` reader and the flat column |
| `offline.blood` | Offline UUIDs and the player name rule |
| `rcon.blood` | Source RCON codec and session, with the vanilla quirks |
| `tick.blood` | Tick loop and the request and reply types |
| `config.blood` | `Config` from `server.properties`, vanilla seed rules |
| `properties.blood` | Java `.properties` reader and writer |
| `client.blood` | `coagulate status-ping`, used as the container health check |
| `golden_tests.blood` | Byte comparisons with vanilla traces in `~/.cache/coagulate/traces` (skipped when absent) |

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
