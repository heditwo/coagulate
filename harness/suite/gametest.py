"""Check the built-in test instance on the frozen flat test pad."""

from .saved import block_data
from .scenario import compile_case

RUN = "execute positioned 4 65 4 run test run minecraft:always_pass"
PAD = "setblock 4 64 4 minecraft:stone"
MULTIPLE = "execute positioned 4 65 4 run test runmultiple minecraft:always_pass 9"
GRID_LOAD = "forceload add 0 0 47 31"
GRID_REPLY = "Marked 5 chunks in minecraft:overworld from [0, 0] to [2, 1] to be force loaded"
ROTATIONS = ("none", "clockwise_90", "180", "counterclockwise_90")
CASES = {"commands--always-pass": (RUN, "none")}
CASES.update({f"commands--always-pass-{turn}": (f"{RUN} 1 false {turn}", rotation)
              for turn, rotation in enumerate(ROTATIONS)})


def run_case(command):
    return {"setup": [PAD, command,
                      "execute if block 4 65 7 minecraft:test_instance_block"],
            "ticks": 5, "observe": {"instance": "data get block 4 65 7"}}


def rotation_cases():
    for name, (command, _) in CASES.items():
        if command != RUN:
            yield "commands", name.removeprefix("commands--"), run_case(command)


def enclosure():
    tests = {}
    for z in range(7, 10):
        for y in range(65, 68):
            for x in range(3, 6):
                if (x, y, z) not in ((4, 65, 7), (4, 66, 8)):
                    tests[f"wall_{x}_{y}_{z}"] = f"execute if block {x} {y} {z} minecraft:barrier"
    case = run_case(RUN)
    case["observe"].update(tests)
    return case | {"ticks": 3, "require_change": list(tests)}


def grid():
    positions = [f"{4 + 6 * i} 65 7" for i in range(8)] + ["4 65 15"]
    setup = [{"rcon": GRID_LOAD, "settle": 2}, PAD, MULTIPLE]
    setup.extend(f"execute if block {pos} minecraft:test_instance_block" for pos in positions)
    return {"setup": setup, "ticks": 4,
            "observe": {f"instance_{i}": f"data get block {pos}" for i, pos in enumerate(positions)}}


def expected_plan(name):
    if name == "commands--test-grid":
        case = grid()
    elif name == "commands--test-enclosure":
        case = enclosure()
    elif name in CASES:
        case = run_case(CASES[name][0])
    else:
        return None
    return compile_case("commands", name.removeprefix("commands--"), case)


def successful_instance(record, tick, rotation="none"):
    block = block_data(record)
    status = "cleared" if tick < 3 else "finished"
    return (set(block) == {"components", "data", "x", "y", "z", "id"}
            and block["components"] == {} and block["id"] == '"minecraft:test_instance_block"'
            and block.get("data") == {
                "test": '"minecraft:always_pass"', "size": ("I", ["1", "1", "1"]),
                "ignore_entities": "0b", "rotation": f'"{rotation}"', "status": f'"{status}"'})


def start(name):
    multiple = name == "commands--test-grid"
    command, rotation = (MULTIPLE, "none") if multiple else CASES.get(name, (RUN, "none"))
    replies = {PAD: "Changed the block at 4, 64, 4",
               command: f"Running {9 if multiple else 1} test(s)...Starting environment minecraft:default batch 0"}
    if multiple:
        replies[GRID_LOAD] = GRID_REPLY
    return replies, rotation
