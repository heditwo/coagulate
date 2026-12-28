import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.protocol import packet_coverage as coverage

PACKET_TABLE = """namespace vanilla.packet.handshake.serverbound

pub const INTENTION: u32 = 0

namespace vanilla.packet.play.clientbound

pub const BUNDLE_DELIMITER: u32 = 0
pub const ADD_ENTITY: u32 = 1

namespace vanilla.packet.play.serverbound

pub const CHAT_COMMAND: u32 = 0
pub const ACCEPT_TELEPORTATION: u32 = 1
"""


IDS = {"intention": 0, "bundle_delimiter": 0, "add_entity": 1, "chat_command": 0, "accept_teleportation": 1}


def frame_line(state, direction, name, key="dir", **changes):
    packet = IDS.get(name.removeprefix("minecraft:"), 0)
    record = {
        "type": "frame",
        key: direction,
        "state": state,
        "id": packet,
        "name": name,
        "len": 2,
        "hex": f"{packet:02x}00",
    }
    record.update(changes)
    return json.dumps(record)


def codegen_line(state, direction, name):
    return json.dumps({
        "state": state,
        "direction": direction,
        "id": IDS[name.removeprefix("minecraft:")],
        "name": name,
        "body": "00",
    })


class PacketCoverageTests(unittest.TestCase):
    def setUp(self):
        Path("/tmp/opencode").mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.packets = self.root / "packets.blood"
        self.packets.write_text(PACKET_TABLE)

    def write(self, relative, *lines):
        path = self.cache / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n")
        return path

    def run_cli(self, *args, cache=None, packets=None, json_output=False):
        argv = []
        if cache is not None:
            argv.extend(["--cache", str(cache)])
        if packets is not None:
            argv.extend(["--packets", str(packets)])
        if json_output:
            argv.append("--json")
        argv.extend(args)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = coverage.main(argv)
        return code, out.getvalue(), err.getvalue()

    def json_report(self, *args, cache=None):
        code, out, err = self.run_cli(*args, cache=cache or self.cache,
                                      packets=self.packets, json_output=True)
        return code, json.loads(out), err

    def test_discovery_rules(self):
        self.write("diff/run1/scenario/java-ref/traces/a.jsonl",
                   frame_line("handshake", "c2s", "intention"))
        self.write("diff/run2/scenario/java-ref/traces/a.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        self.write("diff/latest/scenario/java-ref/traces/ignored.jsonl",
                   frame_line("play", "c2s", "chat_command"))
        (self.cache / "client-runs/good/java-ref").mkdir(parents=True)
        (self.cache / "client-runs/good/java-ref/report.json").write_text('{"ok": true}')
        self.write("client-runs/good/java-ref/traces/b.jsonl",
                   frame_line("play", "c2s", "accept_teleportation"))
        (self.cache / "client-runs/bad/java-ref").mkdir(parents=True)
        (self.cache / "client-runs/bad/java-ref/report.json").write_text('{"ok": false}')
        self.write("client-runs/bad/java-ref/traces/c.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        self.write("client-runs/noreport/java-ref/traces/d.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        self.write("traces/java-ref/e.jsonl",
                   frame_line("play", "s2c", "add_entity"))
        self.write("traces/java-ref/latest.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        self.write("traces/java-ref-online/f.jsonl",
                   frame_line("play", "s2c", "add_entity"))
        self.write("traces/codegen/g.jsonl",
                   codegen_line("play", "serverbound", "minecraft:chat_command"))
        self.write("traces/coagula/h.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        self.write("traces/spawn-candidates/i.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))

        code, data, err = self.json_report()
        self.assertEqual(code, 0, err)
        self.assertEqual(data["files"], 6)
        self.assertEqual(data["malformed"], [])
        self.assertEqual(data["covered"], {
            "handshake.serverbound": {"intention": 1},
            "play.clientbound": {"add_entity": 2, "bundle_delimiter": 1},
            "play.serverbound": {"accept_teleportation": 1, "chat_command": 1},
        })
        self.assertEqual(data["missing"], {})

    def test_codegen_frames_without_type(self):
        self.write("traces/codegen/frames.jsonl",
                   codegen_line("handshake", "serverbound", "minecraft:intention"),
                   codegen_line("play", "clientbound", "minecraft:add_entity"))
        code, data, err = self.json_report()
        self.assertEqual(code, 0, err)
        self.assertEqual(data["covered"], {
            "handshake.serverbound": {"intention": 1},
            "play.clientbound": {"add_entity": 1},
        })

    def test_c2s_s2c_mapping(self):
        self.write("traces/java-ref/mixed.jsonl",
                   frame_line("handshake", "c2s", "intention"),
                   frame_line("play", "s2c", "bundle_delimiter"))
        code, data, err = self.json_report()
        self.assertEqual(code, 0, err)
        self.assertIn("handshake.serverbound", data["covered"])
        self.assertIn("play.clientbound", data["covered"])
        self.assertNotIn("handshake.clientbound", data["covered"])
        self.assertNotIn("play.serverbound", data["covered"])

    def test_missing_report_and_require_all(self):
        self.write("traces/java-ref/one.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        code, out, err = self.run_cli(cache=self.cache, packets=self.packets)
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], "5 packets, 1 with vanilla frames, 4 without")
        self.assertIn("handshake.serverbound:", lines)
        self.assertIn("  intention", lines)
        self.assertIn("play.clientbound:", lines)
        self.assertIn("  add_entity", lines)
        self.assertIn("play.serverbound:", lines)
        self.assertIn("  accept_teleportation", lines)
        self.assertIn("  chat_command", lines)

        code, out, err = self.run_cli("--require-all", cache=self.cache, packets=self.packets)
        self.assertEqual(code, 1)
        self.assertIn("4 without", out)

        self.write("traces/java-ref/one.jsonl",
                   frame_line("handshake", "c2s", "intention"),
                   frame_line("play", "s2c", "bundle_delimiter"),
                   frame_line("play", "s2c", "add_entity"),
                   frame_line("play", "c2s", "accept_teleportation"),
                   frame_line("play", "c2s", "chat_command"))
        code, out, err = self.run_cli("--require-all", cache=self.cache, packets=self.packets)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[0], "5 packets, 5 with vanilla frames, 0 without")

    def test_json_shape_and_ordering(self):
        self.write("traces/java-ref/frames.jsonl",
                   frame_line("play", "c2s", "chat_command"),
                   frame_line("play", "c2s", "chat_command"),
                   frame_line("handshake", "c2s", "intention"))
        code, out, err = self.run_cli(cache=self.cache, packets=self.packets, json_output=True)
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(list(data), ["total", "covered", "missing", "files", "malformed"])
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["files"], 1)
        self.assertEqual(data["malformed"], [])
        self.assertEqual(list(data["covered"]),
                         ["handshake.serverbound", "play.serverbound"])
        self.assertEqual(data["covered"]["handshake.serverbound"], {"intention": 1})
        self.assertEqual(data["covered"]["play.serverbound"], {"chat_command": 2})
        self.assertEqual(list(data["missing"]),
                         ["play.clientbound", "play.serverbound"])
        self.assertEqual(data["missing"]["play.clientbound"],
                         ["add_entity", "bundle_delimiter"])
        self.assertEqual(data["missing"]["play.serverbound"],
                         ["accept_teleportation"])

    def test_malformed_lines_fail(self):
        self.write(
            "traces/java-ref/bad.jsonl",
            '{"type":"header","server":"java-ref"}',
            frame_line("play", "s2c", "bundle_delimiter"),
            "not json",
            '{"type":"frame","state":"play"',
            '{"type":"frame","state":"play","name":"add_entity"}',
            '{"type":"frame","dir":"s2c","name":"add_entity"}',
            '{"type":"frame","dir":"s2c","state":"play"}',
            '{"type":"end","frames":1}',
            "",
        )
        code, out, err = self.run_cli(cache=self.cache, packets=self.packets)
        self.assertEqual(code, 1, err)
        self.assertIn("malformed trace records: 5", out)
        self.assertIn("5 packets, 1 with vanilla frames, 4 without", out)

        code, data, err = self.json_report()
        self.assertEqual(code, 1, err)
        self.assertEqual(len(data["malformed"]), 5)
        self.assertEqual(data["covered"]["play.clientbound"],
                         {"bundle_delimiter": 1})

    def test_frame_bytes_must_match_the_table(self):
        good = frame_line("play", "s2c", "add_entity")
        bad = [
            frame_line("play", "s2c", "add_entity", id=0),
            frame_line("play", "s2c", "add_entity", id=False),
            frame_line("play", "s2c", "add_entity", hex="0000"),
            frame_line("play", "s2c", "add_entity", hex="zz00"),
            frame_line("play", "s2c", "add_entity", hex="010"),
            frame_line("play", "s2c", "add_entity", hex="", len=0),
            frame_line("play", "s2c", "add_entity", len=3),
            frame_line("play", "s2c", "add_entity", len=True),
            frame_line("play", "s2c", "add_entity", type="fram"),
            json.dumps({"state": "play", "direction": "clientbound", "id": 0, "name": "add_entity", "body": "00"}),
            json.dumps({"state": "play", "direction": "clientbound", "id": 1, "name": "add_entity", "body": "0"}),
        ]
        for line in bad:
            with self.subTest(line=line):
                self.write("traces/java-ref/a.jsonl", good, line)
                code, data, err = self.json_report()
                self.assertEqual(code, 1, err)
                self.assertEqual(len(data["malformed"]), 1)
                self.assertEqual(data["covered"], {"play.clientbound": {"add_entity": 1}})

    def test_unknown_packet_name_fails(self):
        self.write("traces/java-ref/a.jsonl", frame_line("play", "s2c", "add_entity"),
                   frame_line("play", "s2c", "chat_command"))
        code, data, err = self.json_report()
        self.assertEqual(code, 1, err)
        self.assertEqual(len(data["malformed"]), 1)
        self.assertIn("unknown packet play.clientbound chat_command", data["malformed"][0])

    def test_zero_trace_files_exits_2(self):
        code, out, err = self.run_cli(cache=self.cache, packets=self.packets)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("no vanilla trace files", err)
        self.write("traces/coagula/x.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        self.write("traces/java-ref/latest.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        code, out, err = self.run_cli(cache=self.cache, packets=self.packets)
        self.assertEqual(code, 2)

    def test_missing_packet_table_exits_2(self):
        self.write("traces/java-ref/one.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        code, out, err = self.run_cli(cache=self.cache,
                                      packets=self.root / "absent.blood")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("packet table", err)

    def test_cache_environment_and_override(self):
        env_cache = self.root / "env-cache"
        arg_cache = self.root / "arg-cache"
        scratch = self.cache
        self.cache = env_cache
        self.write("traces/java-ref/env.jsonl",
                   frame_line("handshake", "c2s", "intention"))
        self.cache = arg_cache
        self.write("traces/java-ref/arg.jsonl",
                   frame_line("play", "s2c", "bundle_delimiter"))
        self.cache = scratch
        with patch.dict(os.environ, {"COAGULATE_CACHE": str(env_cache)}):
            code, out, err = self.run_cli(packets=self.packets, json_output=True)
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["covered"],
                             {"handshake.serverbound": {"intention": 1}})
            code, out, err = self.run_cli(cache=arg_cache, packets=self.packets,
                                          json_output=True)
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["covered"],
                             {"play.clientbound": {"bundle_delimiter": 1}})


if __name__ == "__main__":
    unittest.main()
