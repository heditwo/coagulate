"""Make a standalone, searchable coverage index in the run folder."""

import collections
import csv
from html import escape
from pathlib import Path

if __name__ == "__main__" and not __package__:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from harness.suite.records import read_json


def owner(name):
    prefix = name.removeprefix("net.minecraft.")
    routes = (
        ("world.level.redstone", "redstone"), ("world.level.block.piston", "redstone"),
        ("world.level.portal", "codegen"),
        ("world.level.levelgen", "worldgen"), ("world.level.biome", "worldgen"),
        ("world.level.block.entity", "blocks"), ("world.level.block", "blocks"),
        ("world.level.lighting", "light"), ("world.level.material", "blocks"),
        ("world.entity.ai.attributes", "combat"), ("world.item.enchantment", "combat"),
        ("world.damagesource", "combat"), ("world.food", "combat"), ("world.effect", "combat"),
        ("world.entity.player", "gameplay"), ("world.entity", "entities"),
        ("world.inventory", "gameplay"), ("world.item", "gameplay"),
        ("world.level.storage.loot", "gameplay"),
        ("commands.functions", "datapack"), ("server.packs", "datapack"),
        ("commands", "commands"), ("server.commands", "commands"),
        ("network.chat", "online"), ("network", "protocol"), ("nbt", "blocks"),
        ("server", "server"),
    )
    for path, area in routes:
        if prefix == path or prefix.startswith(path + "."):
            return area
    return "review"


def check_metrics(name, metrics):
    if not isinstance(metrics, dict) or not metrics:
        raise ValueError(f"Missing coverage counters for {name}")
    for metric, counts in metrics.items():
        if (not isinstance(counts, dict) or counts.keys() != {"covered", "missed"}
                or any(type(n) is not int or n < 0 for n in counts.values())):
            raise ValueError(f"Invalid {metric} count for {name}")


def area_counts(packages, totals):
    check_metrics("server", totals)
    areas = {}
    for package, metrics in packages.items():
        check_metrics(package, metrics)
        if metrics.keys() != totals.keys():
            raise ValueError(f"Coverage metrics differ from the server for {package}")
        area = areas.setdefault(owner(package), {})
        for metric, values in metrics.items():
            counter = area.setdefault(metric, {"covered": 0, "missed": 0})
            for key in counter:
                counter[key] += values[key]
    for metric, values in totals.items():
        for key, total in values.items():
            if sum(area[metric][key] for area in areas.values()) != total:
                raise ValueError(f"Package counts differ from the server total for {metric}.{key}")
    return areas


def table_row(name, metrics):
    cells = []
    for key in ("method", "line", "branch"):
        value = metrics[key]
        done = value["covered"]
        total = done + value["missed"]
        cells.append(f"<td>{done:,} / {total:,}</td>")
    return f"<tr><th>{escape(name)}</th>{''.join(cells)}</tr>\n"


def publish(folder):
    summary = read_json((folder / "summary.json").read_text())
    areas = area_counts(summary["packages"], summary["totals"])
    classes = collections.defaultdict(list)
    for name, metrics in sorted(summary["classes"].items()):
        package, _, simple = name.rpartition(".")
        check_metrics(name, metrics)
        if package not in summary["packages"] or metrics.keys() != summary["totals"].keys():
            raise ValueError(f"Invalid coverage class: {name}")
        classes[package].append(table_row(simple, metrics))
    gaps = collections.defaultdict(list)
    with (folder / "gaps.csv").open() as stream:
        for row in csv.DictReader(stream):
            if int(row["covered_instructions"]) == 0:
                gaps[owner(row["class"].rpartition(".")[0])].append(row)
    headings = "<table><tr><th>Name</th><th>Methods</th><th>Lines</th><th>Branches</th></tr>\n"
    with (folder / "index.html").open("w") as out:
        out.write("""<!doctype html><meta charset="utf-8"><title>Vanilla coverage</title>
<style>
body{font:16px system-ui;max-width:80rem;margin:2rem auto;padding:0 1rem;color:#192c41}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:.35rem .6rem;border-bottom:1px solid #ddd;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left;white-space:normal;overflow-wrap:anywhere}
summary{padding:.5rem;background:#e8f1f5;cursor:pointer;margin:.25rem 0}
a{color:#005995} details table{font-size:.9rem}
</style><h1>Vanilla server coverage</h1>
<p>Covered / total. Counts include startup. Coverage does not establish parity.</p>
<p><a href="summary.json">Counters</a> · <a href="coverage.xml">Line and method detail</a>
 · <a href="gaps.csv">All gaps</a> · <a href="#packages">Packages</a></p>""")
        out.write(headings + table_row("net.minecraft", summary["totals"]) + "</table>")
        out.write("<h2>Execution by suggested area</h2>"
                  "<p>Each package counts once. A package can contain code for other areas. "
                  "Review contains packages with no assigned area.</p>")
        out.write(headings)
        for area, metrics in sorted(areas.items()):
            out.write(table_row(area, metrics))
        out.write("</table>")
        out.write("<h2>Methods with no executed instructions</h2>"
                  "<p>Up to 20 per suggested area, in order of missed lines. Check ownership before assigning work.</p>")
        for area, rows in sorted(gaps.items()):
            out.write(f"<details><summary>{area}: {len(rows):,} methods</summary>"
                      "<table><tr><th>Method</th><th>First line</th><th>Missed lines</th></tr>")
            for row in rows[:20]:
                label = f'{row["class"]}.{row["method"]}{row["descriptor"]}'
                out.write(f'<tr><td>{escape(label)}</td><td>{escape(row["first_line"])}</td>'
                          f'<td>{escape(row["missed_lines"])}</td></tr>')
            out.write("</table></details>")
        out.write('<h2 id="packages">Packages and classes</h2>')
        for name, metrics in sorted(summary["packages"].items()):
            out.write(f"<details><summary>{escape(name)}</summary>")
            out.write(headings + table_row("All classes", metrics))
            out.writelines(classes[name])
            out.write("</table></details>\n")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    publish(parser.parse_args().folder)
