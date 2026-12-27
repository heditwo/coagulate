"""A private vanilla server for captures (the offline lab), and the RCON and SNBT helpers they use.

The lab runs on 127.0.0.1 with free ports, in a new temporary folder in ~/.cache/coagulate/tmp,
which x570-run never syncs. Its output is Mojang-derived and stays in the cache. It starts a JVM:
run the captures on the x570 (x570-run).
"""
import contextlib
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time


class Rcon:
    def __init__(self, port, password):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=60)
        self.next_id = 1
        rid = self.send(3, password)
        if self.read()[0] != rid:
            sys.exit("RCON login failed")

    def send(self, kind, body):
        rid = self.next_id
        self.next_id += 1
        data = struct.pack("<ii", rid, kind) + body.encode("utf-8") + b"\0\0"
        self.sock.sendall(struct.pack("<i", len(data)) + data)
        return rid

    def exact(self, n):
        buf = b""
        while len(buf) < n:
            part = self.sock.recv(n - len(buf))
            if not part:
                sys.exit("RCON connection closed")
            buf += part
        return buf

    def read(self):
        (length,) = struct.unpack("<i", self.exact(4))
        data = self.exact(length)
        rid, _ = struct.unpack("<ii", data[:8])
        return rid, data[8:-2].decode("utf-8")

    def command(self, text):
        # Vanilla splits long replies into packets of 4096 characters, so an unknown request (which
        # vanilla answers after the reply) marks the end. Vanilla takes one TCP read as one request,
        # so the marker is sent only after the first reply packet: two requests in one read close
        # the connection.
        rid = self.send(2, text)
        got, body = self.read()
        if got != rid:
            sys.exit("RCON reply for request %d, expected %d" % (got, rid))
        parts = [body]
        end = self.send(100, "")
        while True:
            got, body = self.read()
            if got == end:
                return "".join(parts)
            if got == rid:
                parts.append(body)


class Snbt:
    """Parses the text form that `data get` prints (SNBT with spaces)."""

    def __init__(self, text):
        self.s = text
        self.i = 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] == " ":
            self.i += 1

    def value(self):
        self.ws()
        c = self.s[self.i]
        if c == "{":
            self.i += 1
            out = {}
            self.ws()
            if self.s[self.i] == "}":
                self.i += 1
                return out
            while True:
                self.ws()
                key = self.string() if self.s[self.i] in "\"'" else self.word()
                self.ws()
                assert self.s[self.i] == ":", self.s[self.i:self.i + 40]
                self.i += 1
                out[key] = self.value()
                self.ws()
                c = self.s[self.i]
                self.i += 1
                if c == "}":
                    return out
                assert c == ",", self.s[self.i - 1:self.i + 40]
        if c == "[":
            self.i += 1
            prefix = ""
            if self.s[self.i:self.i + 2] in ("B;", "I;", "L;"):
                prefix = self.s[self.i]
                self.i += 2
            out = []
            self.ws()
            if self.s[self.i] == "]":
                self.i += 1
                return (prefix, out) if prefix else out
            while True:
                out.append(self.value())
                self.ws()
                c = self.s[self.i]
                self.i += 1
                if c == "]":
                    return (prefix, out) if prefix else out
                assert c == ",", self.s[self.i - 1:self.i + 40]
        if c in "\"'":
            return ("str", self.string())
        return ("num", self.word())

    def string(self):
        q = self.s[self.i]
        self.i += 1
        out = []
        while self.s[self.i] != q:
            if self.s[self.i] == "\\":
                self.i += 1
            out.append(self.s[self.i])
            self.i += 1
        self.i += 1
        return "".join(out)

    def word(self):
        start = self.i
        while self.i < len(self.s) and self.s[self.i] not in ",:]} ":
            self.i += 1
        return self.s[start:self.i]


def parse(text):
    p = Snbt(text)
    v = p.value()
    p.ws()
    assert p.i == len(text), text[p.i:p.i + 40]
    return v


def list_ids(v):
    """The ids of a list whose elements are all compounds with a string `id` (attributes,
    modifiers), or None."""
    if not v or not all(isinstance(x, dict) and isinstance(x.get("id"), tuple) and x["id"][0] == "str" for x in v):
        return None
    ids = [x["id"][1] for x in v]
    return ids if len(set(ids)) == len(ids) else None


def differing(a, b, path, out):
    """Adds to `out` the paths whose values differ between the trees a and b. Lists of compounds
    with an id are compared by id (`attributes[minecraft:armor].base`); a different order of their
    ids adds `<path> (order)`. Lists of other values with a different length add the list path."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            sub = path + "." + k if path else k
            if k not in a or k not in b:
                out.add(sub)
            else:
                differing(a[k], b[k], sub, out)
    elif isinstance(a, list) and isinstance(b, list):
        ia, ib = list_ids(a), list_ids(b)
        if ia is not None and ib is not None:
            if ia != ib:
                out.add(path + " (order)" if sorted(ia) == sorted(ib) else path)
            if sorted(ia) == sorted(ib):
                byb = {x["id"][1]: x for x in b}
                for x in a:
                    differing(x, byb[x["id"][1]], "%s[%s]" % (path, x["id"][1]), out)
        elif len(a) == len(b):
            for n, (x, y) in enumerate(zip(a, b)):
                differing(x, y, "%s[%d]" % (path, n), out)
        else:
            out.add(path)
    elif a != b:
        out.add(path)


def covered(path, paths):
    """True when a shorter path in `paths` already covers `path` (`equipment` covers `equipment.head`)."""
    return any(path != p and not p.endswith(" (order)") and (path.startswith(p + ".") or path.startswith(p + "["))
               for p in paths)


def wait_for(rcon, command, expected):
    for _ in range(300):
        reply = rcon.command(command)
        if reply == expected or (expected == "Test passed" and reply.startswith(expected)):
            return
        time.sleep(0.1)
    sys.exit("%r gave %r, expected %r" % (command, reply, expected))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def vanilla_server(version):
    """(cache, java, server jar, libraries) for the vanilla server of the version."""
    cache = os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate"))
    work = os.path.join(cache, "datagen", version)
    jar = os.path.join(work, "versions", version, "server-%s.jar" % version)
    libs = sorted(os.path.join(d, f) for d, _, fs in os.walk(os.path.join(work, "libraries")) for f in fs if f.endswith(".jar"))
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    java = subprocess.run(["mise", "which", "java"], cwd=repo, capture_output=True, text=True, check=True,
                          env=dict(os.environ, MISE_QUIET="1")).stdout.strip()
    return cache, java, jar, libs


@contextlib.contextmanager
def lab_server(version, prefix):
    """Starts a vanilla server on a new flat world (seed 123456789, default properties apart from
    RCON, offline mode, loopback and free ports), loads chunk 0 0 and yields an Rcon. A failed run
    keeps its lab folder (and server.log) in ~/.cache/coagulate/tmp for inspection."""
    cache, java, jar, libs = vanilla_server(version)
    os.makedirs(os.path.join(cache, "tmp"), exist_ok=True)
    lab = tempfile.mkdtemp(prefix=prefix, dir=os.path.join(cache, "tmp"))
    server_port, rcon_port, password = free_port(), free_port(), "codegenlab"
    with open(os.path.join(lab, "eula.txt"), "w") as f:
        f.write("eula=true\n")
    with open(os.path.join(lab, "server.properties"), "w") as f:
        # server-ip also binds RCON: the offline lab stays on loopback.
        f.write("enable-rcon=true\nrcon.port=%d\nrcon.password=%s\nserver-port=%d\nonline-mode=false\nserver-ip=127.0.0.1\n"
                "level-type=minecraft\\:flat\nlevel-seed=123456789\nmanagement-server-port=0\n"
                % (rcon_port, password, server_port))
    log = open(os.path.join(lab, "server.log"), "w")
    server = subprocess.Popen([java, "-Xmx1G", "-cp", ":".join([jar] + libs), "net.minecraft.server.Main", "--nogui"],
                              cwd=lab, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    try:
        rcon = None
        for _ in range(240):
            if server.poll() is not None:
                sys.exit("server stopped, see %s" % log.name)
            try:
                rcon = Rcon(rcon_port, password)
                break
            except OSError:
                time.sleep(1)
        if rcon is None:
            sys.exit("no RCON, see %s" % log.name)
        rcon.command("forceload add 0 0")
        # The forced chunk loads after the command returns; blocks and entities in it count only then.
        wait_for(rcon, "execute if loaded 0 -60 0", "Test passed")
        yield rcon
        rcon.command("stop")
        server.wait(timeout=120)
    finally:
        if server.poll() is None:
            server.kill()
    shutil.rmtree(lab, ignore_errors=True)
