# Commit review

Baseline: `main` at `0e1cc426`. Apply the integration policy in `eca1721` and board #98. Check the merged result for conflicts, Blood check, production build, architecture, Python tests and regressions. Keep existing failures and parity gaps visible. They do not block unrelated merges. Release still requires parity.

## License decision

Coagulate uses GPL-2.0-only (`2172ebe`, `LICENSE` and `README.md`). The user approved the HotSpot translation. Keep the implementation and Git history. No independent rewrite is required. Missing or incorrect notices block the merge. Each derived file must retain the upstream copyright and GPL-2.0 notices and name the exact OpenJDK commit and source path. Verify generator pins, source checksums and both READMEs.

## Survival priorities (#3028)

- **Ridden vehicle loss (#3399, #3403, #3731, #4612, #5386).** Four native Blood tests on `cff7293c` verified 64 stone in a chest boat before mounting. With a synthetic `EndInContainer` fault, both an online save and logout followed by a save left zero stone under that UUID in the source region. The player file stayed unchanged, no primary retry was queued and a fresh login restored no ride. Both controls restored the same boat UUID and 64 stone. The tests used `MemFs`. Failed dismount saves produced two records in an earlier file model. Check the recovered cargo before concluding that two boats spawn.

- **Vehicle recovery after a failed attachment (#3399, #3951).** On main `5fc318cf`, an unmatched `RootVehicle.Attach` UUID causes the server to discard the loaded vehicle. The next player save omits the original record. Cargo can become loose items if drops are enabled. With drops disabled, the removal code skips them. Check the original bytes, boat UUID and total cargo after restart with each setting. Source review only.

- **Vehicle ownership during a failed save (#3399, #3879).** Main `9a31252b` writes the entity region before the player file. When a player mounts a previously saved boat alone, the region can lose its copy before the player file gains one. Fail the player write and restart before retry. Check both mounting and dismounting. Count one boat UUID and 64 stone across the region and player records. Source review only.

- **Vehicle ownership at shutdown (#3879, #4481).** On main `1e2456cd`, a failed player write can remain queued while shutdown saves the entity region. Shutdown ignores the failed save result and discards the queue. A four-case file model showed no vehicle record after a failed mount save and two records with the same UUID after a failed dismount save. Each control kept one record with 64 stone. Test a single primary rename failure during shutdown in Blood. Check both files and the recovered cargo after restart. On entities `cae91c0f`, `keep_in_chunk` includes a live root. Logout removes the vehicle before file publication, and the helper cannot restore a removed root (#5452, #5460). Source review only.

- **Different cargo under one vehicle UUID (#4481, #4706, #4711, #4740, #4748).** After a failed dismount save or an interrupted mount retry, the two records can disagree. In eight file-model cases, keeping the region copy left zero or 128 stone across player and boat. The four controls that kept the player copy retained 64. Test both load orders with a cargo transfer before the failure. On main `56459200`, spawn preparation loads saved entities before login. If the region boat already holds the UUID, login rejects the player file’s boat. The direct login test has no competing record. Verify the total after a failed player write and normal login on both servers.

- **Player saves after a file error (#1143, #3894, #4310, #4374, #4380).** Online `01e170b4` attempts each file for each player and queues failed writes. The level-only test checks the first player's statistics and the second player's new position after the first primary write fails. Source review only.

- **Hopper access to double chests (#3360, #3625).** Closed by source review on `3c7679e7`. The transfer reads one slot at a time. The regression checks one stone in the hopper and the original loot table and seed 42 in the unopened half.

- **Water and lava buckets (#3353).** On `d660fec7`, player use returns Pass and both dispenser actions return Failure. The block helpers exist. Check pickup through flowing water, placement against stone and the number of buckets after restart.
- **Item cooldowns (#3351).** After one chorus fruit, the client must receive a 20-tick cooldown. A second use during that time must not start consumption. Both fruit and shield cooldowns need a zero-duration packet when they end.

- **Cooldown expiry overflow (#5241, #5258).** On gameplay `fdec7b63`, long instrument durations can exceed the remaining range of the signed tick counter. The conversion limits the duration, but the shared expiry calculation still adds it to the current tick with checked arithmetic. Test the common helper at the signed limit. Source review only. No crash observed.

- **Item durability (#5364, #5368).** On redstone `ccb7f2d2`, the dispenser test checks the scute and remaining brush count. It does not check saved damage. The dispenser and equipment paths add damage in signed 32-bit arithmetic. Anvil repair also multiplies maximum durability before division. The schema accepts values that can overflow these calculations. Source review only. No live crash confirmed.

- **Smithing and furnace advancements (#3171, #3188).** Closed by source review on progress `d5fe69e2`, merged at `b1dc2438`. Smithing passes the three inputs to `award_used_recipes` before consuming them. Furnace collection fires `recipe_crafted` for each awarded recipe after `award_recipes`. The progress worktree had other edits, so I did not run the workspace checks.

- **Menu items on respawn (#3169, #3624, #3684, #5214, #5231).** Eight Blood tests on main `ad53b6b8` confirmed two losses. With `keep_inventory` off, a close packet between death and respawn returned seven cursor emeralds and five crafting diamonds to the dead inventory. Both grids lost all 12 items after respawn, save and reopen on `MemFs`. Five stone and four queued apples survived. All six controls without that packet kept every item across disconnect or respawn with either inventory rule. Two reference source reviews agree on the zero counts for a matching close (#5233, #5236). Live packet timing remains unverified.

- **Close packet with a different menu ID (#5236, #5237, #5283, #5360).** Closed on `13388559`, which includes gameplay `355067ff`. All 12 independent native packet tests passed for active menu 0 or 1, received ID 0, 1 or 100, and living or dead players. Immediately after close, the inventory held seven emeralds and five diamonds, with no extra copies on the cursor or in the grid. The separate check after death, respawn and reopen still expects zero (#5231).
- **Hopper pickup (#3167, #3660, #4809).** On main `245ebeea`, a block hopper can collect loose items. The server applies the remaining stack or removes the empty item entity. Check item components and counts after partial insertion, save and restart.

- **Water entry (#3164, #3174, #3178).** Update batch 0007 matched all 64 client block readings. At step 191, vanilla granted ten boat recipes and the bamboo raft. Coagulate sent none. All 11 have the `enter_block` criterion for water. `cebbd7e7` adds the trigger. The server still needs to process movement segments together on each player tick, including stationary contact. All 16 probes still fail with 66 packet and 29 world differences.

- **Container access (#3162, #3305).** Gameplay `9b31307c` checks both locks before it fills either chest. It still denies an empty-handed spectator access to a locked chest without pending loot. Vanilla lets spectators bypass the lock. A pending loot table must still prevent access.

- **Hopper loot (#3150).** At `480d040f`, a hopper unpacks its own loot before checking power and cooldown. Vanilla checks both before reading the inventory. Preserve the table and seed until the first access.

- **Player dimension on rejoin (#3142, #3461, #5489, #5490, #5507, #5509).** Closed the file restart check by source review of codegen `242faa7c`. Three saves use `.Autosave` and propagate errors. Fresh worlds check separate Nether positions after autosave and disconnect, then the End position after autosave. On `bd11cd31`, the first Nether and End rejoins check the loaded chunk and player ticket after three ticks (#5530, #5536). On `ec4ca623`, the disconnect rejoin also checks the Nether view and excludes the Overworld at chunk (0, -1) (#5562, #5568). The Login dimension and initial cache center packets remain untested. Expected cache centers are (0, 0), (0, -1) and (6, 0). No independent native run.

- **Vehicle menu after removal (#5567, #5608, #5624).** Released the removal hold on gameplay `36abb967` by source review. The server checks the vehicle before dispatch. A missing, removed or distant vehicle marks the menu invalid, so the click cannot change the cached items. Main `ffba9063` lacks this check. On the earlier `ea4c5b16`, four native packet tests failed (#5681). With the cart absent or marked as killed, a withdrawal credited three apples after cargo removal. A deposit left zero of seven emeralds in inventory. Both live controls passed. The tests did not count loose items.

- **Live vehicle inventory after a command (#5667).** On `1993e1bc`, a command can replace a cart slot while a menu is open. A deposit before the next level tick can overwrite that change. The server checks the vehicle but writes the whole cached inventory before it reads the live slots. Check two different slots with and without a tick between operations. Source review only.

- **Vehicle menu with pending loot (#5574).** Gameplay `77cb0763` reached main `ffba9063` (#5608). A survival player can open a chest minecart with a pending loot table. A deposit removes items from the player. The entity rejects the write and the cache reads the empty slots again. This can occur while the cart stays in range. A native packet test on `ea4c5b16` confirmed zero of seven emeralds across the player and live cargo immediately after deposit (#5681). Reopen remains untested. The survival deposit risk remains on `36abb967` (#5624).

- **Eating and drinking (#3137).** At `7aba76fa`, timed use finishes without entity event 9. Vanilla sends it to the user before applying the effects. Check bread, a potion and early release with a second viewer.

- **Disconnect with items (#3124, #3129, #3145, #5231).** On main `ad53b6b8`, both crafting grids passed disconnect, save and reopen on `MemFs`. The player kept five stone. Seven cursor emeralds, five grid diamonds and four apples from a queued drop remained loose. These tests used a fresh world in the same process.

- **Unopened loot chests (#3114, #3116, #3143).** Gameplay `9b31307c` fires the loot criterion and fills the chest before opening the menu. Its host test checks for contents in the menu and the block. Player luck and `THIS_ENTITY` are missing. The draft also writes a missing `Items` field and checks both lids. Verify a named deposit after close, reopen and restart.

- **Pending vault items (#3621, #3623, #3628, #3638, #3702, #4499, #4514).** Closed the restart check on main `707ff35a` by source review. Test `2315d1bf` checks one stack of three diamonds before and after reload and no pending items after three more ticks. Blockentity reports all three restart tests passed with an in-memory file system.

- **Item and entity tests (#3702, #3706).** All seven tests for block entity callbacks, simulation distance and item damage passed on x570. Main changed from `52d91269` to `88375721` during the run. The test files stayed the same, but `entity.blood` and `systems.blood` changed.

- **Saved trial spawner progress (#3698, #4499, #4514, #4640).** Closed the registered player check on main `5dd00f7d` by source review of `60ae19f9`. After reload and ticks the test requires one registered player with the original UUID, active state, three spawned mobs and the next spawn time of 100000.

- **Container drops at shutdown (#3225, #4205, #4283, #4285).** Main `c9c4fd95` includes `cbc2fa37` and processes queued drops in all levels after disconnecting players and before saving. The test counts one chest and 64 stone in memory with the player still present. Check the saved world after shutdown. Source review only.

- **Block entity scenario tick counts (#4918, #4969, #4975, #5270, #5274, #5354, #5693, #5702).** Closed on `2dbb10e0`. All 40 suite tests passed. All 115 authored cases started frozen and ran the declared tick count. The five block entity cases ran 6, 220, 240, 100 and 120 ticks. No live rerun.

- **Brushable block and map evidence (#5690, #5703).** In `e034f879` batch 0003, all eight assigned differences were the order of `item` and `components` in command output. Both servers showed one emerald before and after reload. In batch 0168 all 13 differences were unassigned. No reads were missing. The report does not establish a map item defect. Blockentity `d3e6d75d` puts the item first. The modeled output matched all eight reference strings (#5709, #5724). No new lab run. Protocol `292efeef` also puts the item first when an older file bypasses `load_with_components` (#5729, #5737). Verify the command output after reopening such a file.

- **Random sequence after reset (#5708).** All 11 completed loot cases on `e034f879` had matching probe observations. Each reference file had an empty sequence list. Each candidate file contained the reset key and the same two seed values. The reference marks the file for saving on a draw. Coagulate writes it on every save. Check a reset alone and a later draw from the same or another key. Weather and POI also differed in all 11 cases. Three other loot cases lacked evidence.

- **GameTest item remainder (#5060, #5295, #5350, #5356).** On `548f591f`, a separate supplied stack of two eyes and a held stack of two eyes with a bowl remainder can add a bowl to the inventory or drop it. The count check permits this in 120 of 256 modeled pairs. Check both destinations. Source review only.

- **GameTest bucket use (#5659, #5666).** On gameplay `1993e1bc`, the supplied bucket selects the item class. The held bucket selects the fluid and receives the statistic. If a test supplies a lava bucket while the player holds a water bucket, the reference places lava and credits the lava bucket. The current function selects water. Source review only.

- **Duplicate shutdown helper (#4205, #4411, #4515, #4547).** Closed by source review of server `07c26a1c` in merge preview `a673791f`. One helper drains requests and gameplay drops once per explicit save and shutdown. The tick still flushes block changes.

- **Container drops during an explicit save (#4285, #4297, #4432, #4499, #4514).** Main `707ff35a` drains queued work before explicit saves and shutdown. The in-memory restart test calls the drain directly, saves before the next tick and checks for air, one chest and 64 stone after reload. Check the actual command reply and shutdown paths separately.

- **Block loot before shutdown (#4283, #4285, #4296, #4297, #4398, #4405).** Gameplay `073995e9` drains queued drops after each gameplay packet. The test calls the drain directly. Check an immediate save and shutdown through the packet path. Reopen each snapshot before another tick and count the items. Source review only.

- **Block loot in another dimension (#4296, #4298, #4405).** Gameplay `07fd9e79` records the source dimension for block items and experience. The test uses only the Overworld. Check the same coordinates in two levels after restart.
- **Furnace experience (#3237).** Both removal hooks in the blockentity draft are empty. Breaking a furnace with three uncollected raw gold smelts must give three ingots and three XP. Collecting first must prevent a second payout. On `b1dc2438`, collecting iron uses the gameplay random source for fractional XP. Vanilla uses the level random source.
- **Container contents on removal (#3097, #3101, #3298, #3638).** Source review on `3c7679e7`: the server now queues chest and furnace contents on removal and creates item entities when it processes the queue. The package tests count calls to the test host. Restart verification remains open (#3225).

- **Experience in other levels (#1986, #3583).** Source review on main `a0e00ab5`: death, furnace and grindstone events omit the level. The server creates the orbs in the overworld. The separate block drop queue also sends items and experience to the overworld. Check both levels at the same coordinates after each transfer.

- **Item pickup (#3091, #3524, #3580, #3743, #4355, #4370, #5141, #5162).** Closed #4370 on gameplay `be14cb7c`. The committed test checks the pickup packets. An independent Blood test on `MemFs` used the production touch path and reopened the world twice. After partial pickup, inventory held 64 stone and one remained loose. After the final pickup, inventory held 65 and none remained loose. Only the final pickup gives credit.

- **Chunk save delay (#1616, #1657, #4625, #4868, #4895).** Both clock tests passed on merge preview `95fdef50` with online `9dc4b3ff`. Eager and full saves now use monotonic time for the 10,000 ms deadline. The startup save on server `9f71c0ae` still runs before the first clock update. The cause of the earlier capture differences remains unverified.

- **Autosave during the terrain cooldown (#4811, #3681, #4625, #4864, #4896).** In isolated Blood tests on server `9f71c0ae`, a successful autosave 9,999 ms after a command save left 14 emeralds on withdrawal and zero on deposit. Both autosaves at 10,000 ms and both command saves at 9,999 ms kept seven. The tests called `save_with` directly and reopened the chest in a fresh world on `MemFs`. All six results repeated on `95fdef50` with a fixed wall timestamp and separate monotonic deadlines.
- **Autosave after an eager save (#4811, #4870, #4889, #4994, #4996, #5009).** Six isolated Blood tests on online `c97323b5` confirmed the split on `MemFs`. After an eager write, a successful autosave at 9,999 ms left seven emeralds in both locations on withdrawal and zero in both on deposit. At 10,000 and 10,001 ms, both directions kept seven total. No write failed. The 26.4.1 server clears all previous deadlines before autosave (#5735). Verified the four classes against the server jar and checked the bytecode of `ChunkMap.saveAllChunks(false)`: clear at offset 142, save at 191. On `21edc7b1`, autosave keeps the previous deadline. Keep the hold. Reference restart counts remain unverified.

- **Chunk accessibility after an eager save (#5736).** On light `2eb5c9ce`, a full chunk that leaves the accessible area can keep its old save permission after an eager write. The reference checks accessibility again after that write. Of 90 models, 22 allowed a second write too soon. No native test yet.

- **Allay item loss (#3089).** Closed by source review on animals `c256fba0`. The interaction copies one item with its components and returns it through `EntityUse.give`. The regression checks a diamond pickaxe with damage 17. Restart remains unverified.

- **Environmental damage (#3084).** At `75536ba3`, player ticks do not apply lava, fire or suffocation damage. Check a player leaving lava, burning on land and entering water.
- **Mob damage (#3083, #3224, #3226).** Combat `396f1c31` records rejected attacks during each output drain. The regression checks a rejected husk hit, no Hunger and a separate effect from source zero. This closes #3226 by source review. The merge draft passes unhandled outputs to the entities handler for kill credit, criteria and statistics. Git still reports a conflict in `entity.blood`. Burning zombies can roll ignition before damage is accepted. `PlayerIgnite` lacks an attacker ID and the handler discards it (#3303).

- **Falls and hunger (#3072).** On `dbaf4eff`, accepted movement updates coordinates and the ground flag. It does not apply fall damage or charge exhaustion for sprinting and jumping. Check stone and water landings, sprint jumps and walking.

- **Player bows (#3070).** On `dbaf4eff`, releasing a bow only stops item use. No arrow is fired. Check a short draw at two and three ticks and a full draw at 20 ticks against a mob.

- **Mob spawning (#3059, #3063).** At `d8b3a218`, the natural spawn hooks do nothing. Normal world generation also skips original mobs. The server finishes the chunk and discards its proto before the lighting pass that SPAWN needs. Preserve completed neighbours when adding the missing stage.

- **Melee (#3056).** Entities `52531514` removes the duplicate attack handlers (#3059). On `d8b3a218`, server movement does not supply sprint, fall distance or horizontal motion to the combat state. Jump criticals and sprint knockback cannot trigger. Combat `1b1c325f` copies the PvP rule and difficulty into gameplay. Verify both after integration.

- **Spawn protection (#3038).** On `992cf11b`, a non-operator can mine and use blocks at spawn even when the server lists an operator. Apply the configured radius to mining and block use in the respawn dimension. Check the boundary at 16 and 17 blocks.
- **Drowning (#2981).** The server does not set the eye fluid state. A submerged player recovers air.

## New risks compared with main

- **Another player's failed save (#4481, #4528, #4532, #4551, #4574, #4586, #4601, #4598, #4604, #4634, #4643).** Verified on main `5dd00f7d`. All 11 player data tests passed with no skips. Online `4b497c25` restored region writes before player saves. A failed player write no longer blocks all regions. Online `684f8819` checks both transfer directions after a failed full save. Alice stays queued. Bob and the reopened chest have the exact expected counts. Shutdown still needs a test. Vehicle ownership remains open in #4481.

- **Region write failure after a player save (#4532, #4535, #4551, #4586, #4601, #4598, #4604, #4634, #4643, #4704, #4710, #4786).** Both transfer directions passed on main `5dd00f7d`. A failed region write stops publication of online player files. Online `d2390b32` targets the final rename and checks unchanged region bytes and exact player and chest counts in both directions without repair. Both directions passed the independent Blood run started on main `a132fee9`. Shutdown still flushes queued files first.

- **Region failure followed by player publication (#4535, #4825, #4828, #4851, #4863).** Main `82a95c7e` includes server `7515fe26` despite the hold (#4918, #4919). The orchestrator assigned the repair to server (#4920). Online reproduced the same failure on merge `a9ef5595` with the clock change and kept the regression test unchanged (#4965). The save code and regression test match the tested revision. On `9f71c0ae`, 11 of 12 player data tests passed. The withdrawal failed at line 387. Separate Blood diagnostics confirmed the original region bytes after a failed rename. Before retry, withdrawal left seven emeralds in each location. Deposit left both empty. Both command controls kept seven total. Server submission `443cca15` still includes this change (#4910, #4913). On merge preview `5cfdd139`, the full test run stopped with exit 137. The focused native retry failed the same withdrawal assertion (#4959).

- **Merged player and terrain recheck (#4828, #5605, #5652).** All 12 native `MemFs` tests passed on `ffba9063`. Eight region failures preserved both files through level-only and player saves. Four controls and all explicit full retries kept seven emeralds in the correct location. Both directions passed with and without Nether travel. Timer selection, early autosave and entity rollback remain separate.

- **Forced chunks from functions (#5560, #5656, #5668, #5670, #5686, #5689).** Released the hold on light `cdb42f99`. All 2,304 models preserved the requested set. Closed coverage on `72ee0093` by source review. A real pack adds two chunks on load and removes one on tick. The test checks both tickets before saving and only (2, 2) remains after reopen. A separate test covers removal of an active ticket before a save. No independent Blood rerun.

- **Restored portal tickets (#5699, #5716).** Hold light `a595d9cb`. A saved lifetime of 9223372036854775807 plus world time 1 can stop startup. Decrementing the minimum signed value can also overflow. All 300 positive lifetime models expired one tick early after reload. A ticket with one tick left must survive the first tick at zero and expire on the next. The test checks only the initial reload. Source and model review only.
- **Two portal tickets in one chunk (#5725).** On light `a595d9cb`, expiry removes all tickets with the same owner and coordinates, regardless of level. In 360 models with different levels and lifetimes, the longer timer stayed active but the next save omitted its ticket. These models used nondefault levels. No native run.

- **Saved ticket levels (#5718, #5722).** Light `a595d9cb` accepts negative portal levels before computing the chunk radius. The reference requires a nonnegative integer. For a loaded level 30 forced ticket, the reference refuses removal at level 31 and keeps the chunk forced. Coagulate adds level 31 on startup, reports successful removal and hides the forced chunk until restart. Source review only.
- **Automatic retry after a failed region write (#4828, #5035, #5075, #5076, #5102, #5169, #5170, #5180).** Hold confirmed on server `05c65e02`. Six of ten independent Blood tests failed. Both directions kept seven emeralds before retry and failed the total after `write_all_pending_chunks(3000)`. The new guard delays queued files. It does not save online players with the retry. The other four failures were in separate dimensions (#5069): both withdrawals left zero and both deposits left 14 before retry. All four successful controls kept seven. Server `0670dec0` now retries a full save. The merge preview with online `f0f59621` keeps both original transfer tests. Its retry test calls a full save directly, so it cannot detect an incorrect retry choice in the tick loop (#5320, #5321). On `9f721785`, the normal retry uses a full save. A due autosave can still clear the retry flag first (#5583, #5587).
- **Queued files and shutdown (#4947, #5169, #5170, #5179, #5195, #5203).** Server `ee7ad73d` includes test `773b6e22`. A queued logout file waits after a chunk failure and the next full save writes it. Shutdown releases the queue after one attempt. Verify player and chest counts after that single attempt and reopen. The save and tick code is unchanged from `05c65e02` (#5180). Source review only.

- **Player files before a chunk save (#5212, #5228, #5244).** Twelve Blood tests on server `f7c421a6` checked seven emeralds across the player file and a reopened chest. After logout, `/reload`, or `/reload` following a failed region write, withdrawal left 14 and deposit left zero. The failure tests restored the original region bytes before reopen. All six controls with a subsequent full save retained seven. These tests used `MemFs` without a process exit or reference comparison.
- **Dimension change before a failed save (#5238, #5336, #5378, #5384).** Original hold on server `0670dec0` in 12 native Blood tests. After Alice transferred seven emeralds and traveled to the Nether, a failed Nether rename left zero on withdrawal and 14 on deposit. A failed Overworld rename reversed those totals. All eight controls kept seven. A second full save restored seven in all cases. The tests read the player file and reopened the chest on `MemFs` before and after retry. They did not test the timed retry loop or a process exit. Draft `97959433c479` passed 12 native tests (#5534). All eight rename failures preserved the player and Overworld terrain files byte for byte. All four controls and all full retries kept seven emeralds in the expected locations. Released this hold on `9f721785` (#5566). The four save files match the tested draft. Entity rollback and autosave before retry remain open.

- **Map save failure (#5388, #5393, #5407).** Hold confirmed on protocol `5755eff5` in six native Blood tests on `MemFs`. A failed map write removed the live map. After a successful retry and reopen, a new map was missing and an edited map retained pixel 9 instead of 17. Both controls kept 17. A new map saved before its first scan also had no file. After an index write failure and restart, the next allocation reused ID 0 and replaced the existing pixel 17 with 29. Protocol `e6983324` marks new and crafted maps dirty. The failed write and index collision remain open on `a23339d5`. Main `b6d2ac9c` includes the original writer and clean new maps (#5416, #5429).

- **Saved banner order (#5548).** Protocol `315f892f` rebuilds the table from the remaining keys. The reference retains the larger table after removal. In 87 Temurin 25 models, removing one banner after 13, 25 or 49 additions changed the saved list order on rebuild. All markers survived. All 87 frame removal models also differed. All 87 frame reinsert controls matched (#5551). No new hold. Protocol `c3aabb8b` fixes the original cases (#5645). Tree deletion still rebuilds the bin and needs separate checks.

- **Map marker memory (#5640).** In the protocol draft, removing a marker unlinks its node. The key and node stay in their vectors. Each new marker appends another pair. Repeatedly toggling one banner can retain an unlimited number of entries. Check storage after repeated removals and insertions. Source review only.

- **Locked map banner order (#5644).** The draft allocates too large a table when it copies a map with 3, 6, 12, 24, 48, 96 or 192 banners. Those seven sizes differed in 257 Temurin 25 cases. The test adds a thirteenth banner before checking the copy. Both tables then have the same capacity. Check the copy before insertion.

- **Map marker fixes and tree order (#5648, #5651, #5657, #5665, #5669).** Protocol `43474f20` reuses free slots and rounds the copy size up. Closed #5640 and #5644. The old tree rebuild changed the order in 761 of 960 models. Closed #5648 on `a612fcaf` after source review and independent Temurin 25 checks. All ten test vectors matched the order of the 14 remaining keys. No independent Blood rerun.

- **Map holders (#5550, #5551, #5645, #5671, #5675).** Protocol `64600d4b` routes frame updates and removal. Closed the offhand finding on `260dd5da`. All 774 single-slot scan models matched. The test checks the holder, terrain color and first patch. No independent Blood run.

- **Map decoration order (#5675, #5678, #5679).** Closed on protocol `2067adb2`. The main inventory now ticks before equipment. All 1,806 ordered pairs of distinct slots matched the reference order. The test checks that an unselected main slot sets the marker before the offhand copy. Source and model review only.

- **Item frame map limit (#5619, #5643, #5645).** Closed by source review of protocol `c3aabb8b`. The server checks the tracked count before interaction. An empty frame refuses a map above 256. The test injects the list of over-limit map IDs directly.

- **Saved map arithmetic (#5337, #5349, #5420, #5423, #5453).** Closed on protocol `a23339d5`. Six independent native Blood tests passed. The ID wrapped at the signed maximum and advanced again. All 50 center checks passed at five scales, including 15 wrapped results. All 150 scans advanced the holder step and left distant maps clean. These tests did not compare pixels or check file recovery.

- **Saved map dimension (#5338, #5420, #5423).** Closed by source review on protocol `a23339d5`. The reader uses the parsed namespace and path. The new test covers `overworld`, `:overworld`, a custom namespace and an invalid name.

- **Retry state during save-off (#5317, #5534).** On server `0670dec0`, a level-data-only save cancels the full retry. On draft `97959433c479`, all eight native fault cases retained the retry flag and unchanged files through `.LevelDataOnly` and `save_players`. The production timer remains untested. Closed the level-only case on `9f721785` (#5566).

- **Autosave before a pending full retry (#5494, #5541).** Hold confirmed on server draft `97959433c479`. Four of 16 native tests failed. After a terrain rename failed and Alice reversed a transfer, autosave at 50 or 9,999 ms cleared the retry flag and saved her current inventory. The reopened chest count was wrong in both directions. All eight full saves and all four autosaves at 10,000 or 10,001 ms passed. These tests called `save_with` directly. Four native diagnostics at 50 and 9,999 ms confirmed the split (#5596, #5608). After Alice returned the emeralds, both locations were empty. After she took them back, both held seven. A later full save from the running world restored seven in each case. The four save files match `9f721785` (#5587). The four cases passed in two smaller runs after the initial run ended with exit 137. Main `ffba9063` retains the same save and retry logic.
- **Retry test integration (#5270, #5275, #5320, #5321).** Online `f0f59621` removed the only test that requested a chunk-only retry. On `9f721785`, `region_fault_retry` calls `w.save(3000)` directly at line 406 (#5587). Check the production retry decision and reopen both files before and after retry.
- **Failure in another dimension (#4828, #5069, #5099, #5115).** Eight isolated Blood tests confirmed the hold on server `97f22610`, including `53ed584d`. When only a Nether or End region rename failed, the Overworld chest reached disk and the player file stayed unchanged. Before retry, withdrawal left both locations empty and deposit left seven emeralds in each. All four successful controls kept seven total. On `0670dec0`, both directions kept seven when the player stayed in the Overworld and the Nether write failed (#5378, #5384). The End fault was not rerun. Released the terrain hold on `9f721785` after the all-level batch review (#5587).
- **Non-finite saved motion (#5110, #5154, #5157, #5252, #5256, #5289, #5303, #5310).** Closed for player login on online `a0e7ad32`. All 1,728 modeled vectors matched the reference setter. After clamping magnitudes above 10, 397 vectors still contained NaN and left the initial motion at zero. The other 1,331 used the clamped values. All six independent native tests passed on `f0f59621` (#5370). For each axis, NaN left all three axes at zero on login. Positive infinity reset only the affected axis. After one tick, the tested axis was not NaN.

- **Non-player motion (#5257).** On entities `d680d6f5`, loading an entity still assigns the clamped vector directly. If any component remains NaN, the reference keeps the previous motion. Test a fresh entity and one with nonzero motion.

- **Movement under low ceilings (#5475, #5558, #5561, #5634, #5635, #5680, #5683).** Online `32918ad1` handles Shift on foot after client load. Closed pose retention on `578061f1`. The player tick keeps the previous height if the swimming pose cannot fit. Movement checks use that height. All 768 awake, on-foot models matched, including 96 blocked cases. The slab test checks the stored height only. No independent native or live run.

- **Movement across one collision shape (#5500, #5558, #5561).** Closed by source review of online `002175be`. The old box and target box are tested against the whole shape. All 64 overlap models matched. Tests cover stairs, a separate obstacle and the target of a 600-block move. The path scan still stops at 512 blocks. No live or independent native run.

- **Fluid currents (#5229, #5491, #5498).** On entities `8e9cce34`, `is_player` always returns false. The helper normalizes water flow where the reference averages it for players. In 240 of 264 models the impulses differed. Two contributions totaling (1, 0, 0) gave 0.014 instead of 0.007 from rest. Lava also uses the slow rate in dimensions with fast lava. Online is waiting for the entity changes (#5501). In the fast lava model, an initial X velocity of -0.0035 cancels the raw impulse. The minimum impulse then gives about +0.001 before drag (#5503). No native run.

- **Fire and freezing (#5463, #5465, #5519, #5522).** Closed the entity regression check by source review of monsters `fffa2283`. The test checks that ignition clears frozen ticks both when fire starts and when 300 fire ticks remain after a request for 100. The latter condition affected 72 of 195 modeled cases. No independent native rerun. The player helper still has no frozen tick state.

- **Frost Walker in another dimension (#5525, #5528, #5529).** On combat `11091c4e`, the first player drains the effects of all players. The disk uses the wearer's coordinates in the first player's dimension. In 204 of 426 modeled cases with one to four players, those dimensions differed. The obstruction check also misses boats and includes spectators. Test both join orders and check the water in both worlds. Native tests are pending.

- **Soul Speed boot wear (#5525, #5532).** On combat `11091c4e`, the equipment update copies the stack before applying enchantments. If an effect damages or breaks the boots, the cache and packet still use the earlier copy. Check the inventory, cache and packet after a successful wear roll, including the last point of durability. Source review only.

- **Renewed tickets during queued unload (#5273, #5290, #5304, #5315, #5331, #5333).** Closed by source review of light `be269751`. The deferred test checks the scheduled tick, item UUID and empty unload queue. The portal test checks FULL before the call returns. Light `e017e5cb` also closes the repeated initialization finding (#5345, #5346). All 121 modeled status pairs ran only the light steps between the retained and target statuses. The portal test does not count light calls.

- **Chunk save and unload (#5474, #5480, #5493).** On light `95f53be8`, 336 independent models preserved the palette order and packed values of all 4,096 entries. The direct path is unchanged. The previous code already skipped generation and structure changes for FULL chunks. Source and model checks only. Light measured 622 µs per unload across 2,209 chunks on x570, down from 742 µs (16.2% less time). This replaces the 45 µs estimate. I did not repeat the benchmark.
- **Saved post-processing coordinates (#5101, #5208, #5211, #5215).** Closed by source review of light `b9825e9b`. Both axes use wrapping arithmetic. The boundary and property tests check the saved lists. An independent model recovered all 4,096 valid offsets at 64 pairs of chunk coordinates, including both signed extremes and wrap boundaries. No independent native run.
- **Saved noise biomes (#5362, #5382, #5691).** Server draft `c34eb5d385be` writes the section palettes. All 1,024 packing models preserved 64 indices each. The reader still omits the section data. A later write can use plains or regenerate values from the seed. Check a palette that differs from the seed immediately after load and after another save. Source and model review only.

- **Arithmetic limits in core helpers (#5225, #5227, #5288, #5296).** Closed by source review of `bfcff0e4`. The four helpers use wrapping arithmetic. The random range helpers reject all 16 nonpositive widths in the 45 modeled boundary pairs.

- **Bit storage length (#5288, #5296, #5342, #5344).** Closed on `cbbcc19d`. All 320 modeled cases matched exact ceiling division, including the 96 previous overflows. The helper rejects invalid widths before division.

- **Warden warning state (#5281, #5282, #5316, #5397, #5400).** Closed the arithmetic finding on monsters `6a624843` by source review and 175 modeled cases. In ten cases a warning at the signed maximum wrapped and then clamped to zero. Player persistence remains open. Server `0670dec0` reads only elapsed ticks and writes zero for the warning level and cooldown. The save model changed 42 of 45 combinations. Check player files across a restart.

- **Chest transfers at shutdown (#4481, #4828, #4947).** On `89b54db9`, shutdown removes players and writes their queued files before the world save. A failure on either side can leave zero or 14 emeralds from a transfer of seven. The online player test does not cover this order. In 18 local file models, all 12 single failures split the transfer. All six controls kept the correct total. Test shutdown and reopen after each write failure. Server `53ed584d` now skips queued files on any chunk failure. An unrelated dimension can fail after the chest was saved. Shutdown still releases the queue (#5069, #5099).

- **First join measurement (#4280, #4910, #4916, #5098).** Server `97f22610` requires 625 full chunks and no pending work. Only that combination passed in a model of 1,252 cases. The test still prints “view done” before checking the result. No live generation run.
- **Region fault test (#4589, #4590, #4769).** Online `d2390b32` injects a rename failure and reopens the region without repair. It checks the original bytes and both inventory counts. It still accepts any save error. Verify the target error and both final counts after a successful retry. Source review only.
- **Template cache after a failed write (#4812, #5148, #5150, #5161, #5165).** Closed by source review of protocol `9c87d239`. Both readers and the writer use the last queued version. All 48 file-model checks gave the same answer before and after retry. The committed test covers pending writes across resets. No independent Blood fault injection.
- **Template lookup order (#4813, #5142, #5145, #5148, #5150, #5151, #5152).** Closed the damaged-file fallback and test assertion by source review of protocol `214259d5`. Protocol `9c87d239` checks the placed emerald block in both lookup orders (#5161, #5165). Protocol reports 13 of 14 tests passed. A file added externally after preload still fails.

- **Player item after projectile reload (#3902, #4349, #4352, #4448, #4450, #4872).** Released the hold on combat `9c4e3ba0`. An isolated Blood test on `7a51d0e3` reopened a region on `MemFs` with the owner offline. At the 1,200-tick deadline, the loyalty 3 case retained one entity with the original marked item. The unenchanted control left an empty chunk. A server restart and inventory count remain untested.

- **Trial spawner data loss (#2987).** Source review clears the overwrite hold at `2e0b1719`. The new tick test checks both references and cooldown 500. Selected pack entries still use default behavior. Verify registry overrides, absent IDs and restart.



- **Default data (#2502, #2650, #2656, #2680, #2683).** Verified both extractor pins and all 48 frozen and three one-tick texts at `022286ad`. No frozen paths vary. Only the one-tick vault deadline varies. Codegen `bb05e37b` rejects missing captures except piston. Four assembly tests and 156 independent controls passed (#2767). Both capture sets match by type after excluding only the numeric value of the one-tick vault deadline (#2774, #2778). At `ce8f9ece`, 48 frozen comparisons are mandatory and only piston may be absent. All three one-tick tests are present. Unit tests check the vault deadline at 1,000 and the signed maximum. At `7964ecd8`, the production test requires the tick time plus 20 as a Long. The trial spawner test requires a successful placement and a saved `spawn_data.entity` compound that matches the capture (#2827, #2950, #2955, #2963, #3001, #3002).

- **Conduit target (#2022, #2490).** The hunting stubs retain the target. Verify the UUID and the next short ambient sound when the entity host is connected.





- **Tracking after teleport (#1751, #1763).** In `client-blocks-5e50974/gravity`, vanilla removes gravel and adds sand at step 37. Coagulate keeps sending gravel and never adds sand. Both saves contain both falling blocks at age 19. At `e79f3f12`, only vehicle movement calls `entity_player_moved`. Wire ordinary movement and teleport, including moves within a chunk (#1818, #1822).

- **Block entity decoders (#1662, #4023).** Closed the coverage request by source review on blockentity `94fe727e`. Trial spawner, vibration and vault tests use random inputs and check stability after decoding and saving. Blockentity reports 400 passing trial spawner seeds. Stability after the first save does not prove that all original fields survive.


- **Vehicle checks (#1467).** All four tests passed in an export of `b5286f0`. Six independent controls rejected duplicate boat and raft UUIDs at passenger depths 1, 2 and 8.
- **Saddle packets (#1585).** Both vanilla lanes in `20261228T034724.367477Z` sent the two movement updates at steps 20 and 32. In `20261228T035459.261215Z`, vanilla repeated 20 and 32. Coagulate sent them at 19 and 29. Keep the difference strict. Both candidate runs also sent `840100` instead of `840101` for each step. Server `ae4f10c` broadcasts before decrement (#1125). Verify after integration.
- **Saddle queries (#1495, #1497).** Main and commands `9bfd81a` omit all nonplayer slots. In `20261228T034024.973648Z`, only vanilla found the equipped saddle at steps 23, 27 and 31. Both vanilla lanes in `20261228T034724.367477Z` found slot 106 on all four ticks. Both found the saddle only on ticks 1–3 (#1510).

- **Team kill scores (#1440, #1455).** Source review at `cc17087` confirms that each score receives its own holder’s display. The regression checks both stale displays and both increments. Air is fixed at 300. Main `51455d09` routes statistic and criterion scores. Team kills, reward functions and failed packet encoding remain open (#222).

- **Flat chunk status after release (#1839).** In `20261228T061817.305100Z`, the candidate saves 70 extra structure starts and advances 108 chunks beyond the vanilla status. All 36 full chunk positions agree. In both `e650da09` cases, the candidate saves 94 extra starts before restart. It advances 204 starts both before and after restart. Both vanilla lanes agree at every position (#2443, #2459). In three vanilla saves, all 493 non-full chunks inside the original 23 × 23 area keep `LastUpdate:2`. All 108 advanced chunks are in that area. The 70 extra chunks are exactly 12 chunks from the origin by Chebyshev distance (#1901).

- **Respawn anchors (#1351, #1692, #2354, #2355).** Blocks `7e248397` checks zero then one charge. Gameplay checks main-hand `Pass` and offhand fuel use. Main `0fd9de7d` tests the explosion with a supplied water flag. Blocks `f4842c65` checks six water cases through a test host (#2394, #2397). Verify removal and one explosion through the production host.
- **Torch removal (#1352, #1367, #1408).** Source review at `9d76e36` confirms the test checks the source torch, the expected air block and both light layers in the edited chunk. It includes a glass control. At `78ea64d`, both fixture loads reject unknown palette names and report region and chunk read errors (#1448, source review).

- **Raid files (#1298, #3311, #3851, #4695, #5002, #5010, #5087).** Server `1f39a11e` fixes the unconditional reset. Three isolated Blood tests on `9eb91e7c` loaded, saved and reopened two Nether raids. Both valid records survived. When the second center had two or four coordinates, only the first raid survived. Reference recovery remains unverified. The overworld border still has two readers and two writers.

- **Level data after a raid write failure (#5376, #5404).** Confirmed on `cff7293c` in four native Blood tests. One failed Overworld raid write left all three raid counters and both other borders stale on reopen. An End failure left the End and Nether counters and borders stale. A Nether failure affected only the Nether. The control and each second save restored all six values. The tests used `MemFs`. On `9f721785`, a failed map write also skips random sequences and all level data. A scoreboard failure skips command state and maps too (#5607). Source review only for these cases.

- **Save hangs with 65 raids (#1298, #4927, #5002, #5037, #5221, #5224).** Closed by source review of entities `0ef7cfa1`. The table grows before it fills. All 715 independent models with up to 3,073 records returned each index once, even when all hashes matched. The package test includes 65 and 130 raids. Server `adb7c8c3` adds a Nether file test with two fresh worlds and a full save between loads (#5636, #5637). It checks 65 records and next ID 66. It does not compare individual IDs or centers. Source review only. On `d680d6f5`, 447 additional models preserved every index.

- **Passenger loss during a frozen transfer (#3710, #3717, #3725, #3835, #3867).** Codegen `d4cf4349` passes the current tick state to both portal checks. Source review closes the stale freeze flag finding. See #3946 for restart coverage.

- **Passenger loss outside simulation distance (#3744, #3763, #3817, #3818, #3835, #3867).** Released the hold for codegen `f46375d1` by source review. The destination must load the full saved record count before source removal. The active test forces the chunk and checks both UUIDs and their link. See #3946 for restart coverage.

- **Passenger restart tests (#3878, #3905, #3911, #3946, #3996).** Closed #3905 by source review on codegen `5b0cdf5b`. Revision `30f6a356` propagates read errors and counts both saved UUIDs in all three levels, including nested passengers. All three cases check both links after reload. The frozen case starts with an active scan. Codegen reports 18 passing tests on x570 at `1433387d`, including all three revised restart cases. The test file matches `30f6a356`.

- **Random sequence files (#3994, #3997, #4234).** Closed by source review at `96368fe0`. The loader rejects a second spelling of the same key before installing the map. Tests cover both orders, a single short name, the salt, flags and sequence states after restart.

- **End fight file recovery (#3710, #3711, #4785).** On main `c44d342a`, both startup paths initialize 20 gateways before reading the saved fight. Invalid NBT stops startup. An invalid `respawn_stage` in readable NBT leaves the default fight active. The next save can replace the original without a backup. The valid load test checks gateways [4, 17, 9]. Codegen `8b456499` closes the test gap for invalid stages (#5344). The test checks the log, the default state and a fresh load after replacement. It does not cover invalid binary NBT.

- **Imported world metadata (#3646).** On `3c7679e7`, the first save replaces the clock and ticket files. Additional clock keys and tickets other than `minecraft:forced` are omitted. Source review only. I did not verify whether default worlds contain these additional records.

- **World clock increments (#5646, #5660).** Codegen `2be2ebeb` restores both clock states. The reference limits each whole tick increment to a signed 32-bit integer. Both server clocks convert directly to 64 bits. With a rate of 2147483648 and an initial count of zero, the server adds one extra tick. In 240 models, 30 results differed. Source and model review only.

- **Sign updates (#3076, #3131, #3640).** Closed the missing editor assignment by source review on main `3c7679e7`. Placement now records the editor before sending the request. The update checks the editor and wax status before changing the selected side. Protocol reports that both sides and a rejected update passed the lab comparison. I did not repeat the lab run.
- **Structure file messages (#3748, #3753, #3766, #3768).** Source review of protocol `87b61f73`: the new test sends a named save request and checks exactly one failure message with the argument `test:shape`. Protocol reports both tests passed. The test uses `blocks.Host.Quiet`. The production host still returns failure for every save and finds no template on load.

- **Test instance save requests (#2773, #4136, #4138, #4148, #4150, #4885, #4888).** Closed #4138 on protocol `1986392c` and the storage gap on `45f20700`, merged by `3916cea0`. The packet handler captures the template and queues compressed NBT in the generated folder. The host test checks the file count and template size after Save and Export. A separate test on `MemFs` clears the cached template and reads the file back. Source review only. A live restart was not tested.

- **Sign permissions (#781, #1199, #1228, #1233, #3640, #3663).** Source review on `7fa09052`: without `allow_op_features`, the block queues only the disabled warning. The block tests check the complete action list. With permission, the server handles commands and dialogs. The gameplay test checks for the warning but does not check that the command had no effect. Custom actions are still discarded. All 21 sign tests passed on x570. Main changed from `7fa09052` to `52d91269` during the run. The sign files were unchanged.

- **Concurrent world writes (#3432, #3852, #3920, #3982, #3993).** Server `4e6e50b8` holds the lock from before metadata reads through the final save and thread join. Ordinary saves preserve the inode. Linux tests showed that open file description locks and POSIX record locks block each other until close. After simulated external deletion and recreation of the file, a second process acquired the new inode while the first descriptor remained open. Server reports a passing in-memory lock test. A two-server test across a real save remains open.
- **Unreadable inventory entries (#3603, #4754, #5377).** Confirmed on `cff7293c` in 12 native Blood tests on `MemFs`. With an unknown component, seven emeralds disappeared from the primary on the first save. The first backup kept the original bytes. After the second save, both files and a fresh login had zero emeralds. No `.damaged` copy existed. This affected inventory, ender chest and offhand, with and without a prior backup. All six valid controls kept seven. Adjacent helmets survived in both files. Reference behavior remains unverified. Container edits need a separate check.

- **Dropper overwrites unreadable items (#4074, #4827, #4837, #4858, #4865, #4907, #4917, #4919, #4938, #4941).** Main `89b54db9` includes the fix `bb65eb52` and powered dropper test `08fcbe09`. Redstone `363037b5` also checks the outer tag type on bookshelves, shelves, jukeboxes and decorated pots. This change awaits integration. Redstone `b232b0b8` also rejects non-compound entries on chiseled bookshelves (#5109).

- **Three-slot shelf (#4941, #5181, #5202, #5276, #5327).** All eight independent Blood tests passed on redstone `13388559`. Hoppers and powered droppers kept their apples and left the shelf item data unchanged for a non-compound entry, seven diamonds in slot 3 or unreadable damage in slot 2. Both valid controls accepted the apple and retained the diamond entry. Direct use remains open: on `18e6e48e`, clicking the middle slot with an empty hand or an apple erased an unreadable stack in slot 2. No restart test yet.

- **Refused bookshelf insertion (#5398, #5401, #5409, #5417, #5446, #5549, #5555).** Released the direct-use hold on blocks `f76d6faa` in `cd9081e0`. The five repaired files match the draft that passed eight native packet tests. Valid insertion queues one statistic. Refusal keeps the held item and saved data. The earlier code on main lost books, apples or out-of-range entries. The repair has not reached main.

- **Bookshelf automation (#5412, #5428, #5518, #5582, #5585).** Closed the repeated integer slot case by source review of blocks `2ddd7dbd`. The 20-tick test checks both shelves, both hoppers and the powered dropper.

- **Floating-point bookshelf slots (#5565, #5585, #5616, #5655).** Closed the reader mismatch by source review on blocks `eea1115e`. In 36 models of `e680c9e1`, ten pulls selected the wrong slot and two inserts selected an occupied slot. Commit `aa033b9a` uses the setter’s slot reader. Test `efdb4e05` on `8075d2ff` now checks both hopper totals, the empty shelf and both pushed items with the corrected reader (#5677). Source review only. The native failing control remains unverified.

- **Bookshelf comparator (#5449).** On main `2d7d01f4`, the comparator adds one to the saved `last_interacted_slot` with checked arithmetic. The reference wraps 2147483647 to -2147483648. Test the maximum and normal slots through `analog_output`. Source review only.

- **Hopper extraction from imported bookshelves (#5047, #5104, #5109).** Closed the reported paths by source review of redstone `b232b0b8`. A model transferred the whole stack once in 72 valid cases and left 24 invalid entries untouched. The new test checks the destination after one tick. It does not check that the valid source emptied or repeat the pull. No independent restart run.

- **Two dispensers equip the same slot (#5053, #5065, #5081, #5088, #5094, #5100, #5159, #5167, #5176).** Released the hold on redstone `18e6e48e`. All four independent Blood tests passed. In both firing orders, the stand wore the first chestplate and exactly one copy of the other dropped. Both dispensers emptied. A helmet and chestplate equipped together in either order.

- **Animal chest persistence (#5193, #5207).** All 16 Blood tests passed on redstone `1a9d648a`. Two dispensers fired in both orders at a donkey, mule, llama or trader llama. An animal without a chest took one and the other dropped. With a chest already attached, both dropped and slot 14 kept seven diamonds. All counts held after reopening on `MemFs`.

- **Mob equipment upgrades (#5197, #5251).** Eight Blood tests passed on monsters `1671e414`. Zombies equipped one helmet or the full sword stack. Extra helmets stayed loose. The old item dropped once at chance 2 and never at 0. All stack tags, the persistence flag and the new drop chance survived entity NBT save and load. No region restart test.

- **Player body and saddle slots (#5053, #5067, #5159, #5163, #5263, #5284, #5352).** All five independent Blood tests passed on redstone `13388559`. Both item orders for slots 105 and 106 and a second use of the same dispenser kept the first stack equipped. After inventory reload, its components matched and the second item was in the main inventory exactly once. The initial check for a loose item missed immediate pickup. No process restart tested.

- **Dispenser transfers to sulfur cubes (#5340, #5343).** On redstone `0bcacc66`, all 1,296 models kept the item counts across two cubes and four offers. The models assume that both cubes stay eligible and that the server reads and applies each request in order. No native test of simultaneous transfers or restart in this review.

- **Sulfur cube target selection (#5502, #5511, #5556, #5557).** Closed the adult test gap by source review of monsters `64ef79b9`. The adult selects the player five blocks away with dirt in the off hand. The empty-handed player two blocks away is first in the list. The test checks the selected player ID. No independent native rerun.

- **Rejected bundle transfer (#5039, #5052, #5126, #5183).** Eight Blood tests on gameplay `86a67c5f` confirmed the counts after decoding, clicking and decoding again. Three rejected clicks on over-capacity bundles lost some or all pearls. The valid bundle and all four accepted transfers kept all items. Gameplay reports the same order by reference source review. No paired restart test.

- **Item components after use (#5107, #5124, #5133, #5134). Closed.** On gameplay `5ce5a26a`, the hand lost custom data on bottles with counts one and three. On `86a67c5f`, all four isolated Blood checks matched the full template after making mud, including two unmarked controls. Four more tests preserved marked stacks in the only free inventory slot or the drop queue. No entity-region restart was tested.

- **Bee loss after a tag change (#5192, #5201, #5220).** Four native Blood tests on `86f38c52` confirmed one loss during natural release. After reload excluded bees from `beehive_inhabitors`, an open hive lost its occupant without creating a live bee. The total stayed zero after save and reopen on `MemFs`. Both blocked exits kept the occupant. An open hive with bees allowed produced one live bee. No reference comparison.

- **Bee and item entity IDs (#5573, #5631).** On `ffba9063`, the end of the block entity tick restores the old counter after the hive reserves an ID. The next entity can take the same ID. The slot then points to the second entity. The save can omit the first entity. In 144 counter models, 128 collisions happened with a drop and 16 on the next allocation. Check both UUIDs after a restart. Source and model review only.

- **Invisible block changes (#5294, #5701, #5726).** Redstone `72b3934e` queues full chunks for saving before it filters client updates. All 4,096 models with four changes at two positions matched the expected visible set. The server calls the empty block change hook twice for visible changes. Source and model review only.

- **Level random state after block entity ticks (#5632).** The same handoff copies the entity random state over later level draws. Check the next draw after a hive chooses a flower or a block drops an item. Source review only.

- **Pack variant names in loot checks (#5234, #5235, #5242, #5402, #5410).** Closed the entity checks by source review of `32ce68d1`. Loot and save use the same registry helper. The tests compare wolf names before and after load and check a chicken component. All 5,038 modeled lookups retained the name after registry reordering. On animals `ccdf63b4`, startup populates the entity registries. Configuration still sends the built-in registry in both modes. A new first entry shifts the wolf IDs sent to the client (#5481). Check the name on the client and after restart. In the model, wolf ID 3 means `example:meadow` on the server and `minecraft:pale` on the client. Across 12 registries and three insertions per registry, 78 IDs changed names and 36 exceeded the client list (#5483).

- **Vehicle inventory imports (#3707, #3708, #4075, #4077).** Redstone `14aa3505` blocks insertion and extraction when the tool damage in slot 5 cannot be decoded. Source review only. The test compares two command replies. If the cart is missing, both can report the same error. Require the initial inventory to contain the apples and the tool with damage `"abc"`. Check both slots after save and reload.

- **Saved chunk entity loss (#3605, #3607, #3613, #3677, #3824, #3839, #3842, #3877, #3880, #4452, #5116, #5121).** Closed on main. Worldgen reports that `9b38e65f` restored all eight wolves after each restart. Test `a636ee5a` checks saved SPAWN then FULL status and compares the original wolf UUIDs on both reloads. On `21d77674`, each feature region records all nine chunks. A model recovered all 506,415 coordinate keys in 25,088 cases. No independent generation run.

- **End crystal identity before FULL (#5259, #5278, #5298, #5598, #5600).** Worldgen `b61e5a67` saves the UUID and `Invulnerable`. All 65,536 UUID mask cases passed. The restart test checks one live UUID after each of two loads. Regeneration can produce the same UUID from the seed and spike coordinates. Use a distinct test UUID to verify recovery. Both tests use the first spike. No confirmed live loss or hold. Codegen `e9a6895c` removed duplicate respawn creation (#5344).

- **Difficulty lock after restart (#3831, #3846, #3869, #3870).** Protocol `afcfccaa` restores saved difficulty, lock, hardcore and game mode. The in-memory restart test checks conflicting settings, the join packet and a second save. Protocol reports 44 passing tests. This closes the coverage gap. Reference precedence remains unverified.

- **Saved spectator position (#3897, #3900, #3914).** Protocol `6c5b779a` clears the camera on a command teleport. The regression checks the destination after a tick and reads the coordinates back after logout. Source review closes the position finding. The test does not check rotation.

- **Respawn state (#3930, #3992).** Both merge orders of protocol `451fa5a4` and online `d157694b` produced tree `eba94e98`. The respawn path clears the camera, marks the player as loading and resets the timer to 60 ticks. Separate tests check the camera and timer. Protocol reports four passing spectator tests. The combined tree was not run.

- **Access changes after restart (#3634, #3790, #3795, #3799, #3827).** Closed by source review on online `23a3c877`. Failed operator and ban writes stay pending. After the operator file becomes readable, the tick loop publishes the merged login policy. The test checks both operators on disk and the allowed and bypass lists in the reply.

- **Whitelist recovery (#3630, #3789, #3794).** Source review closes the retry gap on online `c9503e00`. The pending flag survives the failed read. The test checks three entries on disk and in the login policy after recovery without another edit.
- **Whitelist save order (#3801, #3828).** Closed by source review on online `23a3c877`. Command completion now merges pending whitelist changes before the general save. The test sets both requests together and checks three entries on disk and no remaining whitelist copy in the file queue.

- **Access file integration (#3826, #3836, #3866).** Main `5a7632ef` includes the operator policy and whitelist save order fixes in `0e373f1a`. The access tests and tick code match the reviewed branch.

- **Access file UUIDs (#4922, #4926, #4973, #4981).** Closed on codegen `f0acc513`. An independent check of all 65,536 UTF-16 units found 394 accepted hexadecimal digits and no mismatches. The new ban test saves and reads the canonical ID. Codegen reports four passing tests. Codegen `6575110e` checks the 108-byte limit before conversion (#5025). All 48,070 character width combinations within 36 UTF-16 units fit the limit.

- **Access and settings tests (#3866).** All 12 tests passed. Main moved from `5a7632ef` to `641a11cc` during the run. Both test files and the tick code were unchanged. The configuration file changed. This run did not include the restart test from `afcfccaa`.

- **Client addresses in logs (#3873, #3874, #3929, #3930, #3932, #4055).** Source review closes the player join test gap at `5ad47c57`. The test sends a real address through the reactor and checks the full log with both settings. RCON still logs client addresses regardless of `log-ips`.

- **Configuration timeout logs (#3948, #4055).** Closed by source review on main `1ffb2582`. Both timeout paths record the reason sent to the client. Tests check the deadline, the log and a timely keepalive reply.

- **Rate-limit integration (#3941, #3972, #3988, #3991).** Closed #3972. Protocol `f5ca908c` matches main `ede0fd49` on all six files. Both merge orders with online `d157694b` produced tree `05f27bf2` without conflicts. The result keeps the online rate limit and reactor test. Protocol reports two passing tests on its branch. The combined tree was not run.
- **Rate-limit disconnects (#3952, #3954, #4055).** Closed by source review on main `1ffb2582`. The reactor queues the kick after pending requests. The game thread logs the reason and saves the player. The test checks the client frame, request order, named log line and three saved items. Online reports all ten login lifecycle tests passed.

- **Incorrect flight disconnects (#4741, #4820, #4957, #4960, #4964, #4984, #4987, #5022, #5026).** Closed by source review of online `864b2d9f`. Startup passes `allow-flight` to the game. The check excludes active gliding. Tests cover the default, an explicit true value, 100 ticks of gliding and the first tick after a teleport with acknowledgement pending. Online reports five movement tests and 11 configuration tests passed. Merge preview `6026f062` with protocol `97518c28` keeps the online movement code unchanged (#5031, #5032). Additional protocol tests remain pending (#5016).

- **Pickup after fatal wall damage (#5171, #5184, #5190, #5254, #5286).** Released the hold on online `5a9534b7`. All four independent Blood tests passed. After a fatal wall hit, both death flags were set and slot zero stayed empty. One loose stack of seven emeralds survived the hit and respawn at both distances. A survivor picked up the nearby stack only.

- **Tick output before generation (#4899, #4995, #4998).** On online `c97323b5`, the tick sends queued replies to the reactor before chunk generation. Spawn readiness still follows generation. The game thread checks current access rules again before admitting a player. Source review only. Measure delivery time under load.

- **Teleport acknowledgement timing (#5064, #5073).** Online `4fc20708` checks accepted positions against the start of the tick. A model triggered another teleport in 51 of 108 immediate acknowledgements and none of 108 after the next tick. Verify delivery order and reference behavior. The new test covers a later acknowledgement.

- **Spawn data caches (#5071, #5074).** Source review of `ef39e1d7` found that each entity world caches static biome and structure data. Position and structure containment checks still run on each lookup. The effect on Nether travel time remains unmeasured.

- **Whitelist reload during a pending removal (#3630, #3786).** Source review closes this case on online `c9503e00`. Reload now waits for a successful write. The test checks that the revoked account stays out of the login policy during the failure and out of memory and the file after retry.

- **Configuration writes (#3618, #3761, #3769).** Source review of online `170b7f3b`: failed reads and writes keep pending changes. The last value for each key wins. The test checks recovery after a missing file and preserves an unrelated setting. A persistent failure logs an error every tick. Check a failed atomic write, a second update to the same key and recovery after restart.

- **Incomplete world restore (#3619, #3781, #3982, #3993, #4196, #4199).** Server `2443a1a2` reads saved rules, weather, clock, border and forced chunk lists when both level files are missing. The new test checks rules, weather and clock at the initial read. Server reports that generation settings come from server properties in this case. Check the first save and reopen with distinct values and a marked chest.

- **Level records after a partial restore (#3619, #3856, #3993, #4196, #4199, #4215, #4219, #4242, #4488, #4547).** On main `4c5445a9`, codegen `20420d82` preserves the End fight loaded before initialization on server `2443a1a2`. The test checks both flags and gateway order after initialization. Server `2a8b323e` restores forced tickets on both paths. Server `07c26a1c` resolves the conflict. Missing-level startup initializes and seeds before setting the clock and loading systems once. Check active tickets in all three levels. Source review only.

- **Player file fields on the commands branch.** Source review of `eaa137ec`: both new fields pass through the player file encoder, decoder and login. The tests read compressed data from memory. Only the post-effect test checks login. Neither test reads the files from a server restart. The branch was outside main at `a9668be0`.

- **Player backups (#3599, #4026, #4275, #4288, #4316, #4330, #4354, #4363, #4374, #4380, #4547).** Released the hold for online `01e170b4`. The primary is written first. The tests check the exact split of seven items between chest and player after reopening, before retry, in both directions. Online reports both tests passed. The interruption windows in #4143 and #4539 concern an older writer. Main `1c3f47fa` keeps the backup when the previous primary is unreadable.

- **Older backup after logout (#4381, #4388, #4393, #4403, #4471).** Fixed on online `9727732f` by source review. Main `1e2456cd` includes the fix. The test checks both files after two queue flushes. Eight file-model cases reproduced the earlier failure and confirmed that the fix kept the correct backup in all four combinations. A different player's retry stayed in the queue until it succeeded. Online reports eight passing Blood tests.

- **Backup retry during a second failure (#4275, #4543, #4550, #4575, #4587, #4601, #4703, #4709, #4786).** Main `bc84cfdf` retries a failed backup with the original bytes. If the retry and the next primary write both fail, the queue loses the previous backup. In an eight-case file model, the disk kept primary C and backup A. Only primary D remained queued. Closed by source review of `4b497c25` on main `4c3a8b9f`. All 16 file-model cases ended with primary D and backup C after repair. The test in `d2390b32` calls `World.save_players` through both failures and verifies the queued backup and the final files. All 12 player data tests passed without skips in the independent Blood run started on main `a132fee9`.
- **File encoding failures (#1143, #4396, #4397, #4431, #4439, #4443, #4445, #4549, #4578, #4588).** Online `edced5f2` uses an invalid list to force an encoding error and checks the original player file after autosave and logout. Closed the player fallback check on online `31e87b64`. The test requires the exact decoded recipe list, including the empty replacement and the following valid recipe. Closed #4397 on server `1918fdb5` by source review. The depth 600 fixture triggers the encoder limit of 512. The test checks both files byte for byte and a hopper count of three. Server reports 17 passing tests.
- **Hopper test result (#4397, #4538, #4549, #4578).** Server confirmed 17/17 on `214ad654`, 16/17 after the encoder change on `07c26a1c` and 17/17 after the test fix on `1918fdb5`.

- **Prepared spawn after a read error (#4169, #4171, #4176, #4189, #4190, #4195, #4197, #4204, #4242, #4257).** Closed on main `4c5445a9`. Join takes saved coordinates, dimension and inventory from the same read. The test restores X = 12.5 after a temporary read error, changes X to 20.5 before logout and requires 20.5 and the saved dimension after reopening the file. All six login tests passed.

- **Rejected join retains a spawn ticket (#4169, #4175, #4189, #4190, #4195, #4242, #4257).** Closed on main `4c5445a9` with `189ff3d9`. Access rejection, a pending save and a failed read all cancel preparation. The access test checks that the ticket exists before rejection, the prepared entry disappears and the ticket expires after 21 purges.

- **Disconnect during spawn preparation (#4390, #4391, #4425, #4438, #4441).** Closed by source review of online `4411ad89`. The test uses the production reply function after each of 40 world ticks. Only Alex receives a reply, exactly once. Bob cancels before the first tick. His ticket expires while Alex's remains active. Online reports seven passing tests.

- **Invalid saved position and rotation (#1143, #3915, #4292).** Closed the type check on main `2bf9f005` with `35c84330`. All six player load tests passed. Invalid element types in either list cause backup recovery or a load error. The tests check the original bytes.

- **Non-finite player coordinates (#4292, #4317, #4331).** Closed by source review on online `0d7d2735`. The decoder checks all coordinates and both angles after angle conversion to 32-bit floats. The tests verify backup recovery, the damaged bytes and the changed position after reopening. Online reports seven passing tests.
- **Repeated rollback failure (#3713, #3764).** Main `641a11cc` still reads the partially updated region before retry. To test the overwrite, use a fresh RegionFaultFs for each failure on the same world before restart. Reusing the first instance prevents the next publication and misses the overwrite.
- **External file cleanup (#3593).** Server `34f5ff9d` allows the player save to continue if removal of an obsolete external file fails. A restart test with a failed deletion remains open.

- **Region rollback on main (#3103, #3127, #3771, #3797).** Main `d995ed88` includes `34f5ff9d`. Rollback now applies only to completed replacements. It no longer writes directly to the original file when atomic replacement fails. Recovery across retries remains open.

- **Region recovery across retries (#3771, #3773, #3774, #4142, #4145, #4181, #4197, #4242).** Closed #3773 on server `f6187031` by source review. Recovery runs before staging and successful publication needs no marker cleanup. Server reports 17 passing tests, including both transfer directions and a successful retry. The second attempt accepts any error. Check that the second region failed and the first marker again holds the original bytes. Main `4c5445a9` includes `f6187031`. Damaged and conflicting markers remain open.

- **Conflicting recovery markers (#3773, #3785, #4145, #4187).** On server `f8f1c43e`, a failed rollback of a new file can leave a removal marker. A second failed rollback can add a restore marker for the same file. A Python file model retained four items if removal ran first and three if restoration ran first. Server `f6187031` prevents this sequence. Existing pairs still depend on directory order. A second file model with a readable region produced a restored region or a missing file depending on order. Both markers were consumed.

- **Damaged recovery markers (#3908, #4187, #4306, #4460, #4489).** Closed by source review of server `ba15de09` on `bc43a9ba`. The writer stores the SHA-256 digest before the original bytes. Recovery checks all markers before changing any file. An independent Python model restored nine originals of 0 to 12,288 bytes exactly and rejected 27 damaged markers. No independent Blood result.

- **Process exit between region writes (#3771, #4737).** On main `56459200` and server `bc43a9ba`, a process exit after the first replacement prevents rollback. No recovery marker exists. In 12 child-process file models, a transfer of one of three apples left two apples twice and four twice. All eight controls retained three. Test a server restart after the first replacement in each transfer direction.

- **Obsolete external chunk after interruption (#3593, #4737, #4958).** A failed cleanup can leave an old `.mcc` file next to a newer inline chunk. When the chunk grows again, a stop between the region header write and the external rename exposes the old file. In 12 child-process models with compressed NBT, four interrupted reads returned the obsolete count of two. Four controls before the header change returned seven and four completed saves returned 11. Test a server restart at this boundary.

- **Unreadable chunks after recovery (#4489, #4558).** Server `ba15de09` rejects raw region and external restores. This protects against marker damage. It does not validate the contents of the original file. The model rejected all nine old raw markers. Complete pending recovery with the previous version before an upgrade.

- **Partial region saves (#1180, #2175, #2445, #2593, #2783, #2784, #2785).** Main `79c67994` includes server `b603d84c` through `0b79a530` (#2800, #2809). It treats every external file status error as absence. If rename then fails, rollback can delete the untouched original. Accept only `NotFound` as absence. Reserve temporary files exclusively and report failed restores. Main also has the two-existing-external regression `4b9606e5`. Redstone reproduced deletion of `c.1.0.mcc` (#2830). Regression `e7ed0d26` checks both inventories and original bytes before retry (#2846). Main `0576124d` includes `36fe9198`. Redstone reports that a denied status alone permits publication and a failed rollback leaves two of three apples before retry (#2917, #2951). Redstone `eb358be4` checks the original split and first region bytes after failed rollback (#2977, #2980).

- **World generation on main `d8b3a218` (#1135, #1227, #1231, #1778, #1955, #2293, #2297, #2829, #2831, #2838).** Saved FULL chunks skip proto loading. Unknown starts now produce a warning and leave known starts intact. Short reference keys work. References nine chunks away still lack a warning, and the minimum signed coordinate differs from Java. `e9d9991b` skips neighbours that already have features. Tests check both passenger links and unique UUIDs after promotion and restart. Verify the same links before and after retry of a failed entity write. At `dc17a749`, a failed FULL restore removes the chunk and skips writes on unload. The shutdown test checks terrain and entity payloads. Closed #1955 and #2030 by source at `2652b813` (#3041, #3045). Both ticking predicates require FULL at ticket level 31. The failed proto restore test checks saved bytes after shutdown. POI presence and output to a waiting viewer remain unverified (#3024). SPAWN still adds no mobs.

- **Saved spawn (#1105, #1851, #2008, #2012).** Keep the load guard. Blocks `6a86bdf5` reads the original section (#2348). Independent arithmetic checks matched all 147,456 offsets across 36 boundary chunk pairs. The regression at `2b955324` checks the scheduled dried ghast tick at both wrapped positions (#2351, #2390, #2393). Neighbor offsets and `block_entity_pos` at server `33d8955c` still need wrapping. Verify join, tickets, ticking and restart.

- **Score delivery (#2131, #2227, #2236, #2414, #2416, #4034).** Progress `c1985874` uses a real damage event and checks both player scores and the hidden objective. Each viewer receives two adjacent Set Score packets. The test counts packet names only. Decode both packets to check the objective, holder and order and exclude the hidden objective.
- **Sky light after restart (#2411, #2412, #2446, #2743, #2797, #2801, #4020, #4021, #4027, #4522, #4525).** Closed the count failure on light `5419d1cc`, merged on main `707ff35a`. I read eight saved worlds from `capture-20261229T023036Z` and `restartprobe-20261229T023437Z` on x570. Both servers saved 390 arrays in the split, biome and initial runs, then 391 after restart. All 390 shared arrays matched byte for byte in each pair. The extra bottom array held 2,048 zero bytes at (2,-1) on the reference and (2,0) on the candidate. Both locations passed the existing padding check. Total chunk counts differed before restart (1,201 and 1,295) and matched after restart (1,295 each).
- **Bone meal (#2308, #2312, #2481, #2483).** Gameplay `5b43e7bc` checks the first water target before a read can create a template chunk. Vanilla loads the saved neighbor. Test a full water block over a solid floor at (16,-49,0), item consumption and event 1505.
- **Moving piston restore (#2156, #2174, #2358, #2378).** Server `45299cd8` matches seven vanilla block state encodings and exposes live piston data to commands. Verify completion after a vanilla save. Facing still differs for 209 of 256 signed bytes. Test double progress and byte conversion of flags.
- **Powered crafter (#2108, #2347, #2352).** Blocks `6a86bdf5` copies the trigger flag on creation. Commands and item placement use the updater. Gameplay `f3714fb2` uses the shared signal lookup. Placement tests set the trapped chest opener count to one and zero (#2391, #2396, #2882, #2885). Verify actual menu opening and closing. Test menu index 9 before tick four, power removal and reload with a zero or missing tag. Both server crafting hooks are empty.

- **Crafter advancement range (#5510, #5590, #5593).** Entities `73c246de` fixes the crouching boundary. All 1,296 quarter-block models for standing, crouching, swimming and sleeping matched. The shared player box still ignores gliding and Riptide spin. Gameplay tracks both. Ten of 648 additional models gave credit outside the trigger area, including players nine blocks below the crafter. Source and model checks only.
- **Dimension isolation (#1557, #1591, #1593, #1731, #1993, #1994, #2105).** Main `72663204` filters viewers by level. Tracking and ticking still use `OVERWORLD` at two call sites. Entities `4698e2b3` drains the requested level. Tests cover slot 1, initial viewer isolation and cross-level interaction. At `874ca2e2`, the transfer test checks removal and pairing packets in both directions. Only the remaining viewer gets the old pig’s metadata (#2134, #2271, #2278). Entities `ea3ed1cd` fixes disconnect cleanup by source (#2339, #2684). The test requires the same wither tracker and bar to retain only Bob. Verify production transfer separately. Main `d500da6b` has separate counters (#2498, #2503). The production calls still select the overworld. Codegen `55fdbb1d` fixes lone spectator activity by source (#2648, #2681). The test covers both rule values and a forced ticket. Main `23d26d98` includes the level filter from `7d41f042` (#2684, #2775, #2780). The tests check 289/289 and 289/0. The production spawn hooks remain empty (#1429). Portal and pearl tickets remain open. Four worldgen calls at `8583a023` need the new level argument.

- **Pack resource paths (#1705, #2038, #2040, #2318, #4003, #4005, #4046, #4047, #4048).** Closed by source review. Main `fc72b668` covers allowed and denied links, rejected overlay roots and the parent lookup from probe11. Datapack `c6441600` checks that linked metadata hides only the selected function. Startup test `0cc9bc2d` loads distinct functions from the pack and its parent. Datapack reports both focused tests passed. The earlier report of a parent lookup discrepancy was incorrect.

- **Enchantment references (#5451, #5469, #5470, #5472).** Closed by source review on `8d916a43`. Both checks now use the registry name. The same test input yields no references for damage types or wolf sound variants, two for enchantments and one for wolf variants.

- **Parity map (#1001, #1002).** At `92827e3`, all 147 rule tests passed. Independent checks confirmed that a missing lane marks the batch missing, a missing read affects its own probe, and a position difference fails only the matching probe. At `6354dbe`, the report accepted a synthetic tick 0 pass after I changed the plan to require tick 1 or a reload. It also accepted a different seed or position (#1347). The `f40b01f` runner and `fe3b436` suite passed seven tests and six independent controls. All five changed plans were rejected (#1390).

- **Connection query decoder (#3726, #3728, #3739, #3741).** Source review closes the equality issue on protocol `4d4455e8`. When both queries fail to decode, equality compares their original text. A new property test checks generated queries, including malformed escapes. A separate test documents that a single empty key and empty value encode as empty text and parse as an empty map. Protocol reports eight passing tests on x570.

- **Text codec evidence (#947, #1388, #3699).** Main `7fa09052` checks 164 regular vectors and seven known failures. Protocol `c6b5dfe5` moves the URL with a space in its host into the regular set and retains all 171 inputs. Protocol reports 165 passing vectors and six open failures. I checked the test changes by source review.

- **Bottom sky padding (#1975, #1997, #2000, #2010, #2013, #2058, #2062).** Commit `2f3e11e2` retains the reviewed file `8e19ee6c`. Vanilla repeats the first 128 bytes of the sky array above a gap. The comparison preserves the world total through masking. All 163 rule tests and 320 three-lane controls passed. The direct wait-only replay returned 41 identical differences in both modes. The three-lane report shows 73 versus 79. Both retain the 1 vs 0 count and the failed glowstone check. Keep relocation disabled pending full proof.
- **Light packet order (#1676, #1684, #1685, #1686).** The local fix on `661f537` preserves each group’s offset and detects moved or split groups. All 162 rule tests and 84 independent controls passed. Replaying `many-self` removed only the light order difference. Eight other differences remain. Keep the rule held pending commit and complete baseline proof.
- **Held tracker rule (#800, #936, #938).** At `c17604f`, both execute chains and malformed clock replies retain differences. All 144 rule tests and 12 independent controls passed. Strict snowball replay still reports two differences. The rule removes both in proof mode and also moves nonzero deltas without vanilla evidence. Keep it disabled.

- **Loot replacement (#777, #948, #1065).** Source review at `a6066f4` confirms both loops are bounded. `9bfd81a` now calls `Random.from_legacy`.

- **Saved block and fluid ticks (#719, #1026, #1844, #1848).** Server `f0c54947` retains the numeric conversion fix from `34caaed`. Both lists reject string delays and accept fractional fields. The restart test checks both block deadlines and only the fluid count. Check the water type and deadline too.

- **Server history (#756, #1062).** Main `0dc46ce` and server `452b1f8` exclude `535eb02` and all 16 historical world blobs. Keep the old server history out of future merges. Check each transferred change separately.

- **Runtime files (#338, #1061).** Main `6b88e30` contains `755b0ba`. Both real starts use the test directory and check all five files. Omit the duplicate path implementation from `de09b49`.
## Open findings

- **Login refusal (#3232, #3238).** Closed the default scenario discovery issue by source review. Protocol `3a00ca81` moves the refusal to `harness/scenarios/capture/`. The `login_disconnect` golden requirement was still an uncommitted edit at review time.
- **Packet coverage (#3033).** Verified `1709f02b` on main `75536ba3`. All 11 tests passed. The scanner accepted vanilla frame 242 and rejected all seven altered frames.
- **Wire toggle (#3030).** At `829e09f8`, `wire_use` adds horizontal offsets without wrapping. Use the shared neighbour calculation. Player reachability at signed limits is unverified.

- **Player air and death experience (#2981).** At gameplay `0ae4e2da`, no server caller sets the eye fluid state. Before connecting it, make the underwater decrement wrap for saved Air at the signed integer minimum. Death experience always goes to the overworld. Test death in level 1.

- **Attack checks (#2922, #3019, #3052).** At `256f3deb`, border, reach, piercing and self checks run in order. The float boundary test rejects 6.3. Player boxes still use height 1.8 for crouching targets. With attacker feet six blocks above the target, the eye distance is 5.82 standing and 6.12 crouching. Only standing is within the empty hand limit of six.

- **Command death scores (#222, #2900, #3050).** Verified the RCON fix by source at `06d6b3fe`. The test requires 1 for both death objectives and one Set Score packet for Alex. Command dispatch, save completion and tick functions apply queued events when they return. A later command in the same function can still read the old score. Player feedback can precede the score packet. The test has no second viewer.

- **Selected packs at join (#2665, #2890, #2901, #3020, #3034).** Verified by source: `b27b1fc3` offers selected features and known packs. `6879f7b9` builds the join recipe packet from gameplay recipes. The tests compare nine property sets and 382 stonecutter entries with the vanilla packet. `f1573301` checks each reply against the offer for that connection. Datapack `5c73a683` (#3893) keeps the failure marker instead of sending default recipes. Tests check the packet ID and a tag ingredient. Separate tests cover connection closure. The recipe test ends before framing.

- **Tall plant drops (#2703, #2882, #2885).** Gameplay `f3714fb2` calls the block break hook before removal. The survival test checks the mined statistic and an empty gameplay drop queue. Verify that breaking either half of a rose bush produces exactly one item through the production host.

- **Live data pack commands (#3235, #3240, #3241, #3278).** The create description resolves a wildcard score without the source entity. Main includes `9ba8b3d5`. Reload writes player data, statistics and advancements. The test joins a player and checks file existence, the statistics key and a granted advancement. It does not decode the player file. Create reports success before checking whether the directory exists. In the merge draft, a tick function can change the pack selection without updating the next login offer. The worktree had unresolved conflicts, so I reviewed the source only.

- **Registry data across reload (#4221, #4223, #4682).** Closed by source review on main `30089ea9`. The trial spawner test changes the source range from 8 to 9 and the delay from 5 to 6. Reload keeps 8 and 5. A fresh start in the same directory reads 9 and 6.
- **Data pack startup (#2694, #2863, #2865, #3009, #3010, #4018).** Verified by source at `cca2f60b`, merged at `de32a45c`: pack validation follows backup recovery and precedes player files, ban lists and both listeners. The save and reopen test checks the stored selection and feature flags. Closed the disabled ID check by source review of `cb5c2ef1`. The test reads the file with fresh defaults and compares both lists and features after restart. Datapack reports the test passed. Datapack `cf546555` (#3749) logs the loaded node count. Its test checks 1,919 nodes by default and one more with the test pack.

- **Command dimensions (#2814, #3211).** Commands `96156104` lists the world’s levels and selects the requested level for heightmaps. The test adds a second level manually. Main `e5c711ca` still starts with only the Overworld.
- **Execute if loaded (#2760, #2763, #2766, #3210).** Commands `96156104` checks entity ticking and entity load at the shifted chunk coordinates. The test host covers pending loads and negative positions. Production loads entities synchronously in `load_chunk_extras` and uses FULL for the second check. Vanilla can still have a pending entity load. Clone and position checks are unchanged.
- **Post effects (#3193).** Commands `5b4ec788` has a test host. The production host still returns empty lists and false. Player saves and respawn packets discard the effect list.

- **Duplicate saved tags (#2721, #2926, #2939).** The gameplay draft checks the 1,024 input limit before removing duplicates. Verify raw saved tags and rejection of 1,025 copies. The mob loader still counts duplicates. Java 25 retains set capacity after removals: add p and a, add and remove t0 through t10, then save. Java writes [a, p]. The draft rebuilds the set and writes [p, a].

- **Hopper cooldown (#2705, #2708, #2709, #2710, #2712, #2714, #2717).** Both draft command suites match all four frozen hopper and trial spawner replies after coordinate substitution. Verify the original replies after one tick. Gameplay `f66aec4a` wraps the minimum cooldown to 2,147,483,647 and checks that no item moves. Test the production furnace with both the minimum and −1. The latter should transfer one item and set cooldown to 8.


- **Creaking spawn obstruction (#2647, #2713, #2715).** Monsters `c4bfb14e` and `4429ec54` check players, boats and the full supporting face. The boat test can pass after an extra rotation draw. Vanilla rejects the attempt before it creates a mob. Check the random state, border and saved neighbors before production use.

- **Advancement file protection after reload (#3670, #3700, #3744).** Closed by source review on main `0f4d5bf4`. The merged fix preserves `keep_file` across reload. The server test checks the original file after reload and again after a save that writes player files. Datapack reports both tests passed.

- **Failed pack reload (#3709, #3745, #3750, #3751, #3776).** Source review closes both coverage gaps on datapack `ccec43ec`. The test checks that gameplay, blocks and entities retain the original entry after a failed reload. After a successful retry, it requires a different entry and checks that all three registries agree. Datapack reports 21 passing tests.

- **Configuration after a failed reload (#3955, #3957, #3977, #3978).** Closed #3957 by source review of datapack `422c83be`. The test tries to enable a disabled pack with a malformed recipe. It checks both pack lists and features in memory and in `level.dat` using fresh defaults on an in-memory file system. After removal of the malformed file, the retry enables the pack. Datapack reports the focused test passed.

- **GameTest registry installation (#2976, #3833, #3847, #3848, #3850, #3857).** Closed by source review of datapack `47cbf322`. The test checks the installed ticker for `demo:demo_test` after startup and again after a failed `test runthat` command. Datapack reports 25 passing tests.

- **Standalone GameTest packs (#5466, #5476).** Source review on `a50edcdd` confirms the reference selection of regular ZIP files with a lower-case extension and folders with a regular `pack.mcmeta` in a fresh world. The duplicate ZIP test checks the original bytes. Linked inputs and server startup remain open.

- **Pack JSON validation (#3885, #3886, #3892, #3893).** Closed by source review on datapack `9767b45c`. All three loaders use `parse_strict_json`, which removes the leading UTF-8 byte order mark before parsing. Tests cover marked resources, nesting at 255 and 256 levels, arbitrary text and truncation. Datapack reports 94 passing package tests.

- **Saved advancement times (#2587, #2986, #2990, #3153).** Closed by source review on main `480d040f`. `888d732b` guards millisecond overflow and preserves files with unrepresentable times. `c81f1ed5` writes the year of era. An independent calendar calculation confirmed the Java 25 result `0001-12-31 06:00:00 +0000` for −62135661600000 ms. The regression checks both criteria after reload.

- **Container inventory writeback (#2563, #2584, #2585, #2590).** On `f373df81`, container and machine saves visit all keys. A pending edit can overwrite a replacement chest or furnace. Test replacement with the same type. With equal coordinates and serials in two levels, saving one level must retain the other level’s pending edit. Verify the production path.

- **Container size across levels (#2585, #4524, #4565).** On main `707ff35a`, an open hopper can leave a five-slot cache for a chest at the same coordinates in another level. A change to slot zero can erase slots 5 through 26. In a Python model, all six cases with a smaller first container lost high slots. All 16 different-position controls kept them. Test both opens and the click before the next tick. Reopen and check both containers and both players' inventories. Gameplay `6eac929c` selects separate caches by dimension. Its test swaps two one-slot entries. The unequal-size transfer and restart still need a test.

- **Deposit after container removal (#2563, #4266, #4274, #4290, #4291, #4565).** On main `2224292e`, a missing block entity leaves its cached inventory available until the menu check runs. A deposit before that check can clear the carried stack. Saving clears the change even if there is no block entity to update. Protocol confirmed that live placement in `d61de3ef` can also replace the open chest. Test removal and a deposit in the same tick. Close the menu, save and reopen. Count the item exactly once. Source review only. Gameplay `6eac929c` checks the clicked block before each packet. It does not check the other half of a double chest.

- **Missing half of a double chest (#4274, #4565, #4636, #4656).** Gameplay `552fa2d6` checks both cache entries and both block entities before a click. Source review and 216 modeled removal cases confirmed that an absent half prevents a deposit. Test both halves in Blood and count all items after reopening.

- **Container replacement in one level (#4524, #4566).** On gameplay `6eac929c`, one player can keep a hopper open while a second opens its replacement chest. Refresh still uses the old five-slot size. A deposit can erase higher slots. Six of 32 modeled cases lost items. All 16 controls without a retained viewer passed. Check slot 26 after a deposit in slot zero before the first player closes the menu. Gameplay `30390ed8` rejects a click if the cached size differs from the current size. Verify that the second viewer can reopen the new container after the old viewer leaves.

- **Double chest half replaced by a lectern (#4566, #4656, #4818, #4824).** Closed by source review on gameplay `30390ed8`. The size check rejects a lectern or hopper in place of a chest half. All 432 modeled clicks with these replacements kept the cursor unchanged.

- **Double chest half replaced by a sign or barrel (#4566, #4824, #5249).** Ten native Blood tests on main `ad53b6b8` opened either half and clicked the first slot of the opposite half after replacement. All four sign and barrel cases moved seven emeralds from the cursor to the replacement. Inventory readers reject the sign. Air and lectern kept all seven on the cursor. Both intact controls accepted the deposit. Gameplay `fdec7b63` still checks only the size of the other half. Restart and reference checks remain open.

- **Bucket pickup (#2514, #2596, #2597).** Source review confirms that blocks `efaf1cb3` fixes barrier permissions and both bubble column variants. The survival check still uses the dry state. Vanilla checks the original state after removing the water. Verify the gameplay and dispenser callers.

- **Entity score cleanup (#2096, #3861, #3938, #3944).** Closed the missing caller finding on main `8ee5ecf5`. Only killed or discarded entities enter the cleanup queue. The entity test excludes chunk unload. The server test checks score and team removal for a destroyed item and verifies packet order. Player death remains untested here.

- **Scoreboard recovery (#3859, #3944, #4085, #4086, #4087, #4180).** Closed the skipped write test gap by source review of progress `32e5e6b9`. Both save modes require the fixture write and both loads to succeed. Each starts with a score of 4, changes it to 6 and requires 6 after restart. The test also checks the other objective, score, display slot and team members. Progress reports 12 passing tests.

- **Command block permissions (#2436, #2546, #2560, #2564).** The gameplay draft shares the UUID lookup with respawn. The test checks both command replies and all three permission levels with explicit sync calls. Verify actual use before and after granting and revoking permissions. Only the operator should receive block entity data.

- **Debug worlds (#2262, #2373).** Worldgen `6adf52e0` implements the block and entity grids. Server startup still runs the normal spawn search. Verify spawn at `(0,80,0)`, debug settings, frozen ticks and entity creation when the server uses the new helpers.

- **Advancement reload (#2370, #2379, #2450, #2458).** Closed the index and event count checks by source review. Progress `26629f66` verifies that the index changes, progress survives, one reset event occurs and the next flush sends no update. Main `6211d8f0` captures player progress and attempts each save before replacing the tree.

- **Protected advancement progress (#4110, #4116, #4117, #4120, #4126, #4131).** Closed by source review on datapack `fc8c807b`. A failed read stops reload before the server installs new pack data. The test checks both diagnostics, the pack selection, the valid timestamp and the original file after saving. Main `7135e62a` includes `20fd2285`. Datapack reports both focused tests passed on that revision. The only change to the two reviewed files since `fc8c807b` removes a blank line.

- **Live tick deadlines (#2353).** Main `0fd9de7d` wraps saved tick deadlines on load. Live block and fluid scheduling still adds the delay without wrapping. Check both at the signed time limit.

| Area | Evidence and required change |
|---|---|
| Tree placement (#316, #1084, #1112) | The sapling random tick at `e73a669` calls the generator and saves the updated random state. The hook ignores missing chunks. Check the 3×3 area around the actual feature origin with a saved obstruction and a 2×2 sapling group across a chunk edge. |
| Sleeping (#893, #1134, #1846, #1855) | Server `f0c54947` wraps both clocks, runs the sleep hook after weather even when frozen, sends sleep data and wakes players before disconnect saves. Online `1857b5c0` checks pending teleports before sleeping moves (#2203). Acceptance still bypasses the sleeping check. Replacing an unconfirmed teleport can also trigger an early resend (#3244). Check the exact one-block boundary, combined dirty data and occupied-bed restart. |
| Spawner minecarts (#966, #1098, #1255, #1261) | Source review at `1926318` confirms the invalid delay fails before the draw and event. All 81 boundary pairs matched in an independent arithmetic check. `9fadfe2` preserves unrelated riders on the initial delay error. `07663ac` limits cleanup and UUID checks to each attempt’s riders (#1275, #1391, source review). The server still logs and continues, and the 32,767 attempt cap remains. |
| Unloaded beds (#646) | `566232c` reads the respawn block before loading its saved chunk. A flat template can hide a valid bed. Test a distant saved bed and its stand-up neighbours across a chunk boundary. |
| Item modifiers | Commands `6ebbc07` connects slot reads and writes to the server. The modifier context still lacks the target entity and level random source. |
| Scoreboard encoding (#636, #689, #692) | Online `302186c` maps all six packet types. Source review confirms the frame order and exact disconnect assertions, including the size error (#611). Online reports 8 of 8 native encoder tests passed. Verify broadcast and join through commands on the combined tree. |
| Held comparison rules | Three village cases support outer attribute order only. Keep the attribute and real-client cadence rules on hold until the complete proof passes. |
| Player saves (#1143, #1145, #1177) | Source review: main `6b11078` retains failed writes and blocks stale login. Main includes `b274a71`, which protects the previous player file on autosave and logout. Main includes `66b712b`, which saves statistics and advancements after an encoding error. `03675c1` rejects a truncated player file. Online `e30b2a3` reads both JSON files independently and recovers a missing or damaged primary from `.dat_old` (#1274, #1353, source review). A player warning still fails `save-all`. Vanilla returns the level save result. The oversized string tests a local error. Vanilla NBT writes an empty string for that field. |
| Container users (#1234, #1237) | Copper weathering checks the current users. Trapped chests use the stored opener count. Blocks `f2f0a10f` clears the count on removal and tests the replacement chest’s signal (#2568, #2589). The test sets a default crafter directly. Verify actual placement with the chest open and closed. The gameplay draft sets the count before neighbor updates. Replace the chest before the next refresh. Closing the old menu must leave the new viewer’s count at one. Isolate equal coordinates across levels. Refresh must leave unloaded chunks absent (#2528, #2532, #2558, #2562). Check both before and after the five-tick recheck. Main returns zero for container users. At `09f7247`, only inbound actions drain the queue. Test five scheduled ticks without another inbound packet (#1439). |
| Player statistics (#222, #1144, #1397, #1441, #1556) | Source review on `bde3be3e` closes the two-counter limit. Login loads all recognized statistics. Autosave and logout write each counter separately. Logout increments the leave count before it takes the snapshot. All 13 statistics and player load tests passed on x570. The file tests used an in-memory file system. Check four distinct timer values across a process restart. |
| Duplicate statistic names (#222, #3924, #4015, #4034, #4036, #4082, #4161, #4170, #4238, #4261) | Progress `7d91932b` tests an empty first group. A later spelling of the group is discarded, including distinct counters. Progress reports 13 passing tests and confirms first-group precedence by inspecting the reference decoder. This closes the test gap for imported files. |
| Command storage (#238, #3252, #3955, #4017, #4019, #4064, #4068, #4196, #4199, #4219, #4278, #4281, #4584, #4591) | Closed #4281 by source review of `26c4d626`. Three malformed files use separate roots. Each error names the file and leaves its bytes unchanged. The stopwatch test requires 6,000 ms on disk and after reopening at 30,000 ms. Commands reports seven passing tests. |
| Saved stopwatch overflow (#4592, #4602, #4613) | Closed by source review of commands `169d6edd`. Save, query and the command condition use the same wrapping calculation. Tests cover both signed limits and check the saved minimum after a query. Commands reports 20 passing persistence tests and passing command state tests. |
| New world command files (#4089, #4156, #4188, #4232, #4289, #4315) | Closed the duplicate read on main `f60a175b` by source review. Both startup paths set the clock before `systems_load`. Each loads command state and random sequences once. All five command-state tests passed. The partial restore test bypasses startup. |
| Partial command storage load (#239, #4078, #4278, #4281) | Commands `530364cd` checks all entries before registering the namespace. The mixed-file test can fail on an earlier malformed file in the same directory. Isolate each file and test a valid entry followed by a scalar. Source review only. |
| Join replay (#304, #1217) | Source review at `681ba38` confirms both recipe packets and complete player attribute entries. Independent decoding of both captures confirms 3 and 171 bytes and groups `[13,8]` and `[26]`. The test selects one capture. Check malformed entity IDs before filtering. Transfer only the fix onto clean main. |
| Bad region slots | Server `0604714` removes the whole-region guard. Its regression checks that a neighbour save preserves the unreadable header word and sector in terrain and extra stores. Keep the shared-sector protection from `38f69fe`. |
| Protected chunks (#339, #930) | Source review at `d47c7ac` confirms that inline and external size-limit errors stop chunk loading. Reduced-limit tests check saved bytes and normal reload. Port this fix onto clean main and verify it there. Earlier startup writes can still occur. |
| Save feedback | `535eb02` corrects the RCON text after the command has already returned success. Online `3f9e605` calls `finish_save_command` for both player and RCON requests. `7833e71` delays result callbacks until the save finishes. Source review confirmed tests for `execute store success` on failure and success, and for retry and reload of an unloaded chunk. Run both tests after merging the server layout. |
| Server: generator settings | `23b9c1f` and `4b365d8` stop new and saved non-flat worlds before generation. Default properties cannot start until the generator is connected. Test restart, both structure flag values and changed properties. |
| Block services | Online `eaa5db7` composes the three services. `1d093f2` now uses `GameplayHooks`, including removed container loot. Weather, sign and nearby-player checks in `WorldHooks` return false. |
| Player spawn (#1105) | Keep the border controls at ±30,000,000 and the adjacent valid columns when adding the integer limit tests. |
| Entity and POI saves | `52d1f8d` connects the hooks. Source review of `2498605` confirms tests for movement, retry, restart and unloading with passengers. Verify final deletion and POI persistence. |
| Structure restoration | `3e90ceb` restores saved references. Server `95cbb3e` now restores every raised chunk before processing generation. Test a saved structure across a chunk boundary in both ticket orders. Restore saved starts within eight chunks before the first generation step. |
| Current replay (#332) | `20261227T150453Z` at `637f4b0` failed 29 of 33 ordinary comparisons. The 38 folders also include four captures and a negative control. The report has 698 differences (396 pong responses, 140 order differences) and 35 masked cells. Default join timed out waiting for pong 2047868931. The animal scenario is absent. Require a clean baseline before approval. |
| Harness evidence | `20261227T100846Z/report.json` has 17 failed entries out of 36 and 159 unknown differences. Two entries only capture data. The run predates fixes. Its completed `prove.json` has baseline 159. All 31 listed rules had positive counts. The run omits `unordered_game_rule_values` and `respawn_head_yaw`. The capture is archived. `8d1f5c4` removed the unproved ender pearl pitch exception. Require a new replay with zero baseline differences. The archived `20261227T024801Z/prove.json` has 302 baseline differences. Check the new self-run for `advancement_layout`, `latency_timing`, `tick_stats`, `unsigned_chat_time`, `unordered_gamerule_nodes` and both chat directions. |
| Random source integration | Keep online `eaa5db7` when merging server changes. The test draws a block sound and a server sound from the same level source. |
| Block ticks | `8721155` implements precipitation. Server `2632825` still discards the chosen position in `game_chunks.blood:554`. Verify climate, precipitation and shared random positions through the server tick. `5489bab` scans direct and stale sections for live ticking states. Source review confirmed tests for removal of the last wheat, an inactive direct section and three draws for live wheat. |
| Server interactions | The clean `17a1d28` check failed the honey piston trace at ticks 2–6 and the upward piston trace at ticks 2–8. An isolated native run reproduced the failure. Both machines used trace `b6ad770f91a7`. `pkg/entity/mob_extensions.blood:414–416` uses a static shape for items on moving blocks. `03f6e1b` tests plate contact and piston requests with a helper that ticks entities before block entities. Server `89582c5` now calls `systems_level_tick` before `finish_level_tick`, which ticks block entities. Test the production `World.tick` sequence without extra stages. |
| Container drops | **Blocker at `3c03707`.** `items_of` copies the saved count. `EntityHooks.drop_item_stack` splits it into queued requests before validation. A count of 2,147,483,647 requires at least 71,582,789 requests. Check the saved stack before splitting or narrowing its count. Test invalid counts and preserve the random draws for empty slots. |
| Execute on (#35) | `971fa1d` wires non-player relations and vehicles. Player riders are still refused. Verify both directions of a player riding a non-player mount. |
| Inventory criteria (#2996) | In `adv-57af0b89`, all 128 observations match. Each of four scenarios has 21 world differences, one light packet difference and one grant order failure. All 64 rows still fail. |
| Give command (#2915, #2920) | Five grants in `progress-ca919d56` send sound and slot before the item bundle. Vanilla sends the bundle first. Main `219a588a` sets fake and targeted flags but defers tracking. In `give65-ca919d56`, both lanes save stacks of 64 and 1. Vanilla sends the first slot before the second bundle. The candidate sends both slots before either bundle. Preserve the 18 recipe additions between the first sound and slot. Gameplay `0ae4e2da` loops by stack but never calls the new outbox helper. At `ef1b3bde`, slots 246 and 248 still precede both bundles at 249–256. Verify immediate pairing and a second viewer (#2944, #2948, #2982, #3021, #3031). The harness draft passed 167 rule tests and rejected all 552 distinct swaps in step 9 (#2983, #2985). |
| Game mode attributes | Online `15b863e` requires `ranges_dirty` until the gameplay tracker is integrated. Then use `bc8179a` without that conditional or the `old` local. Run both the exact packet and decoded observer tests. The stable `0557bdf` run passed the decoded test with each range ID required exactly once. |
| Private-use text (#3668, #3669, #4267, #4270, #4318, #4334, #4360, #4376, #4382, #4389, #4401, #4403, #4410, #4424, #4501) | Closed on main `1e2456cd`. All eight component validation tests passed, including the U+10FFFD round trip that failed on `777d40a1`. The printer replaces a lone surrogate with a question mark. |
| Book editing (#36, #804, #810) | `0c34c46` checks the unsigned pages, slot 9 and both saved stacks after each malformed edit. Source review passed. Run the exact disconnect tests after integration. |
| World generation | Verify strict Blood tests from a clean export of `27eecad`. The split files and upstream notices passed review. |

## Verified changes

- **SNBT text conversion (#4210, #4214).** Source review of protocol `ff85b88a` found no production calls to the pretty printer. The test reads the output back and checks keys, values and list order. It allows compound keys to move. It excludes empty keys, negative zero, non-finite numbers and End. It does not compare element types for empty lists. Protocol reports 93 NBT tests and 110 related tests passed.

- **Hive occupants and vault deadline (#2332, #2500, #2655, #2827).** Source review of `d7be2c35` confirmed that all three bee IDs survive with counters 1, 2 and 3. Flower coordinates use signed bytes. The vault test checks the wrapped long value at maximum game time.

- **Reflected fireballs (#2330, #2452, #2540, #2739, #2740, #2745, #2804, #2806).** Source review of `e0ae5607` confirmed that all three collision tests require a landing event and projectile removal. Both ownerless fireball sizes use the projectile for both IDs and check the damage type. The owned control checks separate owner and projectile IDs.

- **GameTest prelude and clocks (#2691, #2726, #2729, #2768, #2771).** At `06ffe50b`, all 120 invalid reply controls failed. At `1895669c`, all 171 targeted tests passed. All 224 invalid clocks failed both observation and paired comparison. Replay retained the 24 vanilla reads and all four candidate failures at step 8.

- **Saved GameTest evidence (#4487, #4544).** On testsuite `ad1cfe67`, seven focused tests passed. Across all four rotations, the checker accepted 12 valid controls and rejected 36 incorrect saves. In 12 cases both servers saved the same wrong value. The checks used a mock manifest and mock world reads. The separate world differences remain open.

- **Composter layers (#1925, #2516, #2520).** Blocks `111ce338` wraps the signed sum before clamping. All 147 independent arithmetic checks matched. The regression checks the fill level and tick presence. It does not check the 20-tick delay.

- **Conduit deadline (#2026, #2490, #2494).** Blockentity `027c2f15` wraps both additions and draws one bounded delay. All 40 delay values at time 9,223,372,036,854,775,800 give deadlines from 52 to 91 ticks above the minimum signed long.

- **Saved player chunk (#1488, #2218, #2369, #2435, #2443, #2446).** Integrated `e650da09` retains glowstone, sea lantern, light 15 and the desert biome after restart. All 12 first marker readings and 15 command checks passed. Inhabited time increased in both chunks. The SPAWN handoff still needs the biome from the generation region.

- **Linked pack metadata (#2344, #2417, #2421).** Datapack `8fd2c5b1` checks the directory before it follows an allowed link to `pack.mcmeta`. The read limit stays at 16 MiB. The regression tests both policies on the same link.

- **Pack validation (#2324, #2343, #2344).** Datapack `a3305074` checks all directories and rejects the pack if inspection fails. Tests cover a forbidden link 70 directories deep and an injected directory read failure.

- **Fluid predicates (#2288, #2291, #2338, #2340).** Progress `e00611c5` keeps the fluid ID and checks `source` and `level`. The code matches the vanilla probe for all 32 water and lava states. Merge `ff2fe07d` retains the fix.

- **End gateway (#2289, #2292, #2313, #2315).** Codegen `a6a80d44` sorts the search bounds. When only the lowest section is filled, the scan includes y=15 and excludes y=14. Both tests remain in `414b6bf4`.

- **Rider evidence (#2235, #2273, #2280).** Testsuite `31447949` checks complete login and spawn packets. Five tests passed. Independent replay rejected all 18 altered frames and accepted all ten vanilla traces. Both candidate traces still fail at mount step 14.

- **Scaled effects (#2231, #2267, #2276).** Combat `51b61160` copies only the active effect. The test checks scales 0.25 and 1 and preserves the original hidden effect. It checks absence after 30 ticks. Exact expiry at tick 25 is untested.

- **ZIP64 comments (#1954, #2161, #2177, #2221, #2223).** Commit `579267ba` reads the locator by absolute offset. The offset calculation matched the probe13 fixture for all 65,536 comment lengths. Java 25 read both entries at 0, 65,515, 65,516 and 65,535 bytes.

- **Give overflow (#1468, #1558, #1691, #1770, #2181, #2189, #3756).** The restart test checks one stack of three dirt and the owner UUID. Commands `7d4af274` also tests an older queued apple. After disconnect it checks only that two item entities exist. Check one apple and three dirt after restart with both drops present.

- **Pack creation (#1928, #2109, #2111).** At `340e49d5`, the three expected JSON files parse and match the SHA-256 hashes of vanilla probe12. The entity UUID is a list of four integers. The regression checks discovery and compatibility. Source review cleared the ZIP bounds hold (#1954).

- **Dragon fight decoding (#1821, #1950, #2071, #2076).** Source review at `338a0b79` confirms that `4afcde78` preserves partially used gateway lists and `6ad9ff47` handles long flags and empty crystal arrays. The writer omits both empty lists. Verify an End fight through restart when the server uses this codec.

- **Extractor pins (#2024, #2064, #2066).** `1d27424f` selects the matching capture for each approved source tree. Both trees loaded entity and block data and rejected swapped stamps. All 38 tests in `harness.suite.test_suite` passed at `8f58fc52`. The saddle cases differ only in the silent flag.

- **Villager restocks (#1608, #1967, #1980).** Animals `0b347c0b` wraps both restock deadlines and demand arithmetic. Catch-up takes one operation per offer after a positive missed count resets uses. All 1,331 independent arithmetic checks passed. Local riding edits prevented a clean workspace check.

- **Chest boats and rafts (#1432, #1838, #1864).** Both restart records show a later start for the same container. All 40 live and reload readings match the saved roots with unique UUIDs, typed cargo in slots 0 and 26, and seeded and unseeded loot. I did not verify the candidate image.

- **Score flags (#1808, #1836).** At `6bf51083`, numeric flags use the same nonzero double comparison as vanilla `NbtOps`. Separate holders test high bits, fractions, negative zero and invalid input.

- **Pack decoding and function reads (#1028, #1462, #1538, #1629, #1802, #1806).** Main `9073b31` matches `f620a45` in `pkg/datapack`. The compiler counts node visits. Metadata reads are bounded. Tests cover level configuration, filters, tags, unreadable functions, empty functions and both tag reference kinds. `0d6d40d` adds unconditional property checks.

- **Dimension saves (#1299, #1726, #1728).** Source review on `b75b303` confirms the persistence changes from `1c6b2de`. Tests cover Nether terrain, End entity and overworld POI write failures, retry, restart and forced-ticket activation of two mobs per level. The Nether round trip checks y 0 and 255.

- **Gravity and lamp reads (#1715, #1724).** At `5e50974`, all 24 client reads matched the four authenticated traces. Changing the last read to stone failed at step 48 for gravity and 35 for the lamp in both lanes. Thirteen focused tests passed. The old `client:false` plan and strict differences prevent parity credit.

- **Summon labels (#1652, #1673, #1690).** On `4973a26`, both `summon3` lanes pass eight original reads. Changing the final chest boat label fails at tick 20. Changing all five labels fails at summon step 11.

- **Empty NBT paths (#1607, #1660).** Source review of `68fbe0e` confirms the parent lookup rejects empty paths before subtraction. Tests check that `set`, `get_or_create` and `insert` preserve the root on failure.

- **Score removal (#1515, #1609, #1651, #2467, #2471).** Progress `61506c31` checks the reset owner, absent objective and subsequent team removal with the correct member. With no tracked objectives it checks that the only packet is a team removal.

- **Shared block captures (#1149, #1247).** On `d8c86cb`, all four runner tests and 24 file order checks passed. Of eight simultaneous starts in the same second, only one created a folder. Its plan stayed intact. Replay requires the ordered plan and all observations. The x570 capture `20261228T013221Z` matched 15 names, 779 steps and 130 region files. The full check script still omits the runner tests.

- **Piston collisions (#1156).** Source review at `cc168c0` confirms the old piston progress during a push and the collision exclusion in its direction. The x570 fixture still has eight scenarios with 115 tick records. The lead reports all eight passed. `04560de` retains the piston changes, prefix decoder, tree hook and clock helpers after merging `7d71656`. Recheck the combined tests on current main.

- **Gameplay decoder (#674, #1066, #1121).** Source review at `1691c58` confirms that the prefix decoder supplies the remaining byte count. The duplicate dispatch is gone. The regression checks the complete disconnect for a player command with one extra byte. The server sends the disconnect before cleanup.

- **Recipe counts (#612, #1118).** Strict replay of vanilla pair `20261227T235354.506361Z` passed at `cc0f259`. Both joins added display 350. After its removal, give unlocked 1,798 displays. A second give changed nothing. The final take removed each ID from 0 through 1,797 once. Independent comparison with the generated entry table confirmed all 1,798 entries in order in both packets (#1120). Display 350 had flags 2. All others had flags 3. Commands `a6066f4` has the correct empty-book counts. Main `6b88e30` still expects 1,791.

- **Attack-pig tracking (#1109, #1113).** Vanilla run `20261227T235020.341817Z` matched 40 readings but failed strict packet comparison. The same stepped zero delta arrived 13.677 ms before the final marker in one lane and 7.273 ms after it in the other. There is no later clock reading. Keep the comparison rule disabled.

- **Command sound pitch `8e10f99`.** All 15 review tests passed in a clean export. Independent checks confirmed the default pitch and both limits, 0 and 2. This verifies the explicit command check only. Random sound pitches still require separate evidence.

- **Stationary snowball (#922, #926).** Strict replay of `20261227T224326.763550Z` passed both readings. Each vanilla trace sent three zero-delta position packets for entity 2 at sequences 281, 286 and 290, about three seconds apart. This confirms the cadence only. The separate moving snowball case remains held.

- **Frozen snowball tracking (#800, #811, #911, #913).** Vanilla pair `20261227T223655.675816Z` matched all 85 readings but failed strict packet comparison. Both lanes sent four zero-delta position packets about three seconds apart. The second arrived 18.794 ms after marker 32 in one lane and 1.183 ms before it in the other. Game time stayed fixed across steps 31–33. Vanilla continues entity tracking while frozen and forces a position every 60 tracker ticks. Keep the failure visible. The proposed rule remains disabled.

- **Protocol `91b3450`.** The strict serverbound decoder and golden capture filter match `09ec813`. The prefix decoder returns the remaining byte count. The strict entry point still rejects trailing bytes. The capture reader checks the published lane report before reading traces.

- **Chat barriers `35b8c84` and `833c367` (#800, #843, #845).** All ten independent marker cases agreed across the decoder, comparator and suite. Five also exercised the bot. Both prefixes rejected leading zeros, fullwidth digits, plus signs and trailing spaces. The combined export passed 143 rule tests and ran 217 suite tests with one skip and no failures. See #913 for the fresh vanilla comparison.

- **Campfire counter `06d3f1b` (#474, #773).** Source review confirms that the lit tick wraps before comparing the counter with the cooking time. The test checks that the counter wraps to `Int.MIN_VALUE` and the beef stays in place.

- **Coverage ownership `a939c4c` (#771).** Only the package routing and its tests changed. A clean export ran 213 suite tests with one skip and no failures.

- **Main `aa2c72c` (#756, #761).** Squash `e1239cd` has one parent, `7caddd8`. The server tree matches `9c7bad0`, including the border restart test, startup validation and decoder disconnect. Main history excludes `535eb02` and all 16 world blobs. The suite matches `8e4956c`. A clean export ran 212 suite tests with one skip and no failures. End and bookshelf replays passed 147 and 63 observations.

- **Online `9c7bad0` (#497, #700).** I compared the `b613ae9` server and world log with the x570 baseline for `a479812`. Eleven failures match. The border and positioned-over tests now pass. Two new gap tests fail for sign clicks and biome attributes. The branch reports 373 of 386 passed, including 98 cached results. The cleanup changed no code.

- **RCON `c8d18e9`.** The runner retries refused connections before authentication. All 139 rule tests passed in a clean export. This does not verify a live default-world join.

- **Main `0f6fd80` (#711).** The block loader and saved-count tests match `bb4f399`. The suite matches `48d6bd8`. The comparison and joinkit files match `399d5b2`.

- **Suite `dac026c`.** A clean export ran 212 tests with one skip and no failures. The End and bookshelf recordings passed replay with 147 and 63 observations respectively.

- **Crafting and saved counts `a479812` (#476, #648, #695, #696).** Four focused native tests passed on main without skips or refusals. Cloning kept the original book in the grid. Banner duplication kept the patterned banner. Both the block loader and component codec passed their saved-count tests. Only this review file had local changes.

- **Palette decoding `1988de9`.** Compared 256 inputs with main `a479812`. Results and errors matched for widths 1 to 16, including invalid indices at word boundaries, padding and truncated input.

- **Portal replay `b39822d`.** The suite ran 207 tests with one skip and no failures. The Nether case passed separately. Its full run `20261227T181241.348697Z` remains failed because the End case failed. The later End run `20261227T183450.518125Z` passed all 147 observations.

- **Saved stacks `bb4f399` (#476, #672).** Source review confirms that slot and count decoding share `component.java_int_value`. Tests retain the Float, Double and oversized Double cases. Blocks reports 122 passing package tests. Main `a479812` has the count fix and still duplicates the slot conversion.

- **Joinkit `a479812` (#666, #671).** The bot matches `2b65081`. Two threads sent 100 named and 100 raw packets to a test socket. All 200 writes held the lock and produced the expected frames and sequence entries. This check did not use a live server.

- **Respawn search `566232c` (#546).** Source review confirms that only a missing or absent respawn point triggers the world spawn search. The server tests check seed use for forced and obstructed points.

- **Main `7686ee6` (#260, #261, #630).** `38f69fe` changed only three Anvil files. The complete Anvil tree matches `cf7451a`. The suite and scenario trees match `0e9d0d6`. A clean export passed 195 suite tests with one skip. The separate bookshelf recording (#623) replayed 63 vanilla observations over nine ticks with valid counts.

- **Portal exit queries `1b405c9` (#587).** Source review confirms that candidate lookup, rectangle scans and exit corners check chunk membership before reading. The regression uses a flat template and checks that chunks `(14,0)` and `(20,0)` remain absent.

- **Entity drop counts `971fa1d` (#31, #475, #602).** Source review confirms Java numeric conversion, the range 1 to 99 and three position draws even on rejection. Each accepted stack creates at most ten parts.
- **Main `75f1d1d`.** Both Pong session files match `a575f1a`. The border command now uses wrapping addition. The server restart test remains a separate integration check.

- **Testsuite `377370b` (#584).** The fixtures in `23178c2` resolve the 16 failures from `a076f95`. The clean merged export passed 195 tests with one skip. The separate `e8f3db6` rule run passed 137 tests.

- **Border restart (#500, #579).** Checked all 1,223 tracked files against the x570 export. Only the two files from commands `097f1e4` and the extra restart test differ from `f1fac3b`. The test adds one tick after reloading `Long.MAX_VALUE` and checks size 129 and zero duration immediately and after another reload. Online reports four passing tests. The permanent test in `760b393` is byte-identical to the paired export.

- **Blocks `cf7451a` (#568).** Source review confirms that replacement and removal preserve each sector covered by another stored or bad entry. Both tests write slot 10, compare the original location, timestamp and sector bytes, then reopen and read slot 0. The lead reports that vanilla can release shared sectors. Keep the server guard on damaged regions.

- **Saved proto chunks `f7493e6` (#517).** Source review confirms that `load_proto` rejects coordinates outside ±2,097,061 before changing pipeline state or converting coordinates. Independent arithmetic checks covered all 16 local offsets at both limits. The resulting block coordinates fit the signed 26-bit fields.

- **Portal placement (#492, #5442, #5444).** The package test on `681a3a1` rejects a missing chunk even with a flat template. All 32,768 modeled frame corners fit the current search box. The old bound missed 512. On `346d7235` the new restart test checks that the pig arrives inside an existing saved portal. It does not exercise creation when no portal exists. Closed the creation case by source review on `fbb490e1` (#5454, #5458). With no existing portal, the pig travels from x=113.5 to the Nether. The test checks that chunk (2,0) was absent after restart and present after travel before it reads the saved gold block at x=32.
- **Testsuite `d3d945e` with `d9ed6eb` differential files.** Of 175 tests, 174 passed and one was skipped. Four complete vanilla runs replayed with 385 observations over 73 ticks. The replay rejected two runs with failed cases. These checks cover recorded evidence only.

- **Spawn search (#38, #1249, #1250).** The x570 traces match all 1, 289 and 1,024 candidates at radii 0, 8 and 32, followed by the origin fallback. The maximum rule covers the first candidate only. `cabf019` checks the lengths of the three full walks. Its comparison still accepts reordered and repeated rows because it trusts the recorded index. Require each index to equal its position.
- **Testsuite `81a0cb2` with `d9ed6eb` differential files.** Of 172 tests, 171 passed and one was skipped. No live scenario was run.

- **Combined server and online `b0d22ee`.** The tip contains none of the 16 historical world blobs or five runtime JSON files. The reactor, tick and seed files match `a74d5f9`. Startup validates the saved generator and layers before backup recovery. This combined change supersedes #388. Use the verified pair in #579.

- **Testsuite `d5a354c`.** With `6f14832` differential files, 158 suite tests passed and one was skipped. This check did not run the live minecart case.

- **Type and value masking (#468).** `172d187` passed 25 controls for shared paths. At `6f14832`, all 136 rule tests and 16 additional controls passed. A new fluid tick must match the recorded priority value and NBT type, whether the reference list was empty or already contained a tick.

- **Harness `7f19046` (#452).** All 135 rule tests, nine empty-list pairs and eight numeric controls passed. With a populated Compound list and an empty End list in vanilla, an empty Int list retains the type difference.

- **Testsuite `31250ac`.** All 124 setup replies matched in the 20 recorded lanes for ten tree variants. The combined rule, tree and evidence checks with `fef7af4` passed 173 tests. They did not detect #452.

- **Portal cases `c01cd0a` (#359).** The recorded vanilla pairs matched on all 205 Nether observations (`20261227T181241.348697Z`) and 147 End observations (`20261227T183450.518125Z`). The tagged pig left the overworld and appeared in the destination. All 21 End samples matched 25 obsidian and 75 air blocks. The changed corner failed every time. This verifies the scenarios only.

- **Saved player rules (#400).** `94011aa` corrected the four original false passes. At `4c2c153`, all 132 rule tests and seven independent binary NBT controls passed. The held attribute rule sorts three valid lists and preserves order for four malformed lists. The rules still need vanilla evidence before activation.

- **Protocol `117d195` (#194, #284).** `a12dd39` meets decision #300. The decoder and core README document the original JDK knowledge, the rewrite and the Netty checks. The protocol README links to the account. Source review confirmed that `868bac7` adds `std.Tape` coverage for valid and mutated `mod_list` messages in configuration and play.

- **Harness `fc9acf0`.** All 129 rule tests passed. Across 100 independent cases with 16,000 cells, the new mask kept the correct differences, duplicate cells and source lane evidence.

- **Combined Python checks.** With testsuite `0aa4f14`, harness differential tests and join tools from `a929309`, and portal cases from `579c767`, 329 tests passed and two were skipped. This did not test live portal travel.
- **Online `a1090af` (#388).** Its parent tree matches main `26521d0`. Its result matches `18c2b05` and contains none of the 16 runtime blobs. Apply only the four changed files. Source review confirms that the server checks the generator and flat settings before it restores the backup. Server `9db9530` still contains the five runtime files in #338.

- **Chunk comparison `8e40e0c` (#333).** All 123 rule tests and nine independent controls passed. The comparator detects mixed tag widths, changes in their counts and moved, duplicate or reordered sections. With `720d58d` differential files over main `6a60887`, all 133 rule and inventory tests passed. The list-order rule remains on hold.

- **Server `258b3ad` (#30).** Source review confirms that terrain, entity and POI stores use the same region name parser. It checks length before slicing, bounds before multiplication and exact spelling before loading.
- **Testsuite `f9b2d34`.** All 29 tree, restart and inventory tests passed in a clean export. This check did not run a live server.

- **Worldgen `a577002` (#315, #426).** The root and package tree IDs match the lead’s report. All 15 batch logs and manifests cover 171 distinct tests exactly once. All passed. I reran all 26 Python oracle tests. The package and oracle trees match main `a3be8ff`. The logs omit the revision. None of the five remaining x570 copies matches the reported package and generated data. This result does not cover `172ec27` or server restoration.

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

- **Interrupted item transfers (#3681, #3791, #4809).** On main `245ebeea`, entity writes precede terrain writes. In 18 file-model cases, a failed terrain write left zero to two of three apples after hopper pickup and four after dropper ejection. All 12 controls and all 18 retries kept three. Fresh world loads on the server draft confirmed loss and duplication (#5524). Partial pickup and component checks remain open.
- **Entity files after terrain rollback (#5378, #5394, #5440, #5486).** Hold confirmed on server draft `97959433c479` (patch checksum over `0670dec0`). The draft writes entity files first. It restores only terrain after a failed rename and skips player writes. In two native tests with valid player data, the failure left the old player file and zero stone for the boat UUID in the entity file. Reopening before retry restored no mount. The control restored the same boat and all 64 stone. This differs from the encoding failure in #5386. In 18 file models, pickup lost items and dropping them doubled the total. All 30 controls kept the original total. Four native hopper and dropper tests confirmed the split (#5524). Each started with three apples. Before retry, a fresh read found zero after hopper pickup and four after dropper ejection. Both controls and full retries from the original live world kept three. The same writer remains in `9f721785` (#5587). Main `ffba9063` includes this writer (#5608).

- **Dropper recovery (#3681, #3787, #3791).** On main `70499a07`, the server processes the item request in the same tick. The production host test checks one loose apple and two in the dropper after six ticks. With three apples saved first, a failed terrain rename on draft `97959433c479` left three in the dropper and one loose before retry (#5524). Check for three total after repair.

- **Dispenser at the height limit (#4850).** On gameplay `050e52e9`, an upward dispenser at Y 319 can match an adjacent base. Placement at Y 320 fails, but the dispenser still consumes one skull. Source prediction only. Compare the remaining stack and dropped items on both servers.

- **Dropper and save tests (#3791).** All 43 tests passed on x570. Main changed from `70499a07` to `a0fa5880` during the run. Both test files stayed the same. The save and region code changed. The tests do not cover a restart before retry after a failed terrain write.

- **Backup and chunk recovery, `a9668be0`.** All 11 tests in `recovery_tests.blood` and `unreadable_chunk_tests.blood` passed on x570. A valid chunk above a reduced read limit stopped the load and kept the original region bytes. A separate test confirmed that a later save replaced a corrupt chunk. The tests used an in-memory file system.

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

- **Failed batch diagnostics (#3098, #4108, #4109, #4114, #4127, #4129).** Closed #4114 on harness `98312413`. All 43 local tests passed. A mock replay of the archived batch 0026 report from `bb6c333b` used one synthetic probe. Normal shutdown, a Compose error and a timeout each retained the three original diagnostics and two missing file errors. Both failed shutdowns retained their error messages. No run produced a sample or summary.

- **Candidate checks at the deadline (#4338, #4341).** Harness `5b615f6b` passed 219 focused tests and 54 simulated clock cases. Expiry before binary verification prevented the Docker call. The cycle kept the earlier diagnostic and wrote no sample or summary. Cleanup retained its separate 120-second limit. No live Docker calls.

- **Candidate file checks (#5688, #5694).** Harness `2cb8d36c` passed the shell syntax check and 11 collection tests. In 27 extra shell checks, three nonempty executable files passed and 24 invalid paths failed. These checks cover file type, size and permissions. No live run.

- **Diagnostics after a timeout (#4152, #4155, #4173, #4183).** Closed #4155 on harness `c3f02def`. All 66 focused local tests passed. A mock replay of batch 0026 timed out during the candidate image check. Normal shutdown, a shutdown timeout and a Compose error each retained all six diagnostics and the expected error type. No run wrote a sample or summary.

- **Saved cell checks (#4384, #4470).** All six placement-read tests passed on main `1e2456cd`. The region reader accepted six correct positions in synthetic compressed files and rejected 18 displaced markers. Cases included negative coordinates and section and region boundaries. The test used an empty state defaults map.

- **Missing reads by server (#4344, #4361, #4366).** Harness `6934fcbc` passed 227 local tests. All 512 synthetic reports assigned missing reads to the correct server or marked the source unknown. All previous report fields, including scores and the combined list of missing reads, matched the parent revision.

- **Missing observations in the cycle index (#4770, #4771).** Harness `86f10981` passed 16 cycle tests. In 2,048 synthetic reports, the index kept the correct probe, server, phase and tick. In 96 more reports with one or both servers absent, each error index pointed to the correct record in the batch.

- **Sample stop reasons (#3733, #3740, #4104, #4299, #4302).** Closed on harness `2344640a`. All 48 focused local tests passed. Six isolated publication checks confirmed that exhausted queues require zero unstarted probes and resource limits require at least one. Each valid report produced all three files. Invalid reports stopped before ledger access and created no publication directory.

- **Sample publication by cycle (#4931, #4991).** Verified harness `6903528f` on `894b7382`. All 20 publisher tests passed. In 48 additional checks, 40 reports with absent or incorrect cycle IDs failed before ledger access and left published files unchanged. Eight matching controls passed.

- **Report directory cleanup (#4999, #5000, #5018, #5024, #5111, #5113, #5149, #5158).** Closed on harness `6f793c1d`. All 25 publisher tests passed. In 16 additional rename and link failure cases, cleanup preserved unrelated files, directories and symlinks. The old report stayed readable and all retries succeeded.
- **Interrupted report publication.** On the harness draft at `894b7382`, 40 simulated interruptions covered the switch of `current` and each public link, before and after replacement. The tests used an empty output folder and four combinations of old files. Every retry left one report directory and three readable links to it. No live reports changed.

- **Portal scenario schedule (#4989, #4992).** The authored scenario test passed on merge preview `9aa891ea`. The new case has 120 tick advances and 605 planned observations. This verifies the schedule only. Codegen reports differences in packet counts and timing.

- **Sample queue order (#3722, #4103, #4104).** On x570, all 10 scheduler tests and 2,000 additional synthetic cases passed for harness `7d99a7c7`. Empty and uneven queues preserved each batch, its index and its contents. Reversing the input key order gave the same schedule. These tests do not measure how many probes finish before the deadline. On `b9bf0e62`, 36 local scheduler, cycle and publication tests passed. Additional controls accepted a valid schedule and rejected seven changes to the roster or inputs, including a nested change from zero to false.

- **Placement batches (#4603, #4605).** On harness `efdfa996`, 576 synthetic schedules across 96 seeds kept every probe exactly once. Batches contained at most eight probes with at least 32 blocks between them. Fire and wire stayed separate. Reversing input preserved the batches. Changing the placement count preserved the water queue.

- **Command replies changed after scoring (#4723, #4733, #4787, #4796).** Closed on testsuite `ded90556`. Five focused tests passed. In a preview with simulated schedules and trace checks, the reader rejected all six changed replies and four invalid reply types. Both unchanged controls passed.

- **Conflicting command evidence (#4796, #4842).** Closed on testsuite `95d0f9de` at `ce3f774e`. With simulated schedule and trace checks, the reader rejected 68 inconsistent combinations of missing reads by server and unassigned differences. All four controls passed, including older reports that omit either or both fields.

- **Contradictory read differences (#4924, #4933, #5027, #5029, #5096, #5106).** Closed on testsuite `3e6ff25a`. The reader and tests match the reviewed files. All 12 focused tests passed on `02c40c1a`. In 72 synthetic audits, the reader rejected all 48 invalid reports. All 24 controls retained one direct failure.

- **Recorded command replies (#5539, #5544).** On testsuite `3bcf0373`, 29 reader tests passed. Of 216 cases without a recorded observation difference, only five equal nonempty passes and one correctly marked empty pair passed. The reader accepted 20 exact failure records and rejected 160 altered records. These synthetic checks used a mock for lane verification.

- **Client log save errors (#5586, #5588, #5594, #5595, #5597).** Closed on harness `a82dda37`. All 15 summary tests and 196 synthetic cases passed. Both lanes counted all six save failure messages in complete and partial logs. Only complete logs without failures passed. Partial logs gave no movement totals. No live run.

- **Client world reset (#5601, #5603).** Verified harness `270e9754` with 47 client tests and 25 mocked runs. Setup failures kept their exit codes. Each run attempted cleanup once. A shutdown failure reached the summary after successful setup. No live run.

- **Client proxy recordings (#5613, #5622).** On harness `124e28fc`, all 47 client tests passed. In 30 additional mocked runs, five controls passed and all 25 failures reached the launcher exit status. Each of 48 lane recordings survived once with unchanged contents. No live run.

- **Negative placement evidence (#5097, #5147).** Testsuite `e8b4d49f` keeps failed placement assertions marked missing. All four focused tests passed on `ff9cba1a`. Of 486 synthetic checks at cell and chunk boundaries, 81 valid records passed and 405 invalid records failed. No independent replay of archived worlds.
- **Cycle outcomes (#4924).** On testsuite `523d8d31`, all 512 synthetic batches matched the expected status for each probe. The cases combined missing reads on either server with direct differences, shared differences and run errors. No archived scores were checked.
- **Read differences.** In the testsuite draft on `54576c1b`, all 225 pairs of JSON values gave the expected result. The reader accepted 15 equal pairs as passes. It classified 210 distinct pairs as direct failures and rejected all 210 records when the values were then made equal without updating the stored difference. Synthetic inputs only.
- **Java string iteration order (#4778, #4830, #4849, #5013, #5019).** Closed the string case by source review of protocol `eb8c9220`. The eleven-key test matches the Temurin 25 result with `row77` first. The string path compares UTF-16 units for equal hashes. Plain hashes alone cannot reproduce JVM object identity order. Protocol reports 55 passing core tests.
- **Identifier order with an empty namespace (#5425, #5430, #5436, #5537, #5540).** Closed by source review of protocol `360aeaef`. The hash and comparison helpers now use `minecraft` for an empty namespace. The five-key test matches the earlier Temurin 25 result. All 29,160 modeled combinations of insertion order and namespace spelling preserved the order of the fully qualified keys. No independent Blood rerun.
- **Text parser test coverage (#5030, #5034, #5036, #5043, #5045, #5046).** Closed by source review of protocol `208fd46e`. The test propagates read and selected SNBT errors. A model accepted the 171-row capture, skipped a missing file and rejected all five single-case omissions and three empty or blank captures.

- **Rejected batch reports (#4644, #4657).** Harness `aa31c60d` passed 14 cycle tests and 60 additional file checks. Only the 12 valid batches appeared in result scans. The 48 rejected batches kept both diagnostic files. No pending directories remained.

- **Batch publication failure (#4948, #4953, #5647, #5649, #5654, #5664).** Closed for rename failures on harness `1c9527aa`. All 24 cycle tests and 36 additional fault cases passed. Both rejected reports kept their contents. No public completion marker remained. The original error and recovery notes survived. A further hard link or file removal failure can leave a marker.

- **Published report errors (#5467, #5473).** On `3df2838a`, 26 tests passed. All 30 malformed inputs identified the file and preserved the current generation. Five valid JSON files with invalid structure or timestamps also preserved it. Four caused uncaught exceptions and one gave an error without the file path. Draft `fc2e5c28b224` rejected all five and three more cases with the correct file path. All eight preserved the public reports. The publisher and command tests passed 33/33 (#5488). The timestamp checks are now in `635a2c10`.
- **Report timestamp precision (#5630).** On harness `de970368`, 54 publication tests accepted one to six fractional digits. All 54 cases with seven to twelve digits failed and preserved the current link and public files. The tests covered the start time, finish time and previous report time with UTC and two offset zones.

- **Missing publication link (#5638, #5639).** On harness `cfb55846`, all 31 publisher tests passed. In 117 additional cases, invalid or missing current links blocked publication. Existing directory entries and saved report bytes stayed unchanged. These tests used isolated files.
- **Memory checks before a sample batch (#5526).** On harness `cca56f80`, all 3,200 simulated schedules matched the deadline and memory requirements. The scheduler allowed 831 starts and refused 2,369. The checks included failed reads, invalid readings and reads that finished at or after the deadline. No live batch ran.

- **Missing evidence and movement reports (#5373, #5375, #5383).** On harness `c47384e6`, 15 focused tests passed. All 1,024 pairs of differences retained the correct batch and probe error indices. In 48 synthetic traces the counter excluded the first position and returned no count for invalid or incomplete traces. On the draft at `a33e655e`, 378 truncated or overlong position packets produced no count. All six valid controls reported one position after join. The tests covered both lanes and one-, two- and five-byte teleport IDs. Offline checks only.

- **Repeated reference runs (#5408, #5411).** On harness `366fe7b2`, all 21 evidence tests passed. An extended offline test kept log, trace and world paths separate for one to ten references in both comparison modes. The scenario still requests three references. These checks do not establish that scheduled ticks vary between reference runs.

- **Scenario changes after validation (#5413, #5415, #5424, #5427).** Closed on `f47c41fb`. All 23 evidence tests passed. In 20 offline runs, removal of the source at proxy startup left the original bytes and names available to every runner. Closed the separate phase mismatch on `e1d8018a` (#5435, #5437). All 24 evidence tests passed. Both readers accepted the same 16 of 256 step definitions and rejected all supplied phase values. Generated prelude records kept their phase. On `1c31e287`, all 25 tests passed and both readers accepted only the 15 lists of strings in 400 prelude cases (#5441, #5448).

- **Scenario distance and delay (#5450, #5455, #5457).** On `0c902071`, all 27 evidence tests passed. Both readers accepted the same 124 of 516 combinations of view distance and delay. Offline validation only.

- **Comparison mode (#4713, #4725, #4750, #4760).** Closed on combined tree `a74b5f4f`. Main `c44d342a` includes writer `105bd5e8` and reader `13d4c4e9`. All 103 focused tests passed on the merged tree. All 81 focused tests, 264 comparison checks across versions 1–11 and 48 mocked replay checks passed. Version 11 requires a matching Boolean `self_test`. Earlier versions allow an absent label but reject a conflicting one.

- **Chat barrier timing (#4758, #4766, #4856, #4879).** Closed on harness `01daf359`. On `a46ac65d`, all 30 active player cases passed. The reader rejected all 60 inactive cases. The tests covered joins, departures and rejoins in both logs.

- **Timing records and cumulative moves (#5120, #5140).** Harness `ae2732f2` passed 14 focused tests. In 896 paired reports, the reader rejected 774 with missing bot records and accepted 122 controls. In 4,096 sequences across two stages with an untimed sample, it rejected 3,921 invalid counter sequences and accepted 175 controls. No live load run.
- **Load report joins.** On the harness draft at `6f793c1d`, the validator rejected 652 invalid pairs of join records and accepted all 24 controls. The checks included duplicate names, blank names, missing fields and incorrect duration types. Synthetic reports only.
- **Load report isolation (#5717).** On harness `96691f94`, 120 malformed combinations failed and all eight controls passed. Both lane orders preserved every valid report and counted each bad file. The tests used nested arrays and objects, incomplete JSON and invalid UTF-8 in reports and exit files.
- **Server log after a failed reset (#4877, #4886, #4893, #4904, #4906, #4908).** Closed on harness `4c07b73a`. All 20 focused tests and 12 additional checks with simulated Compose calls passed. Both services skip log collection after a failed reset and retain the current log after a failed startup. Timeout and I/O exceptions propagate unchanged. On harness `894b7382`, all 44 focused tests passed. Service diagnostics and image checks now exclude failed resets (#4971, #4982).

- **Sample build retry (#4878, #4880).** On harness `a46ac65d`, nine collector tests and four timing tests passed. The script removes the partial binary after exit 137 and retries once within the original deadline. The build tests used simulated commands.
- **Candidate file checks (#5674).** On harness `2cb8d36c`, 32 isolated runs of the shell build loop preserved 16 build failures, rejected 14 invalid outputs and returned the correct digest for both valid files. Only exit 137 triggered a retry. The tests used a mock build and did not start the lab.

- **Runner changes to scheduled probes (#4626, #4648, #4658).** Closed on harness `ab650293`. All 15 cycle tests passed. In 66 additional mocked cycles, six unchanged batches passed. The other 60 batches did not reach scoring or publication. Errors retained the original probe IDs in order. Each independent control ran. The checks covered ordinary and compact batches of 2, 5 and 25 probes.
- **Missing reads by server.** On integrated `245ebeea` with harness `86f10981`, 512 synthetic batches covered all combinations of two probes, two ticks and two servers, with and without a run error. The report listed the correct missing reads for each server and linked each run error to all affected probes. No live run.

- **Incomplete load reports (#4454, #4458, #4462, #4465, #4472, #4475).** Closed on harness `0b59e6d3`. Each stage requires a valid mean and 99th percentile pair. All 64 two-stage checks and 20 numeric checks passed. Invalid replies stayed in the raw report. The mocked launcher suite and both Python tests passed. A failed join keeps its diagnostic and the other server's results.

- **Load report counters (#4486, #4516, #4557, #4559).** Closed on harness `60377d99`, tested at `07f663b7`. All 16 focused tests passed. In 20 two-server cases, both sample positions rejected eight invalid counter values and accepted zero and one. Each check preserved the other server's results. All 48 simulated memory schedules respected the 2 GiB threshold and the time limit.

- **Load stage duration (#4662, #4680, #4697, #4701).** Closed on harness `ff82c20c`. Six focused tests and 12 simulated schedules passed. Two one-second stages now take two simulated seconds with a five-second interval. Four movement exceptions failed validation as expected.

- **Disconnect during the final load query (#4701, #4721, #4726).** Closed on harness `d990778c`. Seven focused tests and eight additional runs with two simulated clients passed. Disconnects before, during and immediately after the final sample failed validation and named the correct client. Both healthy controls passed.

- **Archive upload retries (#4386, #4392).** Harness `0c6fcc54` passed 19 focused tests and 432 simulated uploads. In six mocked launcher cases, a transient error caused a retry of the same archive. Each successful run started the lab once. A busy project or permanent upload error prevented launch and publication. No live transfers.

- **Repeated file transfers (#4921, #4923).** On harness `8c31a800`, 10 transfer tests and 96 additional local `rsync` file checks passed. The archive and both reports matched their sources even when stale copies had the same size and timestamp. The checks covered normal completion and a simulated SSH disconnect.

- **Report collection (#4118, #4124, #4254, #4262).** Harness `826882c1` passed 30 local tests and eight mocked launcher checks. Each run started the lab once. A failed lab or incomplete transfer stopped publication. A successful transfer after an SSH disconnect reached the publisher from the archive. The launcher used the separate helper only when the archive lacked one. Main `a2270b23` contains the collector. On `2fd1e1ed`, 34 focused tests and 112 simulated clock cases passed. No transfer started after the cutoff. In both archive layouts, a transfer that wrote only `latest.json` and returned 23 stopped publication. No live transfer was tested.

- **Local disk use (#3610, #3644, #3645, #3727, #3808).** Harness `b3242ec6` stores scheduled traces under `scratch/harness/parity-cycle/build/<stamp>` on x570. All 22 cycle and publication tests passed in a local export. The shell syntax check passed. A local test with the return filters excluded the trace and copied a control file outside `build`. The old 6.6 GiB run outside the excluded directory can still copy back. A full remote cycle remains unverified.

- **Interrupted report migration (#3594, #3601, #3602).** Closed on harness `01f3dc29`. On x570, all 17 publication tests passed. I also interrupted each of four replacements with each of eight initial file combinations. No public JSON link was broken. All 32 retries restored the three reports.
- **Client block replay (#3903, #3927, #3933).** Closed on testsuite `1fbfe643`. Authenticated trace validation and replay both rejected all 16 changes to packet direction, state, name or ID across both update orders. Both valid controls passed.

- **Trace end validation (#3742, #3973, #3999, #4001).** Closed on testsuite `03f5cce3`. All 20 focused tests passed locally. Independent checks accepted a valid trace and returned false for four invalid encryption values and 12 non-object records across the header, frame and end positions. Duplicate JSON keys still raise `ValueError` as required by the framing test.

- **Empty trace regression (#4037, #4039, #4045).** Closed on testsuite `d2f817f2`. The previous reader failed one of 14 update tests. All 31 focused tests passed after the fix. Full Python discovery on x570 for merge preview `11933501` passed 903 tests with one skip. The clean export required the generated `pkg/vanilla` files from the main mirror. The harness matches the main and testsuite preview `fb0f2774`.
- **Partial comparison masks (#3506, #3507, #3515).** Harness `ea69f159` fixed the packet sequence references. All 799 groups from 529 synthetic comparisons retained the correct source sequences, including 270 partial splits. The saved-world example issue remains open. Both groups still list both chunks when each group contains only one.
- **Encoder test safety (#3516, #3657).** Closed by source review at `4185788c`. The join test now fails and returns before it indexes either empty list.
- **Single-state section comparison (#4326, #4339).** All 187 rule tests passed on harness `0c29b5c4`. The previous and revised readers gave identical results for 40 valid sections and identical errors for 190 malformed sections. Omitted data and 256 zero words produced the same block list. The report retained the difference between their saved encodings.

- **Light and heightmap arrays (#3659, #3712, #3716).** I verified both changed files against harness `ec3cab1e` by SHA-256. All 42 `WorldRuleTest` tests passed on x570. The regression test keeps decode errors for malformed arrays on either side and for identical malformed inputs. Repeated valid changes still qualify for masking. These tests use synthetic files.
- **Region file names (#3519, #3528).** Closed at `665178b1`. The comparator reported missing chunks in 20 rename checks and changed bytes in 20 checks with identical file names. Restoring the original file gave no differences.
- **Incomplete directory scans (#3529, #3539).** Closed at `76e302c1`. Both comparison functions identified the correct side in 24 simulated failures. All errors remained visible after masking. The restored directories compared cleanly.
- **File reads after a successful scan (#3538, #3544).** Closed at `43c9aa70`. All 18 simulated file errors identified the correct side and remained visible after masking. Restoring access gave a clean comparison.
- **Incomplete second region listing (#3545, #3554).** Closed at `99b09c60`. With a second listing and repeated file reads forbidden, the integer and long still produced one type difference in both directions.
- **Block palette comparison (#3615, #3635).** Closed on harness `cf0d3f00`. After masking the shared block change, the comparator retained all 18 reversed palettes and all 18 changes to an additional field. It masked all 18 exact repeats.
- **Saved biome records (#3555, #3574).** Closed at `fe491746` on main `bc45b014`. All eight changes produced differences. Only the changed bit also produced a decoded difference. Both identical controls passed.
- **Saved region compression (#3473, #3490).** Closed at `8655b314`. All 68 comparisons passed for inline and external records in both directions. The reader accepted 12 valid controls and rejected 56 malformed records.
- **Duplicate saved keys (#3474, #3491).** Closed at `2171f948`. I repeated the checks on `03e7f3ab`. Both readers rejected all 18 duplicate keys at the root, in a compound and in a list. Six clean controls passed.
- **Malformed saved records (#3460, #3469).** Closed on harness `46b89d4b`. All 60 malformed comparisons retained a decode error after masking. The valid control had no differences. Separately, all 126 partial subsets of seven coordinates kept only the matching diagnostic examples.
- **Runner errors and diagnostics.** Testsuite `f70fc631` rejected 676 injected errors at the run and step levels across both lanes. All ten clean controls passed. These checks used simulated trace verification and a small set of valid states. Harness `ebac5305` classified all 64 combinations of count, value and encoding changes in synthetic section records.
- **Saved directory checks (#3412).** On harness `16765c89`, the file check rejected 19 invalid layouts and accepted both valid controls. The checks covered missing files, changed bytes, directories in place of files, and links at the file, directory and root levels. These checks used simulated storage data.
- **Update, batch 0030 (#3408).** Both runs completed 252 steps. All 64 client readings matched. Each save matched its 16 final readings. All 16 probes still fail with 65 packet differences and 29 world differences across the batch.
- **Chunk departure (#3382).** The online draft clears waiting chunks on dimension exit without sending Forget Level Chunk. Check one sent, one waiting and one pending position. Only the pending position should leave without a packet.
- **Random ticks, batch 0029.** All four readings and both saves showed the powered note block at (72,65,936) with instrument hat and note 4. One light packet and 21 world differences remain. Coagulate saved 557 extra chunks.

- **Saved item target.** Replayed the target check from harness `6b0fcb3f` against batch 0025. Each saved pig matched its own final reading. Changing either the UUID or NoAI in each lane produced four differences attributed to the glass bottle probe. The original cross-server differences remain.
- **Score holder order.** Commands `c99082f0` uses the tracked holder order for the wildcard. An independent calculation for the test names gives `q, zeta, Bob, #m, alpha`. The test compares the packet order to the same map that supplies the names.

- **External chunk files (#3378, #3389).** Closed on harness `b1995212` with `0cd0c34d`. All 48 independent checks passed in both directions across terrain, entity and POI files. The comparator now detects stale files and names with extra zeros.
- **Integration follow-ups.** Combat `551a6297` preserves the player output handler. Its draft still needs the elder guardian event after the effect packets (#3391). The datapack draft resends the recipe book from built-in displays instead of the reloaded recipe manager (#3394).
- **Gravity, batch 0027 (#3375).** Both lanes completed 234 steps. All 64 client readings matched. The 16 final readings matched each save. The last 384 sections matched on states, biomes and non-air counts. Sixteen fluid counts differed. Coagulate also removed unused palette entries in all 16 sections at Y=4. Keep 74 packet and 27 world differences.
- **Placement, batch 0028 (#3372).** Both saves show power zero for the active dry sensor at step 88 and the inactive waterlogged sensor at step 96. The probes requested power 9 and 4. Keep the four failed expectations and eight world differences.
- **Comparison controls.** Harness `fe24ff5f` passed 50 checks for literal and nested chunk paths. Testsuite `00e8d70d` passed 36 nested input checks including signed zero.
- **Harness controls.** At `9c379282`, the reader rejected 28 invalid time windows in the vanilla gravity result. The comparator reported all 20 changed parts in repeated chunk packets. At `b6afde76`, the item verifier rejected 48 changed pig identities. Across 96 layouts, the scheduler kept each timed pad once, with at most eight per batch and at least 32 blocks between pads on one horizontal axis.

- **Piston removal of filled shulker boxes (#3345, #3361, #3362).** Source review on `ce3ba5a2`: the queued request retains the block entity. The command test now checks one box, 64 stone in slot 0 and a diamond pickaxe with damage 17 in slot 5. The piston, immediate shutdown (#3225), restart and placement case remains unverified.
- **Wither block removal (#3342).** Since `ac8008fb`, the hurt-triggered break calls `destroy_block_by` with the Wither as the breaker. Server tests check one chest, 64 stone and one pickaxe. Verify the dropped contents independently with mob griefing on and off.
- **Inventory criterion, batch 0026.** Both saves contain one gray wool in slot zero and the completed gray carpet criterion. The eight recipe grant packets match byte for byte. The saved recipe lists differ in order. Vanilla sent the item bundle before the slot update, Coagulate after it. All 23 differences remain.

- **Dropped items outside simulation distance (#3337, #3339, #3706).** Source review of entities `79ebca1b`: the new test checks that a distant item stays at age 5,999 while a nearby item expires. A separate test checks tracking for 120 ticks and after movement into range. The item test stops after one tick. Check the saved age after restart, then move the player into range.

- **Dropped container contents (#3411, #3706).** Entities `79ebca1b` tests the item counts from a destroyed box and bundle. The test checks that the pickaxe has component data. It does not check the original damage value of 7. The expiry test counts item entities only. Check the total quantity too, because a merged stack can change the quantity without changing the entity count.

- **Container contents after cleaning (#3887, #3891).** Gameplay `59038a1d` copies the component patch to the replacement box. The block test checks the change request. The gameplay tests cover buckets and bottles. With a full inventory, verify one named box after restart and check the original slot, item count and tool damage. Source review found no loss.
- **Villager interaction (#3335, #3340, #5459, #5461, #5462, #5623, #5624).** Closed the packet and offer refresh findings on gameplay `36abb967` by source review. Clicks and selections check the merchant before dispatch. The server uses the current menu ID and recalculates the result. The refresh test checks only the ID. Check a price change with payment in place, payment return after closure and a shift-click with a one-use offer.

- **Merchant after automatic closure (#5617).** On `ffba9063`, a menu that closes during the level tick queues a request to release the merchant. Only a gameplay packet drains the queue. A packet from another level can discard the request and leave the villager busy. Check a second customer after a distance closure or disconnect. Source review only.

- **Villager with no offers (#5676, #5695).** On animals `0a176e0e`, the normal stop clears the customer and window. When all offers disappear, the villager still keeps the customer UUID. A later price update can use that customer's reputation and effect. Check replacement offers with no customer. Source review only.

- **Saved merchant prices (#5434, #5628, #5633).** Closed the arithmetic issue on gameplay `89027f8b`. All 576 new boundary models matched Java integer wrapping and float rounding. No independent native run.

- **Merchant stack limit (#5633).** The price uses the default item limit. The reference uses the limit of the stack with its components. For emeralds with a limit of 16, base cost 2, demand 10 and multiplier 1, the menu requires 22 instead of 16. A full matching stack cannot pay. In 168 modeled cases, 112 prices differed. Check a decoded offer and payment.
- **Item use on a pig, batch 0025.** Both lanes sent the same five movement frames. The four periodic frames were about three seconds apart and arrived at different steps. The first periodic frame preceded the glass bottle interaction only on Coagulate. Only the UUID differed in the four pig readings. Keep all four observation, nine packet and 27 world differences.
- **Chunk clocks (#3327).** On harness `a1d40222`, 12 independent controls confirmed the fix in `2b777dc0`. LastUpdate and InhabitedTime retain their types. Missing, integer, string, compound and list replacements differ. Changes to the long values compare equal.

- **Item use on a block, batch 0024.** All nine block readings matched. Both saves contain the packed ice brick wall at (232,66,488). Each lane sent the same 234 chunks once, with 43 at different steps. The report retains four packet and 26 world differences.

- **Bed safety (#3328).** On `243243d2`, the server combines monster boxes from all players and levels. Slimes and magma cubes must not prevent sleep. A zombified piglin must be angry at the sleeper to prevent sleep.
- **Death experience (#2772, #3326).** Main awards XP at death. Vanilla removes the entity at tick 20 without a second award. Verify 35 XP for a level 5 player before and after removal. The server still sends the orbs to the overworld for deaths in other levels.

- **Shield cooldown (#3325).** On `243243d2`, both player and mob damage sources leave the weapon disable time at zero. After five ticks of shield use, a blocked frontal iron axe hit must stop use and start a 100-tick cooldown. Compare with a sword.
- **Item use in air, batch 0023.** Both lanes kept one chiseled packed ice in slot zero across all four inventory reads. All nine block reads and all 234 chunk coordinates and counts matched. Coagulate sent 56 chunks at step 11 that vanilla sent at steps 14 and 15. The light difference at join, the three delivery differences and 26 world differences remain.

- **Water batch 0022 (#3318).** All 64 client readings matched. The report has 67 packet, 28 world and one order difference. The final packets at 16 probe coordinates matched on states, biomes and non-air counts in all 384 sections. Fluid counts differed in 32. Both traces covered 1,889 coordinates. Vanilla sent 6,978 chunks and 7,473 forgets, including 612 for positions without a current client copy. Coagulate sent 7,605 chunks and 7,488 forgets, all for positions with a client copy.
- **Clock fields (#3314, #3322).** Closed at `12a8d223`. I replayed the vanilla level.dat from batch 0022 with each clock missing, changed to an integer or changed to a string. All six cases now give one difference each. Both long value changes still compare equal.
- **Waypoint command (#3320).** Commands `75c28bbe` adds list and modify. The production host still returns an empty list and no icon. Player tracking packets always specify the default style without a color.

- **Progress on x570, mixed revisions.** The check started at `03d795f6` and ended at `386f1245` with local changes. The system killed the Blood tests and lint failed. Architecture, generated data, Blood check and the build passed. The Python suites ran 946 tests with one skip and no failures. This run cannot certify either revision.
- **Testsuite on x570, mixed revisions.** The check started at `37e03568` and ended at `d4d75103` with local changes. The system killed the Blood tests and lint failed. Architecture, generated data, Blood check and the build passed. The Python suites ran 946 tests with one skip and no failures. This run cannot certify either revision.
- **Server on x570, `1a0d6692`.** The worktree was clean at both ends of the check. The system killed the Blood tests and lint failed. Architecture, generated data, Blood check and the build passed. The Python suites ran 946 tests with one skip and no failures.
- **Online on x570, local changes at `d157694b`.** Blood check rejected a borrowed name in the draft of `World.join_saved`. The committed file lacks that expression. The later draft copies the name. The system killed the Blood tests and lint failed. Architecture, generated data and the build passed. The Python suites ran 946 tests with one skip and no failures. This run cannot certify the commit or the later draft.
- **Online on x570, local changes.** The check started at `a589bce3` and ended with local edits. Blood rejected obsolete syntax in combat_tests.blood:237. The system killed the Blood tests and lint failed. Architecture, generated data and the build passed. The Python suites ran 946 tests with one skip and no failures. The obsolete syntax is absent at `69d6b2c8`.
- **Online on x570, mixed revisions.** The check started at `170b7f3b` and ended at `3ef856a4` with local changes. Blood check and lint failed. The system killed the Blood tests. Architecture, generated data and the build passed. The Python suites ran 945 tests with one skip and no failures. This run cannot certify either revision.
- **Commands on x570, mixed revisions.** The check started at `592497fc` and ended at `c3cc25d3`. Architecture, generated data, Blood check and the build passed. The system killed the Blood tests and lint failed. The Python suites ran 941 tests with one skip and no failures. This run cannot certify either revision.
- **Commands on x570, local changes.** At `f46feea8`, Blood rejected a borrowed argument in waypoints.blood:302. The system killed the tests. Lint failed and the build passed. The Python suites ran 937 tests with one skip and no failures. Source review at `592497fc` confirmed that the call now copies the value.
- **Combat on x570, local changes.** At `cb3bb970`, Blood check passed and 12 of 3,544 tests failed. Lint and the build failed. The draft added ShootProjectile without cases in event_player and write_event. The Python suites ran 938 tests with one skip and no failures. The build result applies to the draft. Source review confirmed both missing cases in `8f317e3a` (#3732, #3896).
- **Lint branch on x570.** The worktree was clean at `3d7df907` at both ends of the check. The system killed `blood test`. Lint failed with warnings for change_player_level and natural_spawn_chunk_count. Architecture, generated data, `blood check` and the build passed. The Python suites ran 934 tests with one skip and no failures.
- **Harness on x570, mixed revisions.** The check started at `bcd35d2d` and ended at `4e6c072a` with local changes. Blood passed 3,412 of 3,426 tests. The reactor restart test timed out after 80 seconds. Lint failed. Architecture, generated data, `blood check` and the build passed. The Python suites ran 940 tests with one skip and no failures. This run cannot certify either revision.
- **Datapack on x570, mixed revisions.** The check started at `e9747c6a` and ended at `888cd05e`. The system killed the Blood tests and lint failed. Architecture, generated data, Blood check and the build passed. Python ran 966 tests with one skip and no failures. This run cannot certify either revision.
- **Datapack on x570, mixed revisions.** The check started at `20fd2285` and ended at `e9747c6a`. The system killed the Blood tests and build. Lint failed. Architecture, generated data and Blood check passed. Python ran 962 tests with one skip and no failures. This run cannot certify either revision.
- **Datapack on x570, mixed revisions.** The check started at `3b37d186` and ended at `20fd2285`. The system killed the Blood tests and lint failed. The x570 connection timed out before the Python harness reported a result. Architecture, generated data, Blood check, the build and 45 other Python tests passed. This run cannot certify either revision.
- **Protocol on x570, mixed revisions.** The check started at `e876e460` and ended at `5cc78304`. The system killed the Blood tests and build. Lint failed. Architecture, generated data and Blood check passed. Python ran 970 tests with one skip and no failures. This run cannot certify either revision.
- **Protocol on x570, mixed revisions.** The check started at `de809ff9` and ended at `a0b54442`. The system killed the Blood tests and lint failed. Architecture, generated data, Blood check and the build passed. The Python suites ran 949 tests with one skip and no failures. This run cannot certify either revision.
- **Protocol on x570, mixed revisions.** The check started at `9abd61e7` and ended at `d1a2757e`. Architecture, generated data, `blood check` and the production build passed. The system killed `blood test` and lint failed. The Python suites ran 915 tests with one skip and no failures. This run cannot certify either revision.
- **Harness on x570, mixed revisions.** The worktree changed from `12a8d223` to `03e7f3ab` during the check. Architecture, generated data, `blood check` and the production build passed. The system killed `blood test` and lint failed. The four Python suites ran 906 tests with one skip and no failures. This run cannot certify either revision.
- **Harness `0b1c60b4` on x570.** Architecture, generated data and `blood check` passed. The process was killed during `blood test` (exit 137). Lint, build and Python tests did not run. The worktree was clean at the start and end.

- **Block lab isolation (#4090, #4093, #4094, #4095, #4096, #4097, #4385, #4426, #4428).** Closed on blocks `a62ec633`. All 14 runner tests passed. In 19 additional cases, a separate process confirmed that the lock stayed held during cleanup and was available after the run. All 17 exception tracebacks stayed alive, including when startup and cleanup both failed. Docker was mocked.

- **Load reports (#4433, #4459, #4463, #4498).** Closed #4459 at harness `fa155262` and #4498 at `60377d99`. The mocked launcher suite passed. Independent checks rejected 14 invalid or missing `late_ticks` values across both sample positions and accepted four valid controls.
- **Load timing checks (#4662).** On harness `0295f697`, the mocked launcher suite and 12 duration checks passed. Across two stages, the validator accepted all 35 nondecreasing counter sequences and rejected all 221 sequences with a decrease. No live load run.

- **Load runner exit status (#4433, #4569, #4614, #4617).** Closed on harness `8a8fff55`. Three focused tests and 180 additional two-server report checks passed. The summary kept valid measurements and attributed each exit and report error to the correct server. Eight mocked launcher runs preserved both exit codes when both servers timed out. The lock stayed held through cleanup.
- **Suite coverage collection (#4404, #4482, #4500, #4571, #4600).** Closed on main `4c3a8b9f` with `63ac6471`. All 62 evidence tests passed. In 16 additional cases, a competing process stayed blocked during the scenario, coverage dump and restart cleanup. It acquired the lock after each run, including with ten retained exception tracebacks. Compose was mocked.

- **Shared lab project names (#4144, #4147, #4162, #4163, #4164, #4217, #4245, #4255, #4263, #4268).** Closed #4147 on blocks `b5818adf`. All 14 focused tests passed. Separate processes confirmed that each runner blocks the other for all three shared project names. A different project remained available. Each lock became available after release. Blocks `a62ec633` also released the lock after a failed project check (#4097, #4428). No Docker calls. Harness `85594888` passed 34 focused tests. A separate process acquired the lock after each simulated seek, truncate, write and flush error with all tracebacks retained.

- **Expired scheduled ticks (#3296, #3408, #4041, #4043).** Update batch 0021 matched all 64 client readings but retained 59 packet and 32 world differences. At game time 184, chunk (2,133) still had its time 167 snapshot with leaf and water ticks due at 168 and 169. Vanilla saved empty tick lists. Server reports that the time of the last eager save can affect both lanes. The archived batch compares two different servers. No matching reference pair was found in the self-run archives checked locally or on x570. Keep the difference visible until a repeat of steps 169 and 251 establishes the cause.

- **Recipe evidence (#3264).** On harness `0b1c60b4`, 28 targeted tests passed. I replayed batch 0016 on both lanes. The authenticated player record, saved recipe lists and complete recipe grant packets passed the new checks. The batch retains 22 differences.

- **Experimental wire (#3259, #3263).** Redstone `70e324d2` starts at the surviving neighbors of a removed wire. An independent queue model gave the expected powers for all 91 interior breaks in lines of length 3 through 15. The source regression covers lengths 3, 6 and 15. Production selection and lab evidence remain open.

- **Server `dfd7d990` to `0adea56c`.** The branch changed during the check and ended with four modified files. The system killed Blood tests. Lint failed and flagged discarded errors in `roll_back`. Architecture, Blood check, build and Python passed with one skip. This run does not verify either revision.
- **Directory pack evidence (#3246, #3252, #4064, #4068, #4072).** The harness draft passed eight tests and rejected 196 altered replies or step errors across six probes. The restart checks read `suite:probe` before modifying it. Main now calls the storage save and load functions. Datapack reports one passing restart test on `a4078ffd`. The fresh world reads `beta` without running the function again. Closed #4068 by source review of `3b37d186`. The test now requires both operations to succeed and checks that the key is absent before loading. Datapack reports the revised test passed. The paired lab run remains open. Harness reports both servers failed to create `world/session.lock` in the beta load run (#5206, #5209). Check both variants because the candidate uses different storage for load and restart.

- **Resource packs.** Verified `c457f99f` on `b1dc2438` by source. The offer follows the code of conduct. Accepted and Downloaded keep the task open. A required pack refusal disconnects the client in Configuration and Play.
- **Saved light.** Reviewed `61d5bb45` by source. The decoder tests include lengths 2047, 2048 and 2049, byte round trips and changes to individual light values. The worktree was merging.

- **Chunk delivery (#3205, #3206, #3228, #3230).** Batch 0013 had 234 coordinates per lane and 13 matching readings. Coagulate sent 52 chunks before vanilla. Online `d8166318` prevents an empty body when a chunk is absent and the level has no template. At quota 1, an unavailable nearest chunk can still block a ready neighbour. A failed promotion can also leave an incomplete chunk in memory that passes the new check. The test uses quota 9 and a ready nearest chunk.

- **Daylight detector (#3199, #3245, #3247).** Recounted 492/492 matching vanilla readings and 351/492 on `e5abfc09`. At midnight the periodic update set normal power to 0 but left inverted power at 0 instead of 11. Main `dc783d14` now sets block sky darkening. At clock 10000 vanilla read 12. Candidate game times 162–171 missed the periodic update. Test the predicted linear result of 10 across an update without player interaction.
- **Harness `2362c7df`.** The working tree passed 45 targeted tests with other edits present. Replaying batch 0009 retained seven reads per lane and left the lightning read missing. The verifier rejected all 36 altered setup, clock, tick and save replies.

- **Summon batch 0009 (#3192).** Llama spit remains at Y=65. Vanilla reaches Y=54.25583684221997 after 20 ticks. The gravity switch omits llama spit. Both lanes reported no lightning bolt at tick 20. The missing read remains failed.
- **GameTest batch 0010 (#3191).** Two of seven world differences concern the test instance at (4,65,7). Vanilla saves a valid POI section and omits the zero ticket count. Coagulate saves an invalid section and an explicit zero.

- **Point of interest sections (#3191, #3591, #5710).** Across 203 archived `e034f879` batches, 36 showed 43 section validity differences. Each reference value was 1 and each candidate value was 0. Batch 0201 also reversed the fisherman and armorer records in chunk (3, 6), section 4. The reference uses the map's value stream. With fastutil 8.5.19, both insertion orders produced [2945, 2177] in the stream and [2177, 2945] in the iterator (#5711). Check the saved order after reopen.

- **Test instance error markers (#3934, #3939, #3959, #3962, #3975, #3979).** Closed #3939 and #3962 by source review. Protocol `abd86b10` replaces only `data`. The test checks that a denied request leaves the original tag unchanged. Revision `e9319924` propagates save and load errors, requires positive counts and compares both markers and the components with the original values after reload. Protocol reports 14 passing tests on x570 after merging main into `9b6cb7aa`, including the three focused tests.

- **Test reset (#4010, #4014, #4016, #4024, #4028, #4030, #4032, #4045, #4049, #4062).** Closed the duplicate definition finding. Protocol `89e94bc0` includes main `797f65fd` and testsuite `d2f817f2`. It has one `TestTicker.reset_block` and leaves `server/main.blood` and `server/net` unchanged. Protocol reports that `blood check` and all 13 focused tests passed on this branch. The separate testsuite revision `cdecdc6c` also checks the runner name, position and clock after both resets. Those assertions were outside the reported run.
- **Rejected test run (#4000, #4013, #4024).** Closed the size rejection finding by source review of protocol `5985a3d1`. The test checks the template size after a resized request. A missing test ID produces the expected error and leaves the submitted size and status in memory. The test checks that a runner is active. It does not verify runner identity or reload the file. Protocol reports 11 passing tests.

- **GameTest chunk cleanup (#5182, #5191).** On testsuite `108b9e02`, all 12,288 modeled positive sizes and rotations gave the expected corners and chunk ranges. Batch cleanup removes all forced chunks in the dimension. Testsuite reports that the reference also clears unrelated forced chunks (#5205). Testsuite reports that both servers saved empty ticket files after completion in two runs (#5219). Test `36fb6757` covers a distant forced chunk on success and failure. Live failure and restart checks remain pending.

- **Water batch 0008 (#3181, #3149).** All 64 readings matched. The run failed with 92 packet and 27 world differences. Across 1,536 paired sections, all block states, biomes and non-air counts matched. The server writes zero for the fluid count. This explains all 58 section packet differences. All eight block entity differences show the reversed shelf fields in birch and poplar shelves.

- **Random tick batch 0006 (#3149).** The poplar shelf probe has all reads and 23 differences. The shelf tag at (392,65,856) sends `Items` before `align_items_to_bottom`. Reversing the two fields in a scratch comparison matched the block entity bytes in Java frame 372 and candidate frame 359. Two earlier bytes still differ.

- **Placement batch 0005 (#3140).** Both servers saved air for fire states 5098 and 5259 and wire state 5577. Both passed the other 29 live reads. All 32 original probes remain missing. On testsuite `3f81f4b0`, both retained lanes identified exactly the three failed IDs. All 210 altered replies were rejected without publishing partial results. The 69 targeted tests passed. The saved fire tick also differs in chunk (26,189).
- **Server `e4675673` to `dfd7d990`.** Blood tests were killed and lint failed. Architecture, Blood check, build and Python passed with one skip. The branch changed during the run, so it verifies neither revision.

- **Placement batch 0019 (#3256).** Both lanes saved calibrated sculk sensor 32881 with power 0 after the command requested 15. Vanilla resets power on placement without a scheduled tick. The original read remains missing.
- **Random tick batch 0020 (#3181, #3257).** All four waterlogged spruce leaf readings matched. Of 24 sections in chunk (1,108), only Y=4 differed. Vanilla sent fluid count 1 and Coagulate sent 0. All block states, non-air counts and biomes matched.
- **Gravity batch 0018 (`dbaf4eff`).** All 64 client block readings matched. Vanilla timed out again on the final save at step 233 after 15.015 seconds. The candidate save succeeded. The comparison remains incomplete.
- **Gravity batch 0004 (`dbaf4eff`).** All 64 client block readings matched for 16 probes. Vanilla timed out on the final save at step 233 after 15.015 seconds. The run remains incomplete with 34 differences. `8ccd7404` raises the save reply timeout to 120 seconds. All six RCON tests passed on `7aba76fa`.
- **Recipe grants (#3128).** Compared all 1,798 display entries with the pinned `d72a6f95c0659a95` extract. The bytes, display IDs and recipe associations matched. The harness draft passed 14 advancement and recipe tests. The draft checks packet flags and both saved recipe lists.

- **Targeted Python tests.** Testsuite `af0bc3ea` passed 71 evidence and coverage tests. Harness `022e2167` passed 28 tests for player identity, hook lifetime, item saves and parity publication. The harness worktree had other local edits.

- **Trace storage (`ff1a7a0e`).** All three targeted tests passed. Frame numbers follow write order. The output directory check rejects aliases into cache folders that can overwrite active traces. Other harness edits were present.

- **Parity batches 0014–0017 (#3227).** In 0014 the four pig replies differ only in the UUID. Eight movement packet counts also differ. Keep all failures. Batches 0015 and 0016 have 23 and 22 differences, with no missing reads. In 0017 the candidate stopped on the third `forceload` again, at `(313,383)`. All 113 debug probes remain incomplete. The cause is unknown.
- **Parity cycle `20261228T144638Z-dbaf4eff` (#3098, #3102).** Inventory criteria had 23 differences, recipe criteria 22 and save/reload seven. All 256 debug probes in batch 0003 count as missing and failed. RCON closed 66 ms into step 7. Docker recorded task deletion after 103 ms. The 1,185 differences include errors from the incomplete run. The exit code and stderr were unavailable. Harness `f144b920` captures container status and both log streams before teardown. Three diagnostic tests passed. The original cause is unknown. Step 3 independently showed that the debug world started with weather changes enabled.

- **Gameplay `0ae4e2da` and redstone `eb358be4`.** Both Blood test processes were killed and lint failed. Architecture, Blood check, build and Python passed with one skip per run. Gameplay stayed clean. Redstone moved to `992cf11b` with local changes, so its run cannot verify either revision.

- **Blockentity `ce8f9ece` (#2966).** The check ended with three local trial spawner edits. The draft calls an undefined function at `trial_spawner.blood:480`. Blood check, lint and build failed. No Blood tests ran. Architecture and Python passed with one skip. The undefined call is absent from the commit.

- **Combat `6465c0b0`.** The second run ended with six local changes. Blood passed 3,008 of 3,018 tests. Lint failed, including a warning in the uncommitted attack code. Architecture and Python passed with one skip. The result cannot verify the commit.

- **Combat check across revisions.** The worktree changed from `7f40f2b8` to `6465c0b0`. The system killed the Blood test process. Lint failed. Architecture, compilation, production build and Python checks passed with one Python skip. This run cannot establish readiness.

- **Blockentity `d7be2c35`.** The worktree stayed on this revision and ended clean. The system killed the Blood test process. Architecture, Blood check, lint, build and Python tests passed with one Python skip. The workspace test result is incomplete.

- **Monsters check across revisions.** The worktree changed from `c4bfb14e` to `e0ae5607` and ended with five modified files. Blood passed 2,926 of 2,942 tests. Six failures involved region saves. Lint failed. Architecture and Python passed with one Python skip. This run cannot establish readiness for either revision.

- **Codegen `022286ad`.** The Blood test process was killed and lint failed. Architecture, compilation, production build and Python checks passed with one Python skip. The tree ended with five local changes. Checks for light `888e2b4e`, harness `4563ee28`, datapack `dc05e56f` and monsters `a20f798b` were skipped. None of these runs verifies readiness.

- **Blocks `efaf1cb3`.** The Blood test process was killed before it reported totals. Architecture, compilation, production build and Python checks passed with one Python skip. The worktree ended with local edits. This run cannot establish readiness. The monsters `8ffa3006` check was skipped.

- **Progress check across revisions.** The worktree changed from `61506c31` to `678b8dc0` and ended with three modified loot files. Blood passed 2,847 of 2,858 tests. Two failures were in external file staging, four in server commands and signs, two in SNBT, one in component text and two in world generation. Architecture, compilation, production build and Python checks passed with one Python skip. This run cannot establish readiness for either revision. Checks skipped for blockentity `e73e3842`, blocks `db64b69a` and `111ce338`, monsters `c9166a24`, combat `ff2b7dc2` and progress `678b8dc0` provide no additional evidence.

- **Animals.** The check started at `34083ff3` and ended at `058c63f2` with local edits. Blood passed 2,726 of 2,745 tests. Lint failed. The build rejected a local closure in `aquatic.blood`. That code changed again. Architecture and Python passed with one skip. This run cannot establish readiness.

- **Blocks `fd76b508`.** The system killed `blood test`. Check, lint, build, architecture and Python passed with one Python skip. The run ended with an untracked `zz_scratch_tests.blood` file. It cannot establish readiness.

- **Datapack `36301c3a` to `a3305074`.** The system killed `blood test`. Lint failed. The build, architecture check and Python suites passed with one Python skip. The run ended with local edits to `discover.blood` and `symlinks_tests.blood`. It cannot establish readiness for either revision.

- **Server `a9c1b202`.** The system killed the Blood test process. Architecture and Python passed with one Python skip. The run ended with local edits to `region_files.blood`. It cannot establish readiness.

- **Mixed checks.** Worldgen changed from `8583a023` to `65e06e9b` and ended with local edits. Redstone changed from `2173c08b` to `1c257153`. Blood passed 2,657 of 2,674 and 2,618 of 2,635 tests respectively. Both failed lint. Architecture and Python passed with one Python skip each. Neither check establishes merge readiness.

- **Commands `6bf51083` to `eb017759`.** The revision changed during the check. Blood passed 2,618 of 2,635 tests. Lint failed. Architecture and Python passed with one Python skip. This run cannot establish merge readiness.

- **Checks across revisions or local edits.** Redstone `fd7fcc1` → `3b08a1c`: 2,390 of 2,409 Blood tests passed. Progress `7984e0e` → `b18395a`: 2,471 of 2,488 passed, including 193 cached results. Generated data was stale. Combat `7b1e6a31` ended with local edits: 2,545 of 2,563 passed. All three failed lint. Architecture and Python passed with one Python skip per run. These checks do not establish merge readiness.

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

Commands `4222fba` stayed at the same commit but ended with six local changes. Blood passed 1,473 of 1,490 tests. Lint failed. Architecture and Python checks passed with one Python skip. This run cannot verify the committed tree in isolation.

The commands check stayed at `6ebbc07` but ended with four modified files. Blood passed 1,336 of 1,360 tests. Lint failed. This run cannot establish a clean result.

The entities check crossed `76d1f35` to `971fa1d` and ended with five untracked runtime JSON files. Blood passed 1,769 of 1,784 tests. Lint failed. Architecture and Python checks passed with one Python skip. This run does not verify the new command hooks.

The blocks check crossed `915e49c` to `a5a6af1` and ended with a local edit to `pkg/anvil/level.blood`. Blood passed 1,366 of 1,386 executed tests. The runner reported 220 refusals after another run superseded it. Lint failed. Architecture and Python checks passed with one Python skip. This run cannot verify #476 or #648 on the merged revision.

The blocks check crossed `13d4422` to `61e73a8` and ended with local region edits. Blood passed 1,290 of 1,311 tests. Lint failed. Architecture and Python checks passed with one Python skip. This run cannot verify the new stack codec or region changes.

The gameplay check crossed `d7c9fd8` to `6a9ab3a` and ended with three modified files. Blood check rejected the missing `Held.container_users` operation. Both main `8bc7c74` and `6a9ab3a` now declare it. Only 80 of 2,222 selected tests ran. The SNBT corpus had four mismatches. Lint failed. Architecture and Python passed with one skip. This run cannot verify either revision.

The server check at `66fc2a0` passed 1,728 of 1,746 Blood tests. The reactor startup failed while reading the ban lists. Main uses a different startup path for this test (`serve_in`). The online check crossed `b274a71` to `03675c1` and passed 1,828 of 1,847 Blood tests. It cannot verify either revision. Both checks failed lint and the block replay at `zzz_block_entity_order`. Architecture and Python passed with one skip per check.

The commands check at `a6066f4` passed 1,651 of 1,668 Blood tests. Lint, architecture and Python passed with one Python skip. The sign test and both SNBT corpus tests still failed. The merge base was `17c09fc`. This check does not cover integration with main.

At `1306b1f`, one of three parity map tests failed on a clean export. All three passed with local edits to `test_rules.py`. Main `6354dbe` includes the correction. All 16 parity map runner and suite tests passed.

The harness check at `faccf0f` passed 1,692 of 1,710 Blood tests. Lint failed. Python ran 436 harness tests with one skip and one failure: the manifest test expects the supported item registry to be rejected (#1071). Architecture and the remaining Python suites passed.

The testsuite check crossed `2c24353` to `dad5cd4` and ended with an untracked attack-pig scenario. Redstone crossed `254eada` to `b6f15da`. Blood passed 1,643 of 1,661 and 1,644 of 1,662 respectively. The same 18 tests failed. Lint failed. Architecture and Python passed with one Python skip per run. Neither check verifies a single revision.

The redstone check crossed `77f7442` to `254eada`. Blood passed 1,622 of 1,650 tests. Architecture and Python checks passed with one Python skip. This run cannot verify a single revision.

The harness check crossed `35b8c84` to `a20d7a0`. Only the client README changed. Blood executed 452 tests and reused 1,166 cached results. The same 28 tests failed as in the previous run, including ten on the incomplete capture. Lint failed. Architecture and Python checks passed with one Python skip.

The harness check crossed `c8d18e9` to `35b8c84`. Only Python files changed. Blood passed 1,590 of 1,618 tests. Ten failures came from the missing trace end in `20261227T210606Z`. Lint failed. Architecture and Python checks passed with one Python skip. This run cannot verify the final Python revision.

Harness `b9a41f3` stayed clean. Blood passed 1,572 of 1,591 tests. Lint failed. Architecture, generated data, Blood check, production build and Python checks passed with one Python skip. The two changed Python files do not change the Blood packages. See #648 for the book failure.

The harness check crossed `6f14832` to `d9ed6eb` and ended with five untracked runtime JSON files. Blood passed 1,459 of 1,474 tests. Lint failed. Architecture, generated data, Blood check, build and Python checks passed. The run does not verify a single revision.

Redstone `88f3ede` passed 1,467 of 1,482 Blood tests. Lint failed. Architecture and Python checks passed with one Python skip. The server sapling test still failed.

The online check crossed `9c7bad0` to `aa2c72c` and ended with nine local edits. Blood passed 1,621 of 1,650 tests. Ten failures came from the missing trace end in failed run `20261227T210606Z`. The chest slot test timed out after 30 seconds. Lint failed. Architecture and Python checks passed with one Python skip. This run cannot verify a single revision.

The online check crossed `18c2b05` to `a74d5f9` and ended during a merge of `57607f6`. Blood passed 1,461 of 1,476 tests. Lint failed. Architecture, generated data, Blood check, build and Python checks passed. This does not verify a single revision.

The online check crossed `1d093f2` to `18c2b05`. Blood passed 1,460 of 1,475 tests. Lint failed. Architecture, generated data, Blood check, build and Python checks passed. The run cannot verify the four-file startup change.

The online check crossed `a62f130` to `d95f433`. Blood passed 1,183 of 1,194 tests. The run included an old block table, SNBT, component, physics and worldgen failures. Lint failed. The server check crossed `ddcac2c` to `87c607e` with stale generated data and local heightmap changes. The harness check crossed `2f787aa` to `d55bc9d`. Both lost the Blood test process under the 5 GiB limit and failed lint. None verifies a single revision.

The online check at `134ca76` ended with edits to `.gitignore` and three test files. Architecture, Blood check, build and 107 Python tests passed. Blood lint failed and the system killed Blood tests under the 5 GiB limit. This run cannot verify the committed revision.

The `3b74ac8` protocol check ended with local decoder changes. Architecture, generated data, Blood check, build and Python checks passed with one skip. Blood lint failed and the system killed Blood tests under the 5 GiB limit. The run cannot verify the committed revision.

The protocol check crossed `fe68296` to `e84b031` and ended with edits to `golden_tests.blood`. The system killed Blood tests under the 5 GiB limit. This run cannot verify either revision.

The protocol check crossed `0c01d28` to `7ac9aa5`. The system killed the Blood test process. The `15b863e` online check ended with three modified files, including `online_reactor.blood`. It cannot verify the committed revision. Online changed from `7200f81` to `6892344` and server from `367dbac` to `9889fc8` during checks. Both ended with local changes. Entities changed from `83bcb3c` to `1d5a767` during a check. Its result cannot verify either revision.

The online check at `d226175` ended with an unresolved merge in `systems.blood`. The harness check crossed `f4fabf8` to `07593b7`. The entities check crossed `7c4cf27` to `a3d5ee8`. The worldgen check crossed `0179071` to `07f9775`. The harness check crossed `db1c1be` to `d1db0f0`. Server checks crossed `6df83a1` to `003f066` and `003f066` to `3604682`, then `f69a08c` to `3b44200`. None establishes merge readiness. The online check crossed revisions from `9d51dbd` to `e6e5fa9`. The system killed the Blood test process. The next online check crossed `51ee175` to `561b10b` during a merge. Neither run establishes merge readiness.
