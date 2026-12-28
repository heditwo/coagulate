"""Check the built-in test instance on the frozen flat test pad."""

from .saved import block_data
from .scenario import compile_case

RUN = "execute positioned 4 65 4 run test run minecraft:always_pass"
RETRY = f"{RUN} 2 false 1"
WILDCARD = "execute positioned 4 65 4 run test run *"
NO_SELECTION = {
    "test runmultiple minecraft:always_pass 0": "No tests to run",
    "test runfailed true": "No tests to run",
    "test runmultiple example:missing 0": "No matches for selector 'example:missing' of type 'minecraft:test_instance'",
}
PAD = "setblock 4 64 4 minecraft:stone"
MULTIPLE = "execute positioned 4 65 4 run test runmultiple minecraft:always_pass 9"
GRID_LOAD = "forceload add 0 0 47 31"
VERIFY = "execute positioned 4 65 4 run test verify minecraft:always_pass"
VERIFY_LOAD = "forceload add 0 0 63 95"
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


def retry():
    return run_case(RETRY) | {"ticks": 8}


def release():
    case = run_case(RUN)
    case["observe"].update({"center": "forceload query 4 8", "other_chunk": "forceload query -1 -1"})
    return case


def stopped():
    case = run_case(WILDCARD)
    case["setup"][1:1] = NO_SELECTION
    case["at"] = {"2": ["test stop"]}
    case["observe"].update({"wall_roof": "execute if block 4 67 8 minecraft:barrier",
                            "center": "forceload query 4 8"})
    return case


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


def verification():
    positions = ("4 65 7", "58 65 7", "4 65 15", "58 65 79")
    return {"setup": [{"rcon": VERIFY_LOAD, "settle": 2}, PAD, VERIFY], "ticks": 13,
            "observe": {f"instance_{i}": f"data get block {pos}" for i, pos in enumerate(positions)}}


EXHAUSTIVE = {
    "commands--test-verify": (verification, VERIFY, None, 12),
    "commands--test-enclosure": (enclosure, RUN, "none", 3),
    "commands--test-grid": (grid, MULTIPLE, "none", 3),
    "commands--test-retry": (retry, RETRY, "clockwise_90", 6),
    "commands--test-release": (release, RUN, "none", 3),
    "commands--test-stop": (stopped, WILDCARD, "none", None),
}


def exhaustive_cases():
    for name, (make, *_) in EXHAUSTIVE.items():
        yield "commands", name.removeprefix("commands--"), make()


def expected_plan(name):
    if name in EXHAUSTIVE:
        case = EXHAUSTIVE[name][0]()
    elif name in CASES:
        case = run_case(CASES[name][0])
    else:
        return None
    return compile_case("commands", name.removeprefix("commands--"), case)


def successful_instance(record, tick, rotation="none", completion=3):
    block = block_data(record)
    status = "cleared" if completion is None or tick < completion else "finished"
    return (set(block) == {"components", "data", "x", "y", "z", "id"}
            and block["components"] == {} and block["id"] == '"minecraft:test_instance_block"'
            and block.get("data") == {
                "test": '"minecraft:always_pass"', "size": ("I", ["1", "1", "1"]),
                "ignore_entities": "0b", "rotation": f'"{rotation}"', "status": f'"{status}"'})


def start(name):
    if name in EXHAUSTIVE:
        _, command, rotation, completion = EXHAUSTIVE[name]
    else:
        command, rotation = CASES[name]
        completion = 3
    count = 9 if command == MULTIPLE else 1
    replies = {PAD: "Changed the block at 4, 64, 4",
               command: f"Running {count} test(s)...Starting environment minecraft:default batch 0"}
    if command == MULTIPLE:
        replies[GRID_LOAD] = GRID_REPLY
    if command == VERIFY:
        replies[VERIFY_LOAD] = "Marked 23 chunks in minecraft:overworld from [0, 0] to [3, 5] to be force loaded"
        replies[VERIFY] = "Starting environment minecraft:default batch 0"
    if command == WILDCARD:
        replies.update(NO_SELECTION)
        replies["test stop"] = ""
    return replies, rotation, completion
