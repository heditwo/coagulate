"""Plan one isolated GameTest run per registered instance and rotation."""

from . import data_map
from .gametest import ROTATIONS


def instances(registries):
    tables = {}
    for kind in ("test_environment", "test_instance"):
        rows = dict(data_map.definitions(kind))
        names = registries[kind]
        if len(names) != len(rows) or set(rows) != {"minecraft:" + name for name in names}:
            raise ValueError(f"Wrong {kind} roster")
        tables[kind] = rows
    functions = {"minecraft:" + name for name in registries["test_function"]}
    if len(functions) != len(registries["test_function"]):
        raise ValueError("Duplicate test function")
    if functions != {row.get("function") for row in tables["test_instance"].values()}:
        raise ValueError("Wrong test function roster")
    for name, instance in tables["test_instance"].items():
        if instance["type"] != "minecraft:function" or instance["function"] not in functions:
            raise ValueError(f"Unknown test function for {name}")
        if (instance.get("structure") != "minecraft:empty"
                or instance.get("dimension", "minecraft:overworld") != "minecraft:overworld"
                or instance.get("rotation", "none") != "none"
                or type(instance.get("required", True)) is not bool):
            raise ValueError(f"Unsupported test placement for {name}")
        environment = tables["test_environment"].get(instance["environment"])
        if environment != {"type": "minecraft:all_of", "definitions": []}:
            raise ValueError(f"Unsupported test environment for {name}")
        setup = instance.get("setup_ticks", 0)
        limit = instance["max_ticks"]
        if type(setup) != int or type(limit) != int or setup < 0 or limit < 1 or setup + limit > 9997:
            raise ValueError(f"Invalid test window for {name}")
        yield name, instance, list(range(setup + limit + 4))
