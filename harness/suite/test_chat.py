import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from harness.diff.test_rules import frame, number
from harness.joinkit.wire import encode_string
from harness.suite.chat import signed_inputs
from harness.suite.real_client import ClientRunner


class SignedInput(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "probe.jsonl"
        self.rows = [{"kind": "chat", "input": ["probe", "hello"], "start": 1},
                     {"kind": "command", "input": ["probe", "me waves"], "start": 2}]
        self.session = frame("play", "c2s", "chat_session_update", bytes(24) + b"\x01k\x01s")
        self.message = frame("play", "c2s", "chat", encode_string("hello") + bytes(16) + b"\1" + bytes(261))
        self.command = frame("play", "c2s", "chat_command_signed",
                             encode_string("me waves") + bytes(16) + b"\1" + encode_string("action") + bytes(261))
        self.message["t"] = 1.1
        self.command["t"] = 2.1
        for packet, prefix in [(self.message, "09"), (self.command, "08"), (self.session, "0a")]:
            packet["hex"] = prefix + packet["hex"][2:]

    def failures(self, *frames, authenticated=True):
        records = number(list(frames))
        records[0]["started"] = "1970-01-01T00:00:00+00:00"
        records.append({"type": "end", "encryption": {"authenticated": authenticated}})
        self.path.write_text("".join(json.dumps(row) + "\n" for row in records))
        return signed_inputs(self.path, self.rows, "probe")

    def test_require_session_and_authentication(self):
        self.assertEqual(self.failures(self.session, self.message, self.command), [])
        self.assertEqual(self.failures(self.message, self.command), [0, 1])
        self.assertEqual(self.failures(self.session, self.message, self.command, authenticated=False), [0, 1])
        self.assertEqual(self.failures(self.session, self.message, self.command, authenticated="false"), [0, 1])
        self.assertEqual(self.failures(self.session, self.message, self.message, self.command), [0])
        for packet in (self.session, self.message, self.command):
            raw = packet["hex"]
            for invalid in ("00" + raw[2:], raw[:-2], raw + "00"):
                packet["hex"] = invalid
                self.assertTrue(self.failures(self.session, self.message, self.command))
            packet["hex"] = raw

    def test_unsigned_or_mistimed(self):
        unsigned = frame("play", "c2s", "chat", encode_string("hello") + bytes(22))
        self.assertEqual(self.failures(self.session, unsigned, self.command), [0])
        self.assertEqual(self.failures(self.session, self.message, self.command | {"t": 1.2}), [0, 1])
        self.assertEqual(self.failures(self.session, self.message, self.command | {"hex": "08"}), [1])
        self.assertEqual(self.failures(self.session, self.message, self.command | {"name": "chat_command"}), [1])

    def test_chat_and_command_input(self):
        runner = ClientRunner.__new__(ClientRunner)
        player = Mock()
        runner.bots = {"probe": player}
        for kind, text, typed in [("chat", "hello", "hello"), ("command", "me waves", "/me waves"),
                                  ("command", "/msg probe hi", "/msg probe hi")]:
            runner.do(kind, ["probe", text])
            player.type_chat.assert_called_with(typed)
