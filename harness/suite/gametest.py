"""Check the built-in test instance on the frozen flat test pad."""

from harness.joinkit.bot import pack_position
from harness.joinkit.decoders import CLIENTBOUND
from harness.joinkit.wire import encode_varint
from .saved import block_data
from .scenario import compile_case
from .trace import step_frames

RUN = "execute positioned 4 65 4 run test run minecraft:always_pass"
RETRY = f"{RUN} 2 false 1"
WILDCARD = "execute positioned 4 65 4 run test run *"
NO_SELECTION = {
    "test runmultiple minecraft:always_pass 0": "No tests to run",
    "test runfailed true": "No tests to run",
    "test runmultiple example:missing 0": "No matches for selector 'example:missing' of type 'minecraft:test_instance'",
}
PAD = "setblock 4 64 4 minecraft:stone"
CREATE = "execute positioned 4 65 4 run test create suite:probe 3 2 4"
LIMITS = "execute positioned 4 65 4 run test create suite:probe 1 48 1"
CREATED_SIZES = {"commands--test-create": ["3", "2", "4"], "commands--test-create-limits": ["1", "48", "1"],
                 "commands--test-position": ["3", "2", "4"]}
TOO_LARGE = {f"execute positioned 4 65 4 run test create suite:invalid {size}":
             "The structure size must be less than 48 blocks along each axis"
             for size in ("49 1 1", "1 49 1", "1 1 49")}
FILL = "fill 4 66 8 6 67 11 minecraft:stone"
CLEAR_PREFIX = "execute positioned 4 65 4 run test "
CLEAR = CLEAR_PREFIX + "clearall 3"
OUTSIDE = CLEAR_PREFIX + "clearall 2"
NEARBY = CLEAR_PREFIX + "clearthese"
RESET = CLEAR_PREFIX + "resetclosest"
RESET_ALL = CLEAR_PREFIX + "resetthese"
EXISTING = "execute positioned 8 65 6 run test runclosest 1 false"
EXISTING_ALL = "execute positioned 8 65 6 run test runthese"
EXISTING_ROTATION = RUN + " 1 false 3"
LOCATE_EMPTY = CLEAR_PREFIX + "locate minecraft:always_pass"
LOCATE_NEAR = "execute positioned 7 100 11 run test locate *"
LOCATE_FAR = "execute positioned 255 65 7 run test locate minecraft:always_pass"
LOCATE_START = "Started locating test structures. This might take a while..."
POINT = "tp Probe 5.5 66 4.5 0 0"
TARGET = "setblock 5 67 10 minecraft:stone"
POSITIONS = ("execute as Probe at @s run test pos", "execute as Probe at @s run test pos probe")
HIGHLIGHT = "game_test_highlight_pos"
FAILED_RUNS = tuple("test runfailed" + prefix + suffix
                    for prefix in ("", " true") for suffix in ("", " 1", " 1 true", " 1 true 1", " 1 true 1 1"))
CAMERA = "execute as Probe at @s run test "
CAMERA_MISS = "execute as Probe positioned 4 65 4 run test clearthat"
FACE_AWAY = "tp Probe 4.5 65 4.5 180 0"
FACE_TEST = "tp Probe 4.5 65 4.5 0 0"
CAMERA_RUNS = tuple(CAMERA + "runthat" + suffix for suffix in ("", " 1", " 1 true"))
RUN_FORMS = (RUN + " 1", RUN + " 1 true", CLEAR_PREFIX + "runmultiple minecraft:always_pass",
             CLEAR_PREFIX + "runmultiple minecraft:always_pass 1", RUN + " 1 true 1", RUN + " 1 true 1 1",
             *(CLEAR_PREFIX + verb + suffix for verb in ("runthese", "runclosest")
               for suffix in ("", " 1", " 1 true")))
DEFAULT_CREATE = CLEAR_PREFIX + "create suite:probe"
ONE_CREATE = DEFAULT_CREATE + " 1"
UNIT_CREATE = ONE_CREATE + " 1 1"
DEFAULT_CLEAR = CLEAR_PREFIX + "clearall"
SMALL_CLEAR = DEFAULT_CLEAR + " 1"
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


def creation():
    observe = {"instance": "data get block 4 65 7"}
    for z in range(8, 12):
        for y, block in ((66, "bedrock"), (67, "air")):
            for x in range(4, 7):
                observe[f"created_{x}_{y}_{z}"] = f"execute if block {x} {y} {z} minecraft:{block}"
    return {"setup": [PAD, FILL, CREATE], "ticks": 1, "observe": observe}


def limits():
    observe = {"instance": "data get block 4 65 7"}
    for y, block in ((65, "air"), (66, "bedrock"), (67, "air"), (113, "air"), (114, "stone")):
        observe[f"created_4_{y}_8"] = f"execute if block 4 {y} 8 minecraft:{block}"
    return {"setup": [PAD, "fill 4 66 8 4 114 8 stone", LIMITS, *TOO_LARGE], "ticks": 1, "observe": observe}


def clearing():
    observe = {}
    for key, pos, block in (("instance", "4 65 7", "test_instance_block"),
                            ("floor", "6 66 11", "bedrock"), ("origin", "4 66 8", "bedrock")):
        observe["clear_" + key] = f"execute if block {pos} minecraft:{block}"
        observe["air_" + key] = f"execute if block {pos} minecraft:air"
    return {"setup": [PAD, FILL, CREATE], "ticks": 3,
            "observe": observe | {"created_pad": "execute if block 4 64 4 minecraft:stone"},
            "at": {"1": [OUTSIDE], "2": [CLEAR], "3": [NEARBY]},
            "require_change": list(observe)}


def resetting():
    case = run_case(RUN)
    case["at"] = {"2": [RESET], "4": [RESET_ALL]}
    case["observe"].update({"wall_roof": "execute if block 4 67 8 minecraft:barrier",
                            "center": "forceload query 4 8"})
    case["require_change"] = ["wall_roof"]
    return case


def run_forms():
    case = run_case(RUN_FORMS[0])
    case["at"] = {str(tick): [command] for tick, command in enumerate(RUN_FORMS) if tick}
    case["ticks"] = len(RUN_FORMS) + 1
    case["observe"]["wall_roof"] = "execute if block 4 67 8 minecraft:barrier"
    case["require_change"] = ["instance", "wall_roof"]
    return case


def create_forms():
    return {"setup": [PAD, DEFAULT_CREATE], "ticks": 3,
            "at": {"1": [SMALL_CLEAR], "2": [DEFAULT_CLEAR, ONE_CREATE], "3": [NEARBY, UNIT_CREATE]},
            "observe": {"instance": "data get block 4 65 7",
                        "clear_corner": "execute if block 8 66 12 minecraft:bedrock",
                        "air_corner": "execute if block 8 66 12 minecraft:air",
                        "created_origin": "execute if block 4 66 8 minecraft:bedrock"},
            "require_change": ["clear_corner", "air_corner"]}


def camera():
    setup = [{"join": "Probe"}, PAD, RUN, {"rcon": FACE_AWAY, "settle": 2}, CAMERA_MISS,
             "execute if block 4 65 7 minecraft:test_instance_block", {"rcon": FACE_TEST, "settle": 2},
             *CAMERA_RUNS, CAMERA + "resetthat"]
    return {"setup": setup, "ticks": 3, "at": {"2": [CAMERA + "clearthat"]},
            "observe": {"clear_instance": "execute if block 4 65 7 minecraft:test_instance_block",
                        "air_instance": "execute if block 4 65 7 minecraft:air",
                        "created_roof": "execute if block 4 67 8 minecraft:air"},
            "require_change": ["clear_instance", "air_instance"]}


def empty_failures():
    case = run_case(RUN)
    case["setup"].extend(FAILED_RUNS)
    case["observe"]["wall_roof"] = "execute if block 4 67 8 minecraft:barrier"
    return case


def position():
    return {"setup": [{"join": "Probe"}, PAD, FILL, CREATE, TARGET, {"rcon": POINT, "settle": 2}, *POSITIONS],
            "ticks": 1, "observe": {"instance": "data get block 4 65 7",
                                    "created_target": "execute if block 5 67 10 minecraft:stone"}}


def highlight_failure(path, records, join):
    expected = encode_varint(CLIENTBOUND["play"].index(HIGHLIGHT)) + pack_position(5, 67, 10) + pack_position(1, 1, 2)
    steps = [i for i, row in enumerate(records) if row["input"] in POSITIONS]
    frames = step_frames(path, records, "s2c", {HIGHLIGHT}, verify_clientbound=True)
    if tuple(records[i]["input"] for i in steps) != POSITIONS:
        return join
    matched = 0
    for index, frame in frames:
        if matched == len(steps) or index != steps[matched] or bytes.fromhex(frame["hex"]) != expected:
            return index
        matched += 1
    return steps[matched] if matched < len(steps) else None


def locating():
    case = run_case(RUN)
    case["setup"].insert(1, LOCATE_EMPTY)
    case["setup"].extend([LOCATE_NEAR, LOCATE_FAR])
    return case


def existing():
    case = run_case(EXISTING_ROTATION)
    case["setup"].extend([EXISTING, EXISTING_ALL])
    case["observe"].update({"wall_roof": "execute if block 4 67 8 minecraft:barrier",
                            "created_empty": "execute if block 8 65 9 minecraft:air"})
    case["require_change"] = ["wall_roof", "instance"]
    return case


def verification():
    positions = ("4 65 7", "58 65 7", "4 65 15", "58 65 79")
    return {"setup": [{"rcon": VERIFY_LOAD, "settle": 2}, PAD, VERIFY], "ticks": 13,
            "observe": {f"instance_{i}": f"data get block {pos}" for i, pos in enumerate(positions)}}


EXHAUSTIVE = {
    "commands--test-run-forms": (run_forms, RUN_FORMS[0], "none", len(RUN_FORMS) + 1),
    "commands--test-create-forms": (create_forms, DEFAULT_CREATE, "none", 2),
    "commands--test-camera": (camera, RUN, "none", 2),
    "commands--test-runfailed": (empty_failures, RUN, "none", None),
    "commands--test-position": (position, CREATE, "none", None),
    "commands--test-locate": (locating, RUN, "none", 3),
    "commands--test-existing": (existing, EXISTING_ROTATION, "counterclockwise_90", 3),
    "commands--test-reset": (resetting, RUN, "none", None),
    "commands--test-clear": (clearing, CREATE, "none", 2),
    "commands--test-create-limits": (limits, LIMITS, "none", None),
    "commands--test-create": (creation, CREATE, "none", None),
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


def successful_instance(record, tick, rotation="none", completion=3, *, created_size=None):
    block = block_data(record)
    status = "cleared" if completion is None or tick < completion else "finished"
    return (set(block) == {"components", "data", "x", "y", "z", "id"}
            and block["components"] == {} and block["id"] == '"minecraft:test_instance_block"'
            and block.get("data") == {
                "test": '"suite:probe"' if created_size else '"minecraft:always_pass"',
                "size": ("I", created_size or ["1", "1", "1"]),
                "ignore_entities": "0b", "rotation": f'"{rotation}"', "status": f'"{status}"'})


def valid_observation(name, record, field, tick, rotation, completion):
    active = completion is None or tick < completion
    if name == "commands--test-reset" and field == "wall_roof":
        active = tick < 2
    if field.startswith(("wall_", "clear_", "air_", "created_")):
        present = field.startswith("created_") or active != field.startswith("air_")
        return record["output"] == ("Test passed" if present else "Test failed")
    if name == "commands--test-create-forms":
        return successful_instance(record, tick, completion=None, created_size=["5" if tick < 2 else "1"] * 3)
    if rotation is None:
        rotation = ROTATIONS[min(tick // 3, 3)]
    if name == "commands--test-run-forms" and tick >= RUN_FORMS.index(RUN + " 1 true 1"):
        rotation = "clockwise_90"
    return successful_instance(record, tick, rotation, completion, created_size=CREATED_SIZES.get(name))


def start(name):
    if name in EXHAUSTIVE:
        _, command, rotation, completion = EXHAUSTIVE[name]
    else:
        command, rotation = CASES[name]
        completion = 3
    count = 9 if command == MULTIPLE else 1
    replies = {PAD: "Changed the block at 4, 64, 4",
               command: f"Running {count} test(s)...Starting environment minecraft:default batch 0"}
    if command == CREATE:
        replies[FILL] = "Successfully filled 24 block(s)"
        replies[CREATE] = "Created test setup for test suite:probe"
    if name == "commands--test-clear":
        replies[OUTSIDE] = replies[NEARBY] = "Could not find any tests to clear"
        replies[CLEAR] = "Cleared 1 structure(s)"
    if name == "commands--test-reset":
        replies[RESET] = replies[RESET_ALL] = "Reset succeeded for test: minecraft:always_passReset 1 structure(s)"
    if name == "commands--test-existing":
        replies[EXISTING] = replies[EXISTING_ALL] = replies[command]
    if name == "commands--test-locate":
        replies[LOCATE_EMPTY] = replies[LOCATE_FAR] = LOCATE_START + "Found no test instances"
        replies[LOCATE_NEAR] = (LOCATE_START + "Found structure at: [4, 65, 7 ->[overworld]] (distance: 5)"
                                "Finished locating: found 1 structure(s)")
    if name == "commands--test-position":
        replies[POINT] = "Teleported Probe to 5.500000, 66.000000, 4.500000"
        replies[TARGET] = "Changed the block at 5, 67, 10"
        replies.update(dict.fromkeys(POSITIONS, "Position relative to suite:probe: 1, 1, 2"))
    if name == "commands--test-run-forms":
        replies.update(dict.fromkeys(RUN_FORMS, replies[command]))
    if name == "commands--test-create-forms":
        replies.update(dict.fromkeys((DEFAULT_CREATE, ONE_CREATE, UNIT_CREATE), "Created test setup for test suite:probe"))
        replies[SMALL_CLEAR] = "Could not find any tests to clear"
        replies[DEFAULT_CLEAR] = replies[NEARBY] = "Cleared 1 structure(s)"
    if name == "commands--test-runfailed":
        replies.update(dict.fromkeys(FAILED_RUNS, "No tests to run"))
    if name == "commands--test-camera":
        replies[FACE_AWAY] = replies[FACE_TEST] = "Teleported Probe to 4.500000, 65.000000, 4.500000"
        replies.update(dict.fromkeys(CAMERA_RUNS, replies[RUN]))
        replies[CAMERA + "resetthat"] = "Reset 1 structure(s)"
        replies[CAMERA_MISS] = ""
        replies["execute if block 4 65 7 minecraft:test_instance_block"] = "Test passed"
        replies[CAMERA + "clearthat"] = "Cleared 1 structure(s)"
    if command == LIMITS:
        replies["fill 4 66 8 4 114 8 stone"] = "Successfully filled 49 block(s)"
        replies[LIMITS] = "Created test setup for test suite:probe"
        replies.update(TOO_LARGE)
    if command == MULTIPLE:
        replies[GRID_LOAD] = GRID_REPLY
    if command == VERIFY:
        replies[VERIFY_LOAD] = "Marked 23 chunks in minecraft:overworld from [0, 0] to [3, 5] to be force loaded"
        replies[VERIFY] = "Starting environment minecraft:default batch 0"
    if command == WILDCARD:
        replies.update(NO_SELECTION)
        replies["test stop"] = ""
    return replies, rotation, completion
