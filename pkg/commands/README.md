# commands

Vanilla 26.4.1 commands: a Brigadier dispatcher over the generated command tree (`vanilla.command`), every argument parser, vanilla's execution queue (forks, `return`, functions, the command and fork limits) and the commands themselves. Messages use the vanilla translation keys; `Component.plain()` gives the text that RCON and the console show.

Dependencies: `vanilla`, `nbt`, `component`, `item`, `loot`. Caps: none.

## Use from the server

```blood
// once, at start
let tree = commands.Tree.vanilla()
let state = commands.State {}
state.load_scoreboard(scoreboard_dat)          // data/scoreboard.dat ("data" compound), if present
state.load_storage(namespace, compound)        // each data/command_storage_<namespace>.dat
state.load_timers(level_dat_scheduled_events)  // ScheduledEvents of level.dat
state.load_bossbars(level_dat_custom_boss_events)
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

seed, list, stop, kill, difficulty, gamemode, defaultgamemode, setblock, fill, forceload, time, weather, gamerule, tick, save-all, save-on, save-off, teleport/tp, op, deop, scoreboard, trigger, team, schedule, function, return, data, tag, random, version, worldborder, kick, ban, ban-ip, banlist, pardon, pardon-ip, whitelist, say, me, msg/tell/w, teammsg/tm, tellraw, title, bossbar, help, setworldspawn, spawnpoint, setidletimeout, effect, experience/xp, ride, rotate, spectate, transfer, summon, damage, playsound, stopsound, give, clear, recipe, advancement, attribute, particle, enchant, swing, dialog, stopwatch, clone, fillbiome, locate, spreadplayers, compute, waypoint.

execute: as, at, positioned, rotated, facing, align, anchored, in, store (score, block, entity, storage, bossbar), if/unless (block, blocks, data, dimension, entity, function, loaded, score), run.

## Known gaps (failing parity until fixed)

- debug, perf and jfr: the commands exist; the profiling Host ops (profiler, metrics, JFR, trace file) have default no-op bodies until the server wires them. perf stop delivers the stopped and report messages during the command, not from the next tick and IO thread as vanilla does.
- posteffect and waypoint: the commands exist; the server's Host ops are not wired yet (`post_effects`/`add_post_effect`/`remove_post_effect`/`clear_post_effects` and the player file field, and `waypoints`/`waypoint_icon`/`set_waypoint_icon` with the waypoint packets' style and color).
- Not yet ported: datapack, reload, fetchprofile (vanilla answers it later, from another thread), place.
- loot: the server keeps no random sequences per world yet (each loot table with a random_sequence starts a fresh sequence); give, insert and replace block wait for gameplay's Inventory.add and Container.canPlaceItem (give adds nothing, every slot accepts), spawn makes no item entity yet; kill sees only the type, position, tags and score holder of the entities.
- compute, data modify ... compute and execute if predicate: entities in the loot context have only their type, position, tags and score holder (the server's full loot data is not wired yet); clocks and locations are not in the context.
- item: slots of entities other than players answer nothing until the entities lead's slots exist; item modifiers get no this_entity loot data and no level random yet.
- Most entity and player commands are tested against vanilla only for their errors; their effects need the server's `Host` and are tested with the real client after the server integration.
- execute: `execute if/unless items` and `slots` read only players and block containers (other entities have no slots yet). On main the server does not implement `Host.heightmap_height` (lead/server), `Host.entity_relation` or `Host.vehicle` (lead/entities) yet, so `execute positioned over` answers that the position is not loaded and `execute on` finds no relation; only test hosts that implement them cover these.
- Argument parsers: inline loot tables, predicates and providers are checked only in part, and not against the command's context keys (`argument.resource.validation_failed`); some item component error texts come from `component` and differ from vanilla's codec texts.
- Text components: `nbt` contents resolve to empty text; invalid selector patterns inside `selector` or `score` components fail when the component is resolved, not when it is parsed.
- SNBT: a string with a lone surrogate escape (such as `"\uD83D"`) becomes U+FFFD, because `nbt` strings cannot hold lone surrogates.
- Compound key order in `data get` follows a fresh Java HashMap with the keys put in insertion order (with the resize when a bin gets 9 entries). A command storage compound that lost keys keeps a larger table in vanilla; that history is not tracked.
- Suggestions: text components, styles and NBT give no suggestions yet; data pack registries other than advancements, recipes, functions and storage use only the built-in vanilla data.
- Save files: the server does not save or load the command state yet (systems_save / systems_load); stopwatches have no saved form. The files are `data/minecraft/scoreboard.dat`, `custom_boss_events.dat`, `data/<namespace>/command_storage.dat` and `data/minecraft/scheduled_events.dat`; the API gives the content of `data` (the caller adds the root with `DataVersion`). Vanilla keeps one holder's scores in an identity map, so their order changes between vanilla runs (Coagulate uses creation order). A team that once had more than 12 members keeps a larger Java HashSet in vanilla; the member order after removals can then differ.
