# Coagulate

Coagulate is a rewrite of the Minecraft Java Edition server in [Blood](https://github.com/anomalyco/blood), the programming language from AnomalyCo.

Target: Minecraft Java Edition 26.4.1, protocol 779. Compiler: Blood 0.0.24 (pinned in `workspace.blood`).

NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.

## Requirements

- Blood 0.0.24 in `~/.blood/bin` (add it to `PATH`)
- Java 25 (`mise install` reads `mise.toml`)
- Docker with Compose
- Python 3

## Layout

| Path | Content |
|---|---|
| `server/` | The Blood server (package `coagulate`) |
| `pkg/protocol` | Wire codec: VarInt, framing, compression, handshake and status packets |
| `pkg/nbt` | NBT and SNBT |
| `pkg/vanilla` | Generated vanilla tables (not in Git; run `tools/codegen/gen.py`) |
| `versions/` | Lock files with the official URLs and hashes for each Minecraft version |
| `tools/vanilla/fetch-jar.py` | Downloads and verifies the official server jar into `~/.cache/coagulate/jars/` |
| `tools/vanilla/datagen.sh` | Runs the vanilla data generator into `~/.cache/coagulate/datagen/` |
| `harness/` | Isolated Docker lab with the Java reference server, the Coagulate server and black-box probes |
| `harness/coagulate/` | Dockerfile and entrypoint for the Coagulate container |
| `harness/scenarios/` | Differential scenarios run against both servers |
| `harness/diff/` | Packet, RCON and saved-world comparison with normalisation rules |
| `harness/known-differences.json` | Reviewed list of accepted differences. An unknown difference fails the run |
| `pkg/anvil` | Region files, chunk NBT and `level.dat` |
| `pkg/crypto` | AES-128-CFB8, X25519, HKDF and the 26.4 login key schedule |
| `docs/architecture.md` | Layers, dependency rules, package and repository layout |
| `docs/parity.md` | Parity tracker |
| `research/` | Research notes. Start with `research/00-summary.md` |

## Commands

```sh
tools/check.sh                   # every check: architecture, Blood check/test/lint, Python tests
blood check && blood test        # check and test the Blood code
blood run coagulate.main           # run the server
blood run coagulate.main -- status-ping   # ping a running server
harness/run.sh                   # build Coagulate, probe both servers, join tests, differential scenarios (about 20 min; SKIP_DIFF=1 skips scenarios)
tools/vanilla/datagen.sh                 # generate vanilla reports (blocks, registries, packets, commands)
python3 tools/codegen/gen.py     # generate pkg/vanilla from the reports (run this after a fresh clone)
```

## Rules for vanilla files

The repository must not contain Mojang files or data derived from them: no server jar, no mappings, no decompiled code, no generated reports, no assets. Tools put these files in `~/.cache/coagulate/`, outside the repository.
## License

Coagulate is licensed under the GNU General Public License, version 2 only (GPL-2.0-only). See `LICENSE`.

Some code is derived from OpenJDK HotSpot (GPL-2.0-only) so that Java's `Math` functions give bit-exact results. Those files keep the upstream copyright and licence notices and name the OpenJDK revision they come from.
