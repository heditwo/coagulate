# Commit review

Baseline: `main` at `c4282a6`. **Hold release.** A failed save can lose chunk data. The harness fixes for missing results are on main. The new comparison rules still need proof from vanilla runs. `harness/known-differences.json` has no entries.

## License decision

Coagulate uses GPL-2.0-only (`2172ebe`, `LICENSE` and `README.md`). The user approved the HotSpot translation. Keep the implementation and Git history. No independent rewrite is required. Missing or incorrect notices block the merge. Each derived file must retain the upstream copyright and GPL-2.0 notices and name the exact OpenJDK commit and source path. Verify generator pins, source checksums and both READMEs.

## Open findings

| Area | Evidence and required change |
|---|---|
| Buffered RCON | Online `3023181` calls `process` at `reactor.blood:410` before it drains pending departures. Defer buffered commands under pressure and resume them without another socket write. Test both full channels, a pending leave and shutdown. Keep `online_reactor.blood` with the reactor, tick, tests and main thread handoff. Preserve startup checks. |
| Region names | `28f1c6d` slices `r.mca` with reversed bounds. Unchecked region coordinates can overflow or alias another chunk. Share a checked filename parser across terrain and extra stores. |
| Bad region slots | `28f1c6d` only visits `Region.chunks()`. A bad compression ID leaves the slot out of that list and its sector free for reuse. A neighbor save can erase that sector. Test `Region.faults()` and protect the original bytes in terrain and extra stores. |
| Protected chunks | At `28f1c6d`, `save_if_needed` reports success when `write_chunk` refuses an unreadable chunk. Unloading discards edits. Verify feedback and recovery. Test a record with mismatched coordinates too. |
| Save feedback | `535eb02` corrects the RCON text after the command has already returned success. Online `3f9e605` calls `finish_save_command` for both player and RCON requests. `7833e71` delays result callbacks until the save finishes. Source review confirmed tests for `execute store success` on failure and success, and for retry and reload of an unloaded chunk. Run both tests after merging the server layout. |
| Server: generator settings | `23b9c1f` and `4b365d8` stop new and saved non-flat worlds before generation. Default properties cannot start until the generator is connected. Test restart, both structure flag values and changed properties. |
| Block services | Online `eaa5db7` composes the three services. `GameplayHost.Quiet` is still active. Weather, sign and nearby-player checks in `WorldHooks` return false. |
| Player spawn | `23b9c1f` rejects saved X and Z coordinates at both integer extremes. Online `7200f81` includes this change. Verify vanilla border behavior and search order at radii 8 and 32. |
| Entity and POI saves | `8bd3d6a` calls the unload hook after collecting records. The production hooks still do nothing. Test movement, save, unload, reload and restart. |
| Structure restoration | `3e90ceb` restores saved references. Server `95cbb3e` now restores every raised chunk before processing generation. Test a saved structure across a chunk boundary in both ticket orders. Restore saved starts within eight chunks before the first generation step. |
| RCON barrier | At `02d6433`, a simulated timeout during the join barrier left the step and run successful. A late reply can become the next command output because `Rcon.command` ignores the request ID. Fail the lane and reject stale replies. |
| Off-plan traces | At `938c811`, both lanes recorded a different join from the plan in a synthetic test. Both failed, but `compare_traces` still ran once. Skip trace pairing after a plan failure. The revised `entities-mobs` scenario no longer exercises AI or mob drops. Track that coverage separately. |
| Held rules | `d05d1fe` disables both held rules in normal comparisons. Its proof cannot pass while either stays held. A synthetic zero baseline with evidence for every active rule returned 1 for both held rules. Report held evidence separately. Require zero baseline and evidence for all active rules. Test both outcomes. |
| Harness evidence | `20261227T100846Z/report.json` has 17 failed entries out of 36 and 159 unknown differences. Two entries only capture data. The run predates fixes. Its completed `prove.json` has baseline 159. All 31 listed rules had positive counts. The run omits `unordered_game_rule_values` and `respawn_head_yaw`. The capture is archived. `8d1f5c4` removed the unproved ender pearl pitch exception. Require a new replay with zero baseline differences. The archived `20261227T024801Z/prove.json` has 302 baseline differences. Check the new self-run for `advancement_layout`, `latency_timing`, `tick_stats`, `unsigned_chat_time`, `unordered_gamerule_nodes` and both chat directions. |
| Random source integration | Keep online `eaa5db7` when merging server changes. The test draws a block sound and a server sound from the same level source. |
| Block ticks | `8721155` implements precipitation. Server `2632825` still discards the chosen position in `game_chunks.blood:554`. Verify climate, precipitation and shared random positions through the server tick. `5489bab` scans direct and stale sections for live ticking states. Source review confirmed tests for removal of the last wheat, an inactive direct section and three draws for live wheat. |
| Server interactions | The clean `17a1d28` check failed the honey piston trace at ticks 2–6 and the upward piston trace at ticks 2–8. An isolated native run reproduced the failure. Both machines used trace `b6ad770f91a7`. `pkg/entity/mob_extensions.blood:414–416` uses a static shape for items on moving blocks. `03f6e1b` tests plate contact and piston requests with a helper that ticks entities before block entities. Server `89582c5` now calls `systems_level_tick` before `finish_level_tick`, which ticks block entities. Test the production `World.tick` sequence without extra stages. |
| Give command | Before enabling `/give`, apply the fake and targeted drop flags from gameplay `0557bdf` in `take_gameplay_drops`. Entities `072e3b2` still ignores both flags. Test pickup with a second player. |
| Online generated data | `7d67be4` has 125 suffocating states in its generated table. The local blocks table has 3,052. Regenerate and retest all 2,927 differences. The `9b39d59` check still failed on state 1 (flags 90161 and 254001). |
| Game mode attributes | Online `15b863e` requires `ranges_dirty` until the gameplay tracker is integrated. Then use `bc8179a` without that conditional or the `old` local. Run both the exact packet and decoded observer tests. The stable `0557bdf` run passed the decoded test with each range ID required exactly once. |
| Gameplay packets | `33f3cdb` still uses local failure text for the disconnect reason. Verify the vanilla message and complete inbound packet validation. |
| World generation | Verify strict Blood tests from a clean export of `27eecad`. The split files and upstream notices passed review. |

## Verified changes

- **Harness `d05d1fe`.** All 85 rule tests passed from an export. Both held rules are off by default. The proof exit status remains open.

- **Harness `02d6433`.** All 84 rule tests passed from an export. The 21-cell regression now retains all 21 evidence records, including the final location, both values and the vanilla lane.

- **Worldgen `27eecad`.** Compared all ten derived files against the five upstream sources at the two stated OpenJDK commits. Copyright, GPL-2.0 notices, paths, checksums and both READMEs agree. All nine generated files matched byte for byte after regeneration from an export. The longest generated file has 691 lines. All 22 Python oracle tests passed. Main `b2e32fb` runs them in the full check and CI.

- **Harness `437f0c6`.** All 81 rule tests passed. A runner error or a step that differs from the plan prevents the affected pair from supplying random pitch evidence.

- **Online `3023181`.** Source review confirmed that service updates now use the request backlog. The capacity-one test requires play packet 42, the service update and play packet 43 in that order. Buffered RCON remains open.

- **Harness retention `53b0873`.** All 77 rule tests and six independent simulations passed. Failed runs preserved prior captures. A missing report stopped proof. The script accepted 999 and rejected 1000 and 2⁶⁴ before orchestration.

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

- **Locate oracle, `2c26f4b`.** All six mock tests passed. Independent simulation of reader startup failure confirmed that the process was killed and reaped before temporary directory cleanup. The oracle uses a unique temporary directory after input validation.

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

Worldgen `bd585e2` passed Blood check, the server build and both Python suites (101 harness and 2 codegen). Architecture, lint and Blood tests failed. Of 1,105 tests, 1,092 passed. All 13 failures were outside worldgen. UI and world packet tests timed out. The decorated chunk timeout from `5444252` did not recur.

The protocol check crossed `0c01d28` to `7ac9aa5`. The system killed the Blood test process. The `15b863e` online check ended with three modified files, including `online_reactor.blood`. It cannot verify the committed revision. Online changed from `7200f81` to `6892344` and server from `367dbac` to `9889fc8` during checks. Both ended with local changes. Entities changed from `83bcb3c` to `1d5a767` during a check. Its result cannot verify either revision.

The online check at `d226175` ended with an unresolved merge in `systems.blood`. The harness check crossed `f4fabf8` to `07593b7`. The entities check crossed `7c4cf27` to `a3d5ee8`. The worldgen check crossed `0179071` to `07f9775`. The harness check crossed `db1c1be` to `d1db0f0`. Server checks crossed `6df83a1` to `003f066` and `003f066` to `3604682`, then `f69a08c` to `3b44200`. None establishes merge readiness. The online check crossed revisions from `9d51dbd` to `e6e5fa9`. The system killed the Blood test process. The next online check crossed `51ee175` to `561b10b` during a merge. Neither run establishes merge readiness.
