from argparse import Namespace
import json
import os
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import Mock, patch

from harness.diff.test_rules import frame, number
from harness.joinkit.wire import encode_string, offline_uuid
from harness.suite.chat import chat_inputs
from harness.suite.client_profile import online
from harness.suite.real_client import Client, ClientRunner, configure_client_hosts
from harness.suite.trace import complete_trace, step_frames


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

    def reply(self, number, index, text, time, chat_type=None):
        if chat_type is None:
            chat_type = 2 if text == "waves" else 1
        name = b"\x0a\x08\x00\x04text\x00\x05probe\x00"
        body = (bytes([0x43, number]) + offline_uuid("probe").bytes + bytes([index, 1])
                + bytes(256) + encode_string(text) + bytes(19) + bytes([chat_type]) + name
                + (b"\x01" + name if chat_type == 4 else b"\x00"))
        return frame("play", "s2c", "player_chat") | {"hex": body.hex(), "t": time}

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
        self.assertEqual(self.failures(self.session, self.message, self.reply(0, 0, "hello", 1.2),
                                       self.command, self.reply(1, 1, "waves", 2.2)), [])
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

    def test_online_unsigned_commands_need_a_packet_but_no_message_index(self):
        self.rows.insert(1, {"kind": "command", "input": ["probe", "list"], "start": 1.5})
        command = self.command | {"name": "chat_command", "hex": "07" + encode_string("list").hex(), "t": 1.6}
        before = (self.session, self.message, self.reply(0, 0, "hello", 1.2))
        after = (self.command, self.reply(1, 1, "waves", 2.2))
        self.assertEqual(self.failures(*before, command, *after), [])
        self.assertEqual(self.failures(*before, *after), [1])
        self.assertEqual(self.failures(*before, command, command, *after), [1])
        self.assertEqual(self.failures(*before, command | {"hex": "07" + encode_string("seed").hex()}, *after), [1])
        self.rows[1] = {"kind": "sleep", "input": 0.5, "start": 1.5}
        self.assertEqual(self.failures(*before, command, *after), [1])

    def test_signed_delivery_requires_exact_echo_in_order(self):
        first = self.reply(0, 0, "hello", 1.2)
        last = self.reply(1, 1, "waves", 2.2)
        self.assertEqual(self.failures(self.session, self.message, self.command), [0])
        self.assertEqual(self.failures(self.session, first, self.message, self.command, last), [0])
        self.assertEqual(self.failures(self.session, self.message, first, self.command), [1])
        self.assertEqual(self.failures(self.session, self.message, first, self.command, last, last), [1])
        for offset in (0, 1, 2, 18, 19, 20, 275, 277, 282, 297, 298, 299, 300, 301, -3):
            raw = bytearray.fromhex(first["hex"])
            raw[offset] ^= 1
            bad = first | {"hex": raw.hex()}
            self.assertEqual(self.failures(self.session, self.message, bad, self.command, last), [0])
        for bad in (first | {"t": 2.2}, first | {"hex": "43"}, first | {"hex": first["hex"][:-2]}):
            self.assertEqual(self.failures(self.session, self.message, bad, self.command, last), [0])

    def test_private_message_to_self_requires_both_copies(self):
        self.rows = [{"kind": "command", "input": ["probe", "msg probe hi"], "start": 1}]
        raw = b"\x08" + encode_string("msg probe hi") + bytes(16) + b"\x01" + encode_string("message") + bytes(261)
        command = self.command | {"hex": raw.hex()}
        sent = self.reply(0, 0, "hi", 2.2, 4)
        received = self.reply(1, 0, "hi", 2.3, 3)
        self.assertEqual(self.failures(self.session, command, sent, received), [])
        self.assertEqual(self.failures(self.session, command, sent), [0])
        self.assertEqual(self.failures(self.session, command, sent, sent), [0])
        for bad in (self.reply(0, 0, "hi", 2.2, 3), sent | {"hex": sent["hex"] + "00"},
                    sent | {"hex": sent["hex"][:-12] + b"other\x00".hex()}):
            self.assertEqual(self.failures(self.session, command, bad, received), [0])
        bad = command | {"hex": raw.replace(b"message", b"invalid").hex()}
        self.assertEqual(self.failures(self.session, bad, sent, received), [0])

    def test_join_without_chat_still_needs_authentication(self):
        start = '{"type":"header"}\n' + json.dumps(dict(type="frame", seq=0, len=1, hex="00", id=0,
                                                       dir="c2s", state="handshake", name="intention")) + "\n"
        for flag in (None, False, "true", 1, True):
            end = {"type": "end", "frames": 1, "errors": [], "encryption": {"authenticated": flag}}
            self.path.write_text(start + json.dumps(end))
            self.assertTrue(complete_trace(self.path))
            self.assertEqual(complete_trace(self.path, authenticated=True), flag is True)

    def test_malformed_encryption_and_non_object_trace_records(self):
        header = dict(type="header")
        frame = dict(type="frame", seq=0, len=1, hex="00", id=0, dir="c2s", state="handshake", name="intention")
        end = dict(type="end", frames=1, errors=[], encryption={"authenticated": True})
        for value in (None, [], False, "bad"):
            for records in ([value, frame, end], [header, value, end], [header, frame, value]):
                with self.subTest(records=records):
                    self.path.write_text("\n".join(map(json.dumps, records)))
                    self.assertFalse(complete_trace(self.path, authenticated=True))
            with self.subTest(encryption=value):
                self.path.write_text("\n".join(map(json.dumps, [header, frame, end | {"encryption": value}])))
                self.assertFalse(complete_trace(self.path, authenticated=True))
                self.assertEqual(list(step_frames(self.path, [], "c2s", set(), authenticated=True)), [])

    def test_unsigned_or_mistimed(self):
        first = self.reply(0, 0, "hello", 1.2)
        last = self.reply(1, 1, "waves", 2.2)
        self.assertTrue(self.failures(self.message, self.session, self.message, first, self.command, last))
        self.assertTrue(self.failures(self.session, self.message, first, self.command, last, self.message | {"t": 0.5}))
        unsigned = frame("play", "c2s", "chat", encode_string("hello") + bytes(22))
        self.assertEqual(self.failures(self.session, unsigned, self.command, last)[0], 0)
        self.assertEqual(self.failures(self.session, self.session, self.message, first, self.command, last), [0, 1])
        self.assertEqual(self.failures(self.session, self.message, self.command | {"t": 1.2}), [0, 1])
        self.assertEqual(self.failures(self.session, self.message, first, self.command | {"hex": "08"}), [1])
        self.assertEqual(self.failures(self.session, self.message, first, self.command | {"name": "chat_command"}), [1])

    def test_chat_and_command_input(self):
        runner = ClientRunner.__new__(ClientRunner)
        player = Mock()
        runner.bots = {"probe": player}
        for kind, text, typed in [("chat", "hello", "hello"), ("command", "me waves", "/me waves"),
                                  ("command", "/msg probe hi", "/msg probe hi")]:
            runner.do(kind, ["probe", text])
            player.type_chat.assert_called_with(typed)
