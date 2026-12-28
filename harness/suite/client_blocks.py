"""Replay client block observations from the authenticated packet stream."""

from harness.diff import plan
from harness.joinkit import decoders, wire
from .records import read_json, same_input
from .trace import barrier_failure, complete_trace


WORLD_PACKETS = {
    ("configuration", "registry_data"),
    *(("play", name) for name in ("login", "respawn", "level_chunk_with_light", "forget_level_chunk",
                                  "block_update", "section_blocks_update")),
}


def verify_client_blocks(path, lane, records, player, joined):
    if not complete_trace(path, authenticated=True):
        raise ValueError(f"{lane}: incomplete authenticated trace")
    steps = [{s["kind"]: s["input"]} for s in records]
    failed = barrier_failure(path, steps, player, joined, chat=True)
    if failed is not None:
        raise ValueError(f"{lane}: invalid barrier at step {failed}")
    world = decoders.World()
    world.keep_blocks = True
    names = decoders.clientbound_names()
    reads = {i: row for i, row in enumerate(records) if row["kind"] == "client_block"}
    if not reads:
        raise ValueError(f"{lane}: missing client reads")
    with path.open() as stream:
        header = read_json(next(stream))
        if header.get("server") != lane or not same_input(header.get("protocol"), 779):
            raise ValueError(f"{lane}: wrong trace header")
        for frame in map(read_json, stream):
            if frame.get("dir") != "s2c" or frame["state"] not in ("play", "configuration"):
                continue
            raw = bytes.fromhex(frame["hex"])
            try:
                packet, reader = wire.split_id(raw)
                state = frame["state"]
                name = names.get((state, packet))
                if name is None or name != frame["name"] or not same_input(frame.get("id"), packet):
                    raise ValueError(f"{lane}: wrong packet identity at frame {frame['seq']}")
                if (state, name) in WORLD_PACKETS:
                    decoders.DECODERS[state, name](reader, world)
                    reader.end(name)
                elif name == "system_chat" and (marker := wire.barrier_marker(raw)):
                    index = marker[1] - plan.BARRIER_PING + 1
                    if index in reads:
                        record = reads.pop(index)
                        target, x, y, z = record["input"]
                        value = decoders.state_name(world.block_at(x, y, z))
                        if target != player or value is None or value != record["output"]:
                            raise ValueError(f"{lane}: client block differs from trace at step {index}")
            except wire.DecodeError as error:
                raise ValueError(f"{lane}: invalid world packet at frame {frame['seq']}") from error
    if reads:
        raise ValueError(f"{lane}: unverified client blocks")
