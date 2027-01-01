# In-game parity tests

Run from the repository root. Use the x570 for every lab run. Use the lab images
and cached data from the harness setup. Generate the local registry tables with
`python3 tools/codegen/gen.py --no-extract` when the extractor cache is ready.
Nightly and exhaustive matrices read `blocks.json` and `entities.json` from
`~/.cache/coagulate/extract/26.4.1/by-source/<source-id>/`.
The suite uses the code generator to select the exact source ID and stamp
for this worktree. It rejects unverified pairs.
The suite checks the full extractor stamp. It checks the block entity
captures and the lists of variable fields against the generated tables.
Fast, restart and real-client runs do not load the generated matrix tables.
Run `python3 tools/codegen/gen.py` after each merge from `main`. The suite
checks the source stamp. Before it selects shape or path examples, it checks
the generated suffocation flag, raw path type, pathfinding flags and
heightmap flags for every block state against
the pinned extract. Keep this folder when other worktrees
regenerate the shared files. Change `EXTRACT_PINS` in `matrix.py` only
after you verify a new extractor against the matrix tests.
For a local build, supply `harness/coagulate/bin/coagulate` from the guarded Blood
build. The suite builds its own image from that binary. To test a lab image
that is already on the x570, specify `--image`. Check the recorded image ID.

~~~sh
python3 -m harness.suite fast --list
python3 -m unittest discover -s harness/suite -t .
x570-run python3 -m harness.suite fast --image coagulate-lab/coagulate:local --coverage
x570-run python3 -m harness.suite fast --self --area gameplay
x570-run python3 -m harness.suite fast --self --restart --match boundary-transfer-save
x570-run python3 -m harness.suite fast --verify-agent --match hopper
x570-run python3 -m harness.suite nightly --area redstone
x570-run python3 -m harness.suite nightly --area review --self
x570-run python3 -m harness.suite exhaustive --area entities --match 'pig-*' --shards 20 --shard 0
x570-run python3 -m harness.suite fast --real-client
~~~

Use Java 25 and Docker Compose. The suite has two lab slots, the projects
`coagulate-testsuite` and `coagulate-testsuite-2`. A run takes the first
free slot and holds its suite lock from setup through cleanup. The second
slot is used only when the machine has at least 5 GiB of available memory. A nightly or exhaustive run without `--shards`
is a sweep of 16 shards (`--sweep-shards N` changes the count): each
nonempty shard waits for a free slot, runs, and publishes its own folder.
A shard waits while a fast run waits for a slot, so fast runs go first, but not
longer than 30 minutes. Setup, each scenario and cleanup take the
Compose lock separately. A coverage run keeps the scenario lock until
the JaCoCo dump ends. If a lock is busy, the operation fails before it
can change another runner's containers.
The lab uses an internal network and a 1 GiB vanilla
heap. Each lane starts with a new world. The suite uses the harness profiles,
prelude, proxy, trace checks and comparison rules. The runner has a time
limit of five minutes for joinkit or ten minutes for a real client, plus
two seconds per step and all explicit sleep and settle times. If the
runner times out, the lane fails. The container stops the runner by
force if it does not exit within ten more seconds.
The suite uses the flat profile
unless the case specifies another profile.
Use `--profile NAME` to select cases that use that profile. This option
does not change the profile of a case. The suite excludes experimental
cases with `profile: "flat-redstone"` unless you specify
`--profile flat-redstone`. The suite applies this filter before it assigns
cases to shards.
Use `default` for online mode with mock services or `default-offline` for
the same world settings offline. An explicit `prelude` list replaces all
runner prelude commands. Use `[]` to run without them. The suite checks
the phase, action and input of each step in order in both lanes. An invalid
vanilla prelude command fails the case even if both replies match.
Each `client_block` reading must match a full block state in the vanilla
block report. Missing properties and unknown numeric IDs fail the case.
The suite requires
a comparison for every case. It rejects `capture_only`, `negative_control`
and `reference_runs`. Run those harness experiments directly with the
diff runner.

## Add a case

Create `harness/scenarios/suite/<area>/<name>.json`. Use lower-case letters,
digits, underscores and hyphens for the area and name. Use a unique name.
Select the lowest tier that must run this case. Example:

~~~json
{
  "tier": "fast",
  "setup": [
    {"structure": {
      "origin": [4, 63, 4],
      "palette": {"c": "chest", "h": "hopper"},
      "layers": [["c"], ["h"]]
    }},
    "item replace block 4 64 4 container.0 with apple 3"
  ],
  "at": {"1": ["setblock 5 64 4 redstone_block"], "3": ["setblock 5 64 4 air"]},
  "ticks": 10,
  "observe": {"source": "data get block 4 64 4", "sink": "data get block 4 63 4"}
}
~~~

- Write commands without a slash. Use full SNBT for `summon`. Set a unique
  UUID and tag for each test entity. Use `data get entity @e[tag=sample,limit=1]`
  for the full entity, including position, motion, air, fire, ground state,
  fall distance, health and effects when present. Long RCON replies can exceed
  the runner's single-response limit. Select individual NBT paths in that case.
  For a full `data get entity @e[tag=sample,limit=1]` query, the tagged
  entity must exist at tick 0. Its tag, position and motion must be present.
  A later disappearance can then be compared with vanilla.
- Use each command or client block reading once per tick in `observe`.
  Put commands that change state in `setup`, `at` or `finish`. Use
  `data get`, `list`, `team list`, `scoreboard players list` or
  `scoreboard players get` for readings. An `execute` query can end
  with an `if` or `unless` condition on `block`, `blocks` or `entity`.
  Use `execute in DIMENSION` before a condition or `run data get`.
  Separate arguments with one space.
  The suite checks game time automatically. A second field name for the
  same reading fails validation.
- Use `"require_change":["pos"]` for a movement case where `pos` names a
  `data get entity` query. Each lane must return at least two distinct SNBT
  values on ticks verified in both lanes. An absent entity or a change in key order does
  not count as a change. Each position or motion vector must have three
  finite double values. Vanilla supplies the expected values.
- For a player inventory, use `data get entity PLAYER Inventory`. Each
  reply must name that player. Each stack must have an item ID, a positive
  integer count and a unique byte slot. A different order of the same
  slots does not count as a change.
- For an item merge, require a change in both the stack and the count from
  `execute if entity @e[type=item]`. Each lane needs two distinct positive
  counts. Disappearance alone cannot establish that two stacks merged.
- For a block transition, use `require_change` with a named
  `execute if block X Y Z STATE` query at fixed coordinates. Each lane must
  return both `Test passed` and `Test failed` on ticks verified in both lanes.
  Use `"change_from":9` to require a transition at or after tick 9. This
  excludes the initial placement pulse in `gameplay/furnace-observer`.
  Earlier ticks still count in the comparison.
- For a container, name a full `data get block X Y Z` query in
  `require_change`. The items in at least one slot must change. Timer
  changes and a different order of the same slots do not count.
- A structure has layers from bottom to top. Rows advance along Z. Characters
  advance along X. A dot leaves a block unchanged. The palette can include
  block states and NBT. Each placement sends updates. For a native template
  available on both servers, use `{"structure":"pack:name 4 64 4"}`.
- The suite freezes gameplay, requests a force load for the four chunks around 0,0 and runs
  setup. It runs tick 0 actions and records the initial state. For each
  positive tick it sends the actions, advances one tick and reads the game
  time and each named observation. A stalled or skipped tick fails even if
  both servers do it. Use `finish` for final steps such as `{"save":true}`.
  Do not change the tick rate or unfreeze the world during a case.
- The two fast entity portal cases must show one tagged pig in the
  overworld, then one in the destination. The suite checks both counts
  and the destination position on every tick. Vanilla sets the transfer
  time. The Nether case also checks the cooldown query. The End case
  checks 25 platform blocks, 75 air blocks and a changed corner that
  must fail the block comparison. A failed transfer excludes the case
  from the observation counts.
- Use `"ticks": 0` to capture a frozen world. The game time must stay
  constant from before the arena loads until after the last observation.
  Run `nightly --area worldgen --match 'village-entities*'` for chunks
  (10, 55) and (-146, 37) on seed 12345. The cases check cat appearance
  and sound variants, villager handedness and the attributes of each
  structure mob. Each follow range must include one random spawn bonus
  with a finite double value.
- An object can be a step from `harness/diff/runner.py`. Use
  `{"join":"Probe"}` in setup, then `{"client_block":["Probe",4,64,4]}`
  to read a block state. Use one join per name. Client actions and readings
  must occur after that player's join and before leave. A proxy records packets for
  each player. Join registers the name and includes the whitelist reply.
  For `hold`, `slot`, `use_on` and `place`, the suite checks the packets
  in each step against the requested item, hotbar slot and block position.
  A creative placement must set the stack, select its slot and use the
  item on the top face of the block in that order.
  For `interact`, the suite checks the main hand and target ID against
  the nearest entity of the requested type in joinkit's spawn records.
  It drops removed entities and clears the records on respawn.
  For `attack`, the suite checks the same target ID and requires a
  `punch` packet after the attack in the same step.
  The `attack-pig` case checks health, hurt time, motion and position
  through tick 16. The pig has no AI. The hit changes its motion at
  tick 6, and its position stays fixed. Hurt time returns to zero at
  tick 15. A tracker packet across a tick boundary is a strict failure
  even when all 68 readings match.
  Run `nightly --area entities --match 'animal-*'` for ten survival
  interactions. Each case summons one tagged target and requires an
  interaction with its UUID at tick 1. Compare inventory, target counts,
  animal data and drops through tick 3. A changed age by itself does
  not prove feeding. The inventory must change too.
  The `saddle-pig` case requires both a change in player inventory and
  a change in the pig's saddle slot. Use `execute if items entity
  @e[tag=TAG,limit=1] saddle minecraft:saddle` for this slot. The only
  valid replies are `Test failed` and `Test passed. Count: 1`.
  The separate query `execute if slots entity @e[tag=TAG,limit=1] saddle`
  must return `Test passed. Count: 1` on all four ticks. The empty slot
  exists before the player equips the pig.
  The pig is silent in this control. Use `--match saddle-pig-audible`
  for the same test with `Silent:0b`. Both tests equip the pig before
  its first tick. Use `--match saddle-pig-delayed` to equip the audible
  pig after one tick. Compare sound packets separately from slot replies.
  To trace the source of the pig UUID and the saddle sound, run
  `x570-run python3 -m harness.suite.seed_join --saddle`. This diagnostic
  uses the flat offline profile. It checks the constructor call during
  the summon, the spawn packet, the interaction target and the sound seed.
  It writes `seed-saddle.tsv` and prints the sequence number for this run.
  The capture gives no parity credit.
  In `pig-rider-effects`, Alice rides the pig and Bob watches. Both clients
  must see Alice mount. Only Alice must receive the two speed updates and
  the removal. Replay checks the pig UUID, effect flags, amplifier and
  packet steps. Live durations remain subject to the full comparison.
  Use `pig-rider-spawn` to keep Bob at the flat spawn and run the same
  effect sequence at y = -59. The original case teleports both players.
  The `pig-rider-infinite` control uses the same spawn setup. It requires
  duration -1 in both updates and the live data. The timed cases keep
  all duration differences because mounted entities can tick while the
  game clock is frozen.
  For `dig` in 26.4.1 use action 0 to start and 3 to stop. Action 1 changes
  the destroy direction. For example: `{"dig":["Probe",4,64,4,3]}`.
  The suite checks the action, block coordinates, top face and positive
  sequence number. For `swap_hands`, `release_use` and `drop`, it checks the
  action and requires zero coordinates, face and sequence number.
  The harness assigns packets to the active step by receipt time.
  Freeze does not stop players, networking or async chunk work.
- Set `"client":"vanilla"` and select `--real-client` for cases that need
  real input. This selects only real-client cases. Use the existing client
  image. Both clients connect to `suite-server:25565`. Each lane writes
  `client.hosts` for its JVM to resolve this name to the correct proxy.
  Online lanes also resolve `mocksession`. The handshake stays in the
  packet comparison. The vanilla driver writes `"client":"vanilla"` in each lane's
  `result.json`. Evidence version 3 requires both markers for a real-client
  case. The proxy header alone does not identify the client. Use cached
  assets and one lower-case player name. After each step with a player,
  the runner sends a `tellraw` marker and waits for a new matching line
  in the client log. These system messages stay in the packet comparison.
  A timeout or a client exit fails the run. Use
  `key`, `keydown`, `keyup` or `click` with a player and an X11 key or
  mouse button. Use `{"close":["probe",0]}` to close the inventory with
  Escape, or `{"drop":["probe","item"]}` to drop one item with Q. Use
  `"all"` for Ctrl+Q. The suite requires one matching serverbound packet
  during each close or drop step in each lane. See `client/inventory.json`.
  Use RCON observations.
  The client uses the mock session service when the profile enables online
  mode or keeps the vanilla default. This includes `default` and `flat-online`.
  Each online join needs an authenticated trace, even without chat.
  The `flat` profile runs offline. For joinkit, the suite checks each unsigned
  message and command against the requested text and step. For messages,
  it also checks the timestamp and salt that joinkit derives from the text.
  The real client types `chat` and `command` through its chat window.
  An unsigned command such as `/list` needs its own packet. It does not
  increase the signed message index.
  For online chat, `/me` and `/msg`, the suite requires an authenticated
  trace, a chat session update and the requested text with signature fields
  in the correct step. For each signed input, the suite checks the sender,
  message indices, text, signature, timestamp and salt in the same step's
  `player_chat` reply. A private message to the same player needs both
  copies in order: outgoing, then incoming. The suite checks the sender
  and target names, chat type, filter and packet length. The server
  validates the signatures. The suite still compares
  all packets between lanes. Run
  `x570-run python3 -m harness.suite nightly --real-client --self --match signed-chat`.
  Use `--match flat-online-chat` to test an authenticated join, a signed
  message and a private message on a flat world.
- Never put expected outputs in a case. An invalid vanilla command, a missing
  trace, a missing result or an unsupported Coagulate command must fail.

## Generate the parity map

Run these commands at the repository root. Keep the output in the cache.

```sh
out="$HOME/.cache/coagulate/scratch/testsuite/parity"
mkdir -p "$out"
python3 -m harness.suite.parity_map blocks > "$out/blocks.jsonl"
python3 -m harness.suite.parity_map entities > "$out/entities.jsonl"
python3 -m harness.suite.parity_map block_entities > "$out/block_entities.jsonl"
python3 -m harness.suite.parity_map items > "$out/items.jsonl"
python3 -m harness.suite.parity_map recipes > "$out/recipes.jsonl"
python3 -m harness.suite.parity_map loot > "$out/loot.jsonl"
python3 -m harness.suite.parity_map advancements > "$out/advancements.jsonl"
python3 -m harness.suite.parity_map commands > "$out/commands.jsonl"
python3 -m harness.suite.parity_map dimensions > "$out/dimensions.jsonl"
python3 -m harness.suite.parity_map portals > "$out/portals.jsonl"
python3 -m harness.suite.parity_map packs > "$out/packs.jsonl"
python3 -m harness.suite.parity_map gametests > "$out/gametests.jsonl"
```

Use `--variant` to select one group of probes. The block variants are
`debug`, `placement`, `update`, `water`, `gravity` and `random_tick`.
Read the debug world at the specified coordinates. Use a separate flat
world for each other variant. The pad coordinates repeat across variants.
For `update`, `gravity`, `water` and `random_tick`, use a client and
place the target on stone.
Verify the full target state on the server and client at tick 0. For
`update`, place a redstone block to the east before tick 1 and remove
it before tick 4. For `gravity`, remove the support before tick 1.
For `water`, also place stone under the east neighbour before you place
the target. Before tick 1, put water in the east cell, verify that its
level is 0 and leave it in place. For a standard `random_tick` run,
use one target. Keep the support, move Probe above the target and restore
`random_tick_speed` to 3 before tick 1. This does not prove that the
server selected the target for a random tick.
Read the client state at ticks 0, 1, 4 and 20 with the clock frozen.
Compare the final state with the saved target separately.
For entities, use `summon` for server commands. The `player` and
`fishing_bobber` variants need a client.

The `block_entities` group reads the local reference file
`BlockEntityTypes.java` under `~/.cache/coagulate/decompiled/src` to map
registry keys to classes. Use the `save_reload` variant for default data
and `filled` for stored contents. Verify the requested contents before
ticking. Check the bee and its hive timer, the vault reward queue and
the item in suspicious sand. Support the sand with a solid block.
The vault input queues one emerald. Vanilla drops `total_ejections_needed`
when it loads the data. Compare all fields in the resulting record.
For `moving_piston`, extend a piston into the target position and save
while it moves. Direct placement creates no block entity. Compare the live
data, the saved region and the result after restart separately.

Use `items` with `air`, `block` or `entity` for joinkit interactions.
Stand the player at `feet` on a solid floor. Use an empty selected slot
for a null hand. Otherwise put one specified item in the selected slot.
Check the hand and target at tick 0. Send the action before tick 1.
Check the packet, inventory and target after use. The block target is
stone. The entity target is a pig on the same pad.

The `recipes` variants name the workstations. Read each input grid in row
order. Keep empty cells. Apply stack components, prepare any requested
map in the test world and load the specified fuel. For brewing, the grid
contains the bottle and reagent in that order. Brewing starts on tick 1.
Compare the recipe ID, output and remaining stacks. A recipe book entry
alone cannot prove that a recipe was crafted.
Use `display_ids` for recipe book selection. The simple pot needs a book
selection because its four bricks also match the decorated pot recipe.
The decorated pot probe uses a pottery sherd. For the stonecutter, select
the menu button for the requested recipe after you insert the input.

The `loot` group lists each built-in table with its context, random
sequence and explicit nonzero roll seed. Record successful execution
even for an empty roll. A missing capture fails.

The `advancements` group lists each criterion and its trigger conditions.
Use the `trigger` variant for registered triggers with no built-in
criterion. Write the JSON files from `details.pack` under
`world/datapacks/suite` before startup in an isolated world. Check that
the server loaded the pack and that the criterion starts incomplete.
Use an empty hand on a lever for the two block interactions. Use an eye
of ender in a world with a stronghold in range. For `voluntary_exile`,
give the player bad omen in a village on normal difficulty. Check that
raid omen starts and expires after 600 ticks. The `impossible` variant is a
negative control. Verify that it stays incomplete. A manual grant cannot
prove trigger execution. For loot, advancements, recipes and dimensions,
the generator checks each data pack file against the generated registry
and compares its compact JSON with the bytes in `pkg/vanilla`.

The `commands` group lists executable nodes and redirects. Each row
specifies a command path, generated arguments and a node number. Use a
disposable isolated lab server for each command. Some commands stop the
server, remove players or change permissions. Never run this list on a
shared server. The `unavailable` probes check rejection of commands that
the default dedicated server excludes. A parse error for an available
path is a failed probe, even if both servers give the same error.

To check syntax without executing any generated commands, use
`python3 -m harness.suite.command_syntax --pack "$world/datapacks/check"`.
Use a new flat vanilla world on the x570. Enable `vanilla,file/check`
and set `function-permission-level=4` for this check. Each function has
one command and an invalid second line. Vanilla must reject the second
line for an available path and the first line for an unavailable path.
Stop the server after startup. Check its full console log with
`python3 -m harness.suite.command_syntax --log "$log"`. The function
names include a digest of the probe ID and command. This check gives
no credit for execution or parity.

Use a separate world for each dimension, portal and pack probe.
For `dimensions`, select the specified preset and compare the full chunk
at the probe position, from `min_y` through `min_y + height - 1`.
For `reload`, save and reopen the same world. The `portals` rows refer to
the fast suite cases by name. Verify the tagged pig on both sides of the
portal at each tick. These cases start in the Overworld.

For `packs`, set `initial-enabled-packs` to the listed names in order.
Check the enabled and available lists and the world feature flags at
startup, after the reload command or after restart, as specified.
The vanilla-only case is the default control. Other built-in cases each
enable one experimental pack.

For world packs, write each string in `files` as UTF-8 relative to
`world/datapacks` before the first start. Keep invalid metadata unchanged.
Check `discovered` against the world packs in the enabled and available
lists. Check the specified log message for rejected metadata. For the two
load orders, run `commands` at startup and again after reload or restart.
The first command clears a previous result. The function must write the
specified `source` to storage each time. Compare both lanes with vanilla,
including the enabled order in the saved world.

For `gametests`, use a fresh flat world for each rotation. Run the setup
commands with the clock frozen. Read the test instance block at each
specified tick. Verify its test ID, rotation and status. A finished test
with an error message is a failure. A missing block is also a failure.
To check a scheduled batch, run
`python3 -m harness.suite.gametest_reads "$results/0015" 180 --candidate-image "$image"`.
Use the scheduled folder, rotation and expected Docker image ID. The
reader checks the selection, schedule, both scenarios, six reads per
lane, the saved test blocks and the empty overworld chunk tickets.
Add `--selection-sha256 "$digest"` with the SHA-256 of the selection file
to regenerate the full compact schedule. The reader reports the recorded
classification. It does not change the score.
Run the same four command cases on two vanilla servers with
`x570-run python3 -m harness.suite nightly --self --area commands --match 'always-pass-*'`.
Use `--match always-pass` to check the default rotation without optional
arguments. The instance block stays cleared through tick 2. It finishes
on tick 3. In the exhaustive tier, use `--match test-enclosure` to check
all 25 barrier positions before and after completion. Use
`--match test-grid` to check nine instances across two rows.
Use `--match test-create` to check a new 3 by 2 by 4 instance, all
12 bedrock floor blocks and the 12 cleared positions above them.
Use `--match test-create-limits` to check a height of 48, the blocks
above and below the box, and a rejected size of 49 on each axis.
Use `--match test-clear` to check that radius 2 keeps the test and
radius 3 removes it. Check the instance block, both ends of the floor,
the original stone pad and the reply to a second clear command.
Use `--match test-reset` to reset the nearest test at tick 2 and all
nearby tests at tick 4. Check the roof, forced chunk and instance data.
Use `--match test-existing` to run the nearest test and then all nearby
tests from a second position. Check the original rotation, instance
position and completion tick.
Use `--match test-runfailed` to check all ten argument combinations
with an empty failure list. The first command must stop the active test.
Use `--match 'test-*-forms'` to check the run arguments, the default
size, both ways to set a unit size and the default clear radius.
Use `--match test-locate` to check the horizontal distance and the
replies before placement and outside the search radius.
Use `--match test-position` to check the player's block selection and
the absolute and relative positions in the highlight packet.
Use `--match test-camera` to check the view direction before a run,
reset and clear. The first clear must miss the test.
Use `--match test-verify` to sample four positions on a ten-by-ten grid.
Check the initial rotation and the next three rotations at ticks 3, 6
and 9. The last batch must finish on tick 12. Use
`--match test-retry` for two runs at the same position. The test block
stays cleared through tick 5 and finishes on tick 6.
Use `--match test-release` to check the forced chunks. Both the
structure chunk and an unrelated chunk must stay marked through tick 2.
The batch must release both chunks on tick 3.
Use `--match test-stop` to check empty and missing selections, start
the wildcard selection and stop it at tick 2. The test block must stay
cleared. The roof barrier and the forced chunk must stay in place.

Each line gives one probe ID, registry, entry, class, variant, position
and details. The details include the world seed and the observation
ticks relative to the frozen baseline. A block row specifies the full
state and state ID. An entity row specifies its tag and summon data.
The generator checks every block state ID, default and property against
the generated tables. These rows describe planned work. Only paired
server recordings can establish parity.

Use `python3 -m harness.suite.parity_report blocks RUN/parity.json` to
summarize the runner results by registry entry, class and variant. For
separate batches, supply all the files in one command. Select the same
group and optional `--variant` as the generator. Each result must contain
the full probe plus `status` and `diffs`. The report compares all fields
and JSON types against a new plan, including coordinates, state IDs,
and tick windows. It fails if a probe failed or is missing. A duplicate,
unexpected or inconsistent row invalidates the report. This command
summarizes runner decisions. It does not replay the raw evidence.
Add `--ledger ~/.local/share/coagulate/ledger.sqlite` to include the
owner, full declaring class and port status. The report counts probes
by owner and declaring class. The three display entity classes share
one ledger entry. A missing or ambiguous class stops the report.
The ledger is read-only. Port status gives no parity credit.

For a placement batch, use
`python3 -m harness.suite.placement_reads RUN --batch 0 --size 256`.
Supply the same zero-based batch number and size as the runner. This
also works for a selection of states. Replace `--batch 0 --size 256`
with e.g. `--state-ids 8 9 139 140 141` in execution order. Use
`--candidate-image "$IMAGE_ID"` to check the recorded ID against an
independent value. Both result files must list the same probes. The
check regenerates the probes and checks the commands and replies in
each lane. It requires a game time reading after the freeze and another
after the last block query. For placement both readings must equal
plan.FREEZE_TIME of the revision that made the capture (1200 now; check an
archive with that pinned revision). Older captures without these readings fail. This check gives no credit for
saved worlds, candidate identity or overall parity.

Add `--variant debug` for the debug grid. The server must load each
chunk once, freeze with a plain `tick freeze` (a debug world does not
advance its game time, so there is no target tick; the two readings must
be equal) and read the generated cells without `setblock`. In this preset the weather rule is already false.
For debug and placement runs, add `--saved-cells` to read each target
from both saved worlds. Each state must match the lane's `saved-blocks.json`.
It must also match the requested state unless a placement query returned
`Test failed`. This check covers only the selected positions.

For a scheduled placement with a negative block assertion, use:

```
python3 -m harness.suite.placement_failures RESULTS/0169 --selection-sha256 SELECTION_SHA256 --candidate-image IMAGE_ID
```

Use the pinned scheduler and the SHA-256 of the original `selection.json`
file. The reader checks both frozen lanes, the replies and the saved
cells against the batch report. A placement query can return `Test failed`
if the block does not keep the requested state. If both lanes give this
reply and no other differences affect the probe, it passes. If the replies
differ, the probe fails. The reader lists saved item entities
in each affected cell. A null item list means the save has no entity
directory. An empty list means the directory contains no matching
items. The position alone cannot prove which action
created an item. Exit 0 means all listed probes passed. Exit 1 means at
least one listed probe failed. Exit 2 means the evidence could not be verified.

For `update`, `gravity`, `water` and `random_tick`, use a manifest with
`client: true`. Use `--size 1` or one state ID for a standard `random_tick` run.
For a compact flat-world recording, add `--compact` and supply up to 25
state IDs in execution order. The checker assigns the first target to
(8, 65, 8) and the others to pads 32 blocks apart in the same view.
It checks the recorded positions against this layout. Probe moves once,
above the first target. For compact `random_tick` runs, set the speed
to 3 once after all initial reads and before the first tick.
For a scheduled batch, keep `selection.json` and the numbered layout
file beside the batch directory. For example, `0008-layout.json` goes
beside `0008/`. The checker compares the original probes with the
selection and the ordered positions with the layout. When the cycle
includes `schedule.json`, it also checks the batch number, queue,
queue index and probe order. It rejects a probe repeated in another batch.
The checker verifies the initial state, the planned block or game rule
changes, and the clock before and after each group of
reads. It replays chunk and block packets from the authenticated Probe
trace up to the barrier before each client read. It rejects a reported
state that differs from the packet data. This gives no saved-world credit.

For summons, use
`python3 -m harness.suite.summon_reads RUN --batch 0 --size 2`.
Use the runner's batch number and size. Supply `--candidate-image`
to check an independent image ID. This checks both result files,
all setup replies, one match per selector, the UUIDs, and the typed
position, motion and rotation at ticks 0, 1, 4 and 20. For boats and
rafts, the summon reply and each read must use the same vehicle name
as the vanilla capture.

For a scheduled summon, replace `--batch` and `--size` with
`--selection-sha256 SELECTION_SHA256`. Use the pinned scheduler and
the numbered batch folder. The check rebuilds the schedule and verifies
the probe inputs and both copies of the scenario.

Add `--saved-vectors` to check each lane against its own tick 20 read.
The saved entity must be in the correct chunk and have the same type,
UUID and tags. The check compares the exact NBT types and bits for
position, motion and rotation. It rejects duplicate matches, including
passengers. A successful check does not establish equality between lanes.

Use `python3 -m harness.suite.parity_report all RUN1/parity.json RUN2/parity.json`
to check all groups together. Supply results from each batch once.
The report counts omitted groups as missing. It adds registry and group
totals. Entry names include the registry, so an item and a block with
the same name have separate results. Class totals include every group.

For a scheduled item action, use the scheduler from the pinned commit:

```
python3 -m harness.suite.item_reads RESULTS/0015 --selection-sha256 SELECTION_SHA256 --candidate-image IMAGE_ID
```

The reader checks the action packets, inventory, target block and the
block above it in each save. For an entity action it also checks the
saved pig. It lists ticks with different live reads. A shared failure
or a pass must have equal reads. The reader does not write to the archive.

For a scheduled command, use the scheduler from the pinned commit:

```
python3 -m harness.suite.command_reads RESULTS/0011 --selection-sha256 SELECTION_SHA256 --candidate-image IMAGE_ID
```

Use the SHA-256 of the original `selection.json` file and the expected
Docker image ID. The reader checks the generated command, both scenarios,
frozen clocks, login, trace barriers and saved players. It prints the
original status and both raw RCON replies. A stored pass requires
complete reads, equal normalized replies and no differences.
For each status, the reader compares the recorded step differences with
the normalized replies. It checks the difference count, missing reads
and shared difference indices against the batch. It does not repeat
the full world comparison. An empty reference reply requires a missing
read on the Java server. Exit 1 means missing evidence.
Exit 0 confirms the evidence check. The batch can still have differences.

To check an active cycle, use the scheduler from the pinned commit:

```
python3 -m harness.suite.cycle_reads RESULTS SELECTION_SHA256 --through 67
```

Supply the SHA-256 of the original `selection.json` file and the end of
the contiguous prefix (inclusive, starting at zero): the last slot N such
that every slot up to N has a batch, an error or a deadline-skip record.
With parallel workers a later slot can finish while an earlier one still
runs; that later work is left out and counts as unstarted in the report. The audit rebuilds the
schedule, checks compact layouts and compares both result rosters.
It checks each recorded status and difference count against the missing
read lists, run errors and difference owners. Missing evidence takes
precedence. A direct failure has at least one difference assigned to
the probe. A shared failure has only batch-wide differences.
A batch error takes precedence over any results in the same slot.
A `NNNN-skipped.json` record with the schedule entry and `reason:
"deadline"` marks a slot that did not start before the deadline while a
later slot completed. The audit counts its probes as unstarted. A slot
without a batch, an error record or a skip record fails the audit.
Later slots count as unstarted. The earliest slot below 10% missing
is the first observed crossing. Before the crossing, the audit estimates
the earliest possible slot if all later batches give complete evidence.
A null value means
that the remaining batches cannot reach the target. The audit checks
image ID format only. It does not verify binaries, replay traces or
publish scores.

Add `--top 10` to show the 10 most frequent differences in `ranking`.
Add `--owners 5` to show up to five differences for each lead in `owners`.
You can use both options together. The report uses `unowned` if no rule
matches. Each example gives the slot, the zero-based difference index
in `batch.json` and a probe ID.

The report groups RCON replies by command name. It uses `r.X.X.mca`
for region files and `null` for list indices in saved paths. Each failed
probe counts once per group, even across a reload. Shared differences
count for all failed probes in the batch. Only lane errors count missing
probes. Each lane error affects all probes in its batch. A read
difference groups by registry and variant, and a failed expected reply
groups by command name. `failed_without_ranked_cause` gives the number
of failed probes that no group contains. These counts can overlap.
They do not change the score.

## Select coverage

The review cases include pressure plate release, a hopper transfer across
the X = -1/0 region boundary with a final save, and two fixed sound pitches.
Use `"saved_containers":["source","sink"]` with full `data get block X Y Z`
observations at fixed overworld coordinates. End with `"finish":[{"save":true}]`.
In each lane the suite checks the saved chunk, container position, block
entity ID, slots, item IDs, counts and stack components against the final
live readings. The component check preserves number widths, array types
and list order. See `review/component-save.json` for a chest with two
different sets of custom item data. The harness also compares the saved
worlds between lanes.

Use `{"use_item":"Probe"}` to use the main hand. Joinkit increments
one sequence for each player's `use_item`, `use_on`, `place` and `dig`
actions. The suite checks these numbers in the trace. See
`gameplay/snowball-target.json` for a projectile and a target block.

Use `{"click":["Probe","open",0,0,1]}` to shift-click slot 0 in the
current menu. The suite reads the window ID and state from the server
packets. It checks the click against the latest menu contents or slot
update. Joinkit sends no predicted slots or cursor item. Use plain stacks
that the joinkit menu decoder can read. See `gameplay/chest-quick-move.json`.

For a frozen setup that uses `setblock` with an explicit `Items` list,
include a full block query in `observe`. At tick 0, its stacks must
match the complete list. Extra stacks fail the check, even for `Items:[]`.
Use a full item ID, a byte slot and an integer count. The suite checks
these types in live, saved and reloaded stacks. A later `item replace block` overrides
the specified slot. For a setup that uses `item replace block` with a container slot,
an item and an explicit count, include a full block query in `observe`.
The tick 0 reply must show that stack. The suite also checks the type and value of each field
in a single `minecraft:custom_data` component. A missing or changed stack
invalidates all observations for the case.

Use `--restart` to select only cases with saved containers. After each save,
the suite stops the server, starts the same container and repeats the data
queries without the setup commands. The suite checks the container ID and
start times, compares the reloaded stacks with the save and compares the
full block data between lanes. These checks add no ticks to the report.

Use `nightly --self --restart --area entities --match chest-vehicles`
to check acacia boats and bamboo rafts. Each family includes a plain
vehicle, an empty chest, a chest with components in slots 0 and 26, and
two unopened loot tables, one with an explicit seed. Each UUID must
identify exactly one root entity in chunk `(0, 0)`. A second occurrence
in any entity chunk or passenger list fails the check. Check the inventory and loot fields
in live data, the entity region and the reloaded data.

For active timers, use `"finish":["forceload remove -16 -16 15 15",{"save":true}]`.
The server releases the four chunks before the save. After restart the
suite freezes the game before it loads the chunks again. In this mode
the full block data must also match the last live reading in each lane.
Coagulate uses a private temporary directory for `/data` with the host user
and group IDs so the files survive the stop. Vanilla keeps its lab volume.
Run coverage, agent verification and real clients separately.

For `playsound` with a literal
player name, the suite reads the matching Sound packets from the raw trace
for that step. It checks pitches and the ordered sound seeds against vanilla.
Missing sounds fail the case. See `sound_pitches` and `sound_seeds` in
`results.jsonl`, keyed by lane and harness step. Only `--verify-agent`
allows different seeds because its first lane uses stock vanilla.

Fast runs short interaction tests. Nightly adds representative cross-products.
Use `--area worldgen --match 'bone-meal-*'` for ten nightly tree cases.
Exhaustive adds two 2×2 spruce groups across chunk edges. Their northwest
corners are at (-1,64,0) and (0,64,-1). The player keeps the nearby chunks
loaded. These cases do not test a missing neighbor chunk. Probe uses
bone meal on the plant at 0,64,0. The suite checks the initial plant,
the resulting trunk and leaves, and a low stone ceiling that prevents growth.
It compares each saved block state at X and Z from -8 to 8 and Y from
63 to 92. The `tree_blocks` result gives separate counts for the 8,670
positions, the SHA-256 of the sorted reference positions and states, and
the first difference. These positions add no tick observations.
The tree cases disable automatic saving before the final explicit flush.
Both commands must succeed. A missing world fails the case.
The suite checks the planting commands and the game time at each use of
bone meal and at the save. Invalid evidence excludes the tree block counts
and all four live readings.

Nightly also reads authored inputs from `tools/oracles/entity/traces.py`,
`projectile_traces.py` and `mob_traces.py`. Select these with
`--area entities --match 'oracle-*'`. Each run uses new worlds and fixed
entity UUIDs. Mob cases use the origin instead of the shared lab pen at
X=600. Preparatory settling and pen ticks run before tick 0. The suite reads
full entity NBT on each measured tick. It never loads expected traces.

Use `--area entities --match 'path-type-*'` for the nightly and exhaustive
path cases. Each mob (zombie and husk) gets one state for each raw path type
present in the block extract. The extractor binds the vanilla data pack tags
and supplies the same state at every position. The raw type excludes the
floor, neighbours, mob size, abilities and path penalties. Types that occur
only after these checks have no raw example. The suite places a strip of
blocks with `strict` and checks the centre state and mob NBT at each tick.
The raw type selects the input. Vanilla supplies the observed movement.
Before the mob spawns, the suite checks every block in the strip, including
both halves of each door. An `execute if block` test in `setup` must pass
in both lanes. A failed setup test excludes all readings for that case.
Block update and item use cases also check the target before the action.
Entity cases check the contact block or vehicle. Path cases check the
villager before the mob spawns. In setup, use
`execute if entity @e[type=villager,tag=target]` to require exactly one
entity with that type and tag.
Item use cases read the inventory after `hold` to check the selected stack.
The air case selects an empty slot. In `setup`, use `{"check_hand":true}`
after `hold` to verify the item ID and count, or after `slot` to verify
that the selected slot is empty. The check adds no observation counts.
Shape update cases place the target with `strict` to keep the selected state.

Exhaustive uses all summonable registry entries from the extractor, the
environment and action lists in `matrix.py`, all effects, six neighbour
directions, every item and target block, and two pathfinding mobs against
each block and a representative state for each extracted collision shape.
The block cases named `shape-update-*` use one state per shape ID across
collision, support, outline, interaction, occlusion and face occlusion.
For shapes found only on a face, the neighbour changes on that face.
These cases exercise block updates. They do not prove that a specific
shape query ran. The extractor uses an empty world without a mob context.
Some targets reject an action or need extra setup. Inspect the vanilla trace
to check that a case exercises the intended behaviour. Non-summonable
entities need dedicated scenarios.

Use `--list` to inspect case names. Filter with `--area` and a quoted
`--match` glob. Shard indices start at zero and apply after filtering.
The full product has over two million cases. It is expensive to start a
fresh server for every case. Run small shards. Keep space for the traces.

## Read the results

The command prints the final run folder under `~/.cache/coagulate/suite/runs/`
(a sweep prints one folder per shard).
During execution, files stay in `~/.cache/coagulate/scratch/testsuite/runs/`
on the lab host to prevent concurrent cache syncs from overwriting results.
The suite publishes the folder on exit, including failed runs. An interrupted
run can leave a partial folder in scratch. Check the exit status.
`results.jsonl` records each case. `parity.json` gives counts per area.
`observations.json` gives the planned, compared and equal observation counts
for each area. It separates passing, failed and unsupported cases. An equal
observation in a failed case does not count towards passing coverage.
Missing evidence leaves the planned count intact. The proof reader checks
these totals against the case records. JaCoCo data stays in `record/`.
Check the exit status and all areas, including `_run`. A lab or coverage
failure can occur after the last case. A failed case sets `ok` to false in
`report.json`. If the harness wrote a report, the suite keeps the original
in `harness-report.json`. A proof checks the saved plan, the driver exit
code, the seed agent records and both lane results. Older runs can predate
the driver record or the seed agent records. The verifier compares the
recorded step outputs again. Before it accepts a case with a player or a
save, it also runs the harness comparison on the traces and saved worlds.
Trace frame numbers must start at zero and increase by one. Each payload
must contain the recorded number of bytes.
A difference has the first tick, field and harness step when available.
Each case lists the number of planned, compared and equal named observations.
One observation is one named query at one tick. Both lanes must verify the
tick before the query counts as compared or equal. If either tick-0 clock
is invalid, no observations count. A later invalid clock excludes that tick.
The game time must be a signed 64-bit integer in decimal form with
ASCII digits. Leading zeros, a plus sign and negative zero are invalid.

From evidence version 11, each comparison report must contain the JSON
Boolean `self_test`. It must be true for two reference lanes and false
for a candidate run. Older recordings can omit this field. If present,
it must agree with the requested mode.

Version 10 uses the joinkit main-thread barrier. Each player must receive
one ordered System Chat packet with the exact `harness-barrier-` step ID
from join until leave. Reserve this prefix for the driver. A Pong cannot
replace a chat marker. Explicit Ping Requests still need matching replies.
The suite and harness use the same marker decoder. Version 10 requires
the marker prefix in `driver.json`. Early trial runs without this field
cannot pass replay. Runs with the older Ping driver write version 9.

From evidence version 9, the completion record also contains the SHA-256
of `selection.json`. Replay rejects a changed tier, area, filter, shard
or driver option. Keep the original file with the recording.
Use JSON booleans for `self`, `verify_agent`, `coverage`, `restart` and
`real_client`. Replay rejects numbers, strings and null values for these
options even if the digest matches.

From evidence version 8, each real client trace must contain one System
Chat packet for each step from join until leave. The suite checks the
ordered `suite-barrier-` messages, including the step ID and overlay flag.
Reserve this prefix for the driver.

From evidence version 7, the runner writes `completed.json` after the lab
shuts down. Replay checks the order and SHA-256 of each requested case
file against this list. A partial run cannot pass with partial totals.
The file records completion even if a case failed. Check the case results
for failures. The suite checks the exact freeze, force load and single
step replies. A wrong reply excludes all readings that follow it.

In evidence versions 6 to 9, each joinkit player needs a Ping Request and
matching Pong Response for every step from join until leave. Each response
must arrive before the next step's request. A missing or incorrect pair
excludes readings from that step onwards.
From evidence version 5, each step after the first join must end at the
planned game time. Actions for tick N run before the advance to N. Setup
and tick 0 actions must use the same game time as the first reading.
The driver records the SHA-256 of each JaCoCo dump. Replay checks each
digest and detects exchanged file names. It also checks the counters and
the list of uncovered methods against the XML report.
From evidence version 4, each step from the first join must include the game
time at the step barrier. Each clock and observation must end on its planned
tick in both lanes. The suite uses the same step boundaries
as the packet comparator when it checks inventory, chat and sound packets.
Both lanes use their original tick-0 readings to check subsequent ticks.
Setup, actions, clocks and packets are separate checks. A pair of error
messages can compare equal.
Check the case status and command output before you use the counts.
JaCoCo line and branch counters measure execution independently.
A null tick means a run-level failure. See the per-case `report.json`,
`result.json` files and traces for both values. Explicit missing command
support is `unsupported`. Both `unsupported` and `fail` give a nonzero
exit status. Lab errors also stop the command with a nonzero status.

`--verify-agent` runs stock vanilla first and seeded vanilla second. It uses
the same world seed, profile and worker limit. It disables JaCoCo in both
lanes. See `stock.json` and `seeded.json` for the extra JVM options.
Use stable scenarios to check for unintended effects of the agent. Differences
in random outcomes still fail. A passing case establishes agreement only for
the observations in that case.

`--self` runs seeded vanilla twice. See `tools/oracles/determinism/USAGE.md` for
the two seed sequences and their limits. The candidate container receives
`COAGULATE_TEST_SEED=1`. Check support in the candidate build. This setting
alone cannot prove that both runtimes consume seeds in the same order.
Each seeded JVM must record the transformations of `RandomSupport`,
`Level` and `SpreadPlayersCommand` exactly once. Cases with a player
also require `PlayerSpawnFinder`. See `agent-sites.json`
in the case folder. Replay and `require_change` use the active harness rules for
entity data replies. Other observations retain their raw values.
To compare the named observations without SNBT key sorting
and print a digest for each tick, run:

~~~sh
python3 -m harness.suite.proof RUN/gameplay--hopper
python3 -m harness.suite.proof --run RUN
~~~

Use `--run` with self recordings from evidence version 2 or later.
The command checks the complete case list and totals. It replays each
case and prints the verified case, tick and observation counts per area.
A failure in any case stops the command before it prints totals.

By default, the proof requires two vanilla results. To replay a complete
Coagulate run from evidence version 10 or later, supply the full image ID
from the build:

~~~sh
python3 -m harness.suite.proof --run RUN --candidate-image "$IMAGE_ID"
~~~

The verifier checks the recorded image ID, the image name, the test seed
and each server identity. Use an independent build record for the expected
ID. The recording alone cannot authenticate the image. Both modes require
a passing harness comparison.
Absolute game time is outside the digest. The verifier checks its increment
at each tick. Use `nightly --self --match drop-seeds` to test entity UUIDs
and the motion of dropped items with no explicit UUID in the input.

`--coverage` loads JaCoCo before the seed agent so that the class IDs match
the original inner server JAR. The CLI reads execution data through loopback
inside the vanilla container before shutdown. It checks for a nonempty
recording per case before it combines them. Each session ID, start time
and dump time in the XML must match the recording. For a self-test it samples
the second lane. Open `record/index.html`. See `record/summary.json`, `record/coverage.xml` and
`record/gaps.csv`. Sort the gaps by missed lines, identify the owning
package and add a case for the missed method. Check its counters again.
The suite checks method and class execution against instruction counts.
It adds class, method, instruction and branch counts for each package.
It uses the package line counts because classes can share source lines.
Startup contributes to the counts. A covered line can still have untested
branches. Keep all reports, worlds and traces in the cache.
