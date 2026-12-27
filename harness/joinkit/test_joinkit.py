"""Tests for the join kit. Run: python3 -m unittest harness.joinkit.test_joinkit

The golden tests read vanilla traces from ~/.cache/coagulate/traces/java-ref and skip when the cache
is absent.
"""

import glob
import json
import os
import socket
import threading
import unittest
import zlib

from harness.joinkit import compare
from harness.joinkit import decoders
from harness.joinkit import logincrypto
from harness.joinkit import online
from harness.joinkit import proxy
from harness.joinkit.client import check_trace
from harness.joinkit.wire import (DecodeError, Reader, encode_string, encode_varint, offline_uuid, pack_body,
                                  read_raw_frame, unpack_body)

TRACE_DIR = os.path.join(os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate")), "traces", "java-ref")


def vanilla_traces() -> list[str]:
    return sorted(p for p in glob.glob(os.path.join(TRACE_DIR, "*.jsonl")) if not os.path.islink(p))


def vanilla_traces_or_skip(test: unittest.TestCase) -> list[str]:
    """Skips only when the trace folder does not exist; a folder with no traces is a failure, so that a
    broken capture never looks like a passed test."""
    if not os.path.isdir(TRACE_DIR):
        test.skipTest(f"no vanilla trace folder {TRACE_DIR}")
    traces = vanilla_traces()
    test.assertTrue(traces, f"{TRACE_DIR} has no trace files")
    return traces


class WireTest(unittest.TestCase):
    def test_varint_vectors(self):
        vectors = {0: "00", 1: "01", 127: "7f", 128: "8001", 255: "ff01", 25565: "ddc701",
                   2097151: "ffff7f", 2147483647: "ffffffff07", -1: "ffffffff0f", -2147483648: "8080808008"}
        for value, encoded in vectors.items():
            self.assertEqual(encode_varint(value).hex(), encoded)
            self.assertEqual(Reader(bytes.fromhex(encoded)).varint(), value)

    def test_varint_too_long(self):
        with self.assertRaises(DecodeError):
            Reader(bytes.fromhex("ffffffffff01")).varint()

    def test_truncated_input(self):
        with self.assertRaises(DecodeError):
            Reader(b"\x05ab").string()

    def test_position(self):
        packed = ((-7 & 0x3FFFFFF) << 38) | ((12 & 0x3FFFFFF) << 12) | (-59 & 0xFFF)
        self.assertEqual(Reader(packed.to_bytes(8, "big")).position(), (-7, -59, 12))

    def test_offline_uuid(self):
        # Value from the vanilla Login Finished packet for the name "Probe".
        self.assertEqual(str(offline_uuid("Probe")), "3f0ca0c8-9f16-3b87-92fb-b626b9a1bb99")

    def test_compression_round_trip(self):
        for body in (b"\x01small", bytes(range(256)) * 4):
            frame = pack_body(body, 256)
            r = Reader(frame)
            length = r.varint()
            self.assertEqual(length, len(frame) - r.pos)
            self.assertEqual(unpack_body(frame[r.pos:], 256), body)

    def test_compressed_below_threshold_is_rejected(self):
        body = b"\x01" * 10
        frame = encode_varint(len(body)) + zlib.compress(body)
        with self.assertRaises(DecodeError):
            unpack_body(frame, 256)

    def test_bad_declared_length_is_rejected(self):
        body = b"\x01" * 300
        frame = encode_varint(len(body) + 1) + zlib.compress(body)
        with self.assertRaises(DecodeError):
            unpack_body(frame, 256)

    def test_nbt(self):
        compound = bytes.fromhex("0a" "0800047465787400026869" "0300016e0000002a" "00")
        self.assertEqual(Reader(compound).nbt(), {"text": "hi", "n": 42})
        with self.assertRaises(DecodeError):
            Reader(bytes.fromhex("0a08000474")).nbt()


class DecoderTest(unittest.TestCase):
    def test_paletted_single_value(self):
        values = decoders.paletted_container(Reader(b"\x00\x09"), 4096, 100, block_states=True)
        self.assertEqual(set(values), {9})

    def test_paletted_index_outside_palette(self):
        data = b"\x04" + encode_varint(2) + b"\x00\x01" + b"\xff" * (256 * 8)
        with self.assertRaises(DecodeError):
            decoders.paletted_container(Reader(data), 4096, 100, block_states=True)

    def test_block_states_need_four_bits(self):
        data = b"\x02" + encode_varint(2) + b"\x00\x01" + b"\x00" * (128 * 8)
        with self.assertRaises(DecodeError):
            decoders.paletted_container(Reader(data), 4096, 100, block_states=True)

    @staticmethod
    def spawn_info(dimension_type: int, dimension: str) -> bytes:
        return (encode_varint(dimension_type) + encode_string(dimension) + encode_varint(0) + encode_varint(0)
                + b"\x00\x00" + encode_varint(0) + encode_varint(63))

    def test_respawn_changes_the_dimension(self):
        """Codegen #345: after a Respawn into the Nether the client decodes chunks with 16 sections (the
        Nether's dimension type), and the level of the old dimension is gone."""
        world = decoders.World()
        world.registries["minecraft:dimension_type"] = [("minecraft:overworld", None), ("minecraft:the_nether", None)]
        dimensions = encode_varint(2) + encode_string("minecraft:overworld") + encode_string("minecraft:the_nether")
        login = (b"\x00\x00\x00\x07\x00" + dimensions + encode_varint(20) + encode_varint(4) + encode_varint(4)
                 + b"\x00\x01\x00" + self.spawn_info(0, "minecraft:overworld") + b"\x00\x00")
        decoders.login(Reader(login), world)
        self.assertEqual((world.min_y(), world.section_count()), (-64, 24))
        world.chunks.add((0, 0))
        respawn = decoders.respawn(Reader(self.spawn_info(1, "minecraft:the_nether") + b"\x03"), world)
        self.assertEqual(respawn["data_kept"], 3)
        self.assertEqual((world.min_y(), world.section_count(), world.chunks), (0, 16, set()))
        decoders.respawn(Reader(self.spawn_info(0, "minecraft:overworld") + b"\x00"), world)
        self.assertEqual(world.section_count(), 24)
        for bad in (self.spawn_info(5, "minecraft:the_nether") + b"\x00", self.spawn_info(1, "minecraft:the_moon") + b"\x00"):
            with self.assertRaises(DecodeError):
                decoders.respawn(Reader(bad), world)
            self.assertEqual(world.section_count(), 24)
        with self.assertRaises(DecodeError):
            decoders.respawn(Reader(self.spawn_info(1, "minecraft:the_nether") + b"\x00"), decoders.World())

    def test_registry_sent_twice(self):
        world = decoders.World()
        packet = encode_string("minecraft:cat_variant") + encode_varint(1) + encode_string("minecraft:red") + b"\x00"
        decoders.registry_data(Reader(packet), world)
        with self.assertRaises(DecodeError):
            decoders.registry_data(Reader(packet), world)


class BotSendTest(unittest.TestCase):
    def test_send_takes_the_lock_once(self):
        """A named send and a raw send both reach the socket (an earlier version locked twice and hung)."""
        from harness.joinkit.bot import Bot
        bot = Bot("localhost", 25565, "Probe")
        sent = []
        bot.sock = type("Sock", (), {"sendall": lambda self, data: sent.append(data)})()
        bot.state = "play"
        done = threading.Event()

        def work():
            bot.send("client_tick_end")
            bot.send_raw(0x0D, "client_tick_end")
            done.set()
        threading.Thread(target=work, daemon=True).start()
        self.assertTrue(done.wait(5), "send deadlocked")
        self.assertEqual(len(sent), 2)


class CheckTraceTest(unittest.TestCase):
    def test_first_bad_frame(self):
        path = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"joinkit-bad-{os.getpid()}.jsonl")
        frames = [("play", "set_held_slot", "6c03"), ("play", "set_held_slot", "6c09"), ("play", "game_event", "280d")]
        with open(path, "w") as handle:
            for seq, (state, name, body) in enumerate(frames):
                handle.write(json.dumps({"type": "frame", "seq": seq, "dir": "s2c", "state": state, "name": name, "hex": body}) + "\n")
        try:
            report = check_trace(path)
        finally:
            os.remove(path)
        self.assertFalse(report["ok"])
        self.assertEqual(report["error_count"], 2)
        bad = report["first_bad_frame"]
        self.assertEqual((bad["seq"], bad["name"], bad["offset"]), (1, "set_held_slot", 2))


class CompareTest(unittest.TestCase):
    def test_runs_merge_and_ignore(self):
        frames = [("play", "s2c", "a"), ("play", "s2c", "a"), ("play", "s2c", "set_time"), ("play", "s2c", "b")]
        self.assertEqual(compare.runs(frames, {"set_time"}), ["play          s2c a x2", "play          s2c b"])


class ProxyTest(unittest.TestCase):
    """Runs a fake server through the proxy and checks the trace and the compression switch."""

    def test_login_compression_switch(self):
        names = {("handshake", "c2s", 0): "intention", ("login", "c2s", 0): "hello",
                 ("login", "s2c", 3): "setup_compression", ("login", "s2c", 2): "login_finished",
                 ("login", "c2s", 3): "login_acknowledged", ("configuration", "s2c", 7): "registry_data",
                 ("configuration", "c2s", 2): "custom_payload"}
        client_end, proxy_client = socket.socketpair()
        proxy_server, server_end = socket.socketpair()
        path = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"joinkit-test-{os.getpid()}.jsonl")
        session = proxy.Session(proxy_client, proxy_server, path, "test", names, ("test", 0))
        thread = threading.Thread(target=session.run)
        thread.start()
        big = b"\x07" + bytes(300)
        try:
            client_end.sendall(pack_body(b"\x00" + encode_varint(779) + encode_string("x") + b"\x63\xdd\x02", None))
            client_end.sendall(pack_body(b"\x00" + encode_string("Probe") + bytes(16), None))
            for _ in range(2):
                read_raw_frame(server_end)
            server_end.sendall(pack_body(b"\x03" + encode_varint(256), None))
            server_end.sendall(pack_body(b"\x02" + bytes(16) + encode_string("Probe") + b"\x00" + bytes(16) + b"\x02", None))
            for _ in range(2):
                read_raw_frame(client_end)
            client_end.sendall(pack_body(b"\x03", None))
            read_raw_frame(server_end)
            server_end.sendall(pack_body(big, 256))
            read_raw_frame(client_end)
            client_end.sendall(pack_body(b"\x02" + encode_string("minecraft:brand"), 256))
            read_raw_frame(server_end)
        finally:
            client_end.close()
            server_end.close()
            thread.join(5)
        with open(path) as handle:
            records = [json.loads(line) for line in handle]
        os.remove(path)
        frames = [r for r in records if r["type"] == "frame"]
        self.assertEqual([(f["state"], f["name"]) for f in frames], [
            ("handshake", "intention"), ("login", "hello"), ("login", "setup_compression"),
            ("login", "login_finished"), ("login", "login_acknowledged"),
            ("configuration", "registry_data"), ("configuration", "custom_payload")])
        self.assertEqual(bytes.fromhex(frames[5]["hex"]), big)
        self.assertEqual(records[-1]["type"], "end")


class CryptoVectorTest(unittest.TestCase):
    def test_aes128_fips197(self):
        rk = logincrypto.aes128_key_schedule(bytes(range(16)))
        self.assertEqual(logincrypto.aes128_encrypt_block(rk, bytes.fromhex("00112233445566778899aabbccddeeff")).hex(),
                         "69c4e0d86a7b0430d8cdb78070b4c55a")
        rk = logincrypto.aes128_key_schedule(bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c"))
        self.assertEqual(logincrypto.aes128_encrypt_block(rk, bytes.fromhex("3243f6a8885a308d313198a2e0370734")).hex(),
                         "3925841d02dc09fbdc118597196a0b32")

    def test_cfb8_sp800_38a(self):
        key, iv = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c"), bytes(range(16))
        plain = bytes.fromhex("6bc1bee22e409f96e93d7e117393172aae2d")
        cipher = bytes.fromhex("3b79424c9c0dd436bace9e0ed4586a4f32b9")
        self.assertEqual(logincrypto.CFB8(key, iv, decrypt=False).update(plain), cipher)
        self.assertEqual(logincrypto.CFB8(key, iv, decrypt=True).update(cipher), plain)

    def test_cfb8_is_one_stream(self):
        data = os.urandom(3000)
        whole = logincrypto.CFB8(bytes(16), bytes(16), decrypt=False).update(data)
        parts = logincrypto.CFB8(bytes(16), bytes(16), decrypt=False)
        self.assertEqual(b"".join(parts.update(data[i:i + 7]) for i in range(0, len(data), 7)), whole)
        self.assertEqual(logincrypto.CFB8(bytes(16), bytes(16), decrypt=True).update(whole), data)

    def test_x25519_rfc7748(self):
        self.assertEqual(logincrypto.x25519(
            bytes.fromhex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"),
            bytes.fromhex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c")).hex(),
            "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")
        alice = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
        bob = bytes.fromhex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
        self.assertEqual(logincrypto.x25519_public(alice).hex(),
                         "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")
        self.assertEqual(logincrypto.x25519_public(bob).hex(),
                         "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
        shared = "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
        self.assertEqual(logincrypto.x25519_shared(alice, logincrypto.x25519_public(bob)).hex(), shared)
        self.assertEqual(logincrypto.x25519_shared(bob, logincrypto.x25519_public(alice)).hex(), shared)
        with self.assertRaises(ValueError):
            logincrypto.x25519_shared(alice, bytes(32))

    def test_hkdf_rfc5869_case1(self):
        prk = logincrypto.hkdf_extract(bytes(range(13)), b"\x0b" * 22)
        self.assertEqual(prk.hex(), "077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5")
        self.assertEqual(logincrypto.hkdf_expand(prk, bytes(range(0xF0, 0xFA)), 42).hex(),
                         "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865")

    def test_java_random_and_hash_code(self):
        self.assertEqual(logincrypto.JavaRandom(42).next_int(), -1170105035)
        self.assertEqual(logincrypto.java_hash_code(bytes.fromhex("01ff")), 991)
        self.assertEqual(logincrypto.java_hash_code(b""), 1)

    def test_spki(self):
        raw = os.urandom(32)
        self.assertEqual(logincrypto.spki_decode(logincrypto.spki_encode(raw)), raw)
        for bad in (b"", logincrypto.spki_encode(raw)[:-1], b"\x00" + logincrypto.spki_encode(raw)[1:]):
            with self.assertRaises(ValueError):
                logincrypto.spki_decode(bad)


# Known answers of the vanilla 26.4 key exchange, from pkg/crypto/login_tests.blood (published with
# the Velocity and Passage implementations).
KNOWN_LOGINS = [
    dict(name="Notch", protocol=1073742174, salt=81985529216486895, authenticate=True,
         server_private="5478c5613ba5000d00189e7f8daaf69f92294f8cd2cbf552f618108edc7958db",
         server_public="302a300506032b656e0321009ae55a19e16e7cca1090d28a0a0bfdf3f6520baa21396b47f6c5d674a5223700",
         client_public="302a300506032b656e0321000c3663bd4d628c6631ddced483ebb76e191ef4fde62c542d8b2c188f2879296b",
         signature="3eefb2ea1d95bb3bd207aa58f9a88b945f48be3e53e495c48c8efac18d9d6360",
         server_hash="0TE8IQADBPBPAVDLKLA1GAB3RV2I4SMO70PVR0KT",
         s2c="3c66b44c0119a5559cc5b953c65f4a3e", c2s="2c2b3e679fc77fe1b5a8e5d2664357be",
         s2c_iv="5a1715088275f81730b426785b2fdfd3", c2s_iv="ac4217eb7a356e779a4f3003b45f6c56",
         s2c_cipher="81fb4e4676a3b50bfbb87fd71a057e43e332065b238d2b3db420",
         c2s_cipher="56c76158ed4885db198b9fc2700773d6ebe4367bf88337e22ece"),
    dict(name="jeb_", protocol=778, salt=-6066532066870390270, authenticate=False,
         server_private="86a5435e64e5147b0b69c2196f8487bf38c712565899d24b422805e7a265a617",
         server_public="302a300506032b656e032100613def833aa695f6230f4af2aff7b04a2808d9dbfe72f7abd5a62e1bbc9cae1e",
         client_public="302a300506032b656e032100c7e04f4d9e5fc4a8be68ef5cc5fd3284d2b2979fd65eee51c662750daff4912a",
         signature="4687badc15ec05eba3e9d58bf374f9f58a81d2b33104ccf96c64eb0fe7693c95",
         server_hash="7CVI49CH73VC35CK9GSSPT1SKODQMFNMIPUDHB2R",
         s2c="bfc18072ffc000dfc11d396e152eb3ff", c2s="cb01a8fcd46a15435ecab7f39b4dcee5",
         s2c_iv="d9c89dcf53074fdc8ca632eeb89e73f1", c2s_iv="33795b90bd6bc2b1798aa680a0d814a8",
         s2c_cipher="2910000c58f24830980113b3d63bee8cdfde90fd0ecfb30dfc6d",
         c2s_cipher="fe87bd0aa8e81ab37a6e79d10d98de94604db18c6321e6d03fc6"),
]


class SessionKeysTest(unittest.TestCase):
    def test_vanilla_known_answers(self):
        message = b"Velocity 26.4 known answer"
        for v in KNOWN_LOGINS:
            with self.subTest(name=v["name"]):
                private = bytes.fromhex(v["server_private"])
                server_public = logincrypto.spki_encode(logincrypto.x25519_public(private))
                self.assertEqual(server_public.hex(), v["server_public"])
                client_public = bytes.fromhex(v["client_public"])
                shared = logincrypto.x25519_shared(private, logincrypto.spki_decode(client_public))
                keys = logincrypto.SessionKeys(shared, v["protocol"], v["salt"], v["authenticate"],
                                               "server", server_public, v["name"], client_public)
                self.assertEqual(keys.integrity_digest().hex(), v["signature"])
                self.assertEqual(keys.server_id(), v["server_hash"])
                self.assertEqual((keys.a_to_b.hex(), keys.b_to_a.hex()), (v["s2c"], v["c2s"]))
                self.assertEqual(tuple(iv.hex() for iv in keys.ivs()), (v["s2c_iv"], v["c2s_iv"]))
                inbound, outbound = keys.ciphers("server")
                self.assertEqual(outbound.update(message).hex(), v["s2c_cipher"])
                self.assertEqual(inbound.update(bytes.fromhex(v["c2s_cipher"])), message)
                client_in, client_out = keys.ciphers("client")
                self.assertEqual(client_out.update(message).hex(), v["c2s_cipher"])
                self.assertEqual(client_in.update(bytes.fromhex(v["s2c_cipher"])), message)
                flipped = logincrypto.SessionKeys(shared, v["protocol"], v["salt"], not v["authenticate"],
                                                  "server", server_public, v["name"], client_public)
                self.assertNotEqual(flipped.integrity_digest(), keys.integrity_digest())

    def test_client_and_server_exchange_agree(self):
        server = online.ServerExchange(authenticate=False)
        key_packet = online.decode_key_packet(Reader(server.key_packet()))
        self.assertEqual(key_packet["server_id"], "server")
        client_side = online.ClientExchange("Probe", key_packet)
        response = online.decode_serverbound_key(Reader(client_side.response()))
        server.accept("Probe", response)
        self.assertEqual(server.keys.server_id(), client_side.keys.server_id())
        with self.assertRaises(ValueError):
            online.ServerExchange(authenticate=False).accept("Probe", response)


class OnlineProxyTest(unittest.TestCase):
    """Online login through the proxy: fake server and fake client, the mock session service in a
    thread. The trace must hold the server's frames, decrypted."""

    def setUp(self):
        from http.server import ThreadingHTTPServer

        from harness.mocksession import mocksession, rsa
        mocksession.Handler.mock = mocksession.Mock(rsa.PrivateKey.generate(1024), None, [])
        mocksession.Handler.log_message = lambda *a: None
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), mocksession.Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.session_url = f"http://127.0.0.1:{self.http.server_address[1]}"

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()

    def test_online_login(self):
        names = {("handshake", "c2s", 0): "intention", ("login", "c2s", 0): "hello", ("login", "s2c", 1): "key",
                 ("login", "c2s", 1): "key", ("login", "s2c", 6): "apply_options", ("login", "c2s", 5): "options_applied",
                 ("login", "s2c", 3): "setup_compression", ("login", "s2c", 2): "login_finished",
                 ("login", "c2s", 3): "login_acknowledged", ("configuration", "s2c", 7): "registry_data"}
        client_raw, proxy_client = socket.socketpair()
        proxy_server, server_raw = socket.socketpair()
        client_end, server_end = online.CipherSocket(client_raw), online.CipherSocket(server_raw)
        path = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"joinkit-online-{os.getpid()}.jsonl")
        session = proxy.Session(proxy_client, proxy_server, path, "test", names, ("test", 0), self.session_url)
        thread = threading.Thread(target=session.run)
        thread.start()
        mock = online.SessionClient(self.session_url)
        big = b"\x07" + bytes(300)

        def body(sock, threshold=None):
            return unpack_body(read_raw_frame(sock)[1], threshold)

        try:
            client_end.sendall(pack_body(b"\x00" + encode_varint(779) + encode_string("x") + b"\x63\xdd\x02", None))
            client_end.sendall(pack_body(b"\x00" + encode_string("Probe") + offline_uuid("Probe").bytes, None))
            for _ in range(2):
                read_raw_frame(server_end)
            server = online.ServerExchange(authenticate=True)
            server_end.sendall(pack_body(b"\x01" + server.key_packet(), None))

            key_packet = online.decode_key_packet(Reader(body(client_end)[1:]))
            client_side = online.ClientExchange("Probe", key_packet)
            mock.join("Probe", offline_uuid("Probe"), client_side.keys.server_id())
            client_end.sendall(pack_body(b"\x01" + client_side.response(), None))

            server.accept("Probe", online.decode_serverbound_key(Reader(body(server_end)[1:])))
            self.assertIsNotNone(mock.has_joined("Probe", server.keys.server_id()))
            server_end.sendall(pack_body(b"\x06\x01", None))
            self.assertEqual(body(server_end), b"\x05")
            server_end.decryptor, server_end.encryptor = server.ciphers()
            server_end.sendall(pack_body(b"\x03" + encode_varint(256), None))
            server_end.sendall(pack_body(b"\x02" + offline_uuid("Probe").bytes + encode_string("Probe") + b"\x00"
                                         + bytes(16) + b"\x02", None))

            self.assertEqual(body(client_end), b"\x06\x01")
            decryptor, encryptor = client_side.ciphers()
            client_end.decryptor = decryptor
            client_end.sendall(pack_body(b"\x05", None))
            client_end.encryptor = encryptor
            self.assertEqual(body(client_end), b"\x03" + encode_varint(256))
            self.assertEqual(body(client_end)[0], 2)
            client_end.sendall(pack_body(b"\x03", None))
            self.assertEqual(body(server_end), b"\x03")
            server_end.sendall(pack_body(big, 256))
            self.assertEqual(body(client_end, 256), big)
        finally:
            client_raw.close()
            server_raw.close()
            thread.join(5)
        with open(path) as handle:
            records = [json.loads(line) for line in handle]
        os.remove(path)
        frames = [(r["dir"], r["state"], r["name"]) for r in records if r["type"] == "frame"]
        self.assertEqual(frames, [
            ("c2s", "handshake", "intention"), ("c2s", "login", "hello"), ("s2c", "login", "key"),
            ("c2s", "login", "key"), ("s2c", "login", "apply_options"), ("c2s", "login", "options_applied"),
            ("s2c", "login", "setup_compression"), ("s2c", "login", "login_finished"),
            ("c2s", "login", "login_acknowledged"), ("s2c", "configuration", "registry_data")])
        self.assertEqual(bytes.fromhex(records[-2]["hex"]), big)
        self.assertEqual(records[-1]["encryption"], {"upstream": True, "downstream": True, "authenticated": True})
        self.assertEqual(records[-1]["errors"], [])


class GoldenTraceTest(unittest.TestCase):
    def test_vanilla_traces_decode(self):
        traces = vanilla_traces_or_skip(self)
        for path in traces:
            with self.subTest(trace=os.path.basename(path)):
                report = check_trace(path)
                self.assertEqual(report["errors"], [])
                self.assertEqual(report["registries_received"], 34)
                self.assertGreater(report["chunks_received"], 0)

    def test_corrupt_chunk_is_detected(self):
        traces = vanilla_traces_or_skip(self)
        world = decoders.World()
        with open(traces[-1]) as handle:
            for line in handle:
                record = json.loads(line)
                if record.get("type") != "frame" or record["dir"] != "s2c":
                    continue
                decoder = decoders.DECODERS.get((record["state"], record["name"]))
                body = bytes.fromhex(record["hex"])
                if record["name"] == "level_chunk_with_light":
                    r = Reader(body[:-1])
                    r.varint()
                    with self.assertRaises(DecodeError):
                        decoder(r, world)
                        r.end("chunk")
                    return
                if decoder:
                    r = Reader(body)
                    r.varint()
                    decoder(r, world)
        self.fail("no chunk in the trace")


if __name__ == "__main__":
    unittest.main()
