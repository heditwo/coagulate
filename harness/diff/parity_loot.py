"""Roll a named block loot sequence into an empty barrel in a frozen world."""

import re

from harness.diff import anvil, parity_map, plan
from harness.suite import saved


def supported(probe):
    details = probe["details"]
    return (probe["registry"] == "loot_table" and probe["variant"] == "roll"
            and details["context"] == "minecraft:block" and details["random_sequence"] == probe["entry"]
            and re.fullmatch("minecraft:blocks/[a-z0-9_]+", probe["entry"]) is not None)


def placement(x, y, z, block):
    return {"rcon": f"setblock {x} {y} {z} {block} strict", "expect": f"Changed the block at {x}, {y}, {z}"}


def scenario(probes):
    if len(probes) != 1 or not supported(probes[0]):
        raise ValueError("expected one named block loot sequence")
    parity_map.check_inputs(probes)
    probe, = probes
    x, y, z = probe["pos"]
    table = probe["entry"]
    block = table.replace(":blocks/", ":")
    seed = probe["details"]["loot_seed"]
    source, sink = f"{x} {y} {z}", f"{x + 3} {y} {z}"
    query = f"data get block {sink}"
    steps = [{"rcon": f"forceload add {x} {z}"}, {"wait_ticks": 40},
             {"rcon": "tick freeze", "expect": "The game is frozen"},
             {"rcon": "time query gametime"}, placement(x, y, z, block), placement(x + 3, y, z, "minecraft:barrel"),
             {"rcon": f"execute if block {source} {block}", "expect": "Test passed"},
             {"rcon": query, "note": "before"},
             {"rcon": f"random reset {table} {seed} false false", "expect": f"Reset random sequence {table}"},
             {"rcon": f"loot replace block {sink} container.0 mine {source}", "note": "roll"},
             {"rcon": query, "note": "after"}, {"rcon": "time query gametime"},
             {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}]
    case = {"name": "block-loot", "profile": "flat-online", "steps": steps}
    owners = {i: (probe, 0, s["note"]) for i, s in enumerate(plan.steps(case)) if "note" in s}
    return case, owners


def barrel(record):
    if not isinstance(record.get("output"), str):
        raise ValueError("missing loot container")
    block = saved.block_data(record)
    if block.get("id") != '"minecraft:barrel"':
        raise ValueError("wrong loot container")
    slots = saved.stacks(block["Items"])
    if set(slots) != set(range(len(slots))) or len(slots) > 27 or any(s[1].value <= 0 for s in slots.values()):
        raise ValueError("invalid loot slots")
    return slots


def observations(case, owners, result):
    records = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("bots") != {}
            or result.get("scenario") != case["name"] or plan.check(case, records)):
        raise ValueError("incomplete loot lane")
    plan.require_flat_prelude(case, records)
    plan.require_probe_setup(records)
    clocks = []
    for record in records:
        if (record.get("error") or record.get("errors")
                or "expect" in record and record.get("output") != record["expect"]):
            raise ValueError(f"wrong loot reply at step {record['step']}")
        if record["phase"] != "prelude" and record["input"] == "time query gametime":
            clocks.append(plan.game_time(record.get("output")))
    if len(clocks) != 2 or clocks[0] is None or clocks[0] != clocks[1]:
        raise ValueError("loot roll outside frozen window")
    fields = {field: records[i] for i, (_, _, field) in owners.items()}
    probe, tick, _ = next(iter(owners.values()))
    if barrel(fields["before"]):
        raise ValueError("loot barrel was not empty")
    slots = barrel(fields["after"])
    amount = rf"{slots[0][1].value} \[.+\]" if len(slots) == 1 else f"{len(slots)} items"
    reply = fields["roll"].get("output")
    if not isinstance(reply, str) or not re.fullmatch(rf"Dropped {amount} from loot table {re.escape(probe['entry'])}", reply):
        raise ValueError("loot feedback disagrees with table or stacks")
    return {(probe["id"], "live", tick): fields["after"]["output"]}


def verify_save(folder, probe, reads):
    from harness.diff.parity_lab import saved_state

    x, y, z = probe["pos"]
    world = folder / "world"
    state = saved_state(anvil.read_chunks(world), probe["pos"])
    if not state or state.split("[")[0] != probe["entry"].replace(":blocks/", ":"):
        raise ValueError("missing saved loot source")
    final = reads[probe["id"], "live", 0]
    record = {"input": f"data get block {x + 3} {y} {z}", "output": final}
    if not saved.matches(anvil.read_chunks(world, typed=True), record):
        raise ValueError("saved loot differs from final read")
