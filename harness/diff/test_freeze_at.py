"""Exact game time and setup replies for frozen probes."""

import unittest
from unittest.mock import Mock, call, patch

from harness.diff import compare_runs, plan, runner

FROZEN = "The game is frozen"
SPRINT = "The game is sprinting"
QUERY = "time query gametime"


def clock(tick):
    return f"The game time is {tick} tick(s)"


class FreezeTest(unittest.TestCase):
    def setUp(self):
        self.runner = runner.Runner.__new__(runner.Runner)
        self.runner.rcon = Mock(spec=runner.Rcon)
        self.command = self.runner.rcon.command
        self.sleep = self.enterContext(patch.object(runner.time, "sleep"))

    def test_short_distance_steps(self):
        self.command.side_effect = [FROZEN, clock(12), "Stepping 3 tick(s)", clock(14), clock(15), clock(15)]
        self.assertEqual(self.runner.do("freeze_at", 15), "The game is frozen at game time 15")
        self.assertEqual(self.command.call_args_list, [call("tick freeze"), call(QUERY), call("tick step 3"),
                                                       call(QUERY), call(QUERY), call(QUERY)])

    def test_sprint_then_exact_step(self):
        self.command.side_effect = [FROZEN, clock(10), SPRINT, clock(10), clock(55), clock(61), clock(61),
                                    "No tick sprint in progress", FROZEN, clock(61), "Stepping 39 tick(s)",
                                    clock(100), clock(100)]
        self.assertEqual(self.runner.do("freeze_at", 100), "The game is frozen at game time 100")
        self.assertIn(call("tick sprint 50"), self.command.call_args_list)
        self.assertIn(call("tick step 39"), self.command.call_args_list)

    def test_frozen_sprint_still_reaches_the_target(self):
        self.command.side_effect = [FROZEN, clock(10), SPRINT, clock(10), clock(10),
                                    "Interrupted the current tick sprint", FROZEN, clock(10), "Stepping 90 tick(s)",
                                    clock(100), clock(100)]
        self.assertEqual(self.runner.do("freeze_at", 100), "The game is frozen at game time 100")

    def test_already_at_target(self):
        self.command.side_effect = [FROZEN, clock(15)]
        self.assertEqual(self.runner.do("freeze_at", 15), "The game is frozen at game time 15")
        self.assertEqual(self.command.call_args_list, [call("tick freeze"), call(QUERY)])
        self.sleep.assert_not_called()

    def test_past_target(self):
        self.command.side_effect = [FROZEN, clock(16)]
        with self.assertRaisesRegex(ValueError, "game time 16 is past 15"):
            self.runner.do("freeze_at", 15)

    def test_wrong_reply(self):
        for replies in ([FROZEN + "."], [FROZEN, "bad time"], [FROZEN, clock(12), "Stepping 2 tick(s)"],
                        [FROZEN, clock(10), SPRINT, clock(10), clock(10), "Unknown command"]):
            self.command.side_effect = replies
            with self.subTest(replies=replies), self.assertRaises(ValueError):
                self.runner.do("freeze_at", 100)

    def test_target_bounds(self):
        for target in (1, 1_000_000):
            case = {"steps": [{"freeze_at": target}]}
            plan.validate_scenario(case)
            self.assertEqual(plan.check(case, plan.expected(case)), [])
        for target in (True, False, -1, 0, 1_000_001, 1.0, "1", None):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "freeze_at"):
                plan.validate_scenario({"steps": [{"freeze_at": target}]})

    def test_setup_and_comparison(self):
        case = {"prelude": [], "steps": plan.freeze_steps()}
        self.assertEqual(case["steps"], [{"rcon": "weather clear 1000000", "expect": "Set the weather to clear"},
                                         {"freeze_at": plan.FREEZE_TIME}])
        weather, freeze = plan.expected(case)
        weather["output"] = weather["expect"]
        freeze["output"] = plan.frozen_reply(plan.FREEZE_TIME)
        plan.require_probe_setup([weather, freeze])
        for step in (weather, freeze):
            with patch.dict(step, output="failed"), self.assertRaises(ValueError):
                plan.require_probe_setup([weather, freeze])
        lanes = {"java-ref": {"steps": [freeze]}, "coagulate": {"steps": [dict(freeze, output=FROZEN)]}}
        difference, = compare_runs.compare_steps("freeze", lanes)
        self.assertEqual(difference["field"], "output")
