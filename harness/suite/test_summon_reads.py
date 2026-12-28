import unittest
from unittest.mock import patch

from harness.diff import parity_summon, plan
from .summon_reads import check_lane, summon_batch


class SummonReads(unittest.TestCase):
    def setUp(self):
        self.rows = [{"id": "entity_type/pig/summon", "entry": "minecraft:pig", "class": "Pig",
                      "registry": "entity_type", "variant": "summon", "pos": [16, 65, 16],
                      "details": {"seed": 123456789, "ticks": [0, 1, 4, 20], "client": False,
                                  "tag": "parity_0", "nbt": '{Tags:["parity_0"]}'}}]
        self.steps = plan.expected(parity_summon.summon(self.rows)[0])
        self.result = dict(server="java-ref", scenario="summon", bots={}, steps=self.steps)
        tick = 91
        for step in self.steps:
            command = str(step["input"])
            reply = step.get("expect")
            if command.startswith("gamerule "):
                _, key, value = command.split()
                reply = f"Game rule {key} is now set to {value}"
            elif command.startswith("forceload"):
                reply = "Marked chunk [1, 1] in minecraft:overworld to be force loaded"
            elif command.startswith("tick step"):
                delta = int(command.split()[-1])
                tick += delta
                reply = f"Stepping {delta} tick(s)"
            elif command == "time query gametime":
                reply = f"The game time is {tick} tick(s)"
            elif command.startswith("summon "):
                reply = "Summoned new Pig"
            elif command.startswith("data get"):
                reply = ('Pig has the following entity data: {Tags:["parity_0"],Pos:[16.5d,65d,16.5d],'
                         'Motion:[0d,0d,0d],Rotation:[0f,0f],UUID:[I;1,2,3,4]}')
            step["output"] = reply

    def test_every_step_requires_a_valid_response_and_exact_type(self):
        self.assertEqual(check_lane(self.rows, "java-ref", self.result), 4)
        for step in self.steps:
            with self.subTest(index=step["step"]), patch.dict(step, output="failed"), self.assertRaises(ValueError):
                check_lane(self.rows, "java-ref", self.result)
        with patch.dict(self.steps[-1], input=1), self.assertRaises(ValueError):
            check_lane(self.rows, "java-ref", self.result)
        with self.assertRaises(ValueError):
            check_lane(self.rows, "coagulate", self.result)

    def test_no_partial_credit_for_missing_or_malformed_vectors(self):
        step = self.steps[-3]
        for old, new in (("0d,0d,0d", "0d,0d"), ("0f,0f", "0d,0d"), ("0f,0f", "1e999f,0f"),
                         ("1,2,3,4", "1,2,3,5")):
            with patch.dict(step, output=step["output"].replace(old, new)), self.assertRaises(ValueError):
                check_lane(self.rows, "java-ref", self.result)

    def test_short_last_batch_and_invalid_indices(self):
        with patch("harness.suite.summon_reads.probes", return_value=self.rows * 3):
            self.assertEqual(summon_batch(1, 2), self.rows)
            for args in ((-1, 1), (2, 2), (0, 0), (0, 257)):
                with self.assertRaises(ValueError):
                    summon_batch(*args)
