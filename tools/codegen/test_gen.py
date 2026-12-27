"""Tests for the cache handling in gen.py: several worktrees run it at the same time."""

import multiprocessing
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen  # noqa: E402

FAKE_TOOL = """
import os, sys, time
out = sys.argv[1]
with open(os.path.join(out, "runs.log"), "a") as f:
    f.write("run\\n")
time.sleep(0.5)
with open(os.path.join(out, "result.json"), "w") as f:
    f.write("{}")
"""


def publish_many(src, dest, count, errors):
    try:
        for _ in range(count):
            gen.publish_extract(src, dest)
    except BaseException as e:
        errors.put(repr(e))


def read_many(dest, allowed, stop, errors):
    path = os.path.join(dest, "blocks.json")
    while not stop.is_set():
        try:
            with open(path, "rb") as f:
                data = f.read()
        except FileNotFoundError:
            continue
        if data not in allowed:
            errors.put("partial or mixed file of %d bytes" % len(data))
            return


def ensure_once(out_dir, tool, source, errors):
    try:
        args = types.SimpleNamespace(local_jvm=True, no_extract=False)
        gen.ensure_tool_output(args, out_dir, "fake", "result.json", [source], [sys.executable, tool, out_dir])
    except BaseException as e:
        errors.put(repr(e))


class ConcurrentCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ctx = multiprocessing.get_context("fork")

    def tearDown(self):
        self.tmp.cleanup()

    def drain(self, errors):
        out = []
        while not errors.empty():
            out.append(errors.get())
        return out

    def test_two_publishers_and_a_reader(self):
        sources, contents = [], []
        for n, fill in enumerate((b"a", b"b")):
            src = os.path.join(self.tmp.name, "src%d" % n)
            os.makedirs(src)
            data = fill * (2 * 1024 * 1024)
            for name in ("blocks.json", "items.json"):
                with open(os.path.join(src, name), "wb") as f:
                    f.write(data)
            sources.append(src)
            contents.append(data)
        dest = os.path.join(self.tmp.name, "published")
        os.makedirs(dest)
        errors, stop = self.ctx.Queue(), self.ctx.Event()
        reader = self.ctx.Process(target=read_many, args=(dest, set(contents), stop, errors))
        writers = [self.ctx.Process(target=publish_many, args=(src, dest, 20, errors)) for src in sources]
        reader.start()
        for w in writers:
            w.start()
        for w in writers:
            w.join(120)
        stop.set()
        reader.join(30)
        self.assertEqual(self.drain(errors), [])
        self.assertTrue(all(w.exitcode == 0 for w in writers))
        self.assertEqual(sorted(n for n in os.listdir(dest) if not n.startswith(".lock")), ["blocks.json", "items.json"])

    def test_same_source_runs_the_tool_once(self):
        out_dir = os.path.join(self.tmp.name, "by-source")
        os.makedirs(out_dir)
        tool = os.path.join(self.tmp.name, "tool.py")
        with open(tool, "w") as f:
            f.write(FAKE_TOOL)
        errors = self.ctx.Queue()
        runs = [self.ctx.Process(target=ensure_once, args=(out_dir, tool, tool, errors)) for _ in range(2)]
        for p in runs:
            p.start()
        for p in runs:
            p.join(60)
        self.assertEqual(self.drain(errors), [])
        with open(os.path.join(out_dir, "runs.log")) as f:
            self.assertEqual(f.read().count("run"), 1)
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "stamp-fake.sha256")))


class GeneratedFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def script(self, body):
        path = os.path.join(self.tmp.name, "extra.py")
        with open(path, "w") as f:
            f.write("import os, sys\nout = sys.argv[1]\n" + body)
        return path

    def test_files_are_added(self):
        files = {"package.blood": "x"}
        gen.add_generated_files(files, self.script("open(os.path.join(out, 'hotspot_math.blood'), 'w').write('m')\n"), self.tmp.name)
        self.assertEqual(files, {"package.blood": "x", "hotspot_math.blood": "m"})

    def test_missing_script_is_skipped(self):
        files = {"package.blood": "x"}
        gen.add_generated_files(files, os.path.join(self.tmp.name, "absent.py"), self.tmp.name)
        self.assertEqual(files, {"package.blood": "x"})

    def test_failures_fail(self):
        from generator.common import GenError
        with self.assertRaises(Exception):
            gen.add_generated_files({}, self.script("sys.exit(3)\n"), self.tmp.name)
        with self.assertRaises(GenError):
            gen.add_generated_files({}, self.script(""), self.tmp.name)
        with self.assertRaises(GenError):
            gen.add_generated_files({"package.blood": "x"}, self.script("open(os.path.join(out, 'package.blood'), 'w').write('y')\n"), self.tmp.name)
        with self.assertRaises(GenError):
            gen.add_generated_files({}, self.script("open(os.path.join(out, 'notes.txt'), 'w').write('y')\n"), self.tmp.name)


class CaptureCheckTest(unittest.TestCase):
    def test_present_capture_without_records_fails(self):
        from generator.common import GenError
        from generator.model import check_registry_capture
        with self.assertRaises(GenError):
            check_registry_capture("empty.jsonl", 0, 0, 601)
        with self.assertRaises(GenError):
            check_registry_capture("partial.jsonl", 601, 600, 601)
        check_registry_capture("complete.jsonl", 601, 601, 601)


if __name__ == "__main__":
    unittest.main()