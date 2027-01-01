"""Offline controls for the authored End and Nether portal transfers."""

import unittest
from unittest.mock import patch

from harness.diff import parity_portals, plan
from harness.diff.parity_map import batch_report
from harness.suite import parity_map, scenario

SETUP = {
    "the_end": (
        "Marked 2 chunks in minecraft:the_end from [6, -1] to [6, 0] to be force loaded",
        "Successfully filled 25 block(s)", "No blocks were filled", "Successfully filled 25 block(s)",
        "Changed the block at 98, 110, -2", "Changed the block at 0, -59, 0", "Summoned new Pig"),
    "the_nether": (
        "Successfully filled 20 block(s)", "Successfully filled 6 block(s)",
        "Changed the block at 1, -58, 0", "Summoned new Pig"),
}
PRESENT = "Test passed. Count: 1"
ABSENT = "Test failed"
NO_ENTITY = "No entity was found"


class PortalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        registries = {"block": ["end_portal", "nether_portal"]}
        cls.probes = {p["details"]["destination"].split(":")[1]: p
                      for p in parity_map.world_probes("portals", registries, ("transfer",))}

    def lane(self, destination, arrival=2):
        probe = self.probes[destination]
        with patch.object(parity_portals, "manifest_probes", return_value=[probe]):
            case, owners = parity_portals.scenario([probe])
        self.assertEqual(case["name"], probe["details"]["case"])
        steps = plan.expected(case)
        result = {"scenario": case["name"], "server": "java-ref", "bots": {}, "steps": steps}
        setup = iter(enumerate(SETUP[destination]))
        expected = {}
        records = {}
        for row, step in zip(steps, plan.steps(case), strict=True):
            if row["phase"] == "prelude":
                if row["input"] == "time query gametime":
                    row["output"] = "The game time is 41 tick(s)"
                else:
                    _, name, value = row["input"].split()
                    row["output"] = f"Game rule {name} is now set to {value}"
                continue
            tick, field = step["note"]
            if field == "freeze":
                if "freeze_at" in step:
                    row["output"] = plan.frozen_reply(plan.FREEZE_TIME)
                else:
                    field = "weather"
                    row["output"] = plan.CLEAR_REPLY
            elif field in scenario.CONTROL_REPLIES:
                row["output"] = scenario.CONTROL_REPLIES[field]
            elif field == "setup":
                index, row["output"] = next(setup)
                records[index, field] = row
                continue
            elif field == "clock":
                row["output"] = f"The game time is {plan.FREEZE_TIME + tick} tick(s)"
            else:
                arrived = tick >= arrival
                pos = "[100.5d, 50.0d, 0.5d]" if destination == "the_end" else "[-11.5d, 37.0d, 9.5d]"
                output = {
                    "pig_overworld": ABSENT if arrived else PRESENT,
                    "pig_end": PRESENT if arrived else ABSENT,
                    "pig_nether": PRESENT if arrived else ABSENT,
                    "pig_pos": f"Pig has the following entity data: {pos}" if arrived else NO_ENTITY,
                    "pig_cooldown": "Pig has the following entity data: 300" if arrived else NO_ENTITY,
                    "portal": "Test passed", "dragon": ABSENT,
                    "platform_obsidian": "Test passed. Count: 25",
                    "platform_cleared": "Test passed. Count: 75", "control_changed_corner": ABSENT,
                }[field]
                row["output"] = output
                expected.setdefault((probe["id"], "live", tick), {})[field] = output
            records[tick, field] = row
        self.assertEqual([key[2] for key in expected], probe["details"]["ticks"])
        return records, expected, lambda: parity_portals.observations(case, owners, result)

    def test_transfer_steps_match_the_authored_cases(self):
        for probe in self.probes.values():
            area, name = probe["details"]["case"].split("--")
            source = next(c for a, n, c in scenario.authored("fast") if (a, n) == (area, name))
            original = scenario.compile_case(area, name, source)
            with patch.object(parity_portals, "manifest_probes", return_value=[probe]):
                case, _ = parity_portals.scenario([probe])
            self.assertEqual(case["steps"][2:], original["steps"][1:])

    def test_shifted_origin_rejects_the_transfer(self):
        for destination in SETUP:
            records, _, observe = self.lane(destination)
            for (tick, field), record in records.items():
                if field == "clock":
                    record["output"] = f"The game time is {plan.FREEZE_TIME + tick + 1} tick(s)"
            with self.assertRaisesRegex(ValueError, "wrong portal clock"):
                observe()

    def test_complete_transfers(self):
        for destination in SETUP:
            for arrival in (1, 6):
                with self.subTest(destination=destination, arrival=arrival):
                    _, expected, observe = self.lane(destination, arrival)
                    self.assertEqual(observe(), expected)

    def test_manifest_identity_and_isolation(self):
        for probe in self.probes.values():
            details = probe["details"]
            with patch.object(parity_portals, "manifest_probes", return_value=[probe]):
                for rows in ([probe, probe], [probe | {"id": "other"}],
                             [probe | {"details": details | {"destination": "minecraft:overworld"}}],
                             [probe | {"details": details | {"ticks": details["ticks"][:-1]}}]):
                    with self.subTest(probe=probe["id"], size=len(rows)), self.assertRaises(ValueError):
                        parity_portals.scenario(rows)

    def test_transfer_tick_must_match_the_reference(self):
        for destination, probe in self.probes.items():
            _, _, vanilla = self.lane(destination, 2)
            _, _, candidate = self.lane(destination, 3)
            lanes = {"java-ref": vanilla(), "coagulate": candidate()}
            report = batch_report([probe], lanes, [])
            self.assertEqual(report["parity"][0]["status"], "fail")
            self.assertEqual([d["tick"] for d in report["differences"]], [2])

    def test_clocks_setup_and_controls(self):
        for destination in SETUP:
            records, _, observe = self.lane(destination)
            for index in range(len(SETUP[destination])):
                with (self.subTest(destination=destination, setup=index),
                      patch.dict(records[index, "setup"], output="Unknown command"), self.assertRaises(ValueError)):
                    observe()
            for tick, field, output in ((0, "freeze", "The game is frozen"), (0, "weather", ""),
                                        (0, "arena", "No chunks were marked"),
                                        (1, "advance", "Stepping 2 tick(s)"),
                                        (2, "clock", "The game time is 43 tick(s)"),
                                        (2, "clock", "The game time is 044 tick(s)")):
                with (self.subTest(destination=destination, field=field, output=output),
                      patch.dict(records[tick, field], output=output), self.assertRaises(ValueError)):
                    observe()

    def test_pig_must_transfer_once(self):
        for destination, target in (("the_end", "pig_end"), ("the_nether", "pig_nether")):
            records, _, observe = self.lane(destination)
            for tick, field, output in ((1, target, PRESENT), (1, "pig_overworld", ABSENT),
                                        (2, target, "Test passed. Count: 2"), (2, "pig_pos", NO_ENTITY),
                                        (2, "pig_pos", "Pig has the following entity data: [1d, 2d, 3f]")):
                with (self.subTest(destination=destination, field=field, tick=tick),
                      patch.dict(records[tick, field], output=output), self.assertRaises(ValueError)):
                    observe()
            for arrival in (0, 100):
                _, _, invalid = self.lane(destination, arrival)
                with self.subTest(destination=destination, arrival=arrival), self.assertRaises(ValueError):
                    invalid()

    def test_nether_portal_and_cooldown(self):
        records, _, observe = self.lane("the_nether")
        with patch.dict(records[0, "portal"], output=ABSENT), self.assertRaises(ValueError):
            observe()
        for value in ("-1", "0300", "300s", "300.0", "unknown"):
            with (self.subTest(value=value),
                  patch.dict(records[2, "pig_cooldown"], output=f"Pig has the following entity data: {value}"),
                  self.assertRaises(ValueError)):
                observe()

    def test_end_platform_controls(self):
        records, _, observe = self.lane("the_end")
        for field, output in (("dragon", PRESENT), ("platform_obsidian", "Test passed. Count: 24"),
                              ("platform_cleared", ABSENT), ("control_changed_corner", "Test passed. Count: 25")):
            with self.subTest(field=field), patch.dict(records[2, field], output=output), self.assertRaises(ValueError):
                observe()
