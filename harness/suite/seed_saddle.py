"""Replay the vanilla pig's random source in the delayed saddle diagnostic."""

import uuid

from harness.joinkit import decoders
from harness.joinkit.logincrypto import JavaRandom
from .inventory import entity_spawn, missing_actions, registry_entries
from .scenario import authored, compile_case
from .sound import saddle_sounds
from .trace import step_frames

CALLERS = ["net.minecraft.util.RandomSource.create", "net.minecraft.world.entity.Entity.<init>",
           "net.minecraft.world.entity.LivingEntity.<init>"]


def saddle_plan():
    case, = (item for item in authored("nightly") if item[:2] == ("gameplay", "saddle-pig-delayed"))
    return compile_case(*case) | {"capture_only": True}


def pig_draws(seed):
    random = JavaRandom(seed)

    def next_long():
        return ((random.next_int() << 32) + random.next_int()) % (1 << 64)

    identity = uuid.UUID(int=(next_long() << 64) | next_long(), version=4)
    # The delayed saddle control consumes two more draws before the sound's nextLong.
    random.next_int()
    random.next_int()
    return identity, int.from_bytes(next_long().to_bytes(8, "big"), "big", signed=True)


def pig_source(rows, summon):
    matches = []
    for line in rows:
        fields = line.rstrip("\n").split("\t")
        if (len(fields) == 9 and fields[3] == "generateUniqueSeed" and fields[6:] == CALLERS
                and summon["start"] * 1000 <= int(fields[1]) <= summon["end"] * 1000):
            matches.append((int(fields[4]), int(fields[5], 16)))
    if len(matches) != 1:
        raise ValueError("Expected one living entity random source during summon")
    return matches[0]


def check_saddle(export, path, steps):
    summon, = (r for r in steps if r["kind"] == "rcon" and r["input"].startswith("summon minecraft:pig "))
    with export.open() as rows:
        sequence, seed = pig_source(rows, summon)
    expected, sound = pig_draws(seed)
    world = decoders.World()
    pig = registry_entries("minecraft:entity_type")["minecraft:pig"]["protocol_id"]
    spawns = []
    for index, frame in step_frames(path, steps, "s2c", {"add_entity"}, verify_clientbound=True):
        entity, identity = entity_spawn(bytes.fromhex(frame["hex"]), world)
        kind, pos = world.entities[entity]
        if kind == pig:
            spawns.append((index, identity, pos))
    if spawns != [(summon["step"], expected, (5.5, 65.0, 5.5))]:
        raise ValueError("Pig spawn differs from the summon seed")
    if missing_actions(path, steps, "Probe", target_uuid=expected.bytes):
        raise ValueError("Missing saddle action on the summoned pig")
    interaction, sounds = saddle_sounds(path, steps, "gameplay--saddle-pig-delayed")
    if sounds != [sound]:
        raise ValueError("Saddle sound differs from the pig random source")
    return {"sequence": sequence, "seed": f"{seed:016x}", "pig": str(expected),
            "summon_step": summon["step"], "interaction_step": interaction, "sound_seed": sound}
