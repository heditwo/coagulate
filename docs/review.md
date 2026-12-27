# Commit review

Base: `46832db`. This review includes untracked files. The working tree can change during a check.

**Hold the commit.** A failed save can lose pending chunk writes. The harness hides some stable block and sound differences. An empty command argument can cause an invalid slice. The list in `harness/known-differences.json` is empty.

## Checks

- Architecture: 0 problems.
- The reserved name in `walls.blood` and the duplicate `player_names` are fixed in source. The latest `tools/check.sh` failed at load time for check, test and lint. No Blood tests ran: `pkg/blocks/chorus.blood:110` and `pkg/blocks/vines.blood:80` use the reserved name `test`.
- Python discovery: 1 failure in 74 tests (`test_login_crypto`).
- Initial Blood run: check and lint failed. Of 925 tests, 848 passed, 10 failed and 67 were refused. The tree changed during the run. Repeat the full check after the fixes.
- Failed tests include the wall connection in `zz_doors`, command sessions and parsing, 14 component vectors, entity metadata, equipment, container slots and the generated default component SNBT round trip. The leads received the file and line references.

## Open findings

| Area | Evidence and required change |
|---|---|
| Commands: process safety | **Blocker.** In `pkg/commands/args_resource.blood:392–394`, an empty string gives a missing colon the value zero. The parser then takes `text[1..]` from an empty string. Line 418 accepts a type tag from input. Handle an absent colon separately. Add an empty-string regression test and parser property tests. This finding is from code review. |
| Server: data loss | **Blocker.** `server/game_chunks.blood:132–138` marks chunks clean before the write. `server/game_save.blood:71` removes the pending copies before I/O. An error can leave an unloaded chunk with no pending retry. Keep the queue until success. At `server/persist.blood:332,341,347`, reject an unreadable region, propagate chunk write failures and retain the external file until the region update succeeds. Test retry and restart after a failed save. |
| Harness: world comparison | **Blocker.** In a synthetic test, `harness/diff/compare_runs.py:348–375` suppressed a stable block difference at (20, 10, 20) because a different block at (18, 90, 18) varied in the same chunk. Compare individual positions. Add a negative control for this case. |
| Commands: layers | `pkg/commands/commands_packet.blood:7` builds wire bytes in L4. Only tests use this helper. Make it private to the test file. |
| Harness | `harness/diff/canon.py:237–239` removes pitch from all sounds. With the same seed (123), the comparator returned no difference for pitches 1.0 and 0.8. `coverage-world-fx.json:12` sets a fixed pitch. Compare it. Prove each random field separately with `--self` and add a test that detects a change to fixed pitch. |
| Login and chat | `harness/diff/selftest.py:364` uses invalid public key data. Use valid X25519 public key encodings. At `canon.py:340`, prove each packet rule separately. A change to a login key cannot prove that all chat session fields vary. |
| Server and redstone | `server/game/entity.blood:99–115` returns zero for entity counts and does not move entities with pistons. Use live queries and test a pressure plate in the server. Check that the level tick calls random block ticks. |
| Blocks | `pkg/blocks/random_ticks.blood:7–11` selects sections with unused palette entries and all direct sections. Check live states. Test the next random position after removal of the last ticking block. |
| Commands | `pkg/commands/number.blood:84` rounds the binary value. On x570, Temurin 25 with `Locale.ROOT` and `%.2f` gave 1.01 for 1.005 and 2.68 for 2.675. Correct the implementation and the 1.00 expectation in `number_tests.blood`. |
| World generation | `pkg/worldgen/density.blood` has 1,115 lines. Move the upsampling functions from line 823 into a separate file. This is below the automatic limit of 1,200 lines. |
| Gameplay and architecture | The damage formulas moved to gameplay. Remove the obsolete combat package from `docs/architecture.md:59,75` and `tools/check_architecture.py:17` when the move is complete. |

## Verification

- **Fixed in source: gameplay random numbers.** `pkg/gameplay/game.blood` uses `core.LegacyRandom`. The duplicate implementation is gone.
- **Fixed in source: data generation.** `tools/codegen/templates/golden_tests.blood` checks empty bodies, registry counts, duplicates and command count. `tools/codegen/gen.py` keeps a backup and restores it on a failed replacement.
- **Fixed: entity conversion.** The server uses `protocol.Writer.var_int` and propagates invalid component, modifier and metadata errors. `server/game/entity_wire.blood:10–15` checks the serializer and rejects trailing bytes. All three metadata paths propagate failure. The entity lead reports four tests passed and lint passed in isolation. The reviewer confirmed the source changes. The shared workspace stops before these tests run. See Checks.
- **Fixed: entity dependency.** The manifest and Blood sources in `pkg/entity` have no protocol dependency. The server converts `entity.Event` and `entity.DataValue` in `server/game/entity_wire.blood`. The entity lead reports 30 of 30 tests passed.
- **Fixed: missing component reader property tests.** `pkg/component/fuzz_tests.blood:40–70` now checks random inputs and consumed lengths for all four readers and truncation for component and template values. Verified by inspection.

There was no separate protocol codec change in the initial diff. This review does not establish full game parity.
