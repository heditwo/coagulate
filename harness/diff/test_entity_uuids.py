"""Rule entity_uuids: entity UUIDs by first appearance in RCON replies and saved entity regions."""

import unittest
from unittest.mock import patch

from harness.diff import canon, compare_runs, worldfiles

PIG = "Pig has the following entity data: {Health: 10.0f, UUID: [I; %s], Owner: [I; 1, 2, 3, 4]}"


def held_on():
    return patch.object(canon, "DISABLED", canon.DISABLED - {"entity_uuids"})


def held_off():
    return patch.object(canon, "DISABLED", canon.DISABLED | {"entity_uuids"})


class EntityUuidTest(unittest.TestCase):
    def replies(self, *uuids):
        state = {}
        compare_runs.normalize_output({"kind": "join", "input": "Probe"}, state)
        return [compare_runs.normalize_output({"kind": "rcon", "input": "data get entity @e[limit=1]",
                                               "output": PIG % uuid}, state) for uuid in uuids]

    def test_aliases_follow_first_appearance(self):
        with held_on():
            a = self.replies("5, 6, 7, 8", "-1, 2, -3, 4", "5, 6, 7, 8")
            b = self.replies("9, 9, 9, 9", "0, 0, 0, 1", "9, 9, 9, 9")
        self.assertEqual(a, b)
        self.assertIn('UUID: "<u1>"', a[0])
        self.assertIn('UUID: "<u2>"', a[1])
        self.assertIn("Owner: [I; 1, 2, 3, 4]", a[0])
        with held_on():
            self.assertNotEqual(self.replies("5, 6, 7, 8", "5, 6, 7, 8"), self.replies("1, 1, 1, 1", "2, 2, 2, 2"))

    def test_rule_off_and_players_keep_values(self):
        with held_off():
            self.assertIn("UUID: [I; 5, 6, 7, 8]", self.replies("5, 6, 7, 8")[0])
        state = {}
        compare_runs.normalize_output({"kind": "join", "input": "Probe"}, state)
        reply = "Probe has the following entity data: {UUID: [I; 5, 6, 7, 8]}"
        with held_on():
            self.assertEqual(compare_runs.normalize_output({"kind": "rcon", "input": "data get entity Probe",
                                                            "output": reply}, state), reply)

    def test_saved_entities_and_passengers(self):
        chunk = ("chunk", 0, 0)
        flat = {(chunk, "Entities", 0, "UUID"): "int_array:[5, 6, 7, 8]",
                (chunk, "Entities", 0, "Passengers", 0, "UUID"): "int_array:[1, 1, 1, 1]",
                (chunk, "Entities", 1, "UUID"): "int_array:[5, 6, 7, 8]",
                (chunk, "Entities", 1, "Owner"): "int_array:[1, 2, 3, 4]",
                (chunk, "Entities", 1, "Data", "UUID"): "int_array:[1, 2, 3, 4]"}
        out = worldfiles.aliased_entity_uuids(flat)
        self.assertEqual([out[k] for k in flat], ["int_array:<u1>", "int_array:<u2>", "int_array:<u1>",
                                                   "int_array:[1, 2, 3, 4]", "int_array:[1, 2, 3, 4]"])


if __name__ == "__main__":
    unittest.main()
