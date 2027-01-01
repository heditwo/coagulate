"""Observe a single built-in GameTest in a fresh flat world."""

from harness.diff import anvil, plan
from harness.suite import gametest
from harness.suite.parity_map import probes as manifest_probes
from harness.suite.records import same_input
from harness.suite.saved import block_data, component_value, saved_container
from harness.suite.scenario import CONTROL_REPLIES

VARIANTS = gametest.ROTATIONS


def scenario(probes):
    if len(probes) != 1:
        raise ValueError("GameTest requires one isolated probe")
    probe, = probes
    variant = probe["variant"]
    if variant not in VARIANTS or not same_input(probes, list(manifest_probes("gametests", variant))):
        raise ValueError("GameTest does not match the manifest")
    case = gametest.expected_plan(f"commands--always-pass-{VARIANTS.index(variant)}")
    plan.freeze_suite_case(case)
    details = probe["details"]
    setup = [s["rcon"] for s in case["steps"] if s["note"][1] == "setup"]
    owners = {index: (probe, step["note"][0], "instance")
              for index, step in enumerate(plan.steps(case)) if step.get("rcon") == details["observe"]}
    if setup[:-1] != details["setup"] or [tick for _, tick, _ in owners.values()] != details["ticks"]:
        raise ValueError("unexpected GameTest plan")
    case["profile"] = "flat-online"
    case["steps"].append({"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"})
    return case, owners


def observations(case, owners, result):
    if (result.get("error") or result.get("errors") or result.get("bots") != {}
            or result.get("scenario") != case["name"] or plan.check(case, result["steps"])):
        raise ValueError("incomplete GameTest lane")
    plan.require_flat_prelude(case, result["steps"])
    replies, rotation, completion = gametest.start(case["name"])
    reads = {}
    for index, (action, record) in enumerate(zip(plan.steps(case), result["steps"], strict=True)):
        output = record.get("output")
        if record.get("error") or record.get("errors") or not isinstance(output, str):
            raise ValueError(f"failed GameTest step {index}")
        if record["phase"] == "prelude":
            continue
        tick, field = action.get("note", (None, "save"))
        if field == "freeze":
            plan.require_probe_setup([record])
        elif field == "clock":
            clock = plan.game_time(output)
            if clock is None:
                raise ValueError("missing GameTest clock")
            if clock != plan.FREEZE_TIME + tick:
                raise ValueError("wrong GameTest clock")
        elif index in owners:
            probe, planned, _ = owners[index]
            if tick != planned or not gametest.successful_instance(record, tick, rotation, completion):
                raise ValueError(f"invalid GameTest instance at tick {tick}")
            reads[probe["id"], "live", tick] = output
        else:
            expected = CONTROL_REPLIES.get(field, action.get("expect"))
            if field == "setup":
                expected = replies.get(record["input"], "Test passed")
            if output != expected:
                raise ValueError(f"wrong GameTest reply at step {index}")
    return reads


def verify_save(folder, probe, reads):
    if reads is None:
        raise ValueError("no final GameTest read to verify saved instance")
    details = probe["details"]
    final = reads[probe["id"], "live", details["ticks"][-1]]
    verify_instance(folder, probe["pos"], {"input": details["observe"], "output": final})


def verify_instance(folder, pos, record, *, created=False):
    from harness.diff.parity_lab import saved_state

    world = folder / "world"
    chunks = anvil.read_chunks(world)
    if saved_state(chunks, pos) != "minecraft:test_instance_block":
        raise ValueError("missing saved GameTest block")
    if created:
        x, y, z = pos
        if saved_state(chunks, (x, y + 1, z + 1)) != "minecraft:bedrock":
            raise ValueError("missing saved GameTest floor")
    saved = saved_container(anvil.read_chunks(world, typed=True), tuple(pos))
    live = block_data(record)
    if component_value(saved) != component_value(live | {"keepPacked": "0b"}):
        raise ValueError("saved GameTest instance differs from final read")
