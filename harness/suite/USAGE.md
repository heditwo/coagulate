# In-game parity tests

Run from the repository root. Use the x570 for every lab run. Use the lab images
and cached data from the harness setup. Generate the local registry tables with
`python3 tools/codegen/gen.py --no-extract` when the extractor cache is ready.
Nightly and exhaustive matrices read `blocks.json` and `entities.json` from
`~/.cache/coagulate/extract/26.4.1/by-source/5372781f3422e17a/`.
Earlier codegen versions use `016b1a3d5fbf8a02/` for the same Java
extractor. Both folders must have the same extractor stamp.
Fast, restart and real-client runs do not load the generated matrix tables.
Run `python3 tools/codegen/gen.py` after each merge from `main`. The suite
checks the source stamp. Before it selects shape or path examples, it checks
the generated suffocation flag, raw path type, pathfinding flags and
heightmap flags for every block state against
the pinned extract. Keep this folder when other worktrees
regenerate the shared files. Change `EXTRACT_SOURCE` in `matrix.py` only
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

Use Java 25 and Docker Compose. Run one suite at a time. The private project
is `coagulate-testsuite`. The lab uses an internal network and a 1 GiB vanilla
heap. Each lane starts with a new world. The suite uses the harness profiles,
prelude, proxy, trace checks and comparison rules. It uses the flat profile
unless the case specifies another profile.
Use `default` for online mode with mock services or `default-offline` for
the same world settings offline. An explicit `prelude` list replaces all
runner prelude commands. Use `[]` to run without them. The suite checks
the phase, action and input of each step in order in both lanes. An invalid
vanilla prelude command fails the case even if both replies match.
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
- Use `"require_change":["pos"]` for a movement case where `pos` names a
  `data get entity` query. Each lane must return at least two distinct SNBT
  values on ticks verified in both lanes. An absent entity or a change in key order does
  not count as a change. Vanilla still supplies the expected values.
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
- Use `"ticks": 0` to capture a frozen world. The game time must stay
  constant from before the arena loads until after the last observation.
  Run `nightly --area worldgen --match 'village-entities*'` for chunks
  (10, 55) and (-146, 37) on seed 12345. The cases check cat appearance
  and sound variants, villager handedness and the attributes of each
  structure mob. Each follow range must include one random spawn bonus
  with a finite double value.
- An object can be a step from `harness/diff/runner.py`. Use
  `{"join":"Probe"}` in setup, then `{"client_block":["Probe",4,64,4]}`
  to read a block state. Use one join per name. A proxy records packets for
  each player. Join registers the name and includes the whitelist reply.
  For `hold`, `slot`, `use_on` and `place`, the suite checks the packets
  in each step against the requested item, hotbar slot and block position.
  A creative placement must set the stack, select its slot and use the
  item on the top face of the block in that order.
  For `dig` in 26.4.1 use action 0 to start and 3 to stop. Action 1 changes
  the destroy direction. For example: `{"dig":["Probe",4,64,4,3]}`.
  The harness assigns packets to the active step by receipt time.
  Freeze does not stop players, networking or async chunk work.
- Set `"client":"vanilla"` and select `--real-client` for cases that need
  real input. This selects only real-client cases. Use the existing client
  image. The vanilla driver writes `"client":"vanilla"` in each lane's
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
  The `default` profile uses the mock session service. The flat profile
  runs offline. The real client types `chat` and `command` through its chat
  window. For online chat, `/me` and `/msg`, the suite requires an authenticated
  trace, a chat session update and the requested text with signature fields
  in the correct step. The server validates the signatures. Run
  `x570-run python3 -m harness.suite nightly --real-client --self --match signed-chat`.
- Never put expected outputs in a case. An invalid vanilla command, a missing
  trace, a missing result or an unsupported Coagulate command must fail.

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

Use `--restart` to select only cases with saved containers. After each save,
the suite stops the server, starts the same container and repeats the block
queries without the setup commands. The suite checks the container ID and
start times, compares the reloaded stacks with the save and compares the
full block data between lanes. These checks add no ticks to the report.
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

The command prints the final run folder under `~/.cache/coagulate/suite/runs/`.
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
the driver record or the seed agent records.
A difference has the first tick, field and harness step when available.
Each case lists the number of planned, compared and equal named observations.
One observation is one named query at one tick. Both lanes must verify the
tick before the query counts as compared or equal. If either tick-0 clock
is invalid, no observations count. A later invalid clock excludes that tick.
For evidence version 4, each step from the first join must include the game
time at the step barrier. Each clock and observation must end on its planned
tick in both lanes. The suite uses the same Ping and Pong step boundaries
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
Each JVM records the transformed classes. See `agent-sites.json` in the
case folder. Replay and `require_change` use the active harness rules for
entity data replies. Other observations retain their raw values.
To compare the named observations without SNBT key sorting
and print a digest for each tick, run:

~~~sh
python3 -m harness.suite.proof RUN/gameplay--hopper
~~~

The proof requires two vanilla results and a passing harness comparison.
Absolute game time is outside the digest. The verifier checks its increment
at each tick. Use `nightly --self --match drop-seeds` to test entity UUIDs
and the motion of dropped items with no explicit UUID in the input.

`--coverage` loads JaCoCo before the seed agent so that the class IDs match
the original inner server JAR. The CLI reads execution data through loopback
inside the vanilla container before shutdown. It checks for a nonempty
recording per case before it combines them. For a self-test it samples
the second lane. Open `record/index.html`. See `record/summary.json`, `record/coverage.xml` and
`record/gaps.csv`. Sort the gaps by missed lines, identify the owning
package and add a case for the missed method. Check its counters again.
Startup contributes to the counts. A covered line can still have untested
branches. Keep all reports, worlds and traces in the cache.
