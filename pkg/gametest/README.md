# gametest

Use `Instance.builtin` for a generated test or `parse_instance` for a test
with a named environment. Use `Instance.layout` to calculate the structure
origin and bounds. After placement, call `Grid.placed` to advance the grid
for that dimension.

Use `TestFunctions.load` to register a generated group of tests with
one callback ID. Use `GeneratedTest.single` for one test. Call
`TestFunctions.start` for a registered test. At `RunStep.Invoke`, run the
callback once. Call `Run.succeed` or `Run.fail_function` when it finishes.
Read `Run.error` for the original error. For command runs, call
`TestTicker.tick_with_functions` each tick with the same registry and
a host that implements `commands.Host` and `FunctionHost`. The runner
publishes the running status before the first callback. Use
`callbacks.placement` to get the test name, dimension and structure.
The default `TestTicker.tick` uses only built-in functions.
For a registered function with
scheduled actions, use `Run.tick_function` in place of `Run.advance`.
Implement `FunctionHost.invoke` to handle the start and scheduled actions.
The host can schedule an action for tick zero during the start call.
Append sequences to `callbacks.sequences`. The runner processes them
after the scheduled actions. A wait retries an assertion failure until
overtime. An execute action records a failure immediately. A fail action
must return `FunctionResult.Fail` with the supplied error. To check a
sequence trigger, return `callbacks.check_condition(id, tick)` from the
assertion. Trigger IDs are local to the run.

Use `EntityBuilder.at_block` to spawn at the bottom center of a block.
For an exact position, set `position` to a relative vector. Use the
entity world and level for the test dimension. Set `spawn_reason` to
finalize a mob. Set `free_will` to false to remove goals and brain
behaviors after the mob enters the world.

Use `Structure.move_entity_to_block` for the bottom center of a block.
`Structure.move_entity` accepts an exact relative vector. Both preserve
the yaw and pitch. `Structure.rotate_entity` sets the yaw to the test
rotation. `with_low_health` sets health to 0.25. `make_about_to_drown`
also sets air to zero.

For `mock_player` and `mock_server_player`, supply a fresh random UUID
for the profile `test-mock-player`. Both helpers keep the player outside
the level. Only the server helper sets abilities from the game mode.
Use `MockPlayer.info` to give the current position, equipment and
health to the entity code. A connected mock player still needs a server
connection and a player list entry.

Use `Structure.spawn_item` for one item with zero velocity. Supply the
relative vector without a block center offset. `despawn_items` removes
live item entities that intersect the expanded block box.
Call `Structure.discard_entities` with the IDs of players that the
test controls. Use `ClearStructure` for the structure box,
`ClearTest` for the padded box during placement, and
`Succeeded` to include one extra block on each side.
Use `Structure.kill_entities` with a class predicate to run normal
death handling. It selects the targets before any deaths can create
new drops. Pass `{ _ => true }` to select all eligible entities.
Use `Walk.sequence` to schedule a navigation request two ticks later.
The function host calls `Walk.execute` for that action. It calculates
the path at that tick and uses the rotated target with zero reach.
Use `Placement.set_facing` to set the world direction. The position
rotates with the test. The hopper has a separate facing property
that this helper leaves unchanged.
Give each active `RedstonePulse` a different clear action.
`start` places the redstone block and schedules that action.
Call `clear` when the action is due, even if the block changed.

Use the structure's `absolute_pos` and `absolute_vec` for a block and a
continuous position, respectively. The relative transforms follow
GameTestHelper. A round trip can change the input. Use `assertion_at`
with a relative block position. `TestBlockData.record_failure` saves the
full description and marks the absolute position with the original message.

Use `Structure.block_positions` and `BlockPositions.next_pos` to read the
relative positions in the structure. The x coordinate changes first, then
y, then z. For `Placement.check_block_region`, supply both corners in
either order. Use `None` to search the whole structure.

Use the block context and level for the test dimension when you press a
button, pull a lever or tick a block. `Structure.check_signal` rotates
the position and uses the supplied world direction.
Use `Structure.get_block_entity` with a predicate on the registered
type name. `Structure.check_block_entity_data` checks the data after
the type check. Both report the relative and absolute error position.
For `Structure.place_at`, the supplied stack selects the action and
receives credit in the item statistics. The action consumes or damages
the main hand. A separate stack can supply a block, flint and steel,
a fire charge, honeycomb or bone meal.
Use `Structure.use_held_item_on_block` when the specified item is in
the main hand. Supply the block context and entity world for the test
level. It moves the player to the bottom center of the block and aims
at its center. Bottles and empty buckets can hit fluid sources. Filled
buckets use the block outline. The helper ignores the replacement
stack returned by item use.
For `Structure.tick_precipitation`, supply a relative position to tick
one column. Use `None` for all columns in the structure. Supply the
level's biome weather data, rain state and snow accumulation limit.

Use `Instance.resolve_environment` to load an environment before placement.
For a data pack, use `Environments.register` for each named definition in
pack order. The last definition for a name takes precedence. Then call
`Environments.parse_instance` to resolve references and keep the name for
batch messages. Cycles and expansions above 4096 nodes fail.
The decoder supports named built-ins, nested `all_of`, `clock_time`,
`weather`, `game_rules`, `function` and `difficulty`. It rejects other types and nesting
at depth 32. All rules must be available on the host before activation.
Call `Environment.activate` with the test dimension after placement and
`Activation.teardown` on completion or stop. Teardown restores the
saved values in reverse order. It resets the weather cycle and reapplies
the previous visible weather with a duration of 100000 ticks.

For setup or teardown functions, use `Environment.activate_with_commands`
and `CommandActivation.teardown`. Supply the command state, tree and a list
for the names of functions that could not run. The source runs at level 2
in the test dimension with output suppressed. For command runs, give
`TestTicker.set_environment_commands` the command state and tree before
the run. Call it with `None` after the run to get the state back.
The ticker rejects a change during a run. Call `take_missing_functions`
after commands and ticks to log the names of unavailable functions.
Without a binding, the ticker rejects function environments before placement.

Call `select_groups` with the instances selected by the command. A manual
test runs only if all selected tests are manual. Use `Group.batches` to
repeat the selection. Each call to `Batches.next` returns at most 50
indices into the original selection. Batch numbers start at zero for
each environment and dimension.

The default is one attempt.
A limit of zero or less permits unlimited attempts. If the halt option is
set, the first failure stops the run even when attempts remain.

The clock waits for entities to load and tick in each chunk that
intersects the structure. It starts the test at
tick zero and enters overtime after the last allowed tick.

Call `Instance.loaded` after structure placement. Supply the previous
attempt counts for a retry. For a block-based test in a level, call
`Run.tick_blocks` once per tick with the block context and a list for
log messages. It reads the signals after the start pulse.
For a host that supplies its own signals, call `Run.advance` instead. For
`Trigger`, activate the start block first. For both `Trigger` and
`CheckBlocks`, read the signals and call `Run.check_blocks` in the same
tick. For `LogAndReset`, log each triggered log block and reset it.
Read the first failure in structure scan order. An accept signal takes
priority over a failure. Report a failure on the next tick.
Use `summarize` with the current `Run.progress` values to get the progress
bar and the indices of failed tests. A failure can appear before the run
is complete.

For the built-in empty template, keep one `TestTicker` per server.
Use `Placement.reset` on an existing empty template to remove barriers,
clear the error markers and restore the template. Send the returned
message to the caller. The structure chunk stays forced.
For an authorized player at a test instance block, call
`TestTicker.instance_status` for `Init` or `Query`. Use the test ID
from the packet. Only `Query` returns the size of a known built-in
template. Neither request changes the block.
Use `InstanceBlock.load` to read saved data and error markers. A missing
data field keeps the previous data. A missing marker list clears the
markers. Use `InstanceBlock.update_tag` to write both fields.
For `Set` and `Run`, apply the packet data first. Call
`TestTicker.run_block` for `Run` with the player ID, dimension and
existing block position. It supports the built-in 1 by 1 by 1 empty
template. Send a block update after the action.
For `Save` and `Export`, implement `TemplateHost` and call
`TestTicker.save_block` or `TestTicker.export_block`. Save the unrotated
box with an empty author. Exclude air and structure void. Store the
template in memory before the disk write. Use the template manager
to validate the export path. Return the absolute path on success.
The export result is true for a disabled, missing or failed export.
An unassigned block reports a save error and returns false.
The adapter rejects sizes above 48 on any axis.
For a clear command, pass the selected `TestLocation` values to
`TestTicker.clear_blocks`. The ticker reads the instance data before
it clears any blocks. `TestTicker.block_layout` gives the rotated bounds
for a saved instance, including a block with no registered test.
The server uses the point of interest storage for `test clearall`,
`test clearthese`, `test resetclosest` and `test resetthese`. A zero
count gives a command failure for these four commands. Reset uses the
saved size, rotation and entity flag. It removes the barriers and
error markers. It forces each chunk that intersects the structure.
Clearing removes block ticks and block events inside the box. Fluid
ticks remain. A run also clears block ticks and events after it
places the barriers.
Only the empty template has a placement implementation.
Use `test runclosest` or `test runthese` to run tests in place.
The commands `test runthat`, `test resetthat` and `test clearthat`
use the player's eye and view direction. A spectator camera attached
to another entity still needs a camera lookup.
The command `test locate` searches all dimensions within 250 blocks.
The distance in the reply is horizontal. A different dimension gives
`N/A`. The command `test pos` uses a ten-block ray from the player.
It sends the absolute and relative block positions to that player.
Each test keeps its position and rotation for retries. A run uses the
template size. A reset keeps the size saved in the instance block.
Use `TestTicker.command_result` for command dispatch. It distinguishes a
command error from a successful result of zero. For direct calls,
`TestTicker.execute` sends the error to the source and returns zero.
Call `TestTicker.execute` with the command host, source and parsed context
for `test create`, `test run`, `test runmultiple`, `test verify`, `test runfailed` or `test stop`.
Creation defaults to a 5 by 5 by 5 box. One size sets all three axes.
The adapter rejects reversed dimensions that span more than 48 blocks.
Verification runs four batches of 100 copies per instance, one per
rotation. It keeps selection order across dimensions and environments,
including manual instances. It uses
ten columns and removes the previous batch before it reuses the grid.
The ticker records failed instances. A missing function starts the test
and reports an error on the next tick. Verification stops after all
copies in the current tick finish that tick. The summary counts each
failed attempt. The list for `test runfailed` stores each name once.
`test runfailed true` selects only
required tests. An empty selection retains the failures. A nonempty
run clears them. An ordinary run groups tests by environment and
dimension. Each dimension has its own grid. Groups run in first-seen
order. Vanilla uses a hash map, so the group order can differ.
Retries start after all original
batches. Each copy keeps its own position and attempt counts.
Use `TestTicker.find_tests` for the complete selector result before
manual tests are filtered. Use the level's point of interest storage
for `test_blocks` and `nearest_test`. For `containing_test` and
`looked_at_test`, supply the structure bounds without padding for
each test block. Return `None` for an absent block entity.
Read `TestTicker.take_events` after each command and tick. The built-in
runner reports structure loads before batch start. A retry follows
the pass event and precedes batch completion. The next tick clears
unread events.
Call `TestTicker.tick` once per normal game tick after the levels tick. It uses the
host to place the test blocks, update their data and remove barriers.
At the end of the batch it releases all forced chunks in the dimension.
Other templates need their own placement and block callbacks.
The server discards non-player entities in the cleared volume. A
successful test also discards entities up to one block outside the
structure.

Call `Sequence.next` until it returns a wait, a failure, or a terminal
result. For `Check`, run the assertion. On success, use the result of
`assertion_passed` as the next step. On failure, retry on the next tick
or report the failure in overtime. For `RunAndWait`, run the action once
and resume on the next tick.

For `Placement.check_container` and `Structure.assert_dropped_item`,
supply the component schemas with
the item defaults loaded. Counts include all matching stacks in the
selected area. For a block query, the search extends beyond the test
bounds if the inflated block box does.

`Placement.check_container` reads the block entity at the rotated
position. A single item means one unit across all slots. Other item
types can be present. Use `Structure.check_live_container` with the
level and its block memory to open a loot table. The read-only host
returns `InvalidInstance` when the check requires loot generation.
Both methods read the current crafter slots without opening its table.

`Placement.check_same_states` takes an inclusive source box and the
target corner in relative coordinates. It checks X first, then Y, then
Z. The first mismatch gives the source position and both states.

`Structure.check_entity_predicate` and `Structure.check_entity_data`
require a live match. Each matching entity must pass. The data check
compares the values before it formats them for the failure message.

For manual dispatch, use `Instance.callbacks` and call `due` once per
test tick, after the start function and before sequences.
`Run.tick_function` does this automatically. Use the same
action ID to replace a single deadline. The automatic runner removes
a one-shot action after it returns, including a new deadline that
the action sets for itself. Each `each_tick` registration
runs separately until the tick before the timeout. The host supplies
the actions. The order of actions with equal deadlines is unverified.

Use `parse_launch` to read standalone GameTest arguments. Handle `Help`
before startup. A `Run` result contains paths and test options. The
parser makes no file changes. The host must validate the universe path
before it resets a test world.

For the standalone test server, use `ServerOptions.plan` with registry
names and instances in the same order. It excludes manual tests. Only
an explicit selection enables repeats or verification. Verification
uses two batches of 50 per rotation. Use `server_start` with the level
random source. Read the monotonic clock in nanoseconds just before
the runner starts. Pass this value and the current clock value to
`server_tick_log`. For the final log, read the clock after the reporter
finishes. The standalone server still needs a host entry point.

Set `TestTicker.reporter` with `Reporter.for_launch` and the UTC start
timestamp. After each tick, call `ticker.reporter.take_logs()` and send
each warning or error to the log. The ticker records completed tests
in order. It skips intermediate flaky attempts. For a runner outside
the ticker, call `record` with the elapsed milliseconds and the original
test error, if any.
With `--report`, call `finish` with the total elapsed milliseconds
and write the returned UTF-8 XML to the report path.
