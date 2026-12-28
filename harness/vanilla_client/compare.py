#!/usr/bin/env python3
"""Pixel comparison of two real-client screenshots (for example java-ref and coagulate).

The comparison is tolerant only where vanilla itself is not repeatable: sky and clouds (clouds move
with the client's own clock) are masked. Everything else must match:
  - per pixel: the fraction of pixels whose largest channel difference is above --pixel-threshold;
  - per tile (16x16 pixels): the mean colour of the unmasked pixels of each tile. A tile whose mean
    differs by more than --tile-threshold in one channel is changed. This finds a small change that
    covers a large area, such as a different grass tint or light level, which a per-pixel threshold
    does not see.
Prints JSON and exits with 1 if the screenshots are not similar. --diff writes an image that shows
the masked pixels dark and the changed tiles in red. Needs Pillow (the vanilla client image has it).
"""

import argparse
import json
import sys

TILE = 16


def similar(result: dict, max_changed_fraction: float = 0.02, max_changed_tiles: float = 0.01) -> bool:
    tiles = result.get("tiles")
    changed = result.get("changed_tiles")
    pixels = result.get("changed_fraction")
    fraction = result.get("changed_tile_fraction")
    masked = result.get("masked_fraction")
    return (result.get("same_size") is True and type(tiles) is int and type(changed) is int
            and 0 < tiles and 0 <= changed <= tiles
            and type(masked) in (int, float) and 0 <= masked < 1
            and type(pixels) in (int, float) and 0 <= pixels <= max_changed_fraction
            and type(fraction) in (int, float) and fraction == round(changed / tiles, 4)
            and fraction <= max_changed_tiles)


def is_sky(pixel: tuple) -> bool:
    r, g, b = pixel
    return (b > r + 20 and b > g) or min(pixel) > 200


def compare(first: str, second: str, pixel_threshold: int, tile_threshold: float, diff_path: str | None) -> dict:
    from PIL import Image

    a = Image.open(first).convert("RGB")
    b = Image.open(second).convert("RGB")
    if a.size != b.size:
        return {"same_size": False, "size_a": a.size, "size_b": b.size}
    result, masked, changed_tiles = compare_pixels(a.load(), b.load(), a.size, pixel_threshold, tile_threshold)
    if diff_path:
        write_diff(a, masked, changed_tiles, diff_path)
    return result


def compare_pixels(pa, pb, size: tuple, pixel_threshold: int, tile_threshold: float) -> tuple:
    """pa, pb: pixel access objects (pa[x, y] is an RGB tuple). Returns (result, masked pixels, changed tiles)."""
    width, height = size
    changed_pixels = compared = 0
    sums_a, sums_b = [0, 0, 0], [0, 0, 0]
    tiles = changed_tiles = 0
    changed_tile_list = []
    masked = set()
    for ty in range(0, height, TILE):
        for tx in range(0, width, TILE):
            ta, tb, count = [0, 0, 0], [0, 0, 0], 0
            for y in range(ty, min(ty + TILE, height)):
                for x in range(tx, min(tx + TILE, width)):
                    p, q = pa[x, y], pb[x, y]
                    if is_sky(p) or is_sky(q):
                        masked.add((x, y))
                        continue
                    count += 1
                    if max(abs(p[i] - q[i]) for i in range(3)) > pixel_threshold:
                        changed_pixels += 1
                    for i in range(3):
                        ta[i] += p[i]
                        tb[i] += q[i]
            compared += count
            for i in range(3):
                sums_a[i] += ta[i]
                sums_b[i] += tb[i]
            if count * 2 < TILE * TILE:
                continue
            tiles += 1
            if max(abs(ta[i] - tb[i]) / count for i in range(3)) > tile_threshold:
                changed_tiles += 1
                changed_tile_list.append((tx, ty))
    compared = max(compared, 1)
    return {
        "same_size": True,
        "masked_fraction": round(len(masked) / (width * height), 4),
        "mean_rgb_first": [round(v / compared, 1) for v in sums_a],
        "mean_rgb_second": [round(v / compared, 1) for v in sums_b],
        "changed_fraction": round(changed_pixels / compared, 5),
        "tiles": tiles,
        "changed_tiles": changed_tiles,
        "changed_tile_fraction": round(changed_tiles / max(tiles, 1), 4),
    }, masked, changed_tile_list


def write_diff(image, masked: set, changed_tiles: list, path: str) -> None:
    out = image.copy()
    po = out.load()
    width, height = image.size
    for x, y in masked:
        p = po[x, y]
        po[x, y] = (p[0] // 4, p[1] // 4, p[2] // 4)
    for tx, ty in changed_tiles:
        for y in range(ty, min(ty + TILE, height)):
            for x in range(tx, min(tx + TILE, width)):
                p = po[x, y]
                po[x, y] = (255, p[1] // 2, p[2] // 2)
    out.save(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("--pixel-threshold", type=int, default=40)
    parser.add_argument("--tile-threshold", type=float, default=6.0)
    parser.add_argument("--max-changed-fraction", type=float, default=0.02)
    parser.add_argument("--max-changed-tiles", type=float, default=0.01)
    parser.add_argument("--diff")
    args = parser.parse_args()
    result = compare(args.first, args.second, args.pixel_threshold, args.tile_threshold, args.diff)
    result["similar"] = similar(result, args.max_changed_fraction, args.max_changed_tiles)
    print(json.dumps(result))
    sys.exit(0 if result["similar"] else 1)


if __name__ == "__main__":
    main()
