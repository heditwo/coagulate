"""Fixed walking course for the unmodified client."""

import time


def course():
    yield "fill 6 238 31 10 238 100 minecraft:stone"
    for x in (7, 9):
        yield f"fill {x} 239 31 {x} 245 87 minecraft:stone"
        yield f"setblock {x} 239 49 minecraft:oak_fence"
    yield "fill 8 239 31 8 245 31 minecraft:stone"
    for height in range(3):
        for z, facing in ((34 + height, "south"), (39 - height, "north")):
            yield f"setblock 8 {239 + height} {z} minecraft:oak_stairs[facing={facing},half=bottom]"
    # A jump from a bottom slab can clear the closed gate's 1.5-block collision box.
    yield "fill 8 239 46 8 239 48 minecraft:stone_slab[type=bottom]"
    yield "setblock 8 239 49 minecraft:oak_fence_gate[facing=south,open=false]"
    for y, half in ((239, "lower"), (240, "upper")):
        yield f"setblock 8 {y} 54 minecraft:oak_door[half={half},facing=south,hinge=left,open=false] strict"
    for z, layers in enumerate((1, 4, 7), 60):
        yield f"setblock 8 239 {z} minecraft:snow[layers={layers}]"
    yield "fill 8 238 65 8 238 67 minecraft:farmland"
    yield "fill 8 238 71 8 238 73 minecraft:soul_sand"
    yield "fill 8 239 79 8 241 84 minecraft:stone"
    yield "fill 8 239 78 8 241 78 minecraft:ladder[facing=north]"
    # The boat is 1.375 blocks wide. Keep both sides enclosed through the dismount.
    for x in (6, 10):
        yield f"fill {x} 239 88 {x} 242 100 minecraft:stone"
    yield "fill 7 239 100 9 242 100 minecraft:stone"
    yield "summon minecraft:oak_boat 8.5 239 89.5 {Rotation:[0f,0f]}"


def forward(client, seconds, jump=False):
    client.xdo("keydown", "w")
    if jump:
        client.xdo("keydown", "space")
    time.sleep(seconds)
    if jump:
        client.xdo("keyup", "space")
    client.xdo("keyup", "w")
    time.sleep(1)


def walk(client):
    name = client.args.username
    load = "forceload add 8 31 8 100"
    replies = {load: client.rcon_command(load)}
    time.sleep(5)
    for command in course():
        replies[command] = client.rcon_command(command)
    built = all(reply.startswith(("Marked ", "Changed the block at ", "Successfully filled ", "Summoned new Oak Boat"))
                for reply in replies.values())
    teleport = f"tp {name} 8.5 239 32.5 0 30"
    replies[teleport] = client.rcon_command(teleport)
    time.sleep(client.args.settle)
    start, rotation = client.position(), client.rotation()
    client.step("course", built and start == [8.5, 239, 32.5] and rotation == [0, 30],
                position=start, rotation=rotation, rcon=replies)

    # Stops prevent timing error from accumulating and fix the distance for both clicks.
    def section(step, seconds, z, y=239, *, jump=False, stop=True, door=None):
        barrier = f"fill 8 {y} {z} 8 {y + 2} {z}"
        outputs = {}
        if stop:
            outputs["stop"] = client.rcon_command(f"{barrier} minecraft:barrier")
            time.sleep(1)
        forward(client, seconds, jump)
        position = client.position()
        if stop:
            outputs["release"] = client.rcon_command(f"{barrier} minecraft:air")
            time.sleep(1)
        ok = all(reply == "Successfully filled 3 block(s)" for reply in outputs.values())
        if door:
            outputs["door"] = client.rcon_command(f"execute if block 8 239 54 minecraft:oak_door[open={door}]")
            ok = ok and outputs["door"] == "Test passed"
        reached = bool(position and abs(position[0] - 8.5) < 0.21 and position[1] == y and z - 0.35 < position[2] < z)
        client.step(step, ok and reached, position=position, rcon=outputs)

    section("stairs", 4, 42)
    section("slab", 3, 49.375, 239.5, stop=False)
    section("gate", 2, 54, jump=True, stop=False, door="false")
    client.xdo("click", "3")
    time.sleep(1)
    section("door", 2, 58, door="true")
    section("snow", 3, 64)
    section("farmland", 2, 69)
    section("soul_sand", 5, 76)
    section("ladder", 4, 83, 242, jump=True)
    section("landing", 2, 87)

    client.xdo("click", "3")
    time.sleep(1)
    vehicle = f"data entity {name} RootVehicle.Attach"
    mounted = client.rcon_command(f"execute if {vehicle}")
    before = client.position()
    client.step("boat_enter", mounted == "Test passed. Count: 1" and bool(before and 89 < before[2] < 90),
                position=before, vehicle=mounted)
    forward(client, 2)
    after = client.position()
    riding = client.rcon_command(f"execute if {vehicle}")
    moved = bool(before and after and before[2] + 1 < after[2] < 100 and 7 < after[0] < 10)
    client.step("boat_ride", riding == "Test passed. Count: 1" and moved, position=after, vehicle=riding)
    client.xdo("keydown", "Shift_L")
    time.sleep(0.5)
    client.xdo("keyup", "Shift_L")
    time.sleep(1)
    left = client.rcon_command(f"execute unless {vehicle}")
    end = client.position()
    landed = bool(end and 7 < end[0] < 10 and end[1] == 239 and 89 < end[2] < 100)
    client.step("boat_exit", left == "Test passed" and landed, position=end, vehicle=left)
