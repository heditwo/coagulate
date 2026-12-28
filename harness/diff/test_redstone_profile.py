import unittest

from harness.config import render
from harness.suite.scenario import compile_case


class RedstoneProfileTest(unittest.TestCase):
    def test_experimental_wire_case_only_changes_initial_packs(self):
        case = {"ticks": 1, "observe": {"wire": "execute if block 5 64 0 redstone_wire"}}
        normal = compile_case("redstone", "wire", case)
        experimental = compile_case("redstone", "wire", case | {"profile": "flat-redstone"})
        self.assertEqual(normal["profile"], "flat")
        self.assertEqual(experimental, normal | {"profile": "flat-redstone"})
        flat = render.read_overrides("flat")
        self.assertNotIn("initial-enabled-packs", flat)
        self.assertEqual(render.read_overrides(experimental["profile"]),
                         flat | {"initial-enabled-packs": "vanilla,redstone_experiments"})
