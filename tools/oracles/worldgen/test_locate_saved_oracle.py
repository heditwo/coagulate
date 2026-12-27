import unittest
from pathlib import Path
from unittest import mock

import locate_oracle as lo
import locate_saved_oracle as lso
from test_locate_oracle import FakeProc, FakeTempDir

QUERY = "structure 0 64 0 minecraft:village_plains"


class ArgumentTests(unittest.TestCase):
    def test_invalid_arguments_are_refused_before_any_file_or_process_work(self):
        cases = [(seed, "0", "0") for seed in ["", "../x", "/tmp", "abc", "9223372036854775808", "-9223372036854775809"]]
        cases += [("1", cx, "0") for cx in ["", "../1", "/1", "1.5", "1875001", "-99999999"]]
        cases += [("1", "0", "0", ["biome 0 64 0 minecraft:plains"])]
        for case in cases:
            seed, cx, cz = case[:3]
            queries = case[3] if len(case) > 3 else [QUERY]
            popen = mock.Mock()
            tempdir = mock.Mock()
            with mock.patch.object(lo, "SCRATCH") as scratch:
                with self.assertRaises(ValueError):
                    lso.run(seed, cx, cz, "/nonexistent/out", "/nonexistent/evidence", queries, popen=popen, tempdir=tempdir)
                scratch.mkdir.assert_not_called()
            popen.assert_not_called()
            tempdir.assert_not_called()


class RunTests(unittest.TestCase):
    def test_a_startup_timeout_in_the_first_run_reaps_the_jvm_before_cleanup(self):
        events = []
        proc = FakeProc()
        proc.events = events
        temp = FakeTempDir(Path("/unused"), events)
        with mock.patch.object(lo, "SCRATCH"), mock.patch.object(Path, "write_text"):
            with self.assertRaises(lo.OracleError):
                lso.run("1", "0", "0", "/nonexistent/out", "/nonexistent/evidence", [QUERY],
                        popen=lambda *a, **k: proc, tempdir=temp, startup_timeout=0.05)
        self.assertTrue(proc.killed)
        self.assertTrue(temp.exited)
        self.assertEqual(temp.kwargs["prefix"], "saved-")
        self.assertLess(events.index("wait"), events.index("tempdir exit"))

    def test_a_startup_timeout_in_the_second_run_reaps_that_jvm_before_cleanup(self):
        events = []
        first = FakeProc(["[Server thread/INFO]: Done (1.0s)! For help, type \"help\""], exits_on_stop=True)
        second = FakeProc()
        second.events = events
        procs = iter([first, second])
        temp = FakeTempDir(Path("/unused"), events)
        with mock.patch.object(lo, "SCRATCH"), mock.patch.object(Path, "write_text"), \
                mock.patch.object(lso, "generate_chunk"), \
                mock.patch.object(lso, "empty_starts", return_value=("minecraft:full", [], "{}")):
            with self.assertRaises(lo.OracleError):
                lso.run("1", "0", "0", "/nonexistent/out", "/nonexistent/evidence", [QUERY],
                        popen=lambda *a, **k: next(procs), tempdir=temp, startup_timeout=0.05)
        self.assertEqual(first.returncode, 0)
        self.assertTrue(second.killed)
        self.assertTrue(temp.exited)
        self.assertLess(events.index("wait"), events.index("tempdir exit"))

    def test_a_failure_while_building_the_server_still_reaps_the_jvm_before_cleanup(self):
        events = []
        proc = FakeProc()
        proc.events = events
        temp = FakeTempDir(Path("/unused"), events)
        with mock.patch.object(lo, "SCRATCH"), mock.patch.object(Path, "write_text"), \
                mock.patch.object(lo.threading.Thread, "start", side_effect=RuntimeError("no thread")):
            with self.assertRaises(RuntimeError):
                lso.run("1", "0", "0", "/nonexistent/out", "/nonexistent/evidence", [QUERY],
                        popen=lambda *a, **k: proc, tempdir=temp)
        self.assertTrue(proc.killed)
        self.assertTrue(temp.exited)
        self.assertLess(events.index("wait"), events.index("tempdir exit"))


if __name__ == "__main__":
    unittest.main()
