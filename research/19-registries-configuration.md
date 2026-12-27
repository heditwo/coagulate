# 19. Registries, Tags and the Configuration Phase

Research note for Coagulate. Topic: the configuration phase and registry synchronisation, and the shortest path for a vanilla client to join and see a flat world.

**Version baseline:** latest Java Edition release is **26.4.1** (protocol **779**, data pack format **129.0**, resource pack format **104.0**, 2026-12-17). Most wire details below come from the current Minecraft Wiki "Java Edition protocol" pages (which track 26.4.1), a 26.4 (protocol 778) vanilla packet capture in `ezchr/go-mcjava`, a 26.3 (777) wire probe by JSPrismarine, the 26.3-verified notes on `minecraftdocs.dev`, and the mc-protocol library docs for 776 (26.2). Facts that are inferred or unverified are marked **[unverified]** or **[inference]**.

---

## Summary

- The **Configuration** state sits between Login and Play (since 1.20.2). A server cannot go from `Login Success` directly to Play. It must send registries, tags and `Finish Configuration`, then wait for `Acknowledge Finish Configuration` before it sends `Login (play)`.
- Order inside Configuration (vanilla, 26.x): `Update Enabled Features` → `Select Known Packs` (clientbound) → wait for `Select Known Packs` (serverbound) → one `Registry Data` packet per synchronized registry → one `Update Tags` packet → `Finish Configuration`. Resource pack tasks and the optional Code of Conduct task sit between registry sync and finish.
- **Known packs** are the only compression trick for registries. The vanilla client knows exactly one pack: `("minecraft", "core", <version>)`. If the client confirms the pack, the server lists entries by name only (no NBT). If not, every entry of every registry must carry full network NBT.
- Measured cost, 26.4 capture (pre-compression): names-only registries **13,801 bytes** for 34 registries vs **213,811 bytes** with full NBT. `Update Tags` adds **60,905 bytes** and is never covered by known packs. Total fast path ≈ **74.7 KB** vs ≈ **275 KB** with full NBT. In 26.3, JSPrismarine measured 9,975 bytes vs 157,839 bytes for registry data alone.
- The client **accumulates** everything and validates only when `Finish Configuration` arrives. Registry entry order defines numeric IDs. A reference to a missing entry disconnects the client. A wrong size or a missing required entry gives the generic "Network Protocol Error / Registry Loading" screen.
- The current wiki lists the **required entries and tags** for vanilla acceptance (see §4 and §5): at least one `dimension_type`, biome `minecraft:plains`, 26 damage types, 22 jukebox songs, 11 trim materials, instrument `ponder_goat_horn`, chicken variants `cold/temperate/warm`, 10 `pattern_item/*` tags, block_transformer tags `axe/hoe/shovel`, damage type tags `bypasses_shield/is_explosion/is_fire`.
- The **synchronized registry set changes every drop**: 32 in 26.3, 34 in 26.4 (adds `block_sound_set`, `dispense_behavior`) [source: 26.3 probe + 26.4 capture]. Packet IDs also change. Treat every protocol version as a separate data set.
- **Shortest path to "sees a world"** (proven by `jflat`, a 26.4 test server, and the mc-protocol 26.2 example): Registry sync + tags → `Finish Configuration` round trip → `Login (play)` (`isFlat=true`) → optional `Set Default Spawn Position` / `Player Abilities` → `Synchronize Player Position` → `Set Center Chunk` → `Game Event 13` ("start waiting for chunks") → `Chunk Batch Start` → `Level Chunk With Light` for a square around the player (jflat uses radius 4, mc-protocol radius 3, view distance 3) → `Chunk Batch Finished`. The client then closes the loading screen and sends `Player Loaded`.
- No registries or tags are needed from the client, and no resource pack is needed to join. `Client Information` and the brand/plugin messages are optional. Unknown client plugin messages (for example `minecraft:mod_list` added in 26.4) must be ignored, not rejected.

---

## Key findings

### 1. Versions and data churn

| Release | Protocol | Data pack | Resource pack | Synced registries (observed) |
| --- | --- | --- | --- | --- |
| 26.2 | 776 | 107.1 | 88.0 | (not probed here; mc-protocol targets 776) |
| 26.3 | 777 | 121.0 | 97.1 | 32 (JSPrismarine probe) |
| 26.4 | 778 | 129.0 | 104.0 | 34 (go-mcjava vanilla capture) |
| 26.4.1 | 779 | 129.0 | 104.0 | same family as 26.4 (assumed) |

- 26.3 added `block_transformer`, `worldgen/block_state_provider` (plus unsynced worldgen registries), 26.4 added `block_sound_set` and `dispense_behavior`. 26.2 added `sulfur_cube_archetype`. 26.1 added `world_clock`, `timeline`, mob sound variants.
- 26.3 renamed data-pack folders: `configured_feature` → `feature`, `configured_carver` → `carver`, `surface_rule` → `material_rule`, block state keys `Name/Properties` → `id/properties`. Do not hard-code old paths.
- 26.4 adds a clientbound-friendly custom payload `minecraft:mod_list`; the vanilla client sends an empty one at the start of configuration. It is a plugin message on channel `minecraft:mod_list` and can be ignored. The handshake host field can also carry query parameters now.

### 2. Configuration phase: order and state machine

```mermaid
sequenceDiagram
    autonumber
    participant C as Vanilla client
    participant S as Coagulate server
    C->>S: Handshake (next state 2, protocol 779)
    C->>S: Login Start (name, UUID)
    S->>C: Set Compression (optional)
    S->>C: Login Success
    C->>S: Login Acknowledged
    Note over C,S: state = Configuration
    C->>S: Client Information, Plugin Message(brand), mod_list (26.4+)
    S->>C: Update Enabled Features ["minecraft:vanilla"]
    S->>C: Select Known Packs [("minecraft","core","26.4")]
    C->>S: Select Known Packs (subset it knows)
    S->>C: Registry Data x N (name-only if core pack matched, else full NBT)
    S->>C: Update Tags (always full)
    S->>C: Finish Configuration
    C->>S: Acknowledge Finish Configuration
    Note over C,S: state = Play (server must wait for this packet)
    S->>C: Login (play) with isFlat=true
    S->>C: Player Abilities, Set Default Spawn Position (optional)
    S->>C: Synchronize Player Position
    C->>S: Confirm Teleportation
    S->>C: Set Center Chunk + Game Event 13 (start waiting for chunks)
    S->>C: Chunk Batch Start, Level Chunk With Light x K, Chunk Batch Finished
    C->>S: Player Loaded (loading screen closed)
```

State facts (26.3-verified, minecraftdocs.dev; wiki packets page 26.4.1):

- `Finish Configuration` is clientbound Configuration ID 0x03; `Acknowledge Finish Configuration` is serverbound Configuration ID 0x03; both are terminal packets that swap the protocol table.
- Other configuration packets (all optional for a minimal join): Disconnect 0x02, Keep Alive 0x04, Ping 0x05, Reset Chat 0x06, Resource Pack Pop/Push, Store Cookie, Transfer, Custom Report Details, Server Links, Clear/Show Dialog, Code of Conduct. Serverbound: Cookie Response, Plugin Message 0x02, Keep Alive 0x04, Pong 0x05, Resource Pack Response 0x06, Custom Click Action 0x08, Accept Code of Conduct 0x09.
- The vanilla server sends a serial task queue: registry sync, optional code of conduct, optional resource pack, then `PrepareSpawnTask` and `JoinWorldTask` (which sends `Finish Configuration`). The client decodes nothing until finish; it buffers registry data and tags in `RegistryDataCollector` and resolves at `handleConfigurationFinished`.
- If the server sends `Code of Conduct`, it must wait for `Accept Code of Conduct`. If it pushes a required resource pack, it must wait for a terminal `Resource Pack Response` and disconnect on decline. Without these, do not send them.
- After `Finish Configuration`, the terminal response has a 15-second clock on the client side (minecraftdocs 26.3). Configuration itself has no queue timeout, only keep-alive timeouts.
- Reconfiguration (Play → `Start Configuration` → `Acknowledge Configuration` → Configuration): in vanilla it only runs from a debug command. It does not re-send registries. Coagulate can skip it for MVP.
- **Never send Play packets before `Acknowledge Finish Configuration`.** A proxy post-mortem documents the exact failure: the client decodes the next bytes against the Configuration table and reports a bogus decode error.

### 3. Known packs negotiation

- Clientbound `Select Known Packs`: Configuration ID 15 (0x0F). Serverbound reply: Configuration ID 7 (0x07). Fields per pack: namespace, id, version (three strings).
- Vanilla server sends exactly one entry: `("minecraft", "core", <version>)`, where the captured 26.4 server sends `26.4` and 26.3 sends `26.3`. The client replies with the packs from that list that it also has. Reply is capped at 64 packs.
- Per minecraftdocs (26.3 client code): the comparison is **all or nothing**. If the client's answer is not exactly the request, the server sends every element of every synced registry in full. On a match, entries keep their name but carry no NBT, and the client re-reads the JSON from its own jar.
- The wiki confirms the fallback case: "even a completely vanilla server talking to a vanilla client may fall back to sending all registry data over the wire, if the two are on different protocol-compatible patch versions." go-mcjava therefore accepts a core version equal to its version or with a `.<patch>` suffix (for example server `26.2`, client `26.2.1`); vanilla logic itself is stricter [inference from source comment].
- A server may skip clientbound Known Packs entirely. Then the client sends no reply and every Registry Data entry must carry full NBT. mc-protocol's `autoInit` does the opposite: it offers `minecraft:core` and throws if the client does not confirm it.
- A server that modifies vanilla data must not claim the `minecraft:core` pack; the client would fill entries from its own jar and render stale data.
- **Caveat:** old wiki.vg FAQ warns that the Notchian client can answer Known Packs in surprising ways; test against real clients. First-hand implementations (go-mcjava, NanoLimbo, PicoLimbo PR #78) all ended up matching the version string carefully.

### 4. Synchronized registries (Registry Data, Configuration ID 0x07)

Field layout: `Registry ID (Identifier)`, `Entries (prefixed array of {Entry ID: Identifier, Data: Optional NBT})`. NBT here is network NBT (root compound, no name). The "optional" part is the payload; the entry name must always be listed. Entry order defines the numeric IDs used everywhere else in Play. If a registry is not mentioned at all, it does not exist in the session.

**26.4 capture: 34 packets, in this order (entry count):**

`worldgen/biome` 68, `chat_type` 7, `trim_pattern` 18, `trim_material` 11, `wolf_variant` 9, `wolf_sound_variant` 7, `pig_variant` 3, `pig_sound_variant` 3, `frog_variant` 3, `cat_variant` 11, `cat_sound_variant` 2, `cow_variant` 3, `cow_sound_variant` 2, `chicken_variant` 3, `chicken_sound_variant` 2, `zombie_nautilus_variant` 2, `painting_variant` 51, `sulfur_cube_archetype` 13, `dimension_type` 4, `damage_type` 51, `banner_pattern` 43, `enchantment` 43, `jukebox_song` 23, `instrument` 8, `test_environment` 1, `test_instance` 1, `dialog` 3, `world_clock` 2, `timeline` 4, `decorated_pot_pattern` 23, `block_transformer` 4, `worldgen/block_state_provider` 8, `block_sound_set` 138, `dispense_behavior` 27.

The 26.3 probe list is the same minus `block_sound_set` and `dispense_behavior` (32 registries).

**Entry shapes** (VoidMC 26.1.2 reference; wiki format pages; network codecs differ from disk codecs):

- `dimension_type`: `has_skylight`, `has_ceiling`, `has_ender_dragon_fight`, `coordinate_scale`, `min_y`, `height` (multiple of 16), `logical_height`, `infiniburn`, `ambient_light`, `monster_spawn_light_level`, `monster_spawn_block_light_limit`; optional `has_fixed_time`/`fixed_time`, `skybox`, `cardinal_light`, `attributes`, `timelines`, `default_clock`. Vanilla 26.4 has 4 entries in this id order: 0 `overworld`, 1 `overworld_caves`, 2 `the_end`, 3 `the_nether`.
- `worldgen/biome`: `has_precipitation`, `temperature`, `downfall`, `effects.water_color` (+ optional `foliage_color`, `grass_color`, `dry_foliage_color`, `grass_color_modifier`), optional `attributes`; optional `temperature_modifier`. Client never needs spawners/features/carvers.
- `damage_type`: `message_id`, `scaling`, `exhaustion`, optional `effects`, `death_message_type`.
- `chat_type`: `chat` and `narration` decorations, each `{translation_key, parameters[], style?}`.
- `painting_variant`: `asset_id`, width, height; mob variants: `assets` compound; `jukebox_song`: `sound_event`, `description`, `length_in_seconds`, `comparator_output`; `instrument`: `sound_event`, `use_duration`, `range`, `description`; `trim_material`, `trim_pattern`, `enchantment`, `banner_pattern`, `dialog` and the rest are defined on the wiki registry-format pages.

**What the vanilla client needs to accept Play (wiki, current):**

- `dimension_type`: at least one entry (the Login (play) packet has a required Dimension Type id). The id used must exist.
- `worldgen/biome`: `minecraft:plains` must exist (default for unloaded chunks).
- `damage_type`: `cactus, campfire, cramming, dragon_breath, drown, dry_out, ender_pearl, fall, fly_into_wall, freeze, generic, generic_kill, hot_floor, in_fire, in_wall, lava, lightning_bolt, magic, on_fire, out_of_world, outside_border, spear, stalagmite, starve, sweet_berry_bush, wither` (26 entries).
- `jukebox_song`: `11, 13, 5, blocks, bounce, cat, chirp, creator, creator_music_box, far, lava_chicken, mall, mellohi, otherside, pigstep, precipice, relic, stal, strad, tears, wait, ward` (22).
- `trim_material`: `amethyst, copper, diamond, emerald, gold, iron, lapis, netherite, quartz, redstone, resin` (11).
- `instrument`: `minecraft:ponder_goat_horn`.
- `chicken_variant`: `cold, temperate, warm`.
- The wiki table marks 13 registries as "Non-empty": `painting_variant`, `sulfur_cube_archetype`, `cat_variant`, `cat_sound_variant`, `chicken_sound_variant`, `cow_variant`, `cow_sound_variant`, `frog_variant`, `pig_variant`, `pig_sound_variant`, `wolf_variant`, `wolf_sound_variant`, `zombie_nautilus_variant`. minecraftdocs (26.3) notes 14 client-side registry validators: 13 `nonEmpty` checks and the timeline validator (the exact 13 are not listed there, so the match is [inference]). Omitting these registries is risky [inference: an absent registry fails non-empty validation].
- **Caution:** the wiki calls `chat_type`, `dialog`, `enchantment`, `trim_pattern`, `world_clock`, `timeline`, `test_environment`, `test_instance` "Optional". That means validation passes without them; chat will not render without `chat_type`. A safe MVP sends all vanilla entries anyway (names only when core pack matches).

**Why capture/embed beats hand-writing NBT:** a proxy author spent three days on Registry Data and solved it by embedding captured vanilla registry-codec bytes per version (NanoLimbo approach). go-mcjava generates its packets from Mojang's data generator plus a vanilla join. mc-protocol sets `autoInit: true` and sends "the full vanilla set". All three converge on the same advice: produce registry data from machine-readable vanilla data, not by hand.

### 5. Tags (Update Tags, Configuration ID 0x0E)

- Layout: tag-registry count; for each registry: registry Identifier, tag count; for each tag: tag Identifier (no `#`), prefixed array of VarInt numeric entry IDs. Tags are **already flattened** (nested tag refs resolved) and numeric, so they are only valid after registry data in the same configuration.
- One packet covers every **static** (built-in) registry plus every **synced dynamic** registry whose payload is not empty. In 26.4 capture: **16 tag registries, 60,905 bytes** (81% of the fast-path configuration bytes). Counts: `block` 318, `item` 241, `worldgen/biome` 89, `entity_type` 53, `damage_type` 38, `enchantment` 22, `fluid` 11, `banner_pattern` 11, `potion` 5, `game_event` 5, `timeline` 4, `point_of_interest_type` 3, `instrument` 3, `dialog` 2, `painting_variant` 1, `block_sound_set` 1.
- **Tags are never sourced from known packs.** If any Registry Data packet is sent during reconfiguration, all earlier tags are forgotten. Sending Finish Configuration without any Registry Data keeps old tags (a reload-style optimization; ignore for join).
- Wiki "must be defined for the vanilla client to accept Finish Configuration": banner pattern tags `minecraft:pattern_item/{bordure_indented, creeper, field_masoned, flow, flower, globe, guster, mojang, piglin, skull}`; block transformer tags `minecraft:axe`, `minecraft:hoe`, `minecraft:shovel`; damage type tags `minecraft:bypasses_shield`, `minecraft:is_explosion`, `minecraft:is_fire`. (These come from default item component values that refer to tags.)
- minecraftdocs adds the hard rule: a `HolderSet` field that names a tag **hard-fails on a client that lacks that tag**. That is why the tags packet must precede any Play traffic that references tags, and why trimming tags is risky.
- Other tags (mining tiers, tooltips, recipe ingredients) are not needed for join but affect UI and behavior. Start with the full captured packet; trim later only with client tests.

### 6. Feature flags and other configuration content

- `Update Enabled Features` (clientbound 0x0D): prefixed list of identifiers. Vanilla sends exactly `["minecraft:vanilla"]`. Feature flags gate experimental registries and elements; send before registry data. The 26.3 client declares four flags: `minecraft:vanilla`, `minecraft:trade_rebalance`, `minecraft:redstone_experiments`, `minecraft:minecart_improvements`. Coagulate should only send `minecraft:vanilla`.
- Optional configuration content, all skippable for join: brand plugin message (`minecraft:brand`), Server Links, Custom Report Details, Store Cookie / Cookie Request, Transfer, Show Dialog, Clear Dialog, Code of Conduct, Resource Pack Push/Pop, Keep Alive / Ping. JSON text components in 26.x are network NBT, not JSON strings; that includes disconnect reasons in Configuration.

### 7. Data packs and resource packs: where the registry data comes from

- A data pack is `pack.mcmeta` plus `data/<namespace>/<registry>/<path>.json`; tags are `data/<namespace>/tags/<registry>/<path>.json`. The vanilla pack lives inside `client.jar` and the inner `server.jar` under `data/minecraft/`. Registries: `dimension_type/`, `worldgen/biome/`, `damage_type/`, `chat_type/`, `banner_pattern/`, `enchantment/`, `instrument/`, `jukebox_song/`, `painting_variant/`, `trim_material/`, `trim_pattern/`, `wolf_variant/`, `dialog/`, `world_clock/`, `timeline/`, `block_transformer/`, `block_sound_set/`, `dispense_behavior/`, `sulfur_cube_archetype/`, `decorated_pot_pattern/`, `test_environment/`, `test_instance/`, `worldgen/block_state_provider/`, plus mob sound variants and others. Entries that live in folders marked experimental make the pack an experimental pack.
- Pack format numbers are per-drop: 26.2 = 107.1, 26.3 = 121.0, 26.4/26.4.1 = 129.0 (data); resource 88.0, 97.1, 104.0. `pack.mcmeta` now uses `min_format` / `max_format` arrays, not `pack_format` + `supported_formats`.
- On the wire, each registry JSON becomes one network-NBT entry in `Registry Data`. The vanilla client is lenient about schema here (wiki FAQ), but the network codec omits server-only fields (biome spawners/features, mob variant spawn conditions).
- Machine-readable sources:
  - Mojang data generator: `java -DbundlerMainClass=net.minecraft.data.Main -jar server.jar --reports --server` writes the full vanilla data pack (≈10,000 files, 34 MB for 26.3) and `reports/registries.json` (built-in registry name→id maps), `reports/blocks.json` (block states), etc.
  - `misode/mcmeta` branches: `data`, `registries`, `summary`, one commit/tag per version (26.4.1 included).
  - `PrismarineJS/minecraft-data`: PC 26.2/26.4 data in progress (PR #1358 open, issue #1197); check coverage before relying on it for 26.4.1.
- Resource packs: nothing is mandatory for join. A server-pushed pack uses `Add Resource Pack` in Configuration and a terminal `Resource Pack Response`; a required pack must disconnect on decline. The vanilla server offers one pack from `server.properties`; the protocol supports a stack. Skip for MVP.
- Pack loading order: later packs override earlier ones; tags merge unless `"replace": true`. Known packs use the same stacking rule when multiple packs match.

### 8. Minimal "join and see a world" path (flat world)

**Configuration (mandatory):**

1. Handshake (protocol 779, next state 2) and Login Start.
2. Optional `Set Compression` (threshold 256 is vanilla), then `Login Success`. Offline mode needs no Encryption Request. Receive `Login Acknowledged`.
3. Send `Update Enabled Features` with `minecraft:vanilla`.
4. Either (a) send `Select Known Packs` offering `("minecraft","core","26.4.1")` (or the matching drop string), wait for the serverbound reply, and if it matches send the 34 `Registry Data` packets with names only; or (b) skip Known Packs and send the 34 packets with full NBT. Hybrid: match per reply, fall back to full NBT when the reply is empty/mismatched.
5. Send `Update Tags` (16 tag registries, 60.9 KB in 26.4).
6. Send `Finish Configuration`; wait for `Acknowledge Finish Configuration`.

**Play (minimum demonstrated by jflat on 26.4 and the mc-protocol 26.2 example):**

| Step | Packet | Flat-world notes |
| --- | --- | --- |
| 1 | `Login (play)` | Entity ID, `isHardcore=false`, dimension names list `["minecraft:overworld"]`, max players, view distance (2–32), simulation distance, reduced debug, respawn screen, limited crafting, **Dimension Type VarInt id** (index into your `dimension_type` list; vanilla order puts `minecraft:overworld` at 0), Dimension Name Identifier, hashed seed Long, game mode, previous game mode, **isFlat=true**, isDebug=false, death location absent, portal cooldown 0, **sea level** (jflat uses -63), online mode, enforces secure chat |
| 2 | `Player Abilities` (optional) | jflat omits it; mc-protocol sends flags 0x0F, fly 0.05, walk 0.1 |
| 3 | `Set Default Spawn Position` (optional) | jflat sends (0,-60,0); client default is 8,64,8 |
| 4 | `Synchronize Player Position` | Teleport id 1, (0.5, y, 0.5), flags 0 |
| 5 | `Confirm Teleportation` (serverbound) | Client sends it; server ignores or matches id. 26.3 adds echoed X/Y/Z/yaw/pitch |
| 6 | `Set Center Chunk` (optional) | 0,0. Not needed if chunks stay inside default loading area around origin (2×view+7 wide) |
| 7 | `Game Event` id **13** | "Start waiting for chunks". **Required after every Login (play) and Respawn**; without it the loading screen never closes |
| 8 | `Chunk Batch Start`, `Level Chunk With Light` × K, `Chunk Batch Finished` | jflat: radius 4 (9×9) with view distance 4; mc-protocol: radius 3 (7×7) with view distance 3. Client does not render a chunk until its 8 neighbors are loaded and lit. Include heightmaps, block states, biome palette referencing `minecraft:plains`, and lighting |
| 9 | `Player Loaded` (serverbound) | Client sends when "Loading terrain..." closes (or after 60 ticks) |

- The chunk for a flat world is the same packet as any world. For a superflat column the client only sees: a `dimension_type` (vanilla `minecraft:overworld` = min_y −64, height 384, logical_height 384; or a custom entry with `min_y=0`, `height=256`), `isFlat=true` (void fog / horizon at Y=0 instead of 63), and chunks whose block-state palettes contain the flat layers (for example bedrock, dirt, grass_block) with air above. A custom `dimension_type` must be sent with full NBT because `minecraft:core` does not contain it, and chunk section count must equal `height/16`.
- Chunk heightmaps use the 1.21.5+ flat array encoding (prefixed array of {type, long[]}), not NBT. Get this from a chunk-focused note.
- Keep alive: answer client keeps alives and send your own (vanilla every ~10–15 s) in Play. Not needed before the loading screen closes in a short join.
- Everything else the vanilla server sends after Login (Change Difficulty, Set Held Item, Update Recipes, Commands, Player Info Update, Update Time, world border, recipes, inventory, entities) is optional for "sees a world". jflat sends none of them and the client can walk around.
- Handy fact: the wiki FAQ's "minimum packets to get past loading terrain" (1.21.4) lists exactly: Login Success, Login Acknowledged, Registry Data, Finish Configuration, Acknowledge, Login (play), Game Event (start waiting for chunks), Chunk Data and/or Synchronize Player Position.

### 9. Failure modes reported by others

- **Skipping Configuration** (sending Play packets right after Login Success): client decodes against the wrong table → "Failed to decode packet 'clientbound/minecraft:login'" or similar.
- **Missing or wrong-length Registry Data NBT**: later packets look like random IDs → "Was larger than I expected" or ID collisions. One hand-written NBT bug caused a cascade on all 1.21.x versions.
- **Missing required entry or tag**: client shows "Network Protocol Error — Registry Loading" with "Unbound values in registry ..." or "Failed to load registries due to errors" and disconnects. No useful server-side error.
- **Version mismatch with known pack**: a 26.2-style client behind a translator got names only and dropped with Network Protocol Error (Registry Loading); go-mcjava now falls back to full NBT for any client that does not report a matching core pack. Horizon issue #15138 is the same class of bug ("offer the client's own core pack; 26.2 clients fail to load 26.3 registry data").
- **Wrong VarInt vs Int** in Set Center Chunk coordinates or a stale registry-dependent ID: decode errors ("found 10 bytes extra").
- **Do not require the client's Known Packs reply content** beyond using it for the fast path; ignore unknown plugin messages and unknown serverbound config packets that are harmless (mod_list, brand, Client Information).

---

## Resources

Primary protocol documentation:

- https://minecraft.wiki/w/Java_Edition_protocol/Packets — current (26.4.1) packet reference: Configuration section (Feature Flags 0x0D, Registry Data 0x07, Update Tags 0x0E, Known Packs 0x0F, Finish Configuration 0x03) and Play packets (Login (play), Game Event 13, Set Center Chunk, Chunk Data and Update Light, Synchronize Player Position, Player Abilities, Start Configuration).
- https://minecraft.wiki/w/Java_Edition_protocol/Registries — synchronized registry list, NBT formats, Known Packs negotiation flow, required damage types/songs/trim materials/chicken variants and required tags for vanilla acceptance.
- https://minecraft.wiki/w/Java_Edition_protocol/FAQ — recommended login sequence; "minimum packets to get past loading terrain".
- https://minecraft.wiki/w/Java_Edition_protocol/Chunk_format — chunk section, palette, heightmap and lighting structure.
- https://minecraft.wiki/w/Data_pack — data pack folder structure, pack.mcmeta, pack format history, experimental folders.
- https://minecraft.wiki/w/Dimension_type — all dimension_type JSON/NBT fields and vanilla values.
- https://minecraft.wiki/w/Java_Edition_26.4 and https://minecraft.wiki/w/Java_Edition_26.3 and https://minecraft.wiki/w/Java_Edition_26.4.1 — per-release protocol/data/resource pack versions and new registries, mod_list payload, folder renames.
- https://minecraft.wiki/w/Java_Edition_data_values/Protocol_and_data_versions — protocol → data version table for 26.x releases.
- https://voidminecraft.github.io/VoidMC/reference/protocol-specs/v26.1.2/configuration.html — clean packet-by-packet Configuration spec (26.1.2) with IDs and semantics.
- https://voidminecraft.github.io/VoidMC/reference/protocol-specs/v26.1.2/registries.html — synced registry list, Known Packs handshake, entry NBT schemas for biome, dimension_type, chat_type, damage_type, painting, variants, enchantment, jukebox song, instrument.
- https://voidminecraft.github.io/VoidMC/reference/protocol-specs/v26.1.2/tags.html — Update Tags wire layout and which tag registries the client uses.
- https://minecraftdocs.dev/systems/networking/protocol-phases — 26.3-verified explanation of login/configuration/play phases, configuration task queue, PrepareSpawnTask, reconfiguration.
- https://minecraftdocs.dev/systems/foundations/identifiers-and-registries — 26.3-verified client registry layers, RegistryDataCollector, all-or-nothing Known Packs match, feature flags.
- https://minecraftdocs.dev/systems/foundations/tags — 26.3-verified tag sync, "client gets integers", HolderSet hard fail on missing tag.

Reference implementations and field reports:

- https://github.com/ezchr/go-mcjava — Go protocol library for 26.2/26.3/26.4; `server/server.go` shows Known Packs fallback + resource pack handling + config loop; `cmd/jflat/main.go` is a minimal 26.4 superflat server; `v778/vanilla/` holds the 37 captured vanilla configuration packets (26.4) and `v778/vanilla_full/` the full-NBT variants.
- https://github.com/BoomEaro/NanoLimbo — lightweight Java limbo server; embeds per-version captured registry codec bytes; history of rewriting login→configuration for 1.20.5+ known packs.
- https://github.com/czp3009/minecraft-protocol/blob/master/protocol-server/README.md — protocol-server preset that negotiates Status/Login/Configuration and sends the first Login (play); documents resource pack flow in Configuration.
- https://github.com/Quozul/PicoLimbo/pull/78 — merged PR that handles `select_known_packs` and skips registry NBT when accepted.
- https://github.com/horizon-rust/horizon/issues/15138 — bug report: "offer the client's own core pack; 26.2 clients fail to load 26.3 registry data".
- https://hypixel.net/threads/i-thought-proxying-minecraft-would-take-a-weekend-it-took-13-days-heres-why.6064963/ — first-hand account of Configuration and Registry Data failures and the capture-and-embed fix (plus 1.21.5+ heightmap format change).
- https://jsprismarine.dev/research/java-registries-and-components — 26.3 probe: 32 registry_data packets, 15 tag registries, 157,839 → 9,975 bytes with known pack; registry growth across releases.
- https://jsprismarine.dev/research/java-datapacks — data pack format, data generator invocation, pack version history, misode/mcmeta and minecraft-data licensing/sources.
- https://jsprismarine.dev/plans/java-multiprotocol — plan for serving many protocols: per-version registry ids, core pack fast path, disconnect clients without the pack.
- https://github.com/PrismarineJS/minecraft-data — per-version JSON data (registries, blocks); 26.4 support in PR #1358.
- https://github.com/misode/mcmeta — processed vanilla data/registry branches per version, including 26.4.
- https://mc-protocol.vercel.app/docs/server and https://mc-protocol.vercel.app/docs/connection-states and https://mc-protocol.vercel.app/packets/config/registrydata — mc-protocol (26.2/776) docs: autoInit sequence, join packet order, Registry Data page.
- https://c4k3.github.io/wiki.vg/Protocol.html and https://wikivg.booky.dev/Protocol_FAQ — archived wiki.vg protocol and FAQ (older versions; useful historical notes on Known Packs).

---

## Open questions

1. **True minimum registry set for 26.4.1.** The wiki gives explicit required entries and tags, but no complete minimal list of registries. Unknown: whether omitting `chat_type`, `dialog`, `test_environment`, `test_instance`, `enchantment`, `trim_pattern`, `world_clock`, `timeline` passes validation; whether omitting the 13 non-empty variant registries fails `RegistryValidator.nonEmpty`. Needs a client test matrix.
2. **Minimum tag set.** Only 16 required tags are documented as "must be defined". How many of the other ~770 tags can be dropped before a client error or broken UI appears? Are tags referenced by default item components the only hard requirement? Test with a probe client and inspect client log.
3. **Patch-version Known Packs matching for Coagulate.** Which core version string does a 26.4.1 client report when the server offers `26.4` (and vice versa)? go-mcjava accepts prefix match as a deliberate deviation; vanilla would send full NBT. Measure both.
4. **Protocol-version strategy.** One version at a time (26.4.1/779) or multi-version (26.2–26.4.1 like go-mcjava)? Each adds generated registry tables, tag tables, packet IDs and codec changes. Start with one version.
5. **Registry data generation pipeline in Blood.** No Blood library for binary NBT or JSON is known to the author; check the Blood standard library / community packages first. Plan for a build-time generator (tool written in another language?) that emits data tables or prebuilt packet bytes consumed by Blood.
6. **Client behavior on unknown or extra registry IDs.** A client error exists ("The server send registries with unknown keys"); does it apply only to unknown keys inside known registries or also to whole unknown registries? Not documented clearly.
7. **Chunk format details for 26.4.1.** Heightmap array encoding (1.21.5+), lighting sections, biome palette, and the exact minimum chunk neighborhood (3×3 vs 5×5 vs 7×7) for the loading screen to close. jflat works with radius 4; mc-protocol says radius 3 with view distance 3; a smaller ring may work or not.
8. **Flat-world specifics.** Does the client use `sea_level` for anything visible in a flat world? jflat sends -63; vanilla superflat defaults may differ. What is the correct `dimension_type` for a custom flat world if Coagulate wants min_y=0/height=256?
9. **Reconfiguration and /reload.** Not needed for MVP, but decide whether Coagulate will implement `Start Configuration` and Update Tags in Play for reloading datapacks.
10. **Mod list and future payloads.** 26.4 sends `minecraft:mod_list` at configuration start. Confirm ignoring it is safe (vanilla server accepts an empty list; unknown channels are normally ignored). Check if 27.x changes the configuration flow.
11. **Licensing.** Vanilla data pack data and registry JSON are under Mojang's EULA; misode/mcmeta has no license; minecraft-data says MIT without a LICENSE file. Redistributing embedded vanilla registry bytes may need legal review.

---

## Recommendations for Coagulate

1. **Target one protocol version first (26.4.1 / 779) and generate all registry and tag data from Mojang's own jar at build time.** Run the data generator (`--reports --server`) and keep: built-in registry id maps (`reports/registries.json`, `blocks.json` for block states), the vanilla data pack's JSON for the 34 synchronized registries, and the 16 tag registries. Store the result as versioned data assets keyed by protocol number. Do not hand-write registry NBT.
2. **Keep a raw-bytes fast path plus a structured path.** Capture one vanilla 26.4.1 join (for example with a probe client) and store the seven non-registry configuration packets (Update Enabled Features, Select Known Packs, Update Tags, Finish Configuration) and the per-registry name lists. At runtime: build `Registry Data` from structured entries when Coagulate needs custom entries; otherwise send the captured payload. This is how NanoLimbo and go-mcjava stay correct.
3. **Implement Known Packs with a safe fallback.** Offer `("minecraft", "core", version)` where version is chosen to match the client's game version when known from the handshake's protocol number; if the client's reply is empty or does not match, send full-NBT Registry Data. Never claim `minecraft:core` if Coagulate modifies any vanilla entry. Consider an option to skip Known Packs entirely for the first prototype (simpler, bigger join).
4. **Model registries as ordered maps with stable numeric IDs.**
   - Static registries: generated name→id tables from `reports/registries.json` (block, item, entity_type, sound_event, particle_type, ...). IDs differ per version; never persist numeric IDs across versions.
   - Dynamic synced registries: ordered `Vec<(Identifier, Option<EntryData>)>` built from data pack JSON. Numeric id = index. Preserve vanilla entry order when using the core pack.
   - Registries loaded from data packs must resolve entry references by name (a two-phase load: names first, then bind references) because entries cross-reference each other.
5. **Always send the full captured `Update Tags` for the selected version in Configuration.** It is 61 KB (compressed much smaller). Add a build-time check that the 16 required tags above are present and that every tag ID is within the registry's entry count. Later, consider trimming with a client test matrix; do not trim before the world join works.
6. **Implement configuration as an explicit state machine with a strict order guard.** States: Handshake → Login → Configuration (AwaitClientInfo / AwaitKnownPacks / SendRegistries / SendTags / AwaitFinishAck) → Play. Reject or ignore packets that are out of order; never emit a Play packet before `Acknowledge Finish Configuration`. Keep the ordering as data so packet IDs come from a per-version table.
7. **Minimal Play bootstrap for a flat world:**
   - `Login (play)`: vanilla `minecraft:overworld` dimension type (id 0), dimension `minecraft:overworld`, `isFlat = true`, game mode creative, view distance 3–4, simulation distance 2, sea level per test, `hashedSeed = 0`, no death location, `onlineMode = false`, `enforcesSecureChat = false`.
   - `Set Default Spawn Position` (optional), `Synchronize Player Position` (teleport id 1), `Set Center Chunk` (0,0), `Game Event 13`, `Chunk Batch Start`, 7×7 or 9×9 `Level Chunk With Light`, `Chunk Batch Finished`.
   - Send `Player Abilities` and `Update Time` when convenient; add `Update Attributes` only when movement attributes matter.
   - Flat chunk generator server-side: bedrock at min_y, dirt layers, grass at y=−60 (or your chosen height), air above; one biome (`minecraft:plains`); single-valued palettes; full sky light in open air; heightmap for the top non-air block.
8. **Build a conformance harness before gameplay code.** A small probe client (like JSPrismarine's 150-line probe) that:
   - connects with protocol 779, answers Known Packs with and without `minecraft:core`,
   - parses all 34 `Registry Data` packets and `Update Tags` and asserts counts match the version table,
   - records the exact bytes of one join from the vanilla server for golden tests,
   - drives the real 26.4.1 client in CI (or manually) to verify the loading screen closes.
   The harness also protects against the per-drop registry set changes.
9. **Fail loud and early in tests, fail gracefully in production.** Validate at startup that the required entries and tags exist and that every `HolderSet`/tag reference in your bundled registry data resolves. At runtime, a failed Known Packs negotiation must fall back to full NBT, not disconnect.
10. **Defer** resource packs, dialogs, code of conduct, cookies, transfer, reconfiguration, and tagged reload to later phases. They are optional for join and add state-machine surface. Do keep the capacity to add them: the common packets are legal in both Configuration and Play, and the state table should allow them.
