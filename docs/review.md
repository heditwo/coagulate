# Commit review

Baseline: `main` at `a07568c`. Apply the integration policy in `eca1721` and board #98. Check the merged result for conflicts, Blood check, production build, architecture, Python tests and regressions. Keep existing failures and parity gaps visible. They do not block unrelated merges. Release still requires parity.

## License decision

Coagulate uses GPL-2.0-only (`2172ebe`, `LICENSE` and `README.md`). The user approved the HotSpot translation. Keep the implementation and Git history. No independent rewrite is required. Missing or incorrect notices block the merge. Each derived file must retain the upstream copyright and GPL-2.0 notices and name the exact OpenJDK commit and source path. Verify generator pins, source checksums and both READMEs.

## New risks compared with main

- **Blocks `b49c71d` (#260, #261).** Replacing or removing a bad overlapping slot frees sectors still in use by another slot. The new test writes slot 10 to sector 2 while slot 0 still points there. Main `963cfd8` includes the change. Before `b49c71d`, only stored entries were released. Test with a readable slot 0 and check its contents after reopening.

- **Server and online: squash only.** Both `ddcac2c` and `134ca76` contain ancestor `535eb02`. Its `world/` folder has 24 paths and 16 distinct blobs. None of those blobs occur in either tip tree or in the history of main at `a577002`. Do not merge either branch history into main. Check the squash for all 16 blobs under any path and retain the `/world/` ignore rule.

- **Server `8329c5d` (#162).** The overworld save now replaces `world_border.dat`. A saved `size:128.0f` falls back to `59999968.0` because the reader accepts only Double. Preserve supported numeric values and protect the original file if decoding fails. Test restart and the upper limit of `lerp_time` with a timed border addition.

- **Server `f5619d9` (#30).** Main skips unparseable terrain regions. The new failure path multiplies unchecked coordinates and can mark unrelated chunks unwritable. The new entity and POI loaders also slice malformed filenames. Reject invalid names before either operation. The terrain parser and bad-slot problems already exist on main.
- **Entities `a866dfd` (#31).** Main has an empty `drop_item_stack` hook. The new implementation queues an unbounded number of requests from a saved count. Validate the count before splitting.

## Open findings

| Area | Evidence and required change |
|---|---|
| Held comparison rules | Three village cases support outer attribute order only. Keep the attribute and real-client cadence rules on hold until the complete proof passes. |
| Protocol provenance (#194, #284) | The author reports that `e4f1aca` used remembered JDK structure. `514ec2d` describes observed Netty behavior. Decision #300 requires the README and decoder comment to describe both the original JDK knowledge and the Netty checks. Verify both after the move to `pkg/core`. |
| Player statistics (#222) | Online `1d093f2` still writes only time and leave counters. Verify the gameplay statistics survive join, save, leave and restart. |
| Command storage (#238, #239) | `5165f8d` tests empty namespaces at package level. Verify the production save and load hooks with two namespaces and deletion of the last entry in one. |
| Join replay (#304) | `a89159a` checks only the first `recipe_book_add`. The first-join capture has a 3-byte packet at sequence 57 and a 171-byte packet at 72. Check both. Reject incomplete attributes and compare modifiers. |
| Region names | `28f1c6d` slices `r.mca` with reversed bounds. Unchecked region coordinates can overflow or alias another chunk. Share a checked filename parser across terrain and extra stores. |
| Bad region slots | `b49c71d` reserves bad compression records on open and checks the header, timestamp and sector after a neighbor write. Server `274d0ac` still visits only `Region.chunks()`. Protect bad slots before direct writes and verify all stores. |
| Protected chunks | At `28f1c6d`, `save_if_needed` reports success when `write_chunk` refuses an unreadable chunk. Unloading discards edits. Verify feedback and recovery. Test a record with mismatched coordinates too. |
| Save feedback | `535eb02` corrects the RCON text after the command has already returned success. Online `3f9e605` calls `finish_save_command` for both player and RCON requests. `7833e71` delays result callbacks until the save finishes. Source review confirmed tests for `execute store success` on failure and success, and for retry and reload of an unloaded chunk. Run both tests after merging the server layout. |
| Server: generator settings | `23b9c1f` and `4b365d8` stop new and saved non-flat worlds before generation. Default properties cannot start until the generator is connected. Test restart, both structure flag values and changed properties. |
| Block services | Online `eaa5db7` composes the three services. `1d093f2` now uses `GameplayHooks`, including removed container loot. Weather, sign and nearby-player checks in `WorldHooks` return false. |
| Player spawn | `23b9c1f` rejects saved X and Z coordinates at both integer extremes. Online `7200f81` includes this change. Verify vanilla border behavior and search order at radii 8 and 32. |
| Entity and POI saves | `8bd3d6a` calls the unload hook after collecting records. The production hooks still do nothing. Test movement, save, unload, reload and restart. |
| Structure restoration | `3e90ceb` restores saved references. Server `95cbb3e` now restores every raised chunk before processing generation. Test a saved structure across a chunk boundary in both ticket orders. Restore saved starts within eight chunks before the first generation step. |
| Current replay | Use only `20261227T150453Z` at `637f4b0`. Three earlier runs shared the same lab and were discarded. Require exclusive access to the Compose project before any server reset. Check masked cells and active proof against the captured plans. `4e33d49` adds an animal scenario after this replay started. |
| Harness evidence | `20261227T100846Z/report.json` has 17 failed entries out of 36 and 159 unknown differences. Two entries only capture data. The run predates fixes. Its completed `prove.json` has baseline 159. All 31 listed rules had positive counts. The run omits `unordered_game_rule_values` and `respawn_head_yaw`. The capture is archived. `8d1f5c4` removed the unproved ender pearl pitch exception. Require a new replay with zero baseline differences. The archived `20261227T024801Z/prove.json` has 302 baseline differences. Check the new self-run for `advancement_layout`, `latency_timing`, `tick_stats`, `unsigned_chat_time`, `unordered_gamerule_nodes` and both chat directions. |
| Random source integration | Keep online `eaa5db7` when merging server changes. The test draws a block sound and a server sound from the same level source. |
| Block ticks | `8721155` implements precipitation. Server `2632825` still discards the chosen position in `game_chunks.blood:554`. Verify climate, precipitation and shared random positions through the server tick. `5489bab` scans direct and stale sections for live ticking states. Source review confirmed tests for removal of the last wheat, an inactive direct section and three draws for live wheat. |
| Server interactions | The clean `17a1d28` check failed the honey piston trace at ticks 2–6 and the upward piston trace at ticks 2–8. An isolated native run reproduced the failure. Both machines used trace `b6ad770f91a7`. `pkg/entity/mob_extensions.blood:414–416` uses a static shape for items on moving blocks. `03f6e1b` tests plate contact and piston requests with a helper that ticks entities before block entities. Server `89582c5` now calls `systems_level_tick` before `finish_level_tick`, which ticks block entities. Test the production `World.tick` sequence without extra stages. |
| Container drops | **Blocker at `3c03707`.** `items_of` copies the saved count. `EntityHooks.drop_item_stack` splits it into queued requests before validation. A count of 2,147,483,647 requires at least 71,582,789 requests. Check the saved stack before splitting or narrowing its count. Test invalid counts and preserve the random draws for empty slots. |
| Execute on | At `02c6662`, the server implements neither `Host.entity_relation` nor `Host.vehicle`. Even the vehicle fallback returns no entity. Connect the production adapter and test riding and passenger order with real entities. |
| Give command | Before enabling `/give`, apply the fake and targeted drop flags from gameplay `0557bdf` in `take_gameplay_drops`. Entities `3c03707` still ignores both flags. Test pickup with a second player. |
| Game mode attributes | Online `15b863e` requires `ranges_dirty` until the gameplay tracker is integrated. Then use `bc8179a` without that conditional or the `old` local. Run both the exact packet and decoded observer tests. The stable `0557bdf` run passed the decoded test with each range ID required exactly once. |
| Book editing | At `ff2546a`, only package tests call `Game.edit_book`. Connect the inbound packet and test editing and signing through the server. |
| Gameplay packets | `33f3cdb` still uses local failure text for the disconnect reason. Verify the vanilla message and complete inbound packet validation. |
| World generation | Verify strict Blood tests from a clean export of `27eecad`. The split files and upstream notices passed review. |

## Verified changes

- **Worldgen `a577002` (#315).** The lead reports a clean export. I checked all 15 batch logs and name lists against the 171 distinct test declarations. Fourteen batches passed 12 each and one passed 3. No tests were missing, duplicated, skipped or refused. The logs do not identify the source revision. The worldgen package and Python oracle trees match main `a07568c`. I reran all 26 oracle tests successfully. Saved structure restoration still needs the server integration tests.

- **Main `a07568c` (#191, #268).** All 11 inventory and village checks passed. The real-client runner returns the game time after checking liveness. The village validator accepted 24 recorded attribute readings and rejected 168 amount substitutions.
- **Signed captures (#39).** Both machines now have matching default files with 777 and 771 authenticated frames and matching service data. Independent checks verified the protocol, frame sequence, length, count and clean end records. The lead reports the default replay passed.

- **Protocol `7212bf3`.** An independent Java 25.0.5.1 run on x570 with Netty 4.2.19 reproduced all 100 expected hashes for 200,000 UTF-8 inputs. This verifies the test data. Source review of `e0a037d` confirmed the first nonblank record determines the header and displaced headers fail. The lead reports 218 protocol tests passed.

- **Saved files `6b3f353` (#252).** All 118 rule tests passed. Six independent controls detected dotted NBT and JSON keys, a changed duplicate JSON key, an unrelated region file and orphan external files in both terrain and entity folders.
- **Codegen `7d1da02`.** The revision stayed clean throughout the check. Architecture, generated data, Blood check, production build and Python checks passed (324 tests, one skipped). The system killed Blood tests under the 5 GiB limit and lint failed. Independent edits to each capture script, the shared lab script and the extractor shell script changed the cache key. Restoring each source restored the key. Python bytecode had no effect.

- **Shared seeds.** The seed implementation and tests match between server `274d0ac` and online `1d093f2`. Gameplay `5cb271f` contains the removed-container loot hook and includes main `161ca32`.

- **Harness `2f787aa`.** All 109 rule tests passed. Invalid game-time replies stopped the lane after one step. In diagnostic mode all six village differences disappeared. Malformed attributes, a nested say command, signed zero changes and a nonempty tick-end packet stayed distinct.
- **Online `a62f130` (#39).** The local worktree and x570 `scratch/online-build` had identical generated block data. All 37,840 suffocation flags matched the oracle, with 3,052 set and 2,927 additions. Regenerate per worktree. The six channel files cover only `5c2bd27..a62f130`. Keep the earlier authentication, reactor, tick and main thread changes. The reactor drains the channel before the remaining replies from `Completion`.
- **Online `d95f433`.** Only four test files changed. The x570 signed replay files contain 777 and 771 authenticated frames and match all 12 selected frames per lane. Service files match. The login trace contains 8,782 frames. The unsigned traces contain 268 and 239. All five passed independent sequence, length and end checks.

- **Online `5c2bd27`.** The `/world/` rule matches all 24 historical paths. Source review confirmed the pending save keeps the score unset on the first attempt and at zero during the retry. The tick loop test queues RCON requests directly and checks zero after failure and one after success. It uses an in-memory file system. The lead reports that the four-tick backlog and mock profile checks passed. The squash requirement still applies.

- **Online `134ca76`.** Only the backlog test changed. Source review confirmed that both channels fill, the departure precedes one buffered command without a new socket event, reads resume after the reply, and shutdown blocks the next command. Keep `online_reactor` with the reactor, tick loop and main entry point. Retain the startup checks. The lead reports 257 grouped server tests passed.
- **Testsuite `48d4ea2` (#161).** All 20 restart and saved-container tests passed in an export. Six independent checks rejected freeze and force-load errors in either lane or both lanes.

- **Protocol `3b74ac8` (#127).** Source review confirmed that a duplicate end or appended frame fails. The scanner accepts trailing blank lines and headerless codegen data. The lead reports 56,768 matching packets.

- **Protocol captures (#127).** Both explicit `diff` output folders match the scanner. Both plans passed. The three traces have 238, 1,270 and 1,821 frames, one header, one final end, matching counts and no proxy errors. The configuration trace contains `server_links`, `resource_pack_push` and `resource_pack`.

- **Online `987d147`.** Keep this revision with `173318e` and `3023181`. The queue now holds the RCON continuation until a full read fits and earlier departures clear. Source review confirmed tests one slot below the threshold and at the threshold. The socket test checks unchanged input, delivery before shutdown and no further command after shutdown. The lead reports 257 server tests passed in groups and 79 network tests passed again after lint changes.

- **Saved components `7376cf9` (#92).** Independent replay of `20261227T152230.039310Z` passed 2/2. Changing `flag: 1b` to `flag: 1` in both lanes failed at save and, in a separate check, at reload. The original evidence was unchanged.

- **Harness `77d234a`.** All 11 lock and retention tests passed on main. A busy project exits with status 3 before proof. A reused run path exits with status 2.
- **Testsuite `7376cf9`.** The export passed 112 suite tests and skipped the generated-data matrix. Four independent binary NBT checks accepted the matching stack data and rejected a changed array type, float width or list order.

- **Main `d37d211`.** All 26 worldgen oracle tests now run and pass. The worldgen package and oracle files match `3dd65c3`. CI uses Bash with pipe failure detection at `a9099ff`.
- **Harness `f781310`.** All 97 rule tests passed from an export. The Compose project lock precedes server resets. The self-check folder lock spans retention and proof. The busy exit path still needs a guard.

- **Server `92df97f`.** Source review confirmed that the unreadable `level.dat` test checks failure without a backup, recovery with one and unchanged region bytes in both cases.

- **Worldgen `30935bd`.** This revision adds only saved-locate oracle tests to `27eecad`. All 26 Python oracle tests passed in a clean export.
- **Online `173318e` integration.** The five files in the handoff list match the full diff from `15b863e`. The online lead reports 256 server tests passed in four groups, plus check and build. Preserve the server startup checks.

- **Online `173318e`.** Pending departures and buffered commands share a queue. `987d147` also delays decoding. The test drains the backlog, departure, command and shutdown in order without another write. Keep the reactor, `online_reactor`, tick and main thread handoff together with the startup checks.
- **Server `7eb31ba`.** The generator restart test now compares the saved settings file byte for byte after the property change.

- **Harness `f64b226`.** All 95 rule tests passed from an export. An independent send timeout test confirmed that the next command fails before it sends or receives data.

- **Testsuite `f9d6628`.** The export passed 93 of 94 suite tests. The matrix test requires generated vanilla data and was skipped. `require_change` uses distinct parsed entity values on verified ticks in each lane.

- **Harness `221ecf5`.** All 94 rule tests passed from an export. Three independent simulations of `prove_rules.main` passed: a clean baseline with full active evidence returned 0, a dirty baseline returned 1, and missing active evidence returned 1. Held rules now supply diagnostics only.

- **Gameplay `ff2546a`.** Source review closed the encoding cleanup and duplicate range findings. `gameplay_end_failed` calls `kick`, which calls `leave`. The player and observer must each receive one update. Negative tests reject either duplicate range and a missing range. Keep main’s deferred save callbacks and permission tree update. The worktree had local changes, so the full check for this tip remains open.

- **Harness `21f1201`.** All 150 harness tests passed from a clean export. A barrier failure now stops the lane and marks both step and run. Wrong reply IDs and receive timeouts prevent command reuse. Each live player must return the step Ping value after the RCON reply.

- **Harness `8c864f1`.** All 86 rule tests passed from an export. Plan failures now prevent trace pairing. Mob AI and drops have separate capture-only scenarios. In a 23-cell test, the report kept all 21 matching evidence records and left both the third value and the cell without evidence visible.

- **Harness `d05d1fe`.** All 85 rule tests passed from an export. Both held rules are off by default. The proof exit status remains open.

- **Harness `02d6433`.** All 84 rule tests passed from an export. The 21-cell regression now retains all 21 evidence records, including the final location, both values and the vanilla lane.

- **Worldgen `27eecad`.** Compared all ten derived files against the five upstream sources at the two stated OpenJDK commits. Copyright, GPL-2.0 notices, paths, checksums and both READMEs agree. All nine generated files matched byte for byte after regeneration from an export. The longest generated file has 691 lines. All 22 Python oracle tests passed. Main `b2e32fb` runs them in the full check and CI.

- **Harness `437f0c6`.** All 81 rule tests passed. A runner error or a step that differs from the plan prevents the affected pair from supplying random pitch evidence.

- **Online `3023181`.** Source review confirmed that service updates now use the request backlog. The capacity-one test requires play packet 42, the service update and play packet 43 in that order.

- **Harness retention: closed on main `b7ddee4`.** Both `8d1f5c4` and `53b0873` are merged. All seven `SelfCheckTest` cases passed from a clean export of main. At `53b0873`, all 77 rule tests and six independent simulations passed. Failed runs preserved prior captures. A missing report stopped proof. The script accepted 999 and rejected 1000 and 2⁶⁴ before orchestration.

- **Harness `e71d267`.** All 73 rule tests passed. Five independent traces confirmed that an old removal no longer hides head yaw after tracking resumes. A subsequent removal still counts for a new entity ID. Approval requires the clean vanilla replay.

- **Entity retention `072e3b2`.** Source review confirmed that a refused rider is kept only when its vehicle is registered or retained. The regression checks three load and unload cycles with a duplicate root and its duplicate rider.

- **Entities `1d5a767` and gameplay `adb7744`.** Source review confirmed that refused riders remain in saved passenger lists across reload. The loot ceiling now saturates and tests both signs. Component errors use the core Java number formatters.

- **Entity NBT `83bcb3c` and core `0c01d28`.** Source review confirmed wrapping subtraction on load and save. The x570 bytecode confirms that vanilla floors or rounds up before the saturating cast. Use the shared core conversions at integration.

- **Loot `cbe47e9`.** Source review confirmed exact float remainder arithmetic and a wide integer range check in `between_checked`. Both vanilla random sources use the same bound error message. Tests include signed zero and 2⁶⁰ modulo 3.

- **Online `fdb82a6`.** Biome resends now preserve encoding errors. Startup still checks both generator inputs. The cross-chunk test moved unchanged from `5bd99be`. It checks packet counts and reloads the negative chunk. Server `fc39b85` adds exact positions, complete decode checks and load error propagation. Online `9b39d59` includes the identical test from `fc39b85`. Only the test file changed.

- **Online `06f201b`.** Source review confirmed that admin and dialog errors reach connection cleanup. A failed frame discards its batch. Keep the two-argument `generator_problem` check during integration.
- **Gameplay `34a35f9`.** The tracker uses live attributes for pairing and updates. The regression checks a range modifier before a second player joins and one later update for each player. The worktree had local changes, so I did not run the full check.

- **Locate evidence, `bd585e2`.** Source review confirmed that the parser requires the final bracket. Tests cover truncated one-entry and two-entry bodies and a valid two-entry body.

- **Oracle NBT, `6d4c6bb`.** The saved lookup now includes the captured village reference. All 16 Python tests passed. Independent checks round-tripped all 65,536 UTF-16 code units and rejected 576 malformed continuation cases.

- **Saved village lookup, `4a47c5a`.** Both files matched across machines. The evidence shows chunk (10, 55) at `minecraft:full`, empty starts and its retained village reference. Both raw vanilla replies match (−144, −832). All 13 Python oracle tests passed.

- **Online `7d67be4`.** Both ticker changes are merged. The restart and reload tests check the furnace order from both vanilla probes and the piston reset at time 91. The lead reported both tests passed. The full check at `9b39d59` had no server test failures.

- **Command tests, `a69225f`.** The kick test checks the closing connection and removal after a tick. Both ban tests now require the exact RCON reply and list entry. All 15 command effect tests failed on the commands branch. Rerun them after integrating the server changes.

- **Ticker registration.** The x570 `Registration.java` probe calls vanilla registration with furnace and piston entities. Both reported orders match the independent fastutil calculation and the tests in `d9549a6`. Online `6892344` includes `1044d50` and restores `last_ticked` to zero.

- **Locate captures, `5c18e46`.** Each x570 file matched all 20 planned queries exactly once. Source review confirmed seed, coordinate and field checks. Saved-start lookup errors now fail independently of the returned position.

- **Locate oracles: safety finding closed at `30935bd`.** All ten focused tests passed from an export. The saved-world oracle checks the seed and chunk coordinates before file operations. Both JVM runs stop and wait for exit before cleanup. Main `b7cecc9` contains neither locate script. At `2c26f4b`, all six original tests passed. Independent simulation of reader startup failure confirmed that the process was killed and reaped before temporary directory cleanup. The oracle uses a unique temporary directory after input validation.

- **Shape captures, `f14ad31`.** Source review confirmed that the state test rejects missing, repeated and out-of-range IDs before lookup. The x570 fixture contains 5,441 distinct IDs.

- **Decorated chunks, `43a6827`.** Source review confirmed nine separate tests with the same comparisons. The x570 files contain five overworld targets, two Nether targets and two End targets. Each has all 11 expected records. The full check was queued after the locate files were committed in `a811cfd`.

- **Lab output paths.** All 71 rule tests passed at `07593b7`. At `faa208a`, all 41 evidence and comparison control tests passed. The suite starts the driver with an empty output folder and moves evidence into it after the run.

- **Output reuse, `4e20447`.** All 71 rule tests passed. With Compose simulated, a runner failure after writing a result and a successful exit without a result both produced run failures and logs. Reuse returned exit code 2 before any Compose call.

- **Harness, `4c59dcb`.** All 73 comparison and Commands tests passed. Independent replays detected changed command flags, shared nodes replaced by copies and trailing chat bytes. With simulated startup failures, both lanes ran the startup check, saved logs and reported failures.

- **Chat sessions, `ba80be1`.** All 73 comparison and Commands tests passed. The lane check compares the session ID, expiry, key and signature and detects a mismatch or a missing sender.

- **POI records, `35fb27b`.** Separate tests cover a retained section with no records and a root with no sections.
- **Generator fields, `f08b3be`.** The loader rejects a missing or mistyped seed and invalid flat layer fields. Preserve these checks during integration.

- **Biome weather, `5444252`.** Source review confirmed that the duplicate check uses the resolved biome ID. The regression test replaces a row with a short-name duplicate and checks for the duplicate error. Independent fixture checks found 111,792 unique observations for 68 biomes, each with 972 rows at sea level 63 and 672 at 32.

- **Client smoke test, `e2bffc0`.** All four mocked RCON tests passed. An independent check passed all eight combinations of grass, air and dirt replies. Placement requires a successful break.

- **Region deletion, `8bd3d6a`.** Source review confirmed that removing an absent slot skips directory creation and region publication when there are no other changes.

- **Metadata recovery, `7606f9d`.** Source review confirmed that only a readable primary replaces the backup. The test simulates a failed restore and checks the backup after a failed save. Startup rejects missing or unreadable generator files. Decoded field validation remains open.

- **Passenger saves, `a3d5ee8`.** The test writes and unloads each chunk in turn in both orders. It reloads all records and checks for two live entities and one rider. Production ticket integration remains open.

- **Vector headers, `0179071`.** Source review confirmed six required spawn fields, negative header tests and bounds checks for the sine and log vectors. On x570, the three math rows have 65,537, 2,001 and 2,001 fields. Both spawn headers have six fields.

- **Join traces, `c294860`.** Source review confirmed the recipe packet ID check, bounded login name and single terminal record with an empty error list.
- **Block traces, `75b6fcf`.** The test selects one complete run. On x570, `20261227T081139Z` contains 13 scenario logs and all 124 expected region files. The spawn fixture contains each state ID from 0 through 37,839 once.

- **Shared random source, `c793efc`.** Production initializes the level random source once. An independent calculation matched the ticker seed, two level draws, two sound seeds and the final seed counter.

- **Block oracle.** Both machines now have the verified `aaea4ef3` table. Only the suffocation flag changed for 2,927 states. Shapes stayed the same. The flag matched the extractor for all 37,840 states.

- **Scenario plans, `0fc43c7`.** All 64 comparison rule tests passed. An extra trailing step and a shared incorrect command now fail. A valid reference still explains the matching difference. All 75 saved results from 35 scenarios of x570 self run `20261227T024801Z` matched their plans. This check covers step alignment only.

- **Step alignment, `5afe4d8`.** All 61 comparison rule tests passed. Independent changes to step number, phase, kind or input failed in both candidate and extra reference results. Each invalid reference left the output mismatch visible.

- **Extra vanilla runs, `a621d5d`.** All 59 comparison rule tests passed. Independent checks confirmed that missing, failed and undeclared references fail the scenario. A matching third reference can explain a difference. A failed second reference still fails that scenario.

- **Spawn fixture, `451424e`.** Only a confirmed absent `level.dat` skips the test. Read and decode errors and invalid `Data.spawn.pos` now fail. The x570 file passed `gzip -t`. The worldgen lead reported that the spawn test passed. The worktree had other changes, so I did not run Blood.

- **Dropped items, `22bdd36`.** The loader now reads the component patch. The regression test changes the count and compares the name, enchantment and removed default after a second load. Source review only.

- **Shutdown and departures.** Server `43dee6b` queues both beyond the capacity limit. Keep the six online reactor, tick, test and entry point files together. Online `75b4334` includes `3604682` and preserves those files from `75fe3ec` byte for byte. It returns pending replies at thread exit. Server alone still uses a blocking send at `server/game/tick.blood:356`. Both revisions passed architecture checks.

- **Queue order and tick progress.** Server `3604682` and online `75fe3ec` queue movement and limit late ticks to 64 requests. The online test checks movement before an interaction and verifies the position and acknowledgement. Source review only.
- **Structure captures, `caef39d`.** Source review confirmed required counts, unique entity indices, block entity positions and missing data checks. The three local files contain 324 counts, 26 entity records and 79 block entity records.

- **Structure fields, `c15a5bd`.** Source review confirmed that the disabled generation test requires both `starts` and `References` to exist as empty compounds. The worldgen lead reported a pass on x570.

- **Saved generators, `b9ae7fc`.** Source review confirmed that `from_saved` selects noise settings and biome sources from the saved dimension. The x570 fixture has seed 12345 and structures enabled. Only the overworld spawn column is compared. At `aaa1c06`, malformed saved settings fail the test. Flat, debug and inline noise settings must return `UnknownType`. The structure flag suppresses new starts and preserves restored starts. Set it before the first chunk step.

- **Server, `5c15d26`.** Architecture passed. The external chunk test now checks that the `.mcc` exists, reads it through the published region and compares the newest block entity data. Online `3af1e4a` tests the pause and resume with a live TCP socket and checks that an authenticated RCON command precedes shutdown.

- **Server, `c5c8a8b`.** Architecture passed. The current tree contains no tracked `world/` files. They remain in ancestor `535eb02`. Source review confirmed that `newest_copies` prevents a stale external file deletion in one batch.

- **Gameplay, `33f3cdb`.** Source review confirmed that encoding failures now call `kick` and `leave` after iteration. The test checks player removal, peer updates and queued player files.
- **Entity traces, `03f6e1b`.** The test uses captured entity IDs, requires all eight unique scenarios and checks tick counts. All 115 local observations had the expected number of block checks.

- **Protocol, `e44f353`.** The clean check had no protocol failures. UI and world packet tests finished within 30 seconds. `33c6ac0` checks hex and frame counts. `44b4ce4` reduces repeated trace reads.

- **Unsigned chat, `54503aa` and `d1cfcc0`.** All 54 rule tests passed. An independent check confirmed that a nonempty last-seen list preserves the timestamp. In x570 self-run `20261227T024801Z`, four packet pairs from `coverage-client` and `survival-2` differed only in the eight timestamp bytes. Both recipients agreed in each run. The check now separates repeated messages by occurrence.

- **Experience orbs, `d6f5b03`.** Source review confirmed that the server calls `xp_orb_touch` and consumes the orb only on success. The server tick test covers two orbs, pickup delay, mending and take packets.

- **Profile identity, `1bd80a0`.** The RCON dispatcher still uses `perform_command`. Unknown offline profiles use `core.offline_uuid(lower)` after player and cache lookup. The restart test checks the captured UUID and two distinct operators. Online `2cfffd1` keeps the offline fallback in `resolve_profile`. At `883d04c`, the test propagates file errors and checks both names and UUIDs in all three files after a second restart.

- **Server, `cf127bc`.** Source review confirmed that failed writes retain pending copies. A region parse failure stops the save. The test covers retry and reload of 529 chunks.
- **Code generation, `ad1cdde`.** All six code generation tests passed on `d7fa565`.

- **World generation, `ea3c299`.** The tests check the exact record keys per target, including each heightmap type. File existence errors fail the test. I independently checked 11,682 record keys across 126 targets in 10 cached files. The lead reports that all 8 End, 6 End terrain and 9 full targets passed on x570.

- **Harness, `f00c863`.** Both empty-run tests passed. I also ran `compare_runs` with the default known differences file and an empty run. It reported no scenario folders and exited with status 1.

- **World generation, `5a8759b`.** Unknown record types now fail. Full-mode records must match the target coordinates.

- **World generation, `19d5786`.** Read failures after the file exists now fail the test. The checks count `blocks` and `blockentities` records. All 126 targets in 10 local files had the expected chunk coordinates and 11 records per chunk. This verifies capture structure only.

- **World generation, `b95900c`.** The missing math definitions are committed. Single and full modes reject targets without records. Single mode rejects coordinates outside the region. Count tests reject missing feature lines. The lead reports that a clean export passed Blood check and the production build.

- **World generation, `3b17c9b`.** Source review confirmed that setup and terrain failures count as errors. Tests require positive target counts for loaded feature files. The lead reports both negative tests passed in the worktree.

- **World generation, `9c6e6df`.** The feature tests now use `DataPack.vanilla()`. Six parts cover 41 overworld targets. The terrain tests use four overworld parts, one nether test and one end test. The lead reports 9 of 9 full targets passed on x570. Math and terrain differences remain. The checks below predate the trigonometric changes.

- **RCON, `420d555`.** The tick thread calls `perform_command`. The legacy resolver is gone. `server/tick_commands_tests.blood` checks the captured offline UUID and two operator names across restart.

- **SNBT corpus, `c4bf629`.** The test file at `450a958` matches main byte for byte. The restored prefix selects 1,255 of 8,676 rows. The merge hold for this regression is lifted.

- **Harness, `045f817`, merged.** All 51 rule tests and 101 discovery tests passed on an isolated copy of this commit. Missing results, player traces, saved worlds, runner errors and incomplete plans now fail even when both lanes have the same problem. The self-check script preserves orchestration failure and requires a report.

- **Protocol, `69e1ea1`.** The merge preserves serializer and trailing byte checks and malformed metadata tests. Gameplay equipment uses `component.Stack`.
- **Code generation, `05ddb29`.** Both concurrency tests passed. The fix locks publication and initial extraction, uses unique temporary files and gives each lab a private folder. The offline server binds to loopback.
- **World generation, `15a06f0`.** The point, volume and upscaling files preserve all 1,046 code lines after conversion of private methods to functions. The density tests are unchanged. `biome_feature_steps` moved into production code in `feature_sort.blood`. Architecture passed in the worktree.

- **Harness, `a3f9c32`, merged.** All 42 rule tests and all 92 discovery tests passed. The comparator keeps fixed command pitches. Pitch proof requires equal counts and matched non-pitch fields. A stable block beside a variable block and a third value at a variable position both remain failures. Login and chat have separate rules.
- **Scenario suite, `e344264`, branch only.** All 79 suite tests passed. With an invalid tick 0 clock in both lanes, the test now reports zero of eight observations compared. Both lanes must follow the requested prelude and action sequence. Earlier code accepted identical invalid setup commands. The suite includes pressure plate, hopper and fixed pitch cases.
- **Hopper evidence.** Stock versus seeded and seeded versus seeded each had 39 equal raw observations over ticks 0–12. The stock comparison ran without JaCoCo. This evidence applies only to the hopper case. Coverage counts do not establish parity.
- **Commands.** `09276ac` rejects malformed SNBT rows and a present corpus without values. `38d26f1` uses the lower-case name for offline UUIDs in `perform_command`. All three original findings are closed on `c4282a6` by source review. `identifier_problem` handles a missing colon before slicing. Tests cover four empty or colon forms and 19 argument prefixes. `8e3c684` moved the packet helper into the tests. The server calls `vanilla.command.push_commands`. `349888a` corrected decimal rounding. `07b6075` moved the implementation to `core.java_fixed`, with tests for 1.005 → 1.01 and 2.675 → 2.68.
- **Entities.** `716c9f5` removed the protocol dependency from `pkg/entity`. On `lead/entities` at `1cc24a6`, `PlayerInfo` also reads equipment, health, crouching and effects from gameplay. The server adapter rejects incorrect serializers and trailing bytes and propagates conversion errors.
- **Other source checks.** Component readers have property tests. Gameplay uses `core.LegacyRandom`. Code generation checks registry captures and restores the backup after a failed replacement.

## Check status

`35f1e39` added `blood build coagulate.main -o build/coagulate` to local checks and CI.

Both codegen concurrency tests passed at `1714021`. `51c203f` and `c412c20` added Python discovery for codegen to local checks and for both suites to CI.

Architecture passed on `d7fa565`. The nine clean branch checks passed architecture, Blood check, the server build and both Python suites. All nine failed Blood tests and lint.

| Revision | Blood passed | Harness passed | Codegen passed | Timeouts |
|---|---:|---:|---:|---:|
| Protocol `e44f353` | 1,003 of 1,015 | 101 | 2 | 2 |
| Scenario suite `faa208a` | 998 of 1,016 | 181 | 2 | 4 |
| Commands `a69225f` | 1,006 of 1,033 | 101 | 3 | 2 |
| Harness `e71d267` | 995 of 1,014 | 131 | 2 | 4 |
| Blocks `d9549a6` | 1,069 of 1,080 | 101 | 6 | 2 |
| Gameplay `0557bdf` | 1,061 of 1,073 | 101 | 6 | 2 |
| Entities `072e3b2` | 1,159 of 1,172 | 101 | 6 | 2 |
| Server `0d714fe` | 1,065 of 1,075 | 101 | 6 | 2 |
| Online `9b39d59` | 1,179 of 1,188 | 101 | 6 | 2 |

All nine checks timed out on overworld single chunks and terrain vectors. The entities and harness checks reused 897 and 782 cached test results respectively. The scenario suite and harness branches also timed out on UI and world packets. These results do not identify which branch introduced a failure.

Blocks `c9abfa3` passed architecture, Blood check, build, 136 harness tests and six codegen tests. The system killed Blood tests. Lint failed and worldgen discovery found zero tests.

Online `173318e` ended with local edits to `reactor_backlog_tests.blood`. The system killed the Blood test process. This check cannot verify the committed revision.

Worldgen `27eecad` passed architecture, Blood check, build and both Python suites (101 harness and 6 codegen). Lint failed. The system killed the Blood test process under the 3,500 MB limit. A later server check crossed `92df97f` to `f5619d9` with local changes. The system killed the test process under the 5 GiB limit. Server `c006f50` also lost its Blood test process and ended with changes in `server/persist/game_save_tests.blood`. This check cannot verify the committed server revision.

Worldgen `bd585e2` passed Blood check, the server build and both Python suites (101 harness and 2 codegen). Architecture, lint and Blood tests failed. Of 1,105 tests, 1,092 passed. All 13 failures were outside worldgen. UI and world packet tests timed out. The decorated chunk timeout from `5444252` did not recur.

The testsuite check crossed `6b00261` to `0e4925c` and ended with an untracked scenario. The system killed Blood tests. An export of `0e4925c` passed 115 suite tests with one skip.

The online check crossed `a62f130` to `d95f433`. Blood passed 1,183 of 1,194 tests. The run included an old block table, SNBT, component, physics and worldgen failures. Lint failed. The server check crossed `ddcac2c` to `87c607e` with stale generated data and local heightmap changes. The harness check crossed `2f787aa` to `d55bc9d`. Both lost the Blood test process under the 5 GiB limit and failed lint. None verifies a single revision.

The online check at `134ca76` ended with edits to `.gitignore` and three test files. Architecture, Blood check, build and 107 Python tests passed. Blood lint failed and the system killed Blood tests under the 5 GiB limit. This run cannot verify the committed revision.

The `3b74ac8` protocol check ended with local decoder changes. Architecture, generated data, Blood check, build and Python checks passed with one skip. Blood lint failed and the system killed Blood tests under the 5 GiB limit. The run cannot verify the committed revision.

The protocol check crossed `fe68296` to `e84b031` and ended with edits to `golden_tests.blood`. The system killed Blood tests under the 5 GiB limit. This run cannot verify either revision.

The protocol check crossed `0c01d28` to `7ac9aa5`. The system killed the Blood test process. The `15b863e` online check ended with three modified files, including `online_reactor.blood`. It cannot verify the committed revision. Online changed from `7200f81` to `6892344` and server from `367dbac` to `9889fc8` during checks. Both ended with local changes. Entities changed from `83bcb3c` to `1d5a767` during a check. Its result cannot verify either revision.

The online check at `d226175` ended with an unresolved merge in `systems.blood`. The harness check crossed `f4fabf8` to `07593b7`. The entities check crossed `7c4cf27` to `a3d5ee8`. The worldgen check crossed `0179071` to `07f9775`. The harness check crossed `db1c1be` to `d1db0f0`. Server checks crossed `6df83a1` to `003f066` and `003f066` to `3604682`, then `f69a08c` to `3b44200`. None establishes merge readiness. The online check crossed revisions from `9d51dbd` to `e6e5fa9`. The system killed the Blood test process. The next online check crossed `51ee175` to `561b10b` during a merge. Neither run establishes merge readiness.
