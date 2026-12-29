"""Tests for the load test helpers (harness.load.swarm)."""

import os
from pathlib import Path
import subprocess
import unittest

from harness.load.swarm import parse_tick_query

VANILLA = ("The game is running normallyTarget tick rate: 20.0 per second.\nAverage time per tick: 2.4ms "
           "(Target: 50.0ms)Percentiles: P50: 1.6ms P95: 4.5ms P99: 61.4ms. Sample: 100")


class LoadLauncherTest(unittest.TestCase):
    def test_mocked_load_runs(self):
        subprocess.run(["bash", Path(__file__).with_name("test_run.sh")], check=True, timeout=60,
                       env={"PATH": os.environ["PATH"], "MISE_QUIET": "1"})


class TickQueryTest(unittest.TestCase):
    def test_vanilla_reply(self):
        self.assertEqual(parse_tick_query(VANILLA), {"mean_ms": 2.4, "p50_ms": 1.6, "p95_ms": 4.5, "p99_ms": 61.4})

    def test_other_reply(self):
        self.assertIsNone(parse_tick_query("Unknown or incomplete command"))
        self.assertIsNone(parse_tick_query(None))


if __name__ == "__main__":
    unittest.main()
