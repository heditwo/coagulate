"""Lab capture for the server lead: the candidate columns that vanilla's PlayerSpawnFinder visits for a new
player, for one respawn radius. Runs in a lab container next to a vanilla server that was started with a
JDWP agent (-agentlib:jdwp=...,address=*:5005). The candidate square around the world spawn is dug out down
to the void: getLevelRespawnPos refuses a column without any block (its MOTION_BLOCKING height is the
minimum y), so the finder walks all candidates. (A water layer does not work: vanilla returns the floor
under the water.)

Output: one JSON line {radius, setup (the RCON replies), candidateCount, coprime, offset, suggestion, candidates:[[x, z,
index], ...], spawned_at}. Standard library only.
"""

import argparse
import json
import os
import sys
import threading
import time

from harness.diff.runner import Rcon
from harness.joinkit.bot import Bot
from harness.probe import jdwp

FINDER = "net.minecraft.server.level.PlayerSpawnFinder"
SCHEDULE = ("scheduleCandidate", "(IIILjava/util/function/Supplier;)V")
FIELDS = ("radius", "candidateCount", "coprime", "offset")
SURFACE_Y = -59
FLOOR_Y = -64
FILL_LIMIT = 32


class Recorder(threading.Thread):
    def __init__(self, vm: jdwp.Jdwp):
        super().__init__(daemon=True)
        self.vm, self.candidates, self.fields, self.suggestion, self.error = vm, [], None, None, None
        self.armed = threading.Event()

    def arm(self, class_id: int) -> None:
        methods = self.vm.methods(class_id)
        self.field_ids = self.vm.fields(class_id)
        self.vm.breakpoint(class_id, methods[SCHEDULE])
        vec3i = self.vm.class_by_signature("Lnet/minecraft/core/Vec3i;")
        self.vec_fields = self.vm.fields(vec3i) if vec3i else {}
        self.armed.set()

    def run(self) -> None:
        try:
            class_id = self.vm.class_by_signature("L" + FINDER.replace(".", "/") + ";")
            if class_id:
                self.arm(class_id)
            else:
                self.vm.watch_class(FINDER)
                self.armed.set()
            while True:
                for kind, _, thread, extra in self.vm.next_event():
                    if kind == jdwp.CLASS_PREPARE:
                        self.arm(extra[0])
                        self.vm.resume_all()
                    elif kind == jdwp.BREAKPOINT:
                        this, x, z, index = self.vm.frame_values(thread, [(0, "L"), (1, "I"), (2, "I"), (3, "I")])
                        if self.fields is None:
                            values = self.vm.object_fields(this, [self.field_ids[f] for f in FIELDS])
                            self.fields = dict(zip(FIELDS, values))
                            suggestion = self.vm.object_fields(this, [self.field_ids["spawnSuggestion"]])[0]
                            if self.vec_fields:
                                self.suggestion = self.vm.object_fields(suggestion, [self.vec_fields[a] for a in "xyz"])
                        self.candidates.append([x, z, index])
                        self.vm.resume(thread)
        except (jdwp.JdwpError, OSError) as failure:
            self.error = f"{type(failure).__name__}: {failure}"


def capture(args) -> dict:
    with open(args.rcon_password_file) as handle:
        rcon = Rcon(args.server, args.rcon_port, handle.read().strip())
    half = min(args.radius, FILL_LIMIT)
    # Without players no chunk stays loaded, so the hole is made through force-loaded chunks.
    setup = [f"gamerule respawn_radius {args.radius}", f"setworldspawn 0 {SURFACE_Y} 0",
             f"forceload add {-half} {-half} {half} {half}",
             f"fill {-half} {FLOOR_Y} {-half} {half} {SURFACE_Y - 1} {half} minecraft:air",
             f"execute if block {half} {FLOOR_Y} {half} minecraft:air",
             f"forceload remove {-half} {-half} {half} {half}"]
    replies = [rcon.command(command) for command in setup]
    if not replies[4].startswith("Test passed"):
        raise SystemExit(f"the hole is not in place: {replies}")
    vm = jdwp.Jdwp(args.server, args.jdwp_port)
    recorder = Recorder(vm)
    recorder.start()
    recorder.armed.wait(30)
    bot = Bot(args.server, 25565, args.player, label="java-ref", timeout=120)
    bot.join()
    time.sleep(2)
    spawned = list(bot.position[:3]) if bot.position else None
    bot.close()
    vm.sock.close()
    recorder.join(5)
    fields = recorder.fields or {}
    return {"radius": args.radius, "setup": dict(zip(setup, replies)), "suggestion": recorder.suggestion, **fields,
            "candidates": recorder.candidates, "spawned_at": spawned, "error": recorder.error}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", default="java-ref")
    parser.add_argument("--rcon-port", type=int, default=25575)
    parser.add_argument("--rcon-password-file", default="/run/secrets/rcon_password")
    parser.add_argument("--jdwp-port", type=int, default=5005)
    parser.add_argument("--radius", type=int, required=True)
    parser.add_argument("--player", default="Probe")
    parser.add_argument("--out", required=True, help="JSONL file to append to")
    args = parser.parse_args()
    record = capture(args)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "a") as handle:
        handle.write(json.dumps(record) + "\n")
    print(json.dumps({k: v for k, v in record.items() if k != "candidates"}), len(record["candidates"]), "candidates")
    sys.exit(1 if record["error"] or not record["candidates"] else 0)


if __name__ == "__main__":
    main()
