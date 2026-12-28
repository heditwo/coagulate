"""RCON reply framing and request identity."""

import random
import struct
import unittest
from unittest.mock import Mock, patch

from harness.diff import rcon


def frame(sequence, kind, payload=b""):
    return struct.pack("<iii", len(payload) + 10, sequence, kind) + payload + b"\0\0"


def connection(data, width=1):
    sock = Mock()
    source = bytearray(data)

    def read(count):
        chunk = bytes(source[:min(width, count)])
        del source[:len(chunk)]
        return chunk

    sock.recv.side_effect = read
    return sock


class RconFramesTest(unittest.TestCase):
    def test_authentication_checks_id_kind_and_body(self):
        for raw in (frame(-1, 2), frame(2, 2), frame(1, 0), frame(1, 2, b"hello"), frame(1, 2)[:-1]):
            sock = connection(raw)
            with patch("socket.create_connection", return_value=sock), self.assertRaises(OSError):
                rcon.Rcon("java-ref", 25575, "test")
            sock.close.assert_called_once()

    def test_incomplete_invalid_and_late_frames_break_the_channel(self):
        valid = frame(2, 0, b"ok")
        invalid = [valid[:n] for n in range(len(valid))]
        invalid += [struct.pack("<i", n) for n in (-1, 0, 9, rcon.MAX_REPLY_LENGTH + 1, 2**31 - 1)]
        invalid += [valid[:-2] + b"x\0", valid[:-1] + b"x", frame(2, 2), frame(2, 0, b"\xff"), frame(1, 0)]
        for raw in invalid:
            sock = connection(frame(1, 2) + raw)
            with self.subTest(raw=raw), patch("socket.create_connection", return_value=sock):
                client = rcon.Rcon("java-ref", 25575, "test")
                with self.assertRaises(ConnectionError):
                    client.command("list")
                with self.assertRaises(ConnectionError):
                    client.command("seed")
                self.assertEqual(sock.sendall.call_count, 2)

    def test_utf8_responses_across_stream_boundaries(self):
        randomizer = random.Random(779)
        texts = ["", "一" * 4095, "🧪" * 2047]
        texts += ["".join(randomizer.choices("Aa0 §ä一🧪", k=randomizer.randrange(129))) for _ in range(64)]
        replies = b"".join(frame(i, 0, text.encode()) for i, text in enumerate(texts, 2))
        for width in (1, 3, 4096, 16384):
            sock = connection(frame(1, 2) + replies, width)
            with patch("socket.create_connection", return_value=sock):
                client = rcon.Rcon("java-ref", 25575, "test")
                self.assertEqual([client.command("list") for _ in texts], texts)

    def test_full_chunks_have_an_explicit_end_before_the_next_command(self):
        for parts in (["一" * 4096], ["🧪" * 2048, "a" * 4096], ["x" * 4096, "last"]):
            replies = b"".join(frame(2, 0, part.encode()) for part in parts)
            sock = connection(frame(1, 2) + replies + frame(3, 0, b"Unknown request c8") + frame(4, 0, b"ok"), 37)
            with patch("socket.create_connection", return_value=sock):
                client = rcon.Rcon("java-ref", 25575, "test")
                self.assertEqual(client.command("list"), "".join(parts))
                self.assertEqual(sock.sendall.call_args.args[0], frame(3, 200))
                self.assertEqual(client.command("seed"), "ok")

    def test_wrong_chunk_boundaries_and_markers_are_not_partial_successes(self):
        full = frame(2, 0, b"a" * 4096)
        for raw in (full, full + frame(3, 0, b"wrong"), full + frame(4, 0), full + frame(2, 0),
                    full + frame(2, 0, b"end") + full, frame(2, 0, b"a" * 4097)):
            sock = connection(frame(1, 2) + raw, 16384)
            with patch("socket.create_connection", return_value=sock):
                client = rcon.Rcon("java-ref", 25575, "test")
                with self.assertRaises(ConnectionError):
                    client.command("list")
                self.assertTrue(client.broken)
