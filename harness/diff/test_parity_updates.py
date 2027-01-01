"""Controls for timed block changes."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import parity_lab, parity_map, plan
from harness.diff.parity_fixtures import flat_steps

SAND = "minecraft:sand"
AIR = "minecraft:air"


class UpdateTest(unittest.TestCase):
    def setUp(self):
        report = patch("harness.joinkit.decoders.blocks_report", return_value={"names": {0: AIR, 1: SAND}})
        report.start()
        self.addCleanup(report.stop)
        self.probe = {"id": "block/1/gravity", "entry": SAND, "class": "SandBlock",
                      "registry": "block", "variant": "gravity", "pos": [8, 65, 24],
                      "details": {"seed": 123456789, "ticks": [0, 1, 4, 20], "client": True,
                                  "state": SAND, "state_id": 1}}

    def lane(self, probe):
        scenario, owners, observe = parity_lab.prepare([probe])
        steps = flat_steps(scenario)
        tick = 0
        joined = False
        for step in steps:
            command = str(step["input"])
            if command.startswith("tp Probe "):
                step["output"] = "Teleported Probe to 12.500000, 68.000000, 24.500000"
            if command.startswith("tick step "):
                tick += int(command.split()[-1])
            if command == "time query gametime":
                step["output"] = f"The game time is {tick + plan.FREEZE_TIME} tick(s)"
            if step["kind"] == "client_block":
                step["output"] = SAND if tick < 4 else AIR
            if step["kind"] == "leave":
                step["output"] = "left"
            if step["kind"] == "join":
                step["output"] = {"spawned": True, "whitelist": "Added Probe to the whitelist"}
                joined = True
            if joined:
                step["end_game_time"] = f"The game time is {tick + plan.FREEZE_TIME} tick(s)"
        return steps, lambda: observe(scenario, owners, {"steps": steps})

    def test_invalid_setup(self):
        steps, observe = self.lane(self.probe)
        for step in steps[:len(plan.PRELUDE)]:
            with patch.dict(step, output="Unknown command"), self.assertRaisesRegex(ValueError, "prelude"):
                observe()

    def test_placement_requires_the_registered_pad_and_setup(self):
        probe = dict(self.probe, variant="placement", id="block/1/placement",
                     details=dict(self.probe["details"], client=False, ticks=[0]))
        parity_lab.prepare([probe])
        with self.assertRaisesRegex(ValueError, "wrong block pad"):
            parity_lab.prepare([dict(probe, pos=[8, 64, 24])])
        with patch.object(parity_lab, "verify_save") as saved, self.assertRaisesRegex(ValueError, "step 0"):
            parity_lab.verify_block_lane(Path("."), [probe], {"scenario": "placement", "server": "java-ref",
                                        "bots": {}, "steps": []}, "java-ref", [], {})
        saved.assert_called_once()

    def test_timed_lane_requires_authenticated_packet_replay(self):
        from harness.suite.test_update_reads import sample

        rows, result = sample("gravity")
        with tempfile.TemporaryDirectory() as folder, patch.object(parity_lab, "verify_save") as saved, \
                patch("harness.suite.update_reads.block_states", return_value={SAND, AIR}):
            trace = Path(folder) / "traces/Probe.jsonl"
            trace.parent.mkdir()
            trace.write_text("")
            with self.assertRaisesRegex(ValueError, "incomplete authenticated trace"):
                parity_lab.verify_block_lane(Path(folder), rows, result, "java-ref", [], {})
            saved.assert_called_once()

    def test_client_required_for_timed_block_reads(self):
        for variant in ("update", "gravity", "water", "random_tick"):
            probe = dict(self.probe, variant=variant, id=f"block/1/{variant}")
            for flag in (False, None, 1, "true"):
                with self.subTest(variant=variant, flag=flag), self.assertRaises(ValueError):
                    parity_lab.prepare([dict(probe, details=dict(probe["details"], client=flag))])

    def test_other_pad_or_failed_teleport_rejects_read(self):
        with self.assertRaisesRegex(ValueError, "wrong block pad"):
            parity_lab.prepare([dict(self.probe, pos=[24, 65, 8])])
        steps, observe = self.lane(self.probe)
        teleport = next(s for s in steps if str(s["input"]).startswith("tp Probe "))
        teleport["output"] = "Teleported Probe to 24.500000, 68.000000, 8.500000"
        with self.assertRaisesRegex(ValueError, "failed teleport"):
            observe()

    def test_gravity_checks_support_and_final_air(self):
        steps, observe = self.lane(self.probe)
        commands = [s["input"] for s in steps]
        self.assertLess(commands.index("setblock 8 64 24 minecraft:air"), commands.index("tick step 1"))
        reads = observe()
        self.assertEqual(list(reads), parity_map.planned_reads(self.probe))
        self.assertEqual(list(reads.values()), [SAND, SAND, AIR, AIR])
        with tempfile.TemporaryDirectory() as folder, patch.object(parity_lab.anvil, "read_chunks", return_value={}), \
                patch.object(parity_lab, "saved_state", side_effect=[AIR, SAND, None]):
            diffs = []
            for count in range(3):
                parity_lab.verify_save(Path(folder), [self.probe], "java-ref", diffs, reads)
                self.assertEqual(len(diffs), count)
            self.assertEqual(diffs[0]["expected"], AIR)
            self.assertEqual(diffs[0]["tick"], 20)
            report = parity_map.batch_report([self.probe], {"java-ref": reads, "coagulate": reads}, diffs)
            self.assertEqual(report["missing_reads"], [(self.probe["id"], "save", 20)])

    def test_update_changes_neighbour_before_ticks_one_and_four(self):
        probe = dict(self.probe, variant="update", id="block/1/update")
        steps, observe = self.lane(probe)
        commands = [s["input"] for s in steps]
        indices = [commands.index(f"setblock 9 65 24 minecraft:{state}") for state in ("redstone_block", "air")]
        self.assertEqual([commands[i + 1] for i in indices], ["tick step 1", "tick step 1"])
        self.assertLess(indices[0], commands.index("tick step 2"))
        self.assertLess(commands.index("tick step 2"), indices[1])
        self.assertEqual(list(observe()), parity_map.planned_reads(probe))

    def test_water_source_has_support_and_must_be_verified(self):
        probe = dict(self.probe, variant="water", id="block/1/water")
        steps, observe = self.lane(probe)
        commands = [s["input"] for s in steps]
        source = commands.index("setblock 9 65 24 minecraft:water")
        self.assertLess(commands.index("setblock 9 64 24 minecraft:stone"), source)
        self.assertEqual(commands[source + 1:source + 3],
                         ["execute if block 9 65 24 minecraft:water[level=0]", "tick step 1"])
        self.assertEqual(list(observe()), parity_map.planned_reads(probe))

    def test_compact_batch_keeps_tick_barriers_and_one_teleport(self):
        from harness.diff import parity_updates
        from harness.suite.block_pads import CAPACITY, compact_batch
        from harness.suite.test_block_pads import compact_lane

        for variant in parity_updates.VARIANTS:
            rows = compact_batch([self.probe | {"id": f"block/{i}/{variant}", "variant": variant,
                                  "details": self.probe["details"] | {"state_id": i}} for i in range(CAPACITY)])
            case, owners = parity_updates.scenario(rows, compact=True)
            steps = plan.steps(case)
            reads = [owners[i] for i, step in enumerate(steps) if "client_block" in step]
            self.assertEqual(reads, [row["id"] for row in rows] * 4)
            self.assertEqual([step["settle"] for step in steps if step.get("rcon", "").startswith("tp ")], [2])
            self.assertTrue(all(step["settle"] == 0 for step in steps if "client_block" in step))
            with self.assertRaisesRegex(ValueError, "compact block positions"):
                parity_updates.scenario(rows[::-1], compact=True)
            if variant == "random_tick":
                records = compact_lane(rows)["steps"]
                self.assertEqual([(s["kind"], s["input"]) for s in plan.expected(case)],
                                 [(s["kind"], s["input"]) for s in records])

    def test_random_ticks_start_after_initial_read_on_one_pad(self):
        probe = dict(self.probe, variant="random_tick", id="block/1/random_tick")
        steps, observe = self.lane(probe)
        commands = [s["input"] for s in steps]
        speed = commands.index("gamerule random_tick_speed 3")
        self.assertLess(commands.index(["Probe", 8, 65, 24]), speed)
        self.assertEqual(commands[speed + 1], "tick step 1")
        self.assertEqual(list(observe()), parity_map.planned_reads(probe))
        steps[speed]["output"] = "Unknown game rule"
        with self.assertRaises(ValueError):
            observe()
        with self.assertRaisesRegex(ValueError, "one pad"):
            parity_lab.prepare([probe, dict(probe, pos=[8, 65, 40])])

    def test_failed_setup_or_clock_drift_rejects_lane(self):
        for command in ("execute if block 8 65 24 minecraft:sand", "setblock 8 64 24 minecraft:air",
                        "tick step 3", "time query gametime", ["Probe", 8, 65, 24]):
            steps, observe = self.lane(self.probe)
            step = next(s for s in steps if s["input"] == command and s["phase"] == "steps")
            step["output"] = "The game time is 200 tick(s)" if command == "time query gametime" else AIR
            with self.assertRaises(ValueError):
                observe()

    def test_client_barrier_must_match_the_frozen_window(self):
        steps, observe = self.lane(self.probe)
        last = next(s for s in reversed(steps) if s["kind"] == "client_block")
        for clock in (None, "The game time is 42 tick(s)"):
            last["end_game_time"] = clock
            with self.assertRaisesRegex(ValueError, "wrong client clock"):
                observe()

    def test_barriers_required_from_join_through_save(self):
        steps, observe = self.lane(self.probe)
        joined = next(i for i, step in enumerate(steps) if step["kind"] == "join")
        for step in steps[joined:]:
            if step["kind"] == "client_block":
                continue
            for clock in (None, "The game time is 023 tick(s)", "The game time is 999 tick(s)"):
                with self.subTest(step=step["step"], clock=clock), patch.dict(step):
                    if clock is None:
                        del step["end_game_time"]
                    else:
                        step["end_game_time"] = clock
                    with self.assertRaisesRegex(ValueError, "barrier outside frozen window"):
                        observe()

    def test_tick_step_can_be_in_progress_only_until_wait_finishes(self):
        steps, observe = self.lane(self.probe)
        index = next(i for i, step in enumerate(steps) if step["input"] == "tick step 16")
        steps[index]["end_game_time"] = f"The game time is {plan.FREEZE_TIME + 10} tick(s)"
        self.assertEqual(list(observe()), parity_map.planned_reads(self.probe))
        steps[index + 1]["end_game_time"] = f"The game time is {plan.FREEZE_TIME + 10} tick(s)"
        with self.assertRaisesRegex(ValueError, "barrier outside frozen window"):
            observe()

    def test_unknown_or_unloaded_client_state_is_missing(self):
        steps, observe = self.lane(self.probe)
        last = next(s for s in reversed(steps) if s["kind"] == "client_block")
        for value in (None, "123", "minecraft:unknown"):
            last["output"] = value
            self.assertEqual(list(observe()), parity_map.planned_reads(self.probe)[:-1])
