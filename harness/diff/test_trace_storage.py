"""Check trace storage and client-first disconnects."""

import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from harness.diff import orchestrate
from harness.joinkit import proxy, wire


class TraceStorageTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.cache = self.home / ".cache/coagulate"
        self.cache.mkdir(parents=True)

    def test_reject_cache_sync_paths_including_aliases(self):
        alias = self.home / "alias"
        alias.symlink_to(self.cache)
        for root in (alias, self.cache):
            for name in ("diff", "scratch-old", "scratch/../diff"):
                self.assertIn("cache sync", orchestrate.output_folder_problem(root / name / "run"))
            self.assertIsNone(orchestrate.output_folder_problem(root / "scratch/protocol/run"))
        self.assertIsNone(orchestrate.output_folder_problem(self.home / "run"))

    def test_sequence_numbers_follow_writes_when_pumps_interleave(self):
        path = self.home / "trace.jsonl"
        session = proxy.Session(None, None, str(path), "java-ref", {}, ("localhost", 12345))
        write = session.write

        def interleave(record):
            if record["dir"] == "c2s":
                session.handle("s2c", b"\x01", b"\x00")
            write(record)

        with session.out, patch.object(session, "write", side_effect=interleave):
            session.handle("c2s", b"\x01", b"\x00")
            session.handle("c2s", b"\x01", b"\x80")
        frames = list(map(json.loads, path.read_text().splitlines()))[1:]
        self.assertEqual([f["dir"] for f in frames], ["s2c", "c2s"] * 2)
        self.assertEqual([f["seq"] for f in frames], list(range(4)))
        self.assertIn("error", frames[-1])

    def test_client_close_finishes_trace_with_upstream_still_open(self):
        client, downstream = socket.socketpair()
        upstream, server = socket.socketpair()
        for sock in (client, downstream, upstream, server):
            self.enterContext(sock)
        server.settimeout(5)
        path = self.home / "trace.jsonl"
        session = proxy.Session(downstream, upstream, str(path), "java-ref", {}, ("localhost", 12345))
        worker = threading.Thread(target=session.run, daemon=True)
        worker.start()
        client.sendall(wire.pack_body(b"\x00", None))
        wire.read_raw_frame(server)
        client.close()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        records = list(map(json.loads, path.read_text().splitlines()))
        self.assertEqual([r["type"] for r in records], ["header", "frame", "end"])
        self.assertEqual(records[-1]["closed_by"], "client")
        self.assertEqual(records[-1]["frames"], 1)
        self.assertEqual(records[-1]["errors"], [])
