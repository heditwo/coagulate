"""Controls for matching complete proxy traces to one runner lane."""

from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import orchestrate
from harness.joinkit import wire
from harness.joinkit.client import SB
from harness.suite.trace import complete_trace


def trace(start=112, *, header=None, frame=None, end=None):
    packet = SB["login", "hello"]
    body = wire.encode_varint(packet) + wire.encode_string("Probe") + wire.offline_uuid("Probe").bytes
    records = [
        {"type": "header", "server": "java-ref", "peer": "127.0.0.1:5000", "protocol": 779,
         "started": datetime.fromtimestamp(start, timezone.utc).isoformat(), "version": "26.4.1", "format": 1},
        {"type": "frame", "seq": 0, "t": 0.1, "dir": "c2s", "state": "login", "name": "hello",
         "id": packet, "hex": body.hex(), "len": len(body), "wire": len(body) + 1},
        {"type": "end", "frames": 1, "t": 0.2, "closed_by": "client", "errors": [],
         "encryption": {"authenticated": True}},
    ]
    return "".join(json.dumps(record | (change or {}), separators=(",", ":")) + "\n"
                   for record, change in zip(records, (header, frame, end)))


class TraceCollectionTest(unittest.TestCase):
    def collect(self, *files, players=("Probe",), reverse=False):
        result = {"scenario": "demo", "started": 110, "finished": 120,
                  "bots": {name: {"local_port": 5000} for name in players}}
        with TemporaryDirectory() as out:
            source = Path(out) / "proxy-traces/java-ref"
            source.mkdir(parents=True)
            for i, text in enumerate(files):
                (source / f"{i}.jsonl").write_text(text)
            glob = orchestrate.glob.glob
            with (patch.object(orchestrate, "TRACE_WAIT", 0), patch.object(orchestrate.sys, "stderr"),
                  patch.object(orchestrate.glob, "glob", lambda pattern: sorted(glob(pattern), reverse=reverse))):
                orchestrate.collect_traces(out, "java-ref", result, "java-ref-2", 100)
            target = Path(out) / "demo/java-ref-2/traces"
            return {path.name: path.read_text() for path in target.glob("*.jsonl")}

    def test_complete_trace(self):
        good = trace()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "trace.jsonl"
            path.write_text(good)
            self.assertTrue(complete_trace(path, authenticated=True))
        self.assertEqual(self.collect(good), {"Probe.jsonl": good})

    def test_duplicate_eligible_traces_in_either_order(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                self.assertEqual(self.collect(trace(112), trace(115), reverse=reverse), {})

    def test_duplicate_bot_ports(self):
        self.assertEqual(self.collect(trace(), players=("Probe", "Other")), {})

    def test_reused_port_outside_runner_window(self):
        good = trace()
        for start in (99, 105, 121):
            with self.subTest(start=start):
                self.assertEqual(self.collect(trace(start)), {})
                self.assertEqual(self.collect(trace(start), good), {"Probe.jsonl": good})

    def test_unrelated_malformed_traces_do_not_block_collection(self):
        good = trace()
        for bad in ('{"type":"hea', 'null\n', trace(header={"peer": "127.0.0.1:5001", "started": "bad"}),
                    trace(header={"peer": "127.0.0.1:5001"})[:-6]):
            with self.subTest(prefix=bad[:30]):
                self.assertEqual(self.collect(bad, good), {"Probe.jsonl": good})

    def test_malformed_frame_json(self):
        header_line, _, end_line = trace().splitlines(keepends=True)
        self.assertEqual(self.collect(header_line + '{"type":"frame",\n' + end_line), {})

    def test_invalid_header_or_frame(self):
        for header in ({"type": "other"}, {"server": "coagulate"}, {"protocol": 778}, {"protocol": 779.0},
                       {"version": "26.4.0"}, {"format": True},
                       {"peer": None}, {"started": "bad"}):
            with self.subTest(header=header):
                self.assertEqual(self.collect(trace(header=header)), {})
        for frame in ({"type": "other"}, {"seq": 1}, {"len": 1}, {"hex": "zz", "len": 1},
                      {"error": "decode failed"}):
            with self.subTest(frame=frame):
                self.assertEqual(self.collect(trace(frame=frame)), {})

    def test_incomplete_or_invalid_terminal_record(self):
        header, frame, end = trace().splitlines(keepends=True)
        for tail in ("", '{"type":"end","fra', '{"type":"end"}\n', end + end):
            with self.subTest(tail=tail):
                self.assertEqual(self.collect(header + frame + tail), {})
        for change in ({"frames": 2}, {"frames": True}, {"errors": ["proxy error"]}):
            with self.subTest(end=change):
                self.assertEqual(self.collect(trace(end=change)), {})
