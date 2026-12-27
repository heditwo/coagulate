"""Run the harness scenario driver in the vanilla client image."""

import argparse
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import time

from harness.diff.runner import Runner, load_scenario, register_player
from harness.vanilla_client.session import Session
from .client_profile import online


CLIENT_HOST = "suite-server"


def configure_client_hosts(args):
    hosts = Path(args.out).resolve() / "client.hosts"
    entries = Path("/etc/hosts").read_text().splitlines()
    entries.append(f"{socket.gethostbyname(args.via)} {CLIENT_HOST}")
    if args.discovery_url:
        entries.append(f"{socket.gethostbyname('mocksession')} mocksession")
    hosts.write_text("\n".join(entries) + "\n")
    options = shlex.split(os.environ.get("CLIENT_JVM_ARGS", ""))
    os.environ["CLIENT_JVM_ARGS"] = shlex.join([*options, f"-Djdk.net.hosts.file={hosts}"])


def client_port(port):
    ports = []
    for table in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        if not table.exists():
            continue
        for line in table.read_text().splitlines()[1:]:
            _, local, remote, state, *_ = line.split()
            if state == "01" and int(remote.split(":")[1], 16) == port:
                ports.append(int(local.split(":")[1], 16))
    if len(ports) != 1:
        raise RuntimeError(f"Expected one game connection, found {len(ports)}")
    return ports[0]


class Client(Session):
    local_port = None
    disconnect_reason = None
    undecoded = ()

    def __init__(self, args, name, rcon):
        super().__init__(argparse.Namespace(
            username=name, server=f"{CLIENT_HOST}:{args.port}", label=args.server,
            discovery_url=args.discovery_url, width=854, height=480, heap="1G", cpus=4,
            jvm_arg=[], join_timeout=90, out=args.out))
        self.rcon = rcon
        self.errors = []

    def alive(self):
        return hasattr(self, "client") and self.client_alive()

    def close(self):
        if hasattr(self, "monitor"):
            self.monitor.stop.set()
        self.stop()

    def join(self, port):
        self.prepare_game_dir()
        self.start_display()
        self.start_client()
        if not self.wait_join() or not self.find_window():
            raise RuntimeError("Vanilla client did not join")
        self.local_port = client_port(port)

    def sync(self, value, timeout):
        # The unmodified client cannot send a joinkit ping on demand.
        start = len(self.log_text())
        marker = f"suite-barrier-{value}"
        self.rcon.command(f'tellraw {self.args.username} "{marker}"')
        if not self.wait_log(rf"(?m)\[CHAT\] {marker}\r?$", timeout, start):
            raise TimeoutError(f"Vanilla client did not receive {marker}")

    def type_chat(self, text):
        if not self.alive() or not text or not text.isprintable():
            raise ValueError("Expected a running client and one line of chat")
        subprocess.run(["xdotool", "key", "t"], check=True, timeout=10)
        time.sleep(1)
        subprocess.run(["xdotool", "type", "--delay", "40", "--", text], check=True, timeout=30)
        time.sleep(0.5)
        subprocess.run(["xdotool", "key", "Return"], check=True, timeout=10)


class ClientRunner(Runner):
    def barrier(self, step):
        reply = super().barrier(step)
        if any(not player.alive() for player in self.bots.values()):
            raise RuntimeError("Vanilla client exited during the step")
        return reply

    def run(self, scenario):
        if scenario.get("client") != "vanilla":
            raise ValueError("The vanilla driver requires a vanilla client scenario")
        return super().run(scenario) | {"client": "vanilla"}

    def do(self, kind, value):
        if kind == "join":
            if self.bots:
                raise ValueError("Only one real player per scenario")
            player = Client(self.args, value, self.rcon)
            self.bots[value] = player
            if self.args.discovery_url:
                player.register_player()
            else:
                register_player(value)
            whitelist = self.rcon.command(f"whitelist add {value}")
            player.join(self.args.port)
            return {"spawned": True, "whitelist": whitelist}
        if kind in ("chat", "command"):
            name, text = value
            self.bot(name).type_chat("/" + text.lstrip("/") if kind == "command" else text)
            return "typed"
        if kind in ("close", "drop"):
            name, action = value
            key = "Escape" if kind == "close" else {"item": "q", "all": "ctrl+q"}[action]
            self.do("key", [name, key])
            return "closed" if kind == "close" else "dropped"
        if kind in ("key", "keydown", "keyup", "click"):
            name, button = value
            player = self.bot(name)
            if not player.alive():
                raise RuntimeError("Vanilla client exited")
            subprocess.run(["xdotool", kind, str(button)], check=True, timeout=10)
            return kind
        return super().do(kind, value)


def main():
    parser = argparse.ArgumentParser()
    for key in ("scenario", "server", "via", "out"):
        parser.add_argument("--" + key, required=True)
    parser.set_defaults(port=25565, rcon_port=25575, rcon_password_file="/run/secrets/rcon_password")
    args = parser.parse_args()
    scenario = load_scenario(args.scenario)
    args.discovery_url = "http://mocksession:8080/minecraft/client" if online(scenario["profile"]) else ""
    Path(args.out).mkdir(parents=True, exist_ok=True)
    configure_client_hosts(args)
    result = ClientRunner(args).run(scenario)
    (Path(args.out) / "result.json").write_text(json.dumps(result, default=str))


if __name__ == "__main__":
    main()
