"""Assign action packets to the same steps as the differential comparator."""

import json

from harness.diff import canon


def step_frames(path, records, direction, names, *, authenticated=False):
    starts = [row["start"] for row in records]
    marker = "ping_request" if direction == "c2s" else "pong_response"
    frames = []
    with path.open() as stream:
        header = json.loads(next(stream, "{}"))
        if header.get("type") != "header":
            raise ValueError("Missing trace header")
        for frame in map(json.loads, stream):
            if frame.get("type") == "end":
                if authenticated and frame.get("encryption", {}).get("authenticated") is not True:
                    return
                break
            if (frame.get("dir") == direction and frame.get("state") == "play"
                    and (frame["name"] in names or frame["name"] == marker)):
                frames.append(frame)
        else:
            raise ValueError("Missing trace end")
    markers = canon.barrier_markers(frames, len(starts))[direction] if hasattr(canon, "barrier_markers") else []
    for position, frame in enumerate(frames):
        if frame["name"] in names:
            index = canon.step_of(canon.frame_time(header, frame), starts)
            if markers:
                index = canon.bounded_step(index, position, markers)
            yield index, frame
