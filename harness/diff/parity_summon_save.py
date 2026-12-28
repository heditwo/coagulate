"""Check saved summons against the last live observation in the same lane."""

import math

from harness.diff import anvil, canon, snbt
from harness.joinkit.wire import Tag
from harness.suite import matrix
from harness.suite.saved import component_value


def check_entity(probe, live, entities, *, serializable=True):
    uuid = component_value(live["UUID"])
    matches = [record for record in entities if record[2].get("UUID") == uuid]
    if not serializable:
        if matches:
            raise ValueError("non-serializable entity was saved")
        return
    if len(matches) != 1:
        raise ValueError(f"expected one saved UUID, found {len(matches)}")
    coord, root, saved = matches[0]
    if not root:
        raise ValueError("entity saved as a passenger")
    expected_chunk = tuple(math.floor(float(live["Pos"][i][:-1])) // 16 for i in (0, 2))
    if coord != expected_chunk:
        raise ValueError(f"entity saved in {coord}, expected {expected_chunk}")
    if saved.get("id") != Tag("string", probe["entry"]):
        raise ValueError("wrong entity type")
    if probe["entry"].endswith(("_boat", "_raft")):
        check_inventory(probe, saved)
    expected = live | {"id": '"' + probe["entry"] + '"'}
    if component_value(saved) != component_value(expected):
        raise ValueError("saved entity differs from the final live observation")


def saved_entities(chunks):
    for coord, chunk in chunks.items():
        if chunk.type != "compound" or chunk.value.get("DataVersion") != Tag("int", 5141):
            raise ValueError(f"wrong entity data version at {coord}")
        if chunk.value.get("Position") != Tag("int_array", list(coord)):
            raise ValueError(f"wrong entity region coordinates at {coord}")
        listing = chunk.value.get("Entities")
        if listing is None or listing.type != "list":
            raise ValueError(f"missing entity list at {coord}")
        pending = [(entity, True) for entity in listing.value]
        while pending:
            entity, root = pending.pop()
            if entity.type != "compound":
                raise ValueError(f"invalid entity record at {coord}")
            yield coord, root, entity.value
            passengers = entity.value.get("Passengers")
            if passengers is not None:
                if passengers.type != "list":
                    raise ValueError(f"invalid passenger list at {coord}")
                pending.extend((child, False) for child in passengers.value)


def check_inventory(probe, saved):
    chest = probe["entry"].endswith(("_chest_boat", "_chest_raft"))
    if chest:
        if "LootTable" in saved:
            if "Items" in saved or saved["LootTable"].type != "string":
                raise ValueError("invalid unopened loot")
            if "LootTableSeed" in saved and saved["LootTableSeed"].type != "long":
                raise ValueError("invalid loot seed")
        elif "Items" not in saved or saved["Items"].type != "list" or "LootTableSeed" in saved:
            raise ValueError("missing inventory list")
    elif {"Items", "LootTable", "LootTableSeed"}.intersection(saved):
        raise ValueError("plain vehicle has inventory data")


def verify_save(folder, probes, server, reads, diffs):
    types = {row["name"]: row["can_serialize"] for row in matrix.extract_json("entities.json") if row["can_summon"]}
    chunks = anvil.read_chunks(folder / "world", kind="entities", typed=True)
    entities = list(saved_entities(chunks))
    for probe in probes:
        tick = probe["details"]["ticks"][-1]
        output = reads.get((probe["id"], "live", tick))
        if output is None:
            continue
        serializable = types.get(probe["entry"])
        if type(serializable) is not bool:
            raise ValueError(f"missing serialization flag for {probe['entry']}")
        live = snbt.parse(output.partition(canon.ENTITY_DATA)[2])
        try:
            check_entity(probe, live, entities, serializable=serializable)
        except ValueError as error:
            diffs.append({"kind": "world", "key": "saved entity", "probe_id": probe["id"],
                          "server": server, "tick": tick, "detail": str(error)})
