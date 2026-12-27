#!/usr/bin/env python3
"""Generate the Blood package `vanilla` from the vanilla data generator output.

The output is Mojang-derived data. It goes to pkg/vanilla/, which is in .gitignore.
Never commit it.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from generator.blocks import emit_block_properties, emit_blocks
from generator.commands import emit_commands
from generator.common import check, GenError, REPO, TEMPLATES
from generator.config import emit_config, emit_dimensions
from generator.data_pack import emit_data_pack, emit_structure_templates
from generator.extracted import emit_entity_details, emit_extracted_misc, emit_sound_sets
from generator.files import locked, replace_file
from generator.harness import write_harness_json
from generator.items import emit_items, emit_lang, load_lang
from generator.model import build_model, default_commands_trace, default_registry_trace, load_extract, load_version
from generator.protocol import emit_ids, emit_package, emit_packets, emit_registries, emit_version
from generator.recipes import emit_recipes


# ---------------------------------------------------------------- main

def write_tree(out_dir, files):
    """Replaces out_dir with the files. The old folder stays complete until the new one is in place:
    unchanged files are copied (with their time stamps) into a new folder, the old folder is renamed
    to a backup, the new one takes its name, and only then is the backup deleted. On a failure the
    backup gets its name back."""
    out_dir = os.path.abspath(out_dir)
    parent = os.path.dirname(out_dir)
    os.makedirs(parent, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".vanilla-new-", dir=parent)
    backup = None
    try:
        for name, content in files.items():
            path = os.path.join(out_dir, name)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    if f.read() == content:
                        shutil.copy2(path, os.path.join(tmp, name))
                        continue
            with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(content)
        if os.path.isdir(out_dir):
            backup = tempfile.mkdtemp(prefix=".vanilla-old-", dir=parent)
            os.rmdir(backup)
            os.replace(out_dir, backup)
        try:
            os.replace(tmp, out_dir)
        except BaseException:
            if backup is not None:
                os.replace(backup, out_dir)
                backup = None
            raise
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


# Bit-exact HotSpot x86-64 Math functions, translated at build time from a pinned OpenJDK download
# (owned by the worldgen lead). The translation is never committed: it exists only in pkg/vanilla.
HOTSPOT_MATH = os.path.join(REPO, "tools", "oracles", "worldgen", "libm", "gen.py")


def add_generated_files(files, script, cache):
    """Runs a generator script that another area owns, with an empty staging folder as its only
    argument, and adds the .blood files it writes there to the package. Its files are part of the
    content hash and of the one-step replacement of pkg/vanilla. A failure of the script fails
    gen.py; only a missing script (its branch is not merged yet) is skipped."""
    if not os.path.isfile(script):
        print("warning: %s is missing; pkg/vanilla has no files from it" % os.path.relpath(script, REPO), file=sys.stderr)
        return
    os.makedirs(os.path.join(cache, "tmp"), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vanilla-extra-", dir=os.path.join(cache, "tmp")) as staging:
        subprocess.run([sys.executable, script, staging], check=True, cwd=REPO, env=dict(os.environ, MISE_QUIET="1"))
        names = sorted(os.listdir(staging))
        check(names, "%s wrote no files" % script)
        for name in names:
            path = os.path.join(staging, name)
            check(name.endswith(".blood") and os.path.isfile(path), "%s wrote %s, not a .blood file" % (script, name))
            check(name not in files, "%s wrote %s, which gen.py also writes" % (script, name))
            with open(path, encoding="utf-8") as f:
                files[name] = f.read()


def source_files(root):
    return sorted(os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs if not f.endswith(".pyc"))


def source_digest(sources):
    digest = hashlib.sha256()
    for path in sources:
        with open(path, "rb") as f:
            digest.update(os.path.relpath(path, REPO).encode() + b"\0" + f.read() + b"\0")
    return digest.hexdigest()


def ensure_tool_output(args, out_dir, name, output, sources, cmd):
    """Runs a tool when its output is missing or a stamp shows that the tool source changed since
    the output was made. A restored cache (CI) can hold output from an older extractor."""
    stamp = os.path.join(out_dir, "stamp-%s.sha256" % name)
    current = source_digest(sources)
    # Other gen.py runs with the same tool source write the same folder: one checks and runs the tool,
    # the others wait and then find the stamp.
    with locked(os.path.join(out_dir, ".lock-%s" % name)):
        if os.path.isfile(os.path.join(out_dir, output)) and os.path.isfile(stamp):
            with open(stamp) as f:
                if f.read().strip() == current:
                    return
        if args.no_extract:
            sys.exit("%s in %s is missing or older than its tool; run %s" % (output, out_dir, " ".join(cmd)))
        run_jvm_tool(args, cmd)
        replace_file(stamp, lambda f: f.write((current + "\n").encode()))


def publish_extract(src, dest):
    """Copies the JSON files to the fixed folder that the harness and the suite read. One publisher
    at a time for each folder; each file is replaced in one step, so a reader never sees a part of
    a file."""
    with locked(os.path.join(dest, ".lock-publish")):
        for name in sorted(os.listdir(src)):
            if name.endswith(".json"):
                with open(os.path.join(src, name), "rb") as inp:
                    replace_file(os.path.join(dest, name), lambda out: shutil.copyfileobj(inp, out))


def run_jvm_tool(args, cmd):
    """Runs a command that starts a JVM (datagen, extractor, vanilla server), from the repository root.
    On the Coagulate machines it runs on the x570 through x570-run, because JVMs must not run on the
    main machine; --local-jvm runs it here."""
    x570 = os.environ.get("COAGULATE_X570_RUN", os.path.expanduser("~/.local/share/coagulate/bin/x570-run"))
    if not args.local_jvm:
        if not os.path.isfile(x570):
            sys.exit("%s needs a JVM: run it on a machine where that is allowed, or pass --local-jvm" % cmd[0])
        cmd = [x570] + cmd
    print("running %s" % " ".join(cmd), file=sys.stderr)
    subprocess.run(cmd, check=True, cwd=REPO, env=dict(os.environ, MISE_QUIET="1"), stdout=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--version", default="26.4.1")
    ap.add_argument("--cache", default=os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate")))
    ap.add_argument("--generated", help="data generator output (default: <cache>/datagen/<version>/generated)")
    ap.add_argument("--jar", help="server jar for version.json (default: <cache>/jars/<version>/server.jar)")
    ap.add_argument("--out", default=os.path.join(REPO, "pkg", "vanilla"))
    ap.add_argument("--no-datagen", action="store_true", help="fail instead of running tools/vanilla/datagen.sh")
    ap.add_argument("--extract", help="extractor output (default: <cache>/extract/<version>)")
    ap.add_argument("--no-extract", action="store_true", help="fail instead of running tools/codegen/extractor/extract.sh")
    ap.add_argument("--local-jvm", action="store_true",
                    help="run datagen.sh and extract.sh on this machine (default: on the x570 through x570-run)")
    ap.add_argument("--commands-trace", help="vanilla capture (capture.py JSONL) with a level-4 Commands packet; "
                    "its child order replaces the report order (default: <cache>/traces/codegen/join-core-level4.jsonl "
                    "if it exists)")
    ap.add_argument("--no-commands-trace", action="store_true", help="keep the report child order")
    ap.add_argument("--registry-trace", help="vanilla capture with full-NBT Registry Data; its compound key order "
                    "replaces the computed hash order (default: <cache>/traces/codegen/join-empty-level4.jsonl "
                    "if it exists)")
    ap.add_argument("--no-registry-trace", action="store_true", help="keep the computed key order")
    args = ap.parse_args()

    t0 = time.monotonic()
    gen_dir = args.generated or os.path.join(args.cache, "datagen", args.version, "generated")
    jar = args.jar or os.path.join(args.cache, "jars", args.version, "server.jar")
    if not os.path.isfile(os.path.join(gen_dir, "reports", "registries.json")):
        if args.no_datagen:
            sys.exit("no data generator output in %s; run tools/vanilla/datagen.sh %s" % (gen_dir, args.version))
        run_jvm_tool(args, ["tools/vanilla/datagen.sh", args.version])
    version = load_version(jar)
    check(version["name"] == args.version, "jar version %s is not %s" % (version["name"], args.version))

    trace = None if args.no_commands_trace else (args.commands_trace or default_commands_trace(args.cache))
    registry_trace = None if args.no_registry_trace else (args.registry_trace or default_registry_trace(args.cache))
    extract_dir = args.extract or os.path.join(args.cache, "extract", args.version)
    extractor = os.path.join(REPO, "tools", "codegen", "extractor")
    entity_nbt = os.path.join(extractor, "entity_nbt.py")
    extractor_sources = [p for p in source_files(extractor) if p != entity_nbt]
    if not args.extract:
        # Worktrees on different branches share the cache: each extractor version gets its own folder.
        extract_dir = os.path.join(args.cache, "extract", args.version, "by-source",
                                   source_digest(extractor_sources)[:16])
        os.makedirs(extract_dir, exist_ok=True)
    ensure_tool_output(args, extract_dir, "extract", "blocks.json", extractor_sources,
                       ["tools/codegen/extractor/extract.sh", args.version, extract_dir])
    ensure_tool_output(args, extract_dir, "entity_nbt", "entity_nbt.json", [entity_nbt],
                       ["python3", "tools/codegen/extractor/entity_nbt.py", "--version", args.version,
                        "--extract-dir", extract_dir])
    try:
        m = build_model(gen_dir, version, trace, registry_trace)
        load_extract(m, extract_dir)
    except GenError as e:
        sys.exit("gen.py: " + str(e))
    src = "Minecraft %s data generator output" % args.version
    config, nbt_size = emit_config(m, src)
    files = {
        "package.blood": emit_package(),
        "version_data.blood": emit_version(m, src),
        "packet_data.blood": emit_packets(m, src),
        "registry_data.blood": emit_registries(m, src),
        "id_data.blood": emit_ids(m, src),
        "block_data.blood": emit_blocks(m, src),
        "config_data.blood": config,
        "command_data.blood": emit_commands(m, src),
        "dimension_data.blood": emit_dimensions(m, src),
        "recipe_data.blood": emit_recipes(m, src),
        "item_data.blood": emit_items(m, src),
        "lang_data.blood": emit_lang(load_lang(jar), src),
        "block_property_data.blood": emit_block_properties(m, src),
        "extracted_data.blood": emit_extracted_misc(m, src),
        "entity_data.blood": emit_entity_details(m, src),
        "sound_set_data.blood": emit_sound_sets(m, src),
        "data_pack_data.blood": emit_data_pack(gen_dir, src, m),
        "structure_template_data.blood": emit_structure_templates(jar, src),
    }
    for name in sorted(os.listdir(TEMPLATES)):
        if name.endswith(".blood"):
            with open(os.path.join(TEMPLATES, name), encoding="utf-8") as f:
                files[name] = f.read()
    add_generated_files(files, HOTSPOT_MATH, args.cache)
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + files[name].encode() + b"\0")
    files["README.md"] = (
        "# vanilla\n\n"
        "Vanilla Minecraft data tables for Coagulate, generated by `tools/codegen/gen.py`.\n"
        "Do not edit and do not commit. This folder contains Mojang-derived data.\n"
        "Make it again with `python3 tools/codegen/gen.py`.\n\n"
        "The public API, the data sources, the decisions and the known gaps are in `tools/codegen/README.md`.\n\n"
        "- Version: %s (protocol %d, data version %d)\n- Command child order: %s\n"
        "- NBT compound key order: %s (%d of 601 entries equal to the capture)\n- Content SHA-256: %s\n"
        % (version["name"], version["protocol_version"], version["world_version"], m.commands_order_source,
           m.registry_order_source, m.registry_nbt_matches, digest.hexdigest()))
    write_tree(args.out, files)
    write_harness_json(m, extract_dir, gen_dir)
    if not args.extract:
        publish_extract(extract_dir, os.path.join(args.cache, "extract", args.version))
    print("vanilla: %d packets, %d registries (%d synced), %d entries, %d blocks, %d states, "
          "%d tag registries, %d tags, %d command nodes, %d NBT bytes; %.2fs"
          % (sum(len(g) for _, _, g in m.packets), len(m.registries), len(m.synced),
             sum(len(r["entries"]) for r in m.registries), len(m.blocks), m.state_count,
             len(m.tag_registries), sum(len(t) for _, t in m.tag_registries), len(m.nodes),
             nbt_size, time.monotonic() - t0))
    print("sha256 %s -> %s" % (digest.hexdigest(), os.path.relpath(args.out, os.getcwd())))


if __name__ == "__main__":
    main()
