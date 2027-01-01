"""wait_until repeats one RCON command until the reply or the time limit."""

import unittest
from unittest.mock import Mock, call, patch

from harness.diff import plan, runner

PASSED = "Test passed. Count: 1"
COMMAND = "execute if entity @a[name=Probe,nbt={Dimension:\"minecraft:the_nether\"}]"


class WaitUntilTest(unittest.TestCase):
    def setUp(self):
        self.runner = runner.Runner.__new__(runner.Runner)
        self.runner.rcon = Mock(spec=runner.Rcon)
        self.command = self.runner.rcon.command
        self.sleep = self.enterContext(patch.object(runner.time, "sleep"))

    def test_reached(self):
        self.command.side_effect = ["Test failed", "Test failed", PASSED]
        self.assertEqual(self.runner.do("wait_until", [COMMAND, PASSED, 10]), PASSED)
        self.assertEqual(self.command.call_args_list, [call(COMMAND)] * 3)
        self.assertEqual(self.sleep.call_count, 2)

    def test_time_limit_gives_the_last_reply(self):
        self.command.side_effect = ["Test failed", "Test failed"]
        with patch.object(runner.time, "monotonic", side_effect=[0, 1, 10]):
            self.assertEqual(self.runner.do("wait_until", [COMMAND, PASSED, 10]), "Test failed")

    def test_no_command_starts_after_the_deadline(self):
        self.command.side_effect = ["Test failed", PASSED]
        with patch.object(runner.time, "monotonic", side_effect=[0, 9.99, 10.04]):
            self.assertEqual(self.runner.do("wait_until", [COMMAND, PASSED, 10]), "Test failed")
        self.assertEqual(self.command.call_count, 1)
        self.assertAlmostEqual(self.sleep.call_args_list[0].args[0], 0.01)

    def test_validation(self):
        plan.validate_scenario({"steps": [{"wait_until": [COMMAND, PASSED, 0.5]}]})
        for value in ([COMMAND, PASSED], [COMMAND, PASSED, 0], [COMMAND, PASSED, True], [COMMAND, 1, 5],
                      (COMMAND, PASSED, 5), [COMMAND, PASSED, float("inf")]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                plan.validate_scenario({"steps": [{"wait_until": value}]})


if __name__ == "__main__":
    unittest.main()
