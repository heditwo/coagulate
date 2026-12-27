# tools/vanilla

Scripts that get the vanilla Minecraft server and its data. The output is Mojang-derived: it stays in `~/.cache/coagulate/` and must not go into Git.

| Script | Use |
|---|---|
| `fetch-jar.py [version]` | Downloads the official server jar into `~/.cache/coagulate/jars/<version>/server.jar` and verifies it against the lock file `versions/<version>.json`. If the jar is in the cache and correct, it does not download it again. |
| `datagen.sh [version]` | Runs the vanilla data generator (`--reports --server`) into `~/.cache/coagulate/datagen/<version>/generated/`. The bundler also extracts the server jar and its libraries into `~/.cache/coagulate/datagen/<version>/`, which the extractor and the oracles use. It calls `fetch-jar.py` first. |

The default version is `26.4.1`. `datagen.sh` starts a JVM with Java 25 from `mise.toml`: on the Coagulate machines, run it on the x570 (`x570-run tools/vanilla/datagen.sh`). It deletes and makes again the `datagen/<version>/` folder, which other tools read, so do not run it while they run.
