from argparse import Namespace
import json
import os
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import Mock, patch

from harness.diff.test_rules import frame, number
from harness.joinkit.wire import encode_string
from harness.suite.chat import chat_inputs
from harness.suite.client_profile import online
from harness.suite.real_client import Client, ClientRunner, configure_client_hosts
from harness.suite.trace import complete_trace


class SignedInput(unittest.TestCase):
    def test_real_client_uses_one_handshake_address_for_both_proxies(self):
        addresses = {"diff-proxy-java-ref": "10.0.0.2", "diff-proxy-coagulate": "10.0.0.3",
                     "mocksession": "10.0.0.4"}
        for name in ("java-ref", "coagulate"):
            with tempfile.TemporaryDirectory() as out, patch.dict(os.environ, CLIENT_JVM_ARGS="-ea"), \
                    patch("harness.suite.real_client.socket.gethostbyname", side_effect=addresses.__getitem__):
                args = Namespace(via=f"diff-proxy-{name}", port=25565, server=name, out=out,
                                 discovery_url="http://mocksession:8080/minecraft/client")
                configure_client_hosts(args)
                hosts = Path(out).resolve() / "client.hosts"
                self.assertEqual(shlex.split(os.environ["CLIENT_JVM_ARGS"]), ["-ea", f"-Djdk.net.hosts.file={hosts}"])
                self.assertEqual(hosts.read_text().splitlines()[-2:],
                                 [f"{addresses[args.via]} suite-server", "10.0.0.4 mocksession"])
                self.assertEqual(Client(args, "probe", None).args.server, "suite-server:25565")

    def test_profile_online_mode(self):
        for profile in ("default", "village", "flat-online"):
            self.assertTrue(online(profile))
        for profile in ("flat", "default-offline", "protocol"):
            self.assertFalse(online(profile))
        for profile in ("../default", "absent-profile"):
            with self.assertRaises(ValueError):
                online(profile)
        with patch("harness.suite.client_profile.read_overrides", return_value={"online-mode": "typo"}):
            with self.assertRaises(ValueError):
                online("flat-online")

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

    def failures(self, *frames, authenticated=True, signed=True):
        records = number(list(frames))
        records[0]["started"] = "1970-01-01T00:00:00+00:00"
        records.append({"type": "end", "encryption": {"authenticated": authenticated}})
        self.path.write_text("".join(json.dumps(row) + "\n" for row in records))
        return chat_inputs(self.path, self.rows, "probe", signed=signed)

    def test_unsigned_chat_and_command(self):
        message = self.message | {"hex": "090568656c6c6f000001a2ba078ab66bd6e04d5a9106ed000000000000"}
        command = self.command | {"name": "chat_command", "hex": "07" + encode_string("me waves").hex()}
        self.rows[1]["input"][1] = "/me waves"
        self.assertEqual(self.failures(message, command, authenticated=False, signed=False), [])
        self.assertEqual(self.failures(message, signed=False), [1])
        self.assertEqual(self.failures(command, signed=False), [0])
        self.assertEqual(self.failures(message, command, command, signed=False), [1])
        self.assertEqual(self.failures(message, self.command, signed=False), [1])
        for i in range(7, 23):
            raw = bytearray.fromhex(message["hex"])
            raw[i] ^= 1
            self.assertEqual(self.failures(message | {"hex": raw.hex()}, command, signed=False), [0])
        for bad in (message["hex"][:-2], message["hex"][:-2] + "01", message["hex"] + "00",
                    "09" + (encode_string("other") + bytes(22)).hex()):
            self.assertEqual(self.failures(message | {"hex": bad}, command, signed=False), [0])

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

    def test_join_without_chat_still_needs_authentication(self):
        start = '{"type":"header"}\n{"type":"frame","seq":0,"len":1,"hex":"01"}\n'
        for flag in (None, False, "true", 1, True):
            end = {"type": "end", "frames": 1, "errors": [], "encryption": {"authenticated": flag}}
            self.path.write_text(start + json.dumps(end))
            self.assertTrue(complete_trace(self.path))
            self.assertEqual(complete_trace(self.path, authenticated=True), flag is True)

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
