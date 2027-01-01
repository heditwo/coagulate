# commands

Vanilla 26.4.1 commands: a Brigadier dispatcher over the generated command tree (`vanilla.command`), every argument parser, vanilla's execution queue (forks, `return`, functions, the command and fork limits) and the commands themselves. Messages use the vanilla translation keys; `Component.plain()` gives the text that RCON and the console show.

Dependencies: `vanilla`, `nbt`, `component`, `item`, `loot`. Caps: none.

## Use from the server

```blood
// once, at start
let tree = commands.Tree.vanilla()
let state = commands.State {}
state.load_scoreboard(scoreboard_dat)          // data/minecraft/scoreboard.dat ("data" compound), if present
state.load_storage(namespace, compound)        // each data/<namespace>/command_storage.dat
state.load_timers(scheduled_events_data)       // data/minecraft/scheduled_events.dat
state.load_bossbars(custom_boss_events_data)   // data/minecraft/custom_boss_events.dat
state.load_functions(tree, files, tags, 2)     // data pack functions: (id, text), function tags: (tag, ids)

// for each command line (RCON, console, a player's chat_command / chat "/..." line)
let src = commands.server_source(host, .Rcon)          // or .Console, or commands.player_source(host, player)
commands.perform(mut host, mut state, tree, src, line)

// each tick, in ServerFunctionManager / ServerLevel order
commands.tick_schedule(mut host, mut state, tree, game_time) // scheduled functions (level tick)
commands.tick_functions(mut host, mut state, tree)          // #minecraft:tick (server tick)
commands.run_functions(mut host, mut state, tree, load_ids) // #minecraft:load, once after (re)load

// after each call: send state.events (scoreboard and team packets) and state.boss_events, then clear them
// on save: state.scoreboard_to_nbt(), state.storage_files(), state.timers_to_nbt(), state.bossbars_to_nbt()
// players: state.bossbar_player_joined(player, uuid) / state.bossbar_player_left(player)

// the Commands packet for a player: the server encodes it with vanilla.command.push_commands(mut out, level)

// tab completion (ServerboundCommandSuggestionPacket): None means "send no reply", as vanilla
match commands.suggest(host, mut state, tree, src, text_after_slash) { .Some(s) => ..., .None => {} }
```

The server implements the trait `commands.Host` (in `host.blood`) on its world. Every method has a default, so the server can add them one by one. The most important ones:

- `deliver(origin, component)`: for `Origin.Rcon` append `component.plain()` to the RCON reply (vanilla joins the messages with no separator), for `Origin.Player(p)` send a `system_chat` with `component.to_tag()`, for `Origin.Console` log `plain()` (the log line of a broadcast is "[Rcon: <message>]").
- `accepts_success`, `accepts_failure`, `informs_admins`: vanilla's CommandSource flags. Return true from `informs_admins` for `.Rcon`, `.Console` and players; then commands that broadcast send "[<source>: <message>]" (gray, italic) to the other operators when `send_command_feedback` is on, and to the log when `log_admin_commands` is on. Each command decides itself whether it broadcasts, as in vanilla; the server does not need a broadcast list.
- `rule(name)` / `set_rule`, `players()`, `entity(e)` (an `EntityInfo` snapshot), `entities_in(dimension)`, `block` / `set_block` / `place_block` / `block_entity`, `is_loaded`, `build_limits`, `spawn`, `seed`, the clock, weather and tick methods.

Entities and players are `u64` handles that the host chooses (for example the entity id). Selectors, scores, teams, bossbars, command storage, functions and schedules live in `State`; the world (blocks, entities, inventories, players, server lists) stays in the server and is reached through `Host`.

## Layout

| Files | Content |
|---|---|
| `reader.blood`, `fail.blood` | Brigadier StringReader with vanilla errors; failures and the `<--[HERE]` context |
| `text.blood`, `text_codec.blood`, `resolve.blood`, `feedback.blood` | Text components (NBT and SNBT forms, resolution), shared message helpers. Java number text comes from `core.java_double`, `core.java_float` and `core.java_fixed` |
| `tree.blood`, `dispatch.blood` | Tree access, Brigadier parse, context chains |
| `args.blood`, `args_item.blood`, `args_resource.blood`, `selector.blood`, `range.blood`, `blocks.blood`, `ident.blood`, `slots.blood`, `nbtpath.blood`, `snbt_args.blood` | Argument parsers (SNBT values through `nbt.read_snbt`, the vanilla SnbtGrammar in `pkg/nbt`) |
| `engine.blood`, `run.blood` | The execution queue and the entry point `perform` |
| `source.blood`, `host.blood`, `state.blood`, `persist.blood` | Command source, the host trait, command-owned state and its save files |
| `selection.blood`, `scores.blood`, `fastmap.blood` | Selector, coordinate and score holder resolution; Java iteration orders. Java math and casts come from `core` (`core.floor`, `core.java_d2i`, `core.mth_sin`, ...) |
| `functions.blood`, `schedule.blood`, `execute.blood` | Functions and macros, schedule, execute |
| `cmd_<command>.blood` | One command (or one command family, such as `cmd_admin.blood` for the server lists) per file |
| `suggest.blood` | Tab completion (`commands_packet_tests.blood` checks the Commands packet that the server sends) |

## Implemented commands

seed, list, stop, kill, difficulty, gamemode, defaultgamemode, setblock, fill, forceload, time, weather, gamerule, tick, save-all, save-on, save-off, teleport/tp, op, deop, scoreboard, trigger, team, schedule, function, return, data, tag, random, version, worldborder, kick, ban, ban-ip, banlist, pardon, pardon-ip, whitelist, say, me, msg/tell/w, teammsg/tm, tellraw, title, bossbar, help, fetchprofile, place, setworldspawn, spawnpoint, setidletimeout, effect, experience/xp, ride, rotate, spectate, transfer, summon, damage, playsound, stopsound, give, clear, recipe, advancement, attribute, particle, enchant, swing, dialog, stopwatch, clone, fillbiome, locate, spreadplayers, compute, waypoint.

execute: as, at, positioned, rotated, facing, align, anchored, in, store (score, block, entity, storage, bossbar), if/unless (block, blocks, data, dimension, entity, function, loaded, score), run.

## Known gaps (failing parity until fixed)

- jfr: the server has no JFR recorder, so /jfr start answers "Failed to start JFR profiling" (vanilla starts a recording). perf: `cmd_perf.blood` builds every file of the report zip with vanilla's layout and number formats (`perf_report_entries`), but the server host (`server/game/command_perf_host.blood`) still writes only `system.txt` and `server/profiling.txt` with the time and tick span, until it calls these builders with measured values.
- place: `place feature` with an inline configured feature answers failure (it waits for a worldgen entry, board #5732). fetchprofile name and id give the request to Host.fetch_profile; the server runs the lookup on an auth worker (server/net) and answers with fetchprofile_answer when the result comes back.
- Loot contexts (compute, execute if predicate, item modifiers, /loot): the host gets a location read for the origin, the location_check offsets, and the positions of the context entities and their vehicle, passengers, target, looked-at and hit entities (also the blocks of stepping_on and movement_affected_by) when the tree has an entity location predicate. The tree includes the predicates, item modifiers and loot tables that it references in the selected packs. Vanilla reads any position on demand; a position that the tree only reaches through a run-time value (for example a position that a function computes from entity data) is still not read.
- Commands are compared with vanilla RCON sessions on the server's world, with a joined player where the capture's bot joined (server/game/command_session_tests.blood, local captures `seq/world_*.jsonl`): blocks, entities, execute, items, place and locate, players and world state match; client-side effects (titles, sounds, particles) are tested with the real client. /loot runs exploration_map with the level's structure search (a first roll finds the searches, the real roll uses the answers); other loot callers (chests, minecart chests) do not set loot.Context.explore_maps yet.
- Argument parsers: inline loot tables (with their pool entries), predicates and providers are checked only in part; the context key check (`argument.resource.validation_failed`) covers execute if predicate, compute, item modifiers and the loot and fish tables of /loot (functions and providers fail, conditions with missing params are constant); some item component error texts come from `component` and differ from vanilla's codec texts.
- Suggestions: 2124 suggestion requests (selectors, registries, block states, item components, SNBT, text, coordinates, odd input) gave the same bytes as vanilla in the x570 lab (`~/.cache/coagulate/scratch/commands/suggest-lab`). Not compared yet: data pack ids (functions, function tags, custom predicates and item modifiers), and which requests of a zero-delay burst get an answer (it follows the tick phase on both servers).
- Save files: the server saves and loads `data/minecraft/scoreboard.dat`, `data/minecraft/custom_boss_events.dat`, `data/minecraft/scheduled_events.dat`, `data/minecraft/stopwatches.dat`, `data/minecraft/random_sequences.dat` and `data/<namespace>/command_storage.dat` in systems_save / systems_load. The API gives the content of `data` (the caller adds the root with `DataVersion`). Vanilla iterates waypoint transmitters and receivers in identity-hash HashSets, so /waypoint list and the connection packet order change between vanilla runs (Coagulate uses insertion order). Vanilla keeps one holder's scores in an identity map, so their order changes between vanilla runs (Coagulate uses creation order).
