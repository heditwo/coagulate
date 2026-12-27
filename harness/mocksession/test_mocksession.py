"""Tests for the mock session service. Run: python3 -m unittest discover -s harness/mocksession

AuthCheckTest runs AuthCheck.java with authlib 13 and the vanilla server jar from ~/.cache/coagulate
(the code that the vanilla server and client use) against the mock. It skips when Java or the
cache is absent.
"""

import base64
import json
import os
import shutil
import subprocess
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from harness.mocksession import mocksession
from harness.mocksession import rsa

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate"))
KEY = rsa.PrivateKey.generate(2048)


class RsaTest(unittest.TestCase):
    def test_sign_and_verify(self):
        for digest in ("sha1", "sha256"):
            signature = KEY.sign(b"payload", digest)
            self.assertEqual(len(signature), 256)
            self.assertTrue(rsa.verify(KEY.n, KEY.e, b"payload", signature, digest))
            self.assertFalse(rsa.verify(KEY.n, KEY.e, b"payloaD", signature, digest))

    def test_stored_key_round_trip(self):
        key = rsa.PrivateKey.from_json(KEY.to_json())
        self.assertEqual(key.sign(b"x"), KEY.sign(b"x"))

    def test_der_shapes(self):
        public = KEY.public_der()
        self.assertEqual(public[:2], b"\x30\x82")
        self.assertEqual(len(public), 294)
        self.assertIn(bytes.fromhex("06092a864886f70d0101010500"), public)
        private = KEY.private_der()
        self.assertTrue(private.startswith(b"\x30\x82"))
        self.assertEqual(private[4:7], b"\x02\x01\x00")


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mocksession.Handler.mock = mocksession.Mock(KEY, None, ["Alex_Mock"])
        mocksession.Handler.log_message = lambda *a: None
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), mocksession.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, token=None):
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        request = urllib.request.Request(self.base + path, data=data, method=method)
        if token:
            request.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw and response.headers["Content-Type"] == "application/json" else raw
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def test_discovery(self):
        status, body = self.call("GET", "/minecraft/client")
        self.assertEqual(status, 200)
        discovery = body["discovery"]
        self.assertEqual(discovery["session"]["endpoints"]["verify"]["uri"], self.base + "/session/minecraft/hasJoined")
        self.assertEqual(discovery["profiles"]["endpoints"]["getTexture"]["validUris"], [self.base + "/textures/{textureId}"])
        for service, keys in {"authentication": ["getPublicKeys"], "session": ["join", "verify", "getProfileById"],
                              "player": ["getCertificates", "getAttributes", "getBlocklist"],
                              "profiles": ["getManyByName", "getByName", "getTexture"]}.items():
            for key in keys:
                self.assertIn(key, discovery[service]["endpoints"])

    def test_join_and_has_joined(self):
        player = mocksession.offline_uuid("Probe")
        self.assertEqual(self.call("POST", "/session/minecraft/join",
                                   {"accessToken": "Probe", "selectedProfile": player.hex, "serverId": "ABC"})[0], 204)
        status, profile = self.call("GET", "/session/minecraft/hasJoined?username=Probe&serverId=ABC")
        self.assertEqual((status, profile["id"], profile["name"]), (200, player.hex, "Probe"))
        textures = profile["properties"][0]
        signature = base64.b64decode(textures["signature"])
        self.assertTrue(rsa.verify(KEY.n, KEY.e, textures["value"].encode(), signature, "sha1"))
        payload = json.loads(base64.b64decode(textures["value"]))
        self.assertTrue(payload["textures"]["SKIN"]["url"].startswith(self.base + "/textures/"))
        status, png = self.call("GET", urllib.request.urlparse(payload["textures"]["SKIN"]["url"]).path)
        self.assertEqual((status, png[:8]), (200, b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(self.call("GET", "/session/minecraft/hasJoined?username=Probe&serverId=XYZ")[0], 204)
        self.assertEqual(self.call("GET", "/session/minecraft/hasJoined?username=Other&serverId=ABC")[0], 204)

    def test_join_rejects_wrong_identity(self):
        other = mocksession.offline_uuid("Other")
        self.assertEqual(self.call("POST", "/session/minecraft/join",
                                   {"accessToken": "Probe", "selectedProfile": other.hex, "serverId": "A"})[0], 403)
        self.assertEqual(self.call("POST", "/session/minecraft/join",
                                   {"accessToken": "not a name!", "selectedProfile": other.hex, "serverId": "A"})[0], 403)

    def test_textures_are_deterministic(self):
        first = self.call("GET", f"/session/minecraft/profile/{mocksession.offline_uuid('Alex_Mock').hex}?unsigned=false")[1]
        second = self.call("GET", f"/session/minecraft/profile/{mocksession.offline_uuid('Alex_Mock').hex}?unsigned=false")[1]
        self.assertEqual(first, second)
        unsigned = self.call("GET", f"/session/minecraft/profile/{mocksession.offline_uuid('Alex_Mock').hex}")[1]
        self.assertNotIn("signature", unsigned["properties"][0])

    def test_certificate(self):
        self.assertEqual(self.call("POST", "/player/certificates")[0], 401)
        status, cert = self.call("POST", "/player/certificates", token="Probe")
        self.assertEqual(status, 200)
        public = base64.b64decode("".join(cert["keyPair"]["publicKey"].strip().splitlines()[1:-1]))
        import datetime
        expires = datetime.datetime.fromisoformat(cert["expiresAt"].replace("Z", "+00:00"))
        signed = (mocksession.offline_uuid("Probe").bytes + int(expires.timestamp() * 1000).to_bytes(8, "big") + public)
        self.assertTrue(rsa.verify(KEY.n, KEY.e, signed, base64.b64decode(cert["publicKeySignatureV2"]), "sha1"))
        self.assertTrue(cert["keyPair"]["privateKey"].startswith("-----BEGIN RSA PRIVATE KEY-----\n"))

    def test_profile_lookup_keeps_known_case(self):
        status, body = self.call("POST", "/profiles/minecraft", ["alex_mock", "bad name"])
        self.assertEqual(body, [{"id": mocksession.offline_uuid("Alex_Mock").hex, "name": "Alex_Mock"}])
        self.assertEqual(self.call("POST", "/mock/players", ["Late_Name"])[0], 204)
        status, body = self.call("GET", "/users/profiles/minecraft/late_name")
        self.assertEqual(body["name"], "Late_Name")

    def test_public_keys_and_attributes(self):
        keys = self.call("GET", "/publickeys")[1]
        self.assertEqual(base64.b64decode(keys["playerCertificateKeys"][0]["publicKey"]), KEY.public_der())
        attributes = self.call("GET", "/player/attributes", token="Probe")[1]
        self.assertTrue(attributes["privileges"]["multiplayerServer"]["enabled"])
        self.assertEqual(self.call("GET", "/privacy/blocklist")[1], {"blockedProfiles": []})


def bundled_classpath(bundler: str, folder: str) -> list:
    """The jars that the vanilla server runs with: the libraries and the inner server jar that its bundler
    lists (META-INF/libraries.list and versions.list), unpacked once into folder and checked by SHA-256.
    This does not depend on what an earlier datagen run left in the cache."""
    import hashlib
    import zipfile
    jars = []
    with zipfile.ZipFile(bundler) as bundle:
        for listing, prefix in (("META-INF/libraries.list", "META-INF/libraries/"),
                                ("META-INF/versions.list", "META-INF/versions/")):
            for line in bundle.read(listing).decode().splitlines():
                if not line.strip():
                    continue
                digest, _, path = line.split("\t")
                target = os.path.join(folder, path)
                if not (os.path.isfile(target) and hashlib.sha256(open(target, "rb").read()).hexdigest() == digest):
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    data = bundle.read(prefix + path)
                    if hashlib.sha256(data).hexdigest() != digest:
                        raise AssertionError(f"{path} in {bundler} does not match its SHA-256")
                    with open(target, "wb") as handle:
                        handle.write(data)
                jars.append(target)
    return jars


class AuthCheckTest(unittest.TestCase):
    def test_authlib_accepts_the_mock(self):
        if os.environ.get("COAGULATE_ALLOW_JVM") != "1":
            self.skipTest("starts a JVM: set COAGULATE_ALLOW_JVM=1 (the x570 and CI do; the main machine must not)")
        java = shutil.which("java")
        bundler = os.path.join(CACHE, "jars", "26.4.1", "server.jar")
        if not java:
            self.skipTest("needs java on the PATH")
        if not os.path.isfile(bundler):
            self.skipTest(f"needs the vanilla server jar {bundler} (tools/vanilla/fetch-jar.py)")
        classpath = bundled_classpath(bundler, os.path.join(CACHE, "mocksession", "bundle"))
        mocksession.Handler.mock = mocksession.Mock(KEY, None, ["Alex_Mock"])
        mocksession.Handler.log_message = lambda *a: None
        server = ThreadingHTTPServer(("127.0.0.1", 0), mocksession.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # Vanilla code must not run with the repository as working folder.
        workdir = os.path.join(CACHE, "mocksession", "authcheck")
        os.makedirs(workdir, exist_ok=True)
        try:
            result = subprocess.run(
                [java, "-cp", os.pathsep.join(classpath), os.path.join(HERE, "AuthCheck.java"),
                 f"http://127.0.0.1:{server.server_address[1]}/minecraft/client", "Alex_Mock"],
                cwd=workdir, capture_output=True, text=True, timeout=180, env=dict(os.environ, MISE_QUIET="1"))
        finally:
            server.shutdown()
            server.server_close()
        out = result.stdout
        self.assertEqual(result.returncode, 0, out + result.stderr[-2000:])
        for expected in ("servers_allowed=true", "profile key valid", "verifies true", "key for another player rejected",
                         "hasJoined textures SIGNED", "fetchProfile secure textures SIGNED", "hasJoined wrong id null",
                         "name=Alex_Mock"):
            self.assertIn(expected, out)
        self.assertNotIn("FAIL", out)


if __name__ == "__main__":
    unittest.main()
