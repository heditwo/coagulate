# Vanilla client smoke test

An unmodified vanilla Minecraft Java Edition 26.4.1 client runs headless in the isolated lab. It joins `java-ref` and `coagulate`, does a scripted session with real X11 input, and the harness checks the result through RCON, the client log and screenshots. The client is not changed: no mods, no agents, no patched classes.

## Contents

| Path | Content |
|---|---|
| `fetch.py` | Downloads the client jar, the Linux x86_64 libraries, the asset index and all assets to `~/.cache/coagulate/client/26.4.1/`. Checks each SHA-1. Run on the host, before the lab starts. |
| `26.4.1.lock.json` | URLs and SHA-1 values of the version JSON, the client jar and the asset index. All other hashes come from the version JSON. |
| `launch.py` | Builds the java command line from the version JSON (classpath, main class, JVM and game arguments, `--quickPlayMultiplayer`) and starts the client. It never downloads. |
| `session.py` | Container entry point: Xvfb, client, join check, RCON set-up, screenshots, input, `report.json`. |
| `compare.py` | Pixel comparison of two screenshots: sky and clouds are masked; per-pixel and per-tile (16x16) limits, so a small colour change over a large area (for example a grass tint) fails. `test_compare.py` tests it without Pillow. |
| `options.txt` | Client options for a fast, repeatable run. |
| `Dockerfile` | Runtime image: Temurin 25 JRE (Ubuntu 24.04, pinned by digest), Xvfb, Mesa llvmpipe, xdotool, ImageMagick, Python 3 with Pillow. |
| `run.sh` | Fetch, build, private lab project, session per server, comparison, JSON report, clean-up. |

## Commands

```sh
harness/vanilla_client/run.sh                                # both servers, lab profile "default" (online mode, mock services)
LAB_PROFILE=default-offline harness/vanilla_client/run.sh    # offline mode
CLIENT_SERVERS=java-ref harness/vanilla_client/run.sh        # one server
python3 -m harness.vanilla_client.fetch                     # download only
```

The run uses the compose project `coagulate-client` (never `coagulate-lab`). It starts one server at a time, then removes the project (`down -v`). `KEEP_LAB=1` keeps it.

Vanilla against vanilla: `CLIENT_SELF=1 harness/vanilla_client/run.sh` runs `java-ref` twice, each with a new world, and compares the fixed views of the two runs. It must pass; it proves that the compared screenshots repeat in vanilla.

Output: `~/.cache/coagulate/scratch/harness/client-runs/<UTC time>/` (`latest` is a link), outside the folders that `x570-run` syncs (a sync during a run can replace files that are still being written). After a run has ended and its vanilla lane passed (`java-ref/report.json` has `ok: true`), the harness lead copies the whole run folder to `~/.cache/coagulate/client-runs/<UTC time>/` on the main machine (`scp -r x570:.cache/coagulate/scratch/harness/client-runs/<run> ~/.cache/coagulate/client-runs/`). That folder is the input of the `pkg/protocol` golden scan, which reads only runs whose vanilla lane passed and whose traces end with their end record. Per server: `report.json`, `client.log` (client standard output), `game/` (game folder with `logs/latest.log` and `options.txt`), `screenshots/`, `server.log`, `traces/*.jsonl` and `proxy.log`. At the top: `report.json` (summary), `compare-fixed-*.json` and `diff-fixed-*.png` (red tiles are different, dark pixels are masked). These files contain data from Mojang programs: they stay in the cache.

The client connects through the recording proxy (`harness/joinkit/proxy.py`, service `proxy-<server>`), which also ends the encryption in online mode. So `traces/` holds every packet in both directions, in the format of the differential traces, including the serverbound packets that only a real client sends. `CLIENT_TRACE=0` connects the client directly. A lane without a trace fails the run.

## Walk session

```sh
x570-run env CLIENT_SESSION=walk harness/vanilla_client/run.sh
x570-run env CLIENT_SESSION=walk CLIENT_SELF=1 harness/vanilla_client/run.sh
```

The default session is `smoke`. The `walk` session uses the same join and fixed start views. It then builds a lane at x 8 with the floor at y 238. The player walks south over stairs and a slab, jumps over a closed fence gate, opens a door and crosses snow, farmland and soul sand. The player climbs a ladder, walks down to an oak boat, rides for 2 seconds on stone and dismounts.

The slab gives the player enough height to jump over the gate. The lane is one block wide until the boat, where it is three blocks wide to fit the hull. Temporary barriers keep the stops at fixed positions. The client uses the same keys and waits in each lane, even if a position check fails.

The run report gives the steps and the RCON positions for each lane. The `movement` values count server warnings and all player position packets after the join teleport. This includes the camera and course teleports. Only the fixed start views are compared. The walk does not reset the camera between steps.

## Smoke session steps

| Step | Input | Check |
|---|---|---|
| `register_player` | Online mode only: `POST /mock/players` | Status 204 |
| `allow_player` | RCON `whitelist add` (vanilla's default is `white-list=true`) | Vanilla's success text |
| `join` | Client starts with `--quickPlayMultiplayer server:25565` | RCON `list` shows the player within 60 s |
| `window` | | `xwininfo` finds the client window; it gets the input focus |
| `fix_world` | RCON: force-load, a two-layer platform at y 238 to 239 around (0, 0), game rules, time 6000, clear weather, teleport to (0.5, 240, 0.5) with yaw 0 and pitch 30 | Outputs are in the report |
| `view`, `view_no_hud` | F1 for the second screenshot | Screenshots for people |
| fixed views | `tp` to (0.5, 240, 0.5), yaw 0, pitch 30, wait 3 s, screenshot with and without the HUD | `fixed-<step>.png` and `fixed-<step>-no-hud.png` after the start and after each step. Only these are compared between the servers; a difference fails the run. |
| `walk_forward` | `W` for 1 s | Position moved more than 1 block (`data get entity`) |
| `look_around` | Relative mouse motion | Yaw and pitch changed |
| `inventory` | `E`, then `Escape` | Screenshot |
| `chat` | `T`, text, `Return` | The client log shows `[CHAT] <name> text` |
| `break_block` | Hold the left button for 1.3 s at pitch 60 | `execute if block 0 239 1 minecraft:air` |
| `place_block` | Right button | `execute if block 0 239 1 minecraft:dirt` |
| `final` | | Client is alive, player is in `list` |

The platform makes the scene the same for each world type. The terrain around it comes from world generation, so the comparison also sees biome colours and terrain.

## Decisions

- **Own launcher, not HeadlessMC.** The launcher is 200 lines of Python and needs no network. HeadlessMC is not necessary for an unmodified client.
- **Java.** The image uses the Temurin 25 JRE base image (pinned digest). The version JSON asks for Java 25.
- **OpenGL through EGL.** 26.4.1 uses SDL3 and tries Vulkan first, then OpenGL. There is no Vulkan driver in the image. SDL's GLX path does not find a matching visual on Xvfb, so `SDL_VIDEO_FORCE_EGL=1` is set: EGL with Mesa llvmpipe works. `options.txt` sets `preferredGraphicsBackend:"opengl"`.
- **Options.** `graphicsPreset:"custom"` is necessary: a named preset overwrites render distance, clouds and other values. `onboardAccessibility:false` skips the first-start accessibility screen. Sound is off (there is no audio device), clouds are off, render distance 2, 30 FPS, GUI scale 2, no chunk fade-in.
- **Logging.** The launcher does not use Mojang's launcher log configuration (it writes XML to standard output only). It starts the client in the game folder, because the client writes `logs/` relative to the working folder.
- **Assets.** The client folder is read-only. The client stores downloaded skins in `<assets>/skins`, so `launch.py` makes a writable assets folder with links to the read-only indexes and objects.
- **Input.** xdotool sends XTEST events into the focused window. The client drops the first relative mouse motion after it captures the mouse, so the session sends several small motions.
- **Player name.** `smoke`, in lower case. In offline mode, vanilla `whitelist add` makes the offline UUID from the lower-case name, so a mixed-case name is refused.
- **Online mode.** authlib 13 reads one discovery document from `-Dminecraft.api.discovery.host=<URL>` and ignores the old `minecraft.api.*.host` properties. With an `online-mode=true` profile, `run.sh` gives `--discovery-url http://mocksession:8080/minecraft/client`, and the access token is the player name. Do not use `--offlineDeveloperMode`. Extra JVM arguments: `CLIENT_JVM_ARGS`.
- **No internet.** The client tries to reach Mojang services, Realms and signaling. These calls fail and the client continues. The report counts these lines as `offline_noise_lines`.
- **Limits.** One client at a time, `-Xmx1G`, `ActiveProcessorCount=4`, `LP_NUM_THREADS=4`, container `mem_limit: 2g` and `cpus: 4`.

## Known limits

- A refused login shows only on the screen: the client does not log the reason. The `join` step fails after 60 s and keeps `screenshots/join-timeout.png`.
- The walk distance depends on timing, so the report checks only that the player moved.
- The "Chat messages can't be verified" toast shows on offline servers. It is in the comparison screenshots of both servers.