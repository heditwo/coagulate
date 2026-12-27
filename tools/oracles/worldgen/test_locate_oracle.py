import io
import unittest
from pathlib import Path
from unittest import mock

import locate_oracle as lo


class FakeProc:
    """A server that prints nothing and only stops when killed or asked to stop."""

    def __init__(self, lines=(), exits_on_stop=False):
        self.stdout = iter(lines)
        self.stdin = io.StringIO()
        self.exits_on_stop = exits_on_stop
        self.killed = False
        self.waited = 0
        self.returncode = None
        self.events = None

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        self.waited += 1
        if self.events is not None:
            self.events.append("wait")
        if self.returncode is None:
            if self.exits_on_stop and "stop" in self.stdin.getvalue():
                self.returncode = 0
            else:
                raise TimeoutError
        return self.returncode


class FakeTempDir:
    def __init__(self, path, events=None):
        self.path = path
        self.exited = False
        self.kwargs = None
        self.events = events if events is not None else []

    def __call__(self, **kwargs):
        self.kwargs = kwargs
        return self

    def __enter__(self):
        return str(self.path)

    def __exit__(self, *a):
        self.exited = True
        self.events.append("tempdir exit")
        return False


class SeedTests(unittest.TestCase):
    def test_valid_seeds(self):
        self.assertEqual(lo.parse_seed("12345"), 12345)
        self.assertEqual(lo.parse_seed("-9223372036854775808"), -(1 << 63))
        self.assertEqual(lo.parse_seed("9223372036854775807"), (1 << 63) - 1)

    def test_invalid_seeds_are_refused_before_any_file_or_process_work(self):
        for bad in ["", "../x", "/tmp", "1/2", "abc", "12 3", "9223372036854775808", "-9223372036854775809", "1e5"]:
            popen = mock.Mock()
            tempdir = mock.Mock()
            with mock.patch.object(lo, "SCRATCH") as scratch:
                with self.assertRaises(ValueError):
                    lo.run(bad, "/nonexistent/out", [], popen=popen, tempdir=tempdir)
                scratch.mkdir.assert_not_called()
            popen.assert_not_called()
            tempdir.assert_not_called()

    def test_invalid_queries_are_refused(self):
        for bad in ["biome 0 64", "teleport 0 0 0 minecraft:plains", "biome 0 x 0 minecraft:plains", "biome 0 0 0 ../etc"]:
            with self.assertRaises(ValueError):
                lo.parse_query(bad)


class RunTests(unittest.TestCase):
    def test_timeout_stops_and_reaps_the_server_before_cleanup(self):
        proc = FakeProc()
        temp = FakeTempDir(Path("/unused"))
        with mock.patch.object(lo, "SCRATCH"), mock.patch.object(Path, "write_text"):
            with self.assertRaises(lo.OracleError):
                lo.run("1", "/nonexistent/out", ["biome 0 64 0 minecraft:plains"], popen=lambda *a, **k: proc,
                       tempdir=temp, startup_timeout=0.05)
        self.assertTrue(proc.killed)
        self.assertGreaterEqual(proc.waited, 2)
        self.assertTrue(temp.exited)
        self.assertEqual(temp.kwargs["prefix"], "seed-")

    def test_answers_are_parsed_and_the_server_stops_cleanly(self):
        lines = ["[Server thread/INFO]: Done (3.2s)! For help, type \"help\"",
                 "[Server thread/INFO]: The nearest minecraft:plains is at [32, 73, -16] (36 blocks away)",
                 "[Server thread/INFO]: Could not find a structure of type \"minecraft:fortress\" nearby"]
        proc = FakeProc(lines, exits_on_stop=True)
        temp = FakeTempDir(Path("/unused"))
        with mock.patch.object(lo, "SCRATCH"), mock.patch.object(Path, "write_text"), \
                mock.patch("builtins.open", mock.mock_open()) as m:
            out = lo.run("12345", "out.txt", ["biome 0 64 0 minecraft:plains", "structure 0 64 0 minecraft:fortress"],
                         popen=lambda *a, **k: proc, tempdir=temp, startup_timeout=2, query_timeout=2)
        self.assertEqual(out, ["biome 0 64 0 minecraft:plains found minecraft:plains 32 73 -16",
                               "structure 0 64 0 minecraft:fortress none"])
        self.assertFalse(proc.killed)
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(temp.exited)
        self.assertIn("stop", proc.stdin.getvalue())


class ServerStartFailureTests(unittest.TestCase):
    def test_a_failure_while_building_the_server_still_reaps_the_jvm_before_cleanup(self):
        events = []
        proc = FakeProc()
        proc.events = events
        temp = FakeTempDir(Path("/unused"), events)
        with mock.patch.object(lo, "SCRATCH"), mock.patch.object(Path, "write_text"), \
                mock.patch.object(lo.threading.Thread, "start", side_effect=RuntimeError("no thread")):
            with self.assertRaises(RuntimeError):
                lo.run("1", "/nonexistent/out", [], popen=lambda *a, **k: proc, tempdir=temp)
        self.assertTrue(proc.killed)
        self.assertIn("wait", events)
        self.assertTrue(temp.exited)
        self.assertLess(events.index("wait"), events.index("tempdir exit"))


if __name__ == "__main__":
    unittest.main()