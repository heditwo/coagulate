# 20 — Commands and chat: Brigadier, the Commands packet, signing, RCON and the console

Research date: 2026-12-26. Target context: current Java release **26.4.1** (protocol 779, data pack 129.0, released 2026-12-17). Most decompiled evidence below is from **26.1.1** sources, the newest public decompilation found. Items marked **(unverified)** or **(secondary)** are not confirmed from primary sources.

## Summary

- Mojang **Brigadier** is a small MIT-licensed Java library (47 classes, version **1.3.11** shipped in 26.3). It holds the command tree, parses with cursor tracking, provides completions, and implements redirect and fork semantics. The server builds the tree per command set; the **Commands** packet sends a per-player filtered, numbered graph to the client.
- The wire format is compact: VarInt-prefixed node array + root index. A node is flags byte, child index array, optional redirect index, optional name, optional parser id + properties, optional suggestion provider. Flags: node type (0 root, 1 literal, 2 argument), executable, has redirect, has custom suggestions, restricted (0x20, added in 1.21.6 (secondary)).
- Parser ids are **registry ids** of `minecraft:command_argument_type`, not names. They are version-specific and changed with **26.4**: Brigadier parsers moved from `brigadier:*` into `minecraft:*`, `brigadier:string` split into `minecraft:word`, `quoted_string`, `greedy_string`, key-only resource parsers were dropped, and properties changed for several arguments. Public tables are stale (minecraft-data stops at 26.1; mcproto-types 0.10.0 claims 26.3 but lacks six parsers 26.3 actually uses).
- The data generator report `generated/reports/commands.json` is the best tree oracle. Its format changed in **26.4-pre-1** (nested `argument` objects, `permissions` on every node, `custom_suggestion`), and it still omits redirects to the root node (`/execute run`) (MC-184512).
- Node order on the wire is **breadth-first** from the root: enqueue children in tree order, then the redirect target. Child order is node insertion order. To match vanilla byte for byte, Coagulate must match registration order, the per-player permission filter (`canUse`), the restricted-flag rule, parser ids, and property bytes.
- Chat signing is still live in 26.3/26.4. Messages are signed with a session key (RSA/SHA-256, signature format version 1) over sender, session UUID, index, salt, timestamp, content and the last-seen window (up to 20 signatures). Chat types are a data-driven registry (7 vanilla types) used to decorate messages; messages carry a chat-type holder (registry id or inline) plus sender (and optional target) name.
- RCON is the Source RCON protocol in little-endian form. Vanilla has quirks: 1460-byte read buffer, login success replies type 2 with empty payload, auth failure uses request id -1, command output is split by 4096 **Java chars** into type 0 packets with double NUL, unknown request types return a text error, RCON runs as permission level OWNER (level 4).
- The vanilla console is simple: a daemon thread reads UTF-8 lines from `System.in`, queues them, and the server tick runs them through `performPrefixedCommand`. There is no readline or tab completion. Vanilla 26.1 also ships a JSON-RPC management server (`management-server-*` properties) as a newer remote API.
- **Byte-for-byte verification plan**: pin the server jar and version; regenerate `commands.json`; capture the real Commands packet from a vanilla server (offline mode, localhost) at each permission level with a small recording client; store uncompressed packet payloads as fixtures; compare Coagulate output byte for byte. Also probe tab completion with a fixed input corpus and compare response sets (start, length, matches, tooltips). Learn parser ids and property layouts from the capture, not from stale tables.

## Key findings

### 1. Brigadier design (MIT, version 1.3.11)

Sources: Mojang/brigadier repo, README, source files, jsprismarine research (26.3 jar `META-INF/libraries.list`).

- License: MIT, "Copyright (c) Microsoft Corporation". Repo is active (last master commit noted as 9ba4f13, test for contextual arguments; 1.3.10 and 1.3.11 exist on libraries.minecraft.net; maven-metadata.xml is stale).
- Core types:
  - `CommandDispatcher<S>`: owns the tree; methods `register`, `parse`, `execute`, `getCompletionSuggestions`, `getAllUsage`, `getSmartUsage`, `getPath`, `findNode`, `findAmbiguities`, `setConsumer`.
  - Nodes: `RootCommandNode` (literals only as children), `LiteralCommandNode`, `ArgumentCommandNode` (name, `ArgumentType`, optional suggestion provider). `CommandNode` holds children in a `LinkedHashMap`, plus optional redirect target, redirect modifier, fork flag, requirement predicate, and command callback.
  - `addChild` merges nodes with the same name: it takes the new command callback and recursively merges grandchildren. Insertion order of first occurrence is preserved. **This order drives wire child order.**
  - Builders: `literal()`, `argument(name, type)`, `.then()`, `.executes()`, `.requires()`, `.redirect()`, `.fork()`, `.suggests()`, `.forward()`.
  - Built-in argument types only: `BoolArgumentType`, `FloatArgumentType`, `DoubleArgumentType`, `IntegerArgumentType`, `LongArgumentType`, `StringArgumentType` with `StringType` = SINGLE_WORD, QUOTABLE_PHRASE, GREEDY_PHRASE. Everything in `minecraft:*` is implemented by the game.
  - Parsing: `parse()` never throws. It returns `ParseResults` with a context, reader cursor, and a map of child node → syntax exception. On multiple viable branches, it prefers results that consumed all input and have no exceptions. Separator must be a space; missing separator gives `dispatcherExpectedArgumentSeparator`.
  - Context: `CommandContext`, `CommandContextBuilder`, `ContextChain` (stages MODIFY, EXECUTE), `ParsedArgument`, `ParsedCommandNode`, `StringRange`, `SuggestionContext`.
  - Suggestions: `ArgumentType.listSuggestions(context, builder)` returns `CompletableFuture<Suggestions>`. `CommandDispatcher.getCompletionSuggestions(parse, cursor)` finds the suggestion context at the cursor, asks every child node of its parent for suggestions, merges them, deduplicates and sorts with `compareToIgnoreCase`.
  - Exceptions: `CommandSyntaxException` with 27 built-in factories (`BuiltInExceptions`), simple/dynamic exception types.
- Fork/redirect execution (since commit b92c420, Oct 2023):
  - `execute(ParseResults)` flattens the context chain. A redirect with a modifier applies it once per source; a fork turns one source into many. Fork mode is sticky.
  - Empty fan-out returns 0. A syntax error inside a forked branch is reported to the `ResultConsumer` with 0 and drops that branch; other branches continue. Unforked errors propagate.
  - A forked command's integer result is the count of branches that executed (1 per branch), not the sum of results.
  - This is the model for `/execute as`, `/execute at`, `/execute on` and the `max_command_forks` / `max_command_sequence_length` gamerules (new names since 1.21.11; defaults reported as 65536, secondary).
- Errors use Minecraft-specific message keys in vanilla; Brigadier's built-in messages are only defaults. For byte-exact error strings, the message catalog must also match.

### 2. Brigadier test suite (useful as a conformance corpus)

Repo layout under `src/test/java/com/mojang/brigadier/`:

| Test file | @Test count | Notes |
| --- | --- | --- |
| `CommandDispatcherTest.java` (650 lines) | 35 | Execute, unknown/impermissible/ambiguous commands, redirects, forks, empty redirect modifier (MC-256419), exception behavior in forked/non-forked paths, path/findNode, result consumer |
| `CommandSuggestionsTest.java` (339 lines) | 16 | Root and subcommand completion, partial input, cursor movement, redirects, lots of redirects, contextual arguments, `execute` simulation, input offsets |
| `StringReaderTest.java` (587 lines) | 65 | Reader cursor, quoted strings, escapes, whitespace, unquoted strings |
| `CommandDispatcherUsagesTest.java` (198 lines) | 6 | Usage strings |
| `context/ContextChainTest.java` (137 lines) | 3 named tests (raw `@Test` count 5) | Single-stage, multi-stage, missing-execute chain cases |
| `arguments/StringArgumentTypeTest.java` | 9 | String escaping and parsing |
| `builder/ArgumentBuilderTest.java` | 4 | Redirect/fork guards |
| Other files | — | Bool/Double/Float/Integer/Long argument types, builder tests, node tests, Suggestions/SuggestionsBuilder tests, exception tests, JMH benchmarks |

- The tests are JUnit 4.11 + Hamcrest + Mockito (test scope) with JMH benchmark sources; MIT-licensed. They are a good behavioral test list for a Blood port (rewrite, do not link Java).
- The vanilla server adds no public command test suite; conformance must come from the data generator report and live packet/behavior capture.

### 3. The Commands packet and node encoding

Sources: Minecraft Wiki protocol pages (26.3, protocol 777), VoidMC 26.1.2 spec, 26.1.1 decompiled `ClientboundCommandsPacket.java`, `Commands.java`, `ArgumentTypeInfos.java`, `SuggestionProviders.java`, JSPrismarine 26.4 commit.

Packet (Play, clientbound; id **0x10** in 26.3, check per protocol version):

```
Commands packet:
  nodes: Prefixed Array (VarInt count) of Node
  rootIndex: VarInt
```

Node:

| Field | Type | When |
| --- | --- | --- |
| flags | u8 | always |
| children count | VarInt | always |
| children | VarInt[] indices | always |
| redirect index | VarInt | flags & 0x08 |
| name | String (32767) | literal or argument |
| parser id | VarInt | argument only |
| parser properties | varies | argument only (see below) |
| suggestions | Identifier (<=26.3) or suggestion-provider entry id + optional fields (26.4) | flags & 0x10 |

Flags byte:

| Bits | Meaning |
| --- | --- |
| 0x03 | node type: 0 root, 1 literal, 2 argument (3 unused) |
| 0x04 | executable (`node.getCommand() != null`) |
| 0x08 | has redirect |
| 0x10 | has custom suggestion provider |
| 0x20 | restricted (requirement fails for a no-permission source) |
| 0xC0 | unused, must be 0 |

Server-side construction in 26.1.1 (`Commands.sendCommands`):

1. `fillUsableCommands` copies the dispatcher root into a new root, recursively keeping only children where `child.canUse(playerCommandSource)`. Redirects are remapped to the copied target. So **each player receives a differently filtered tree**, based on their permission set. The inspector's `isRestricted` is computed once against a source with `PermissionSet.NO_PERMISSIONS`, not per player.
2. `ClientboundCommandsPacket` enumerates nodes with **BFS**: start queue = [root]; poll node, skip if seen, assign next id, enqueue all children in order, then enqueue redirect target if present. Root id is 0.
3. Children are written as `ids.get(child)` in `node.getChildren()` order (insertion order).
4. Parser id = `BuiltInRegistries.COMMAND_ARGUMENT_TYPE.getId(info)`; properties come from `ArgumentTypeInfo.serializeToNetwork`.
5. Suggestion provider id comes from `SuggestionProviders.getName(provider)`; any unregistered provider is sent as `minecraft:ask_server`.

Parser registry in 26.1 (`ArgumentTypeInfos.bootstrap`, verified order and ids 0–56):
`brigadier:bool, float, double, integer, long, string` (0–5), then `entity, game_profile, block_pos, column_pos, vec3, vec2, block_state, block_predicate, item_stack, item_predicate, color, hex_color, component, style, message, nbt_compound_tag, nbt_tag, nbt_path, objective, objective_criteria, operation, particle, angle, rotation, scoreboard_slot, score_holder, swizzle, team, item_slot, item_slots, resource_location, function, entity_anchor, int_range, float_range, dimension, gamemode, time, resource_or_tag, resource_or_tag_key, resource, resource_key, resource_selector, template_mirror, template_rotation, heightmap, loot_table, loot_predicate, loot_modifier, dialog, uuid` (6–56).

Property encodings (26.1):
- Numeric ranges (float, double, integer, long): flags byte (0x01 min present, 0x02 max present), then the present bounds (f32/f64/i32/i64, big-endian like all Java protocol fields).
- `brigadier:string`: VarInt enum 0 SINGLE_WORD, 1 QUOTABLE_PHRASE, 2 GREEDY_PHRASE.
- `minecraft:entity`: one byte, 0x01 single, 0x02 players only.
- `minecraft:score_holder`: one byte, 0x01 allow multiple.
- `minecraft:time`: i32 min ticks.
- `minecraft:resource`, `resource_or_tag`, `resource_key`, `resource_or_tag_key`, `resource_selector`: one identifier (registry id string).
- All other parsers: no property bytes.

Parser registry in 26.3 (secondary: JSPrismarine analysis of 26.3 report):
- 94 root commands, 2475 nodes: 1 root, 1197 literal, 1277 argument.
- 59 distinct parsers used. Six are not in the 26.1 id list: `minecraft:context_float_provider`, `minecraft:context_int_provider`, `minecraft:feature`, `minecraft:slot_source`, `minecraft:swing_animation`, `minecraft:team_color`. Thus ids for new entries are unknown from public tables.
- Four 26.1 parsers are unused in 26.3: `brigadier:long`, `minecraft:angle`, `minecraft:color`, `minecraft:item_slots`.

Changes in 26.4 (sources: JSPrismarine 26.4-pre-1 delta, JSPrismarine commit a79d7ac transcribed against 26.4-rc-1, mcmeta 26.4.1 report):
- The registry was rebuilt as `minecraft:command_argument_type`. `brigadier:bool/float/double/integer/long` became `minecraft:bool/float/double/integer/long`.
- `brigadier:string` split into three entries: `minecraft:word`, `minecraft:quoted_string`, `minecraft:greedy_string`.
- `minecraft:pattern` was added (regex + optional message); no vanilla command uses it.
- `minecraft:resource_key` and `minecraft:resource_or_tag_key` were removed; commands now use `resource` / `resource_or_tag`.
- Properties changed: `minecraft:score_holder` writes one boolean byte (`multiple`); `vec2` and `vec3` write boolean byte `auto_center`; `context_float_provider`, `context_int_provider`, `loot_modifier`, `loot_predicate`, `loot_table`, `slot_source` write a `minecraft:context_key_set` registry entry id; ranges still use flags + bounds; entity still uses bit flags.
- Custom suggestion is no longer an identifier string. It is an entry id in the new `minecraft:command_suggestion_type` registry (entries seen: `ask_server`, `available_sounds`, `literal`, `post_effects`, `summonable_entities`). `minecraft:literal` is followed by a list of strings (suggested words). `all_recipes` is gone.
- 26.4 report (26.4.1) uses new parser names: 59 distinct types, 94 root commands, 2475 nodes, 114 redirects. It lists `minecraft:word/quoted_string/greedy_string` and no `resource_key` or `resource_or_tag_key`.
- JSPrismarine notes a new configuration-state `Commands` packet in 26.4, but vanilla still sends the tree only in Play.
- **No verified numeric id table for 26.4 exists publicly.** The JSPrismarine port reads ids from jar-derived tables (`COMMAND_ARGUMENT_TYPES`, `COMMAND_SUGGESTION_TYPES`, `CONTEXT_KEY_SETS`).

### 4. Tab completion

Packets (26.3 ids; verify per version):
- Serverbound **Command Suggestions Request** (0x0F): transaction id VarInt, text String (32500) including the leading `/`.
- Clientbound **Command Suggestions Response** (0x0F): id VarInt, start VarInt, length VarInt, matches Prefixed Array of { text String (32767), optional tooltip Text Component }.

Server handling (26.1.1 `ServerGamePacketListenerImpl.handleCustomCommandSuggestions`):
1. Strip one optional leading `/`.
2. Parse with the player's command source (incomplete parse is normal).
3. `dispatcher.getCompletionSuggestions(parse)`.
4. If more than 1000 suggestions, truncate the list to 1000.
5. Send response with same transaction id, start/length from the suggestion range, text and converted tooltips.

Brigadier details:
- Suggestion context is found at the cursor; children of the context parent are asked; results are merged, deduplicated, and sorted case-insensitively. Literal children match by prefix; argument nodes call `listSuggestions`.
- Suggestion types on argument nodes: `minecraft:ask_server` makes the client send the request packet. In <=26.3 the other vanilla types (`available_sounds`, `summonable_entities`, `all_recipes` (secondary)) are resolved client-side. In 26.4 suggestions come from `minecraft:command_suggestion_type`; `minecraft:literal` carries explicit word lists.
- The client also sorts suggestions alphabetically before showing them (wiki).
- Clientbound **Custom Chat Completions** (wiki "Chat Suggestions"; minecraft-data `packet_chat_suggestions`) adds/removes strings for chat autocomplete (action VarInt, string array). Regular (non-command) chat completion of player names is client-side from the player list.
- Suggestion requests parse against the full dispatcher, not the per-player filtered copy (`fillUsableCommands` is only for the Commands packet). Permission filtering for suggestions comes from `canUse(player)` checks during parsing and child traversal. (From 26.1.1 code.)

### 5. The data generator report `commands.json`

- Run: `java -cp server.jar net.minecraft.data.Main --reports` (add `--output <dir>` to change output root; default `generated/`). Writes reports for blocks, registries, commands, datapack, etc. Full run takes seconds (secondary: 8 s for 26.3). Minecraft wiki tutorial confirms the command tree report.
- Published copies: misode/mcmeta tag `<version>-summary`, path `commands/data.json` (raw report, copied by `main.py::create_summary`), plus `.min.json`, `.msgpack`, `.gz`. Verified versions used here: 1.21.4, 26.1, 26.2, 26.3, 26.4 snapshots, 26.4-pre-1, 26.4.1.
- Report format **up to 26.3**:
  - Node keys: `type` (root/literal/argument), `children` (object keyed by child name, insertion order), `executable` (bool), `redirect` (array of path segments, e.g. `["execute"]`), `parser` + `properties` (argument only), `permissions` (only on nodes with non-default requirement; 86 nodes in 26.1, 89 in 26.3).
  - Example: `{"type":"argument","parser":"minecraft:entity","properties":{"type":"entities","amount":"multiple"},"redirect":["execute"]}`.
  - Property names differ from wire: entity uses `type` ("players"/"entities") and `amount` ("single"/"multiple"); string uses `type` = "word"/"phrase"/"greedy"; integer has `min`/`max`; time has `min`; resource parsers have `registry`.
  - `permissions` shape: `{"type":"minecraft:require","permission":{"type":"minecraft:command_level","level":"gamemasters"}}`. Levels seen: gamemasters, admins, owners.
  - Custom suggestion providers are **not** recorded in the 1.21.4–26.3 reports (no field found).
- Report format **from 26.4-pre-1** (verified in 26.4.1):
  - No `parser`/`properties`. Argument nodes have `argument`: an object with `type` (now `minecraft:*` names, e.g. `minecraft:integer`, `minecraft:word`, `minecraft:entity`, `minecraft:slot_source`) plus typed fields: `min`, `max`, `registry`, `context`, `players_only`, `single_result`, `multiple`, `auto_center`.
  - Every non-root node has `permissions` (`minecraft:always_pass` on 2385 nodes, `minecraft:require` on 89: 66 gamemasters, 14 admins, 9 owners).
  - `custom_suggestion` is present on 133 argument nodes: `{"type":"minecraft:ask_server"}` (113), `available_sounds` (13), `summonable_entities` (2), `post_effects` (2), and `minecraft:literal` with `values` (3 nodes, e.g. `["60s","1d","3d"]`).
  - `redirect` stays an array of path segments.
- Report caveats for verification:
  - **Redirects to root are missing** (MC-184512): `/execute run` has no `redirect` field in 26.1–26.4.1, while `/execute align` etc. show `["execute"]`. Vanilla has 114 reported redirects; the `run` root redirect must be added from knowledge of the dispatcher or from the wire capture.
  - The report does not include the restricted flag, wire ids, suggestion-provider registry ids, or property ordering (JSON field order is not wire order).
  - The report's child object order matches insertion order in the JSON text, but do not depend on JSON-object semantics across parsers; keep the raw text or a converted ordered structure.
  - The report depends on the exact server jar and data pack; mods/plugins/datapacks that add commands or change registries change the tree and parser properties.

### 6. Chat message signing and chat types

Sources: Minecraft Wiki protocol pages (26.3 / protocol 777), 26.1.1 decompiled chat classes and `ServerGamePacketListenerImpl`, minecraftdocs.dev "Chat and signing" (verified against 26.3), JSPrismarine 26.4 notes, mcmeta `data/minecraft/chat_type/*.json`.

Chat types:
- Data-driven registry `minecraft:chat_type`, files `data/<ns>/chat_type/<name>.json`, synced to clients through Registry Data in Configuration.
- Each type = `chat` and `narration` decorations. A decoration = `translation_key`, `parameters` array (values 0 sender, 1 target, 2 content), optional `style` (NBT/JSON style).
- Seven vanilla types (26.1 `ChatType.bootstrap`): `chat` (`chat.type.text` / `chat.type.text.narrate`), `say_command` (`chat.type.announcement`), `msg_command_incoming`, `msg_command_outgoing` (gray italic), `team_msg_command_incoming`, `team_msg_command_outgoing`, `emote_command` (`chat.type.emote`).
- Wire: messages carry a Chat Type **holder** (registry id VarInt, or 0 with inline definition — minecraft-data `registryEntryHolder`), plus sender display name (Text Component) and optional target name. The client decorates with the registry entry.
- Message packets:
  - Clientbound **Player Chat Message** (`player_chat`, Play 0x42 in 26.3): global index VarInt, sender UUID, index VarInt, optional 256-byte signature, signed body packed (content String 256, timestamp Instant, salt i64, previous messages packed: count + list of {id VarInt = messageId+1; if id==0 then optional 256-byte signature}), optional unsigned content Text Component, filter mask (type VarInt, optional bitset for partially filtered), chat type bound (holder, sender name, optional target name).
  - Clientbound **Disguised Chat Message** (`profileless_chat`): content Text, chat type bound (holder, name, optional target). Used for non-player senders (`/say`, `/me`, console).
  - Clientbound **System Chat Message** (`system_chat`): content Text, overlay boolean (actionbar vs chat).
  - Clientbound **Reset Chat** (Configuration 0x06 in 26.3): no fields.
- Serverbound:
  - **Chat Message** (`chat`, Play 0x09 in 26.3): message String (256), timestamp i64 millis, salt i64, optional 256-byte signature, last-seen update = offset VarInt (message count), acknowledged Fixed BitSet(20) (3 bytes), checksum byte.
  - **Chat Command** (`chat_command`, Play 0x07): command String (32767) without leading `/`.
  - **Signed Chat Command** (`chat_command_signed`, Play 0x08): command String, timestamp i64, salt i64, array (max 8) of {argument name String (16), signature 256 bytes}, last-seen update (offset VarInt, Fixed BitSet(20), checksum byte).
  - **Chat Session Update** (`chat_session_update`): session UUID, expire time i64, public key bytes, key signature bytes (Mojang-signed profile public key). Present in 1.21.5 Yarn docs (secondary); present in 26.1.1.
  - **Chat Ack** (`chat_ack`): offset VarInt only.
- Signature content (format version 1, 4 bytes): sender UUID (16), session UUID (16), message index i32, salt i64, timestamp seconds i64, content byte length i32, content bytes, last-seen count i32 (0–20), then each 256-byte previous signature. Hashed SHA-256 and signed RSA (2048-bit); signature is 256 bytes. Verified by clients for reporting; server validates chain, timestamp, salt, window, session key validity and index order.
- Session/key and chain rules (secondary, minecraftdocs 26.3):
  - The decoder lives per connection; the chain breaks for a session on a bad signature or out-of-order message, and stays broken until a new session key or new connection.
  - A message with no signature is rejected once a chat session exists, independent of `enforce-secure-profile`. `enforce-secure-profile` controls the unsigned case before a session and rejects unsigned commands that have signable arguments.
  - Signed commands: every signable argument must have a signature, names must match the server's own parse, and each consumes its own chain index; all share the command's timestamp, salt and window.
  - Expiry: server treats a message older than 5 minutes as expired/Not Secure; clients flag >7 minutes. Key-based validators latch to invalid after failure.
  - Last-seen validator: 20 slots; acknowledgements that move past held messages, set bits beyond 20, or un-acknowledge slots disconnect the client (`chat_validation_failed`). Checksum 0 means ignore; real checksum computes Java `Arrays.hashCode`-style over signatures and maps 0 to 1. Signature cache is 128 slots per side; packed ids reference it.
  - Spam throttle: separate chat and command thresholds (`chat-spam-threshold-seconds`, `command-spam-threshold-seconds`, added 26.2 (secondary), default 10 s), points per message, disconnect `disconnect.spam` above threshold for non-ops.
  - Commands sent unsigned when secure profiles are not enforced are broadcast as a Disguised Chat message.
  - Chat mode (Full / Commands only / Hidden from Client Information) controls which packets the server may send; illegal chat characters disconnect.
- Chat history note: signing started in 1.19 (22w17a); no removal found. The 1.21.5 change added clientbound player-chat index and chat session update handling (secondary: wiki 1.21.5 page snippet and Yarn 1.21.5 docs). 26.3/26.4 still ship the signed path.

### 7. RCON

Sources: Minecraft Wiki RCON page, 26.1.1 decompiled `RconClient.java`, `RconThread.java`, `RconConsoleSource.java`, `PktUtils.java`, `DedicatedServer.java`, `DedicatedServerProperties.java`. Valve's Source RCON page could not be fetched (bot challenge); vanilla code is the concrete reference.

- Properties: `enable-rcon` (default false), `rcon.port` (default 25575), `rcon.password` (default empty), `broadcast-rcon-to-ops` (default true). RCON stays disabled if port is not 1–65535 or password is empty. Listener binds to `server-ip` (or 0.0.0.0), accept timeout 500 ms, one thread per client connection (no rate limit or auth-attempt limit in 26.1.1 code).
- Framing (little-endian, unlike the game protocol):
  - `length` i32 = byte length of remaining fields (id 4 + type 4 + payload + 2 NULs)
  - `requestId` i32
  - `type` i32: 3 login, 2 command (client→server), 0 response, 2 both auth response and auth success (server→client)
  - `payload` UTF-8 bytes
  - two NUL bytes padding
- Server read: single `read(buf[1460])`; requires at least 10 bytes and `packetSize == read - 4`, else closes. So command payloads must fit in one TCP read of 1460 bytes total (practical max command ~1440 bytes).
- Login (type 3): payload = password. Success: reply id = request id, type 2, empty payload. Failure: reply id = -1, type 2, empty payload. Server sets `authed`; a failed login sets it false.
- Command (type 2): requires auth, else auth failure reply (-1, type 2, empty). Runs `server.runCommand(command)` on the server thread via `executeBlocking`, with `RconConsoleSource` (permission OWNER = level 4, name "Rcon", position = overworld respawn pos, `shouldInformAdmins` = broadcast-rcon-to-ops). Output = concatenation of `message.getString()` with no separators, captured including success and failure messages. Exceptions produce `"Error executing: <cmd> (<message>)"`.
- Response: type 0, same request id, payload split into chunks of **4096 Java chars** (not bytes) via `substring`; each chunk is a complete RCON packet. There is no end marker. Last chunk is shorter. Multi-byte UTF-8 can make a chunk exceed 4096 bytes (secondary caveat from code).
- Unknown type: type 0 response with payload `Unknown request <hex>`.
- Client detection of end of response (wiki): wait for a packet whose payload length < 4096 (not fully reliable), wait a timeout, or send a second command / invalid type 200 and wait for its reply.
- Password is compared in clear text inside the process; no TLS. Never expose the port publicly.

### 8. Server console

Sources: 26.1.1 decompiled `DedicatedServer.java`, `ConsoleInput.java`, `DedicatedServerProperties.java`; wiki RCON/protocol notes.

- Startup thread "Server console handler" (daemon): `new BufferedReader(new InputStreamReader(System.in, UTF_8))`; loops `readLine()` while server is running. Each line becomes `new ConsoleInput(line, createCommandSourceStack())` added to a synchronized list.
- Each server tick: `handleConsoleInputs()` drains the queue and calls `commands.performPrefixedCommand(source, line)` on the server thread. "Prefixed" means an optional leading `/` is accepted. Blank lines and comments behave as dispatcher errors (feedback to console).
- Output: the server uses log4j2 logging to stdout/stderr. Command feedback goes through the source's `sendSystemMessage` (console receives all feedback; `broadcast-console-to-ops` default true forwards to ops).
- No readline, no history, no tab completion, no ANSI handling in vanilla. `nogui` is legacy in this context: the 26.1.1 dedicated server source has no GUI (verified for 26.1.1 only).
- Console permissions: source is the server itself (full permission, equivalent to OWNER); `createCommandSourceStack()` in `MinecraftServer` sets the server source.
- Vanilla stop/commands: `stop`, `save-all`, `whitelist`, `op`, etc. go through the same dispatcher. `commands.yml` (command aliases) is a Bukkit/Paper feature, not vanilla.
- Newer official API in 26.1.1: **JSON-RPC Management Server** in `DedicatedServer` (`net.minecraft.server.jsonrpc`): properties `management-server-enabled` (false), `management-server-host` (localhost), `management-server-port` (0), `management-server-secret` (auto-generated; must be 40 alphanumeric chars when enabled), `management-server-tls-enabled` (true), `management-server-tls-keystore`, `management-server-tls-keystore-password`, `management-server-allowed-origins`. Log line: "Starting json RPC server on <host:port>". Not verified for 26.4.1.

### 9. How to verify that the command tree matches vanilla byte for byte

Three oracles, in increasing strength:

1. **Report oracle (fast, structural)**: run the data generator on the pinned server jar to get `reports/commands.json`. Normalize Coagulate's tree to the same schema (children order preserved, type, executable, redirect path, permissions, parser/argument + properties, custom suggestion). Compare with a schema-aware diff. Exceptions to encode manually: `/execute run` redirect to root; restricted flag rule; parser wire ids; suggestions absent before 26.4.
2. **Wire oracle (definitive)**: capture the real **Commands** packet from a vanilla server. Run vanilla server with `online-mode=false`, vanilla default data pack, no mods. Connect a recording client (a minimal protocol bot, or a local proxy) and log the raw uncompressed packet payload for the Commands packet, per test player and permission level. Save fixtures with metadata: server version, protocol version, jar sha1, data pack version, player op level / permission set, enabled feature flags. Feed the same player state (permission set, feature flags) to Coagulate in a test harness and compare raw bytes of the packet payload before compression. Also verify frame-level length/VarInt framing separately.
3. **Behavior oracle (semantics)**: for parsing, execution, suggestions, errors, feedback text and RCON/console output, capture vanilla behavior from a real server. Suggestions are easy and deterministic: send Command Suggestions Request for a corpus (every literal prefix, each argument position, partial words, cursor edge cases) and compare start, length, matches and tooltips (order can be compared after the same case-insensitive sort). For parse success/failure and side effects, use commands whose effect is observable (scoreboard/storage/entity tags) rather than comparing formatted chat text, unless the message catalog is also mirrored.

Why byte-exact matching is achievable: the encoder is deterministic given (a) the player's filtered tree, (b) child insertion order, (c) BFS node enumeration, (d) parser ids, (e) property bytes, (f) suggestion-provider encoding, (g) flags. Record all of them in golden fixtures.

Practical way to learn unknown parser ids (26.3/26.4): walk the report tree and the captured packet tree in parallel from the root (same child order and node count). Every argument node yields (report parser/argument name and properties) ↔ (wire parser VarInt and property bytes). This recovers every parser the vanilla tree uses, plus the exact property encoding, without reading jar internals. For parsers unused in vanilla (`minecraft:pattern`, `brigadier:long` etc.), read the registry order from the jar or add a synthetic command on a test server build; Coagulate only needs them if it exposes such arguments.

```mermaid
flowchart LR
  A[Vanilla server jar 26.4.1] --> B[Data generator --reports]
  B --> C[reports/commands.json]
  A --> D[Recording client / proxy]
  D --> E[Raw Commands packet per op level]
  D --> F[Command Suggestions Request/Response probes]
  C --> G[Report normalizer]
  E --> H[Wire decoder]
  G --> I[Tree conformance diff]
  H --> I
  H --> J[Parser id + property table extraction]
  I --> K[Coagulate command tree builder]
  J --> K
  K --> L[Byte compare pkts]
  E --> L
  K --> M[Behavior/suggestion compare]
  F --> M
```

Byte-level checklist for the encoder:
- VarInt: standard LEB128, 7 bits per byte, little-endian groups, max 5 bytes for i32.
- Strings: VarInt UTF-8 byte length + bytes; limit command node names and suggestion text 32767; suggestion request text 32500; chat message 256.
- Commands packet: Prefixed Array of nodes + root index VarInt (root = 0 in vanilla BFS).
- Node flag bits in order: type 0/1/2, 0x04 executable, 0x08 redirect, 0x10 custom suggestion, 0x20 restricted.
- Children array: VarInt count + VarInt indices in insertion order; BFS assigns indices after children are enqueued (redirect target is enqueued after children).
- Argument payload order: name, parser id VarInt, properties, suggestion provider (only if 0x10).
- 26.4: parser id from rebuilt registry; suggestion provider = registry entry id + literal values list when provider is `minecraft:literal`; context-bearing arguments write a `minecraft:context_key_set` id.
- Suggestions response: id, start, length, array of (text, optional tooltip component), list capped at 1000 entries. Tooltips are Text Components in NBT/JSON form (protocol version dependent encoding).

```mermaid
sequenceDiagram
  participant V as Vanilla server
  participant C as Recording client
  participant R as Report commands.json
  participant B as Coagulate
  C->>V: login (offline), set op level L
  V->>C: Configuration registry data (chat_type, etc.)
  V->>C: Play Commands packet (raw bytes)
  C->>C: save fixture + sha256 + metadata
  R->>B: expected tree (normalized)
  B->>B: build tree for same permission set
  B->>B: encode Commands payload (BFS, registry ids)
  B-->>C: byte diff against fixture
  C->>V: Command Suggestions Request probes
  V->>C: Command Suggestions Response
  C-->>B: compare suggestion sets
```

## Resources

- https://github.com/Mojang/brigadier — Brigadier source, README, MIT license, test suite.
- https://github.com/Mojang/brigadier/blob/master/src/main/java/com/mojang/brigadier/CommandDispatcher.java — parse, execute, completion algorithms.
- https://github.com/Mojang/brigadier/tree/master/src/test/java/com/mojang/brigadier — test suite files and counts.
- https://minecraft.wiki/w/Java_Edition_protocol/Command_data — node format, flags, parser ids up to 56, suggestion types.
- https://minecraft.wiki/w/Java_Edition_protocol/Packets#Commands — Commands, suggestion and chat packet layouts (page states 26.3 / protocol 777).
- https://minecraft.wiki/w/Java_Edition_protocol/Chat — chat mode matrix, social interactions, packet choice rules.
- https://minecraft.wiki/w/RCON — RCON packet format and fragmentation notes.
- https://minecraft.wiki/w/Tutorial:Running_the_data_generator — how to run the data generator and what reports it writes.
- https://mojira.dev/MC-184512 — commands.json omits redirects to the root node.
- https://github.com/misode/mcmeta — republished generator output; `summary/commands`, `data/minecraft/chat_type`, version tags per release.
- https://github.com/misode/mcmeta/blob/main/main.py — shows `summary/commands` is the raw report copied unchanged.
- https://jsprismarine.dev/research/commands-functions-and-datapack-execution — independent 26.3 research: tree counts, Brigadier 1.3.11, packet layout, parser list.
- https://jsprismarine.dev/research/java-26.4-pre-1-delta — 26.4 registry changes including command_argument_type and command_suggestion_type.
- https://jsprismarine.dev/research/java-26.4-rc-1-delta — 26.4 RC1 delta notes.
- https://github.com/JSPrismarine/JSPrismarine/commit/a79d7ac64fe5006cd1f54fcaa1caea5c8fcb0c6e — 26.4 command node codec transcription (parser/property/suggestion changes).
- https://github.com/ohnodev/decompiled-minecraft-26-1-1 — decompiled 26.1.1 sources used for packet, chat, RCON and console details (reference only, not a license to copy).
- https://voidminecraft.github.io/VoidMC/reference/protocol-specs/v26.1.2/commands.html — 26.1.2 commands spec with validation notes.
- https://docs.rs/mcproto-types/latest/mcproto_types/command/index.html — Rust command node types; claims 26.3 ids but has only 57 variants (incomplete).
- https://raw.githubusercontent.com/PrismarineJS/minecraft-data/master/data/pc/26.1/protocol.json — 26.1 protocol definitions incl. `command_node`, chat packets.
- https://minecraftdocs.dev/systems/networking/chat-and-signing — chat signing walkthrough verified against 26.3.
- https://www.minecraft.net/en-us/article/minecraft-java-edition-26-4 — 26.4 release notes (search snippet only; unverified details).
- https://developer.valvesoftware.com/wiki/Source_RCON_Protocol — Source RCON reference (page blocked by bot challenge during research).

## Open questions

- Exact wire parser id order for **26.3** (at least 63 entries, 6 new) and **26.4.1** (rebuilt `minecraft:command_argument_type` with renamed/split entries). No verified public table exists. Must come from jar or wire capture.
- 26.4 `minecraft:pattern` parser encoding (properties: regex + optional message) and the `minecraft:literal` suggestion values wire layout (string list length limit?) are taken from a third-party transcription, not from Mojang sources.
- Full 26.4 `minecraft:context_key_set` registry contents and whether every context-bearing argument writes exactly one registry id.
- Did 26.4 change anything else in the Commands packet (e.g. flag semantics, the new configuration-state Commands packet)? Vanilla does not send the configuration packet per JSPrismarine; confirm with a capture.
- Is the 26.4 report format change (nested `argument`, `permissions` on every node, `custom_suggestion`) accompanied by semantic changes, e.g. new permission levels or default-always-pass meaning?
- `/execute run` redirect to root is still absent from the 26.1–26.4.1 reports. Confirm whether this is the only root redirect and whether Mojang intends to fix MC-184512.
- Chat: exact 26.3/26.4 chat-session handshake (wiki mentions a "Player Session" packet; the 26.1 protocol data has only serverbound Chat Session Update). Need a 26.3/26.4 capture to confirm clientbound session packets and field order.
- Chat enforcement matrix with `enforce-secure-profile=true/false` and no session vs active session; details above come from secondary analysis of 26.3.
- RCON and console behavior are verified only in 26.1.1 sources; confirm unchanged in 26.4.1. Also confirm whether RCON read size 1460 and 4096-char chunking are still current.
- Vanilla console in 26.4.1: any new console command handling, logging format, or management-server changes.
- Whether client completion filtering uses the per-player filtered tree or full tree server-side for suggestions (26.1 code parses against the full dispatcher).
- Exact error/feedback text catalog (language file `en_us.json`) for command errors, needed only if error strings are part of parity.

## Recommendations for Coagulate

1. **Build a Brigadier-shaped core in Blood.** Model `CommandDispatcher`, nodes, builders, parse results, contexts, redirect/fork chain, suggestions, and exception types. Port behavior from the MIT Brigadier tests, not from decompiled Mojang code (decompiled sources are reference only). Keep node child order as insertion order and implement merge-on-duplicate the same way.
2. **Separate three concerns cleanly**:
   - Tree model and execution semantics.
   - Report importer/normalizer (version-gated: <=26.3 `parser/properties`, >=26.4 `argument` object, `permissions`, `custom_suggestion`).
   - Wire codec for Commands / suggestions (version-gated by protocol number: 777 for 26.3, 779 for 26.4.1; <=26.3 ids and identifier suggestion types, 26.4 registry-id parsers, boolean properties, context ids, suggestion provider registry ids).
3. **Do not hardcode parser ids.** Store a per-protocol-version table derived from the pinned server jar or from wire capture. Keep the table in data, with a test that fails when the target version changes. Include the 26.4 renames/splits and new parsers.
4. **Add a fixture-based wire conformance test from day one.** Commit small golden files: `commands-<version>-op<level>.bin` (uncompressed packet payload), sha256, `version.json` (protocol/data version, jar sha1), and `commands.json` (or its sha256 + download instructions). In CI, build the same tree for a synthetic source with the matching permission set and compare byte for byte. Start with op level 0 and 4; add 1–3 if `op-permission-level` changes the tree.
5. **Match vanilla registration order.** Tree child order is the order commands and subcommands are registered in vanilla's `Commands` constructor (94 roots in 26.x). Copy the root order from the report (top-level key order) and each node's child order from the report, and assert it in tests. BFS enumeration then follows automatically.
6. **Handle the report's gaps explicitly.** Inject the `/execute run` redirect to root, derive the `0x20` restricted flag from permissions (or from capture), and never infer parser ids from report names before 26.4.
7. **Completion tests**: build a probe corpus and compare Command Suggestions Response fields (id echo, start, length, matches, tooltips) after the same case-insensitive sort, with the 1000-item cap and leading-slash stripping. Reuse Brigadier's `CommandSuggestionsTest` cases: partial input, cursor move (request always completes at end of input from client), redirect, execute simulation.
8. **RCON implementation notes**: implement exact vanilla framing and quirks if compatibility matters: little-endian, 1460-byte read limit, auth success reply type 2 with empty payload, auth failure id -1, chunking by 4096 chars, unknown type text response, permission OWNER source, output = concatenated component text, `broadcast-rcon-to-ops`. Add a TCP integration test that mimics real clients (mcrcon-style) and edge cases (bad password, oversized command, multi-chunk output, UTF-8 output).
9. **Console design**: keep the vanilla-compatible path (UTF-8 line stdin, queue, run on tick thread, optional leading `/`, full console feedback to stdout/log). Add a separate modern interactive console (JLine-like line editing, history, tab completion fed by the same dispatcher and filtered for console permission) behind a flag so scripts and tests still get plain stdin behavior. Never block the tick thread on input. Add `broadcast-console-to-ops` and `broadcast-rcon-to-ops` properties.
10. **Chat first-pass scope**: implement chat types (data-driven registry, 7 vanilla), system chat, disguised chat, and the unsigned command path. For signed chat, at minimum decode and accept all chat/signed-command/ack/session packets without crashing, implement last-seen update fields and send `Disguised Chat` for non-player output. Full RSA profile-key verification and report signing are a later milestone; keep it off by default (`enforce-secure-profile=false`) until implemented. Record in docs that unsigned servers still send the signature/window fields on the wire.
11. **Version policy**: pick one target version (26.4.1 / protocol 779) for parity and gate older/newer formats on protocol version. The wiki protocol page was still at 26.3 (777) while 26.4.1 released; verify against the jar and captures, not the wiki alone.
12. **Later option: management API.** Vanilla 26.1 already has a JSON-RPC management server. If remote administration is a goal, this is a more modern official interface than RCON; do not implement it before the core RCON/console path unless requested.
