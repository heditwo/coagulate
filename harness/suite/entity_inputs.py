"""Reuse the entity lead's authored inputs. Each lane gets a new world."""

import sys


def inputs():
    search_path = sys.path[:]
    try:
        from tools.oracles.entity import traces, projectile_traces, mob_traces
    finally:
        sys.path[:] = search_path
    return traces.SCENARIOS, projectile_traces.SCENARIOS, mob_traces.SCENARIOS


def motion(values):
    return "Motion:[" + ",".join(f"{number}d" for number in values) + "]"


def summon(kind, pos, velocity, serial, nbt=""):
    fields = [f'Tags:["probe{serial}"]', f"UUID:[I;1,2,3,{serial}]"]
    if nbt:
        fields.append(nbt.rstrip(","))
    if velocity is not None:
        fields.append(motion(velocity))
    coords = " ".join(map(str, pos))
    return f"summon {kind} {coords} " + "{" + ",".join(fields) + "}"


def blocks(spec, y_offset=0):
    return [f"setblock {x} {y + y_offset} {z} {state} strict" for x, y, z, state in spec["blocks"]]


def physics(spec):
    setup = []
    if "entities" in spec:
        setup.append({"rcon": "forceload add 272 -32 344 32", "settle": 1})
        actors = spec["entities"]
    else:
        kind = spec.get("entity", "item")
        extra = 'Item:{id:"minecraft:stone",count:1},PickupDelay:32767,Age:-32768' if kind == "item" else ""
        actors = [dict(spec, entity=kind, nbt=extra, probe=True)]
    terrain = blocks(spec)
    setup.extend(terrain)
    setup.append({"rcon": "tick step 2", "settle": 0.3})
    setup.extend(terrain)
    observe = {}
    serial = 0
    for actor in actors:
        for _ in range(actor.get("repeat", 1)):
            serial += 1
            setup.append(summon(actor["entity"], actor["pos"], actor["motion"], serial, actor["nbt"]))
            if actor["probe"]:
                observe[f"entity{serial}"] = f"data get entity @e[tag=probe{serial},limit=1]"
    return {"setup": setup, "ticks": spec["ticks"], "observe": observe}


def mob(spec):
    y = -60 + spec.get("base_y", 0)
    terrain = blocks(spec, -60)
    setup = ["difficulty normal", *terrain]
    pen = []
    if not spec.get("nopen"):
        k = spec.get("pen", 1)
        pen = [(x, y + dy, z) for x in range(-k, k + 1) for z in range(-k, k + 1)
               if max(abs(x), abs(z)) == k for dy in range(3)]
        if spec.get("roof"):
            pen += [(x, y + 2, z) for x in range(1 - k, k) for z in range(1 - k, k)]
        setup += [f"setblock {x} {h} {z} glass strict" for x, h, z in pen]
    setup.append(summon(spec.get("entity", "pig"), [0.5, y, 0.5], None, 1, spec.get("nbt", "")))
    selector = "@e[tag=probe1,limit=1]"
    if pen:
        wait = spec.get("wait", 110)
        setup.append({"rcon": f"tick step {wait}", "settle": 8 * wait / 110})
        setup += [f"setblock {x} {h} {z} air strict" for x, h, z in pen]
        setup.extend(terrain)
        setup.append(f"data merge entity {selector} " + "{" + motion(spec["motion"]) + "}")
    return {"setup": setup, "ticks": spec["ticks"], "observe": {"mob": f"data get entity {selector}"}}


def scenarios():
    basic, projectiles, mobs = inputs()
    for group, specs, make in (("physics", basic, physics), ("projectile", projectiles, physics),
                               ("mob", mobs, mob)):
        for spec in specs:
            yield "entities", f"oracle-{group}-{spec['name']}", make(spec)