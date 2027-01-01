"""Assign each ranked difference to the first lead whose rule matches."""

from fnmatch import fnmatchcase
import json

VARIABLE = "harness (run-to-run)"
TIME_STATS = ("play_time", "time_since_death", "time_since_rest", "total_world_time")

FILES = (
    ("data/minecraft/weather.dat", VARIABLE),
    ("players/data/*", "server"),
    ("players/stats/*", "progress"),
    ("players/advancements/*", "progress"),
    ("*/poi", "entities"),
    ("*/poi/*", "entities"),
    ("chunk_tickets.dat", "light"),
    ("random_sequences.dat", "commands"),
    ("raids.dat", "entities"),
    ("level.dat", "server"),
    ("level.dat_old", "server"),
    ("world_gen_settings.dat", "worldgen"),
    ("*/entities/r.X.X.mca", "entities"),
    ("*/entities", "entities"),
)

CHUNKS = (
    ("block_entities*", "blockentity"),
    ("block_ticks*", "blocks"),
    ("fluid_ticks*", "blocks"),
    ("Heightmaps*", "worldgen"),
    ("*SkyLight*", "light"),
    ("*BlockLight*", "light"),
    ("*light*", "light"),
    ("sections*", "worldgen"),
)

PACKETS = (
    ("light", ("light_update",)),
    ("blocks", ("block_update", "section_blocks_update", "level_event", "block_event", "block_destruction", "sound")),
    ("blockentity", ("block_entity_data",)),
    ("entities", ("set_entity_data", "add_entity", "remove_entities", "update_attributes", "teleport_entity",
                  "move_entity_*", "entity_position_sync", "set_entity_motion", "rotate_head", "take_item_entity")),
    ("gameplay", ("container_*", "set_cursor_item", "recipe_book_*")),
    ("progress", ("update_advancements", "award_stats")),
    ("commands", ("system_chat",)),
)


READ_OWNERS = (
    ("block", "blocks"), ("item", "gameplay"), ("entity_type", "entities"), ("block_entity_type", "blockentity"),
    ("command", "commands"), ("loot_table", "commands"), ("trigger_type", "progress"), ("recipe", "gameplay"),
    ("test_instance", "testsuite"), ("data_pack", "datapack"), ("dimension", "worldgen"),
)


def owner(kind, name, field) -> str:
    if kind in ("run", "expect"):
        return "harness"
    if kind == "trace-check":
        return "protocol" if name == "coagulate" else "harness"
    if kind == "client":
        # A missing bot record follows a lane timeout, which the run record already reports.
        return "online" if name == "coagulate" and not field.endswith("no bot record") else "harness"
    if kind == "read":
        registry = name.split("/")[0]
        return next((lead for prefix, lead in READ_OWNERS if prefix == registry), "unowned")
    if kind == "observation":
        if name == "step client_block":
            return "blocks"
        return "harness" if name.startswith("step") else "commands"
    if kind in ("packet", "order"):
        packet = field if name == "s2c first-occurrence order" else name
        for lead, patterns in PACKETS:
            if any(fnmatchcase(packet, "play/s2c/" + pattern) for pattern in patterns):
                return lead
    if kind in ("world", "file", "path"):
        name = name.removeprefix("folder ").removeprefix("file ")
        if name == "chunks":
            return "server"
        if name in ("chunk", "chunk typed value"):
            for pattern, lead in CHUNKS:
                if fnmatchcase(field, pattern):
                    return lead
        if isinstance(field, str) and field.startswith("["):
            field = json.loads(field)
        path = field if isinstance(field, list) else [field]
        if name == "data/minecraft/world_clocks.dat" and "total_ticks" in path:
            return VARIABLE
        if name.startswith("players/stats/") and any(
                isinstance(v, str) and v.split(":")[-1] in TIME_STATS for v in path):
            return VARIABLE
        if name.startswith("players/advancements/") and len(path) >= 2:
            if path[-2] == "criteria" and isinstance(path[-1], str):
                return VARIABLE
        if name.startswith("players/data/"):
            if "ticks_since_last_warning" in path or path[:1] == ["attributes"]:
                return VARIABLE
            if path[:1] == ["recipeBook"]:
                return "progress"
        for pattern, lead in FILES:
            if fnmatchcase(name if "/" in pattern else name.split("/")[-1], pattern):
                return lead
    return "unowned"
