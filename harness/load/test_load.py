"""Tests for the load test helpers (harness.load.swarm)."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, mock_open, patch

from harness.load import swarm
from harness.load.report import summarize
from harness.load.swarm import parse_tick_query

VANILLA = ("The game is running normallyTarget tick rate: 20.0 per second.\nAverage time per tick: 2.4ms "
           "(Target: 50.0ms)Percentiles: P50: 1.6ms P95: 4.5ms P99: 61.4ms. Sample: 100")


class LoadLauncherTest(unittest.TestCase):
    def test_mocked_load_runs(self):
        subprocess.run(["bash", Path(__file__).with_name("test_run.sh")], check=True, timeout=60,
                       env={"PATH": os.environ["PATH"], "MISE_QUIET": "1"})


class WalkerTest(unittest.TestCase):
    def simulate(self, error=None, *, hold=0.01, interval=0.02, stages="1", disconnect=None):
        args = SimpleNamespace(rcon_password_file="unused", server="test", rcon_port=1, port=2,
                               stages=stages, prefix="load", view_distance=4, seed=1, radius=24,
                               hold=hold, interval=interval)
        bots = []
        attempts = []

        def connect(*args, **kwargs):
            attempted = Event()
            attempts.append(attempted)

            def move(*args, **kwargs):
                attempted.set()
                if error:
                    raise error

            bot = Mock()
            bot.alive.return_value = True
            bot.move.side_effect = move
            bots.append(bot)
            return bot

        def query(command):
            if disconnect is not None:
                bots[disconnect].alive.return_value = False
            return VANILLA

        def advance(interval):
            for attempted in attempts:
                self.assertTrue(attempted.wait(2))
            clock.monotonic.return_value += interval

        with (patch("builtins.open", mock_open()), patch.object(swarm, "Bot", side_effect=connect),
              patch.object(swarm, "Rcon") as rcon, patch.object(swarm, "time") as clock):
            clock.monotonic.return_value = 0
            clock.sleep.side_effect = advance
            rcon.return_value.command.side_effect = query
            return swarm.run(args)

    def test_normal_shutdown_keeps_valid_run(self):
        report = self.simulate(stages="2")
        swarm.validate(report, "test", [2])

    def test_nested_input_does_not_hide_the_other_server(self):
        report = self.simulate()
        servers = ["java-ref", "coagulate"]
        for name in ("java-ref.exit", "java-ref.json"):
            with self.subTest(name=name), TemporaryDirectory() as directory:
                out = Path(directory)
                for server in servers:
                    (out / f"{server}.json").write_text(json.dumps(report | {"server": server}))
                    (out / f"{server}.exit").write_text("0")
                nested = "[" * 10000 + "]" * 10000
                if name.endswith(".json"):
                    nested = '{"server":"java-ref","errors":' + nested + '}'
                (out / name).write_text(nested)
                with patch("builtins.print"):
                    self.assertEqual(summarize(out, servers, [1], require_exit=True), 1)
                summary = json.loads((out / "summary.json").read_text())
                self.assertIn(name, summary["java-ref_errors"][0])
                self.assertEqual(summary["coagulate_errors"], [])
                self.assertEqual(summary["coagulate"][0]["bots"], 1)

    def test_each_join_requires_a_nonnegative_integer_duration(self):
        report = self.simulate(stages="1,2")
        report["joins"][0]["ms"] = 0
        report["joins"][1]["ms"] = 19
        swarm.validate(report, "test", [1, 2])
        for index, join in enumerate(report["joins"]):
            for value in (False, True, None, -1, 1.5, "5", [], {}):
                with self.subTest(index=index, value=value), patch.dict(join, ms=value):
                    with self.assertRaisesRegex(ValueError, join["bot"]):
                        swarm.validate(report, "test", [1, 2])
            with patch.dict(join):
                del join["ms"]
                with self.assertRaisesRegex(ValueError, join["bot"]):
                    swarm.validate(report, "test", [1, 2])

    def test_invalid_join_records_do_not_count_as_successes(self):
        report = self.simulate(stages="2")
        for record in (None, [], {}, {"bot": "  ", "ms": 5}, report["joins"][0]):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "distinct bot names"):
                report["joins"][1] = record
                swarm.validate(report, "test", [2])

    def test_move_counts_include_untimed_samples(self):
        report = self.simulate(stages="1,1")
        first, second = [stage["samples"] for stage in report["stages"]]
        first[0].update(moves=7, late_ticks=1)
        second[0].update(moves=9, late_ticks=1)
        second.insert(0, dict(second[0], tick=None, moves=7))
        swarm.validate(report, "test", [1, 1])
        for value in (False, None, -1, 7.0, "7", 6, 10):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "moves"):
                second[0]["moves"] = value
                swarm.validate(report, "test", [1, 1])
        del second[0]["moves"]
        with self.assertRaisesRegex(ValueError, "moves"):
            swarm.validate(report, "test", [1, 1])

    def test_late_ticks_cannot_exceed_moves(self):
        report = self.simulate()
        sample = report["stages"][0]["samples"][0]
        sample.update(moves=2, late_ticks=2)
        swarm.validate(report, "test", [1])
        sample["late_ticks"] = 3
        with self.assertRaisesRegex(ValueError, "late_ticks"):
            swarm.validate(report, "test", [1])

    def test_disconnect_during_final_query_names_the_bot(self):
        for index in (0, 1):
            with self.subTest(index=index):
                report = self.simulate(stages="2", disconnect=index)
                self.assertEqual(report["stages"][0]["samples"][-1]["alive"], 1)
                name = f"load{index:03d}"
                self.assertEqual(report["errors"], [f"{name}: disconnected before shutdown"])
                with self.assertRaisesRegex(ValueError, name):
                    swarm.validate(report, "test", [2])

    def test_each_stage_samples_at_its_deadline(self):
        for hold, expected in ((1, [[1], [2]]), (5, [[5], [10]]), (6, [[5, 6], [11, 12]])):
            with self.subTest(hold=hold):
                report = self.simulate(hold=hold, interval=5, stages="1,1")
                self.assertEqual([[s["t"] for s in stage["samples"]] for stage in report["stages"]], expected)

    def test_failed_movement_with_connected_bot_invalidates_run(self):
        report = self.simulate(OSError("send failed"))
        sample = report["stages"][0]["samples"][0]
        self.assertEqual(sample["alive"], 1)
        self.assertEqual(sample["moves"], 0)
        self.assertEqual(report["errors"], ["load000: movement failed: OSError: send failed"])
        with self.assertRaisesRegex(ValueError, "load000"):
            swarm.validate(report, "test", [1])


class TickQueryTest(unittest.TestCase):
    def test_vanilla_reply(self):
        self.assertEqual(parse_tick_query(VANILLA), {"mean_ms": 2.4, "p50_ms": 1.6, "p95_ms": 4.5, "p99_ms": 61.4})

    def test_other_reply(self):
        self.assertIsNone(parse_tick_query("Unknown or incomplete command"))
        self.assertIsNone(parse_tick_query(None))


if __name__ == "__main__":
    unittest.main()
