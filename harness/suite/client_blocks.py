"""Replay client block observations from the authenticated packet stream."""

from harness.joinkit import decoders, wire
from .records import same_input
from .trace import chat_barrier, checked_frames, trace_record


WORLD_PACKETS = {
    ("configuration", "registry_data"),
    *(("play", name) for name in ("login", "respawn", "level_chunk_with_light", "forget_level_chunk",
                                  "block_update", "section_blocks_update")),
}


def replay_chunk(reader, world, cache):
    # Flat worlds repeat the same section, heightmap, block entity and light bytes at many coordinates.
    body = reader.data[reader.pos + 8:]
    if body in cache:
        x, z = reader.int(), reader.int()
        reader.take(len(body))
        sections, blocks, masks = cache[body]
        for index, states in enumerate(sections):
            world.sections[x, index, z] = states[:]
        world.chunks.add((x, z))
        world.chunks_received += 1
        world.chunk_blocks += blocks
        world.light_masks = masks
        return
    previous = world.chunk_blocks
    x, z = decoders.level_chunk_with_light(reader, world)
    reader.end("level_chunk_with_light")
    if len(body) <= 65536 and world.section_count() <= 64:
        if len(cache) == 8:
            del cache[next(iter(cache))]
        sections = tuple(world.sections[x, i, z][:] for i in range(world.section_count()))
        cache[body] = sections, world.chunk_blocks - previous, world.light_masks


def verify_client_blocks(path, lane, records, player, joined):
    if not path.is_file():
        raise ValueError(f"{lane}: incomplete authenticated trace")
    end = next((i for i in range(joined, len(records))
                if records[i]["kind"] == "leave" and records[i]["input"] == player), len(records))
    index = joined
    world = decoders.World()
    world.keep_blocks = True
    chunks = {}
    names = decoders.clientbound_names()
    reads = {i: row for i, row in enumerate(records) if row["kind"] == "client_block"}
    if not reads:
        raise ValueError(f"{lane}: missing client reads")
    with path.open("rb") as stream:
        first = next(stream, None)
        if first is None:
            raise ValueError(f"{lane}: incomplete authenticated trace")
        header = trace_record(first)
        if header.get("type") != "header" or header.get("server") != lane or not same_input(header.get("protocol"), 779):
            raise ValueError(f"{lane}: wrong trace header")
        for frame in checked_frames(stream, authenticated=True):
            if frame.get("state") == "play" and frame.get("name") in ("ping_request", "pong_response"):
                raise ValueError(f"{lane}: unexpected ping exchange in block trace")
            barrier = chat_barrier(frame, "harness", index, end)
            if frame.get("dir") != "s2c" or frame["state"] not in ("play", "configuration"):
                continue
            raw = bytes.fromhex(frame["hex"])
            try:
                packet, reader = wire.split_id(raw)
                state = frame["state"]
                name = names.get((state, packet))
                if name is None or name != frame["name"] or not same_input(frame.get("id"), packet):
                    raise ValueError(f"{lane}: wrong packet identity at frame {frame['seq']}")
                if (state, name) == ("play", "level_chunk_with_light"):
                    replay_chunk(reader, world, chunks)
                elif (state, name) in WORLD_PACKETS:
                    if name in ("login", "respawn", "registry_data"):
                        chunks.clear()
                    decoders.DECODERS[state, name](reader, world)
                    reader.end(name)
                elif barrier:
                    index += 1
                    if index in reads:
                        record = reads.pop(index)
                        target, x, y, z = record["input"]
                        value = decoders.state_name(world.block_at(x, y, z))
                        if target != player or value is None or value != record["output"]:
                            raise ValueError(f"{lane}: client block differs from trace at step {index}")
            except wire.DecodeError as error:
                raise ValueError(f"{lane}: invalid world packet at frame {frame['seq']}") from error
    if index != end:
        raise ValueError(f"{lane}: invalid barrier at step {index}")
    if reads:
        raise ValueError(f"{lane}: unverified client blocks")
