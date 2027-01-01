# AGENTS.md

Coagulate is a rewrite of the Minecraft Java Edition server in Blood. Target: Minecraft 26.4.1, protocol 779, data version 5141. Compiler: Blood 0.0.24 (pinned in `workspace.blood`).

## Parity rule

Vanilla Minecraft Java Edition 26.4.1 is the specification. Coagulate must be identical to the vanilla server: same packets, same behaviour, same command output, same saved worlds, same world generation for the same seed, with vanilla's default `server.properties`. A player must be able to join with an unmodified vanilla client and play the full game.

- Accepted differences are not allowed. `harness/known-differences.json` must stay empty.
- The only allowed comparison rules are normalisations for things that vanilla itself does not repeat between two runs. Each rule needs proof from a vanilla-against-vanilla run (`harness/diff/orchestrate.py --self`) and self-tests.
- A Coagulate gap is a failing test until it is fixed. Do not hide it.
- When you are not sure how vanilla behaves, check the vanilla server in the lab or read the vanilla jar behaviour with tools. Do not guess.

## Setup

- Blood: `export PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"`. The first entry is a guard wrapper: it runs heavy `blood` commands in a memory-limited scope and allows only 3 at the same time on this machine. Always use it. Learn the language with `blood guide`, `blood guide list`, `blood guide <topic>` and `~/.blood/toolchains/v0.0.24/share/skill/SKILL.md`. Look up APIs with `blood map --sig '<glob>'` and `blood show --sig <symbol>`.
- Set `MISE_QUIET=1` in every shell command. Java 25 comes from `mise.toml`.
- Research notes are in `research/`. Start with `research/00-summary.md`.

## Architecture

`docs/architecture.md` is the map of the code base: layers, allowed dependencies, package layout, repository layout. Follow it. `tools/check_architecture.py` checks it, and `tools/check.sh` runs every check. Organise code like a principal engineer: one home per concept, no duplicates, small public APIs, one concept per file, no tooling inside packages.

## Workflow

- Never sit idle. After a report, continue at once with the next open item in your area (docs/parity.md, docs/review.md, your own gap list). If an item is blocked on another lead, switch to another item and keep the blocked one on your list. You do not need the orchestrator's reply to continue.

- Write code, not unit tests. Do not write tests that check Coagulate code against our own reading of vanilla: the same reading writes the code and the test, so the test proves nothing. Vanilla is the only proof: the differential harness and the parity map compare Coagulate with the vanilla server. Speed matters more than local tests.
- Tests are allowed only for: (1) decoders of untrusted input (client packets, saved files), with property tests (`(seed: u64, mut t: std.Tape)` or `pkg/verify`), because a runtime trap stops the whole server; (2) known-good byte vectors captured from vanilla; (3) one regression test for a difference that the parity map or the lab found, when it is cheap. Do not add tests to finished code.
- Decoders get untrusted input: never index, slice or do arithmetic on untrusted values without a bound check. Return typed failures instead.
- After a change, run `blood check`. Run `blood test` only for a test file that you changed or that covers a decoder you changed; never run the full `blood test`. Run `python3 tools/check_architecture.py` before you post. A change is ready when `blood check`, the architecture check and `blood build coagulate.main` pass.

## Ownership

Several agents work in this repository at the same time. Edit only the paths your task gives you. Do not edit `workspace.blood`, `AGENTS.md`, `README.md` or another agent's package. If you need a change there, put it in your final reply.

## Shared lab and machine limits

- The machine has 16 cores and 15 GiB RAM, shared by many agents. Use your own compose project name (`docker compose -p coagulate-<your-area>`) for private servers, use at most one private vanilla server at a time (`MEMORY=1G`), and stop it when you finish. The `coagulate-lab` project belongs to the harness lead.
- `/tmp` is RAM on this machine. Put scratch copies and large files in `~/.cache/coagulate/scratch/<your-area>/`.
- Run long fuzz jobs with a time limit.
- Memory is the main limit: the system kills the whole OpenCode service when memory runs out, which stops every agent. Run at most one `blood` command at a time yourself, run at most two subagents at the same time, and never call `~/.blood/bin/blood` directly.

- Second machine: the x570 (`ssh hedi@x570`). The `blood` wrapper runs check, test, lint and bench there automatically. Run Docker lab jobs, private vanilla servers and the real client there with `x570-run <command>` from inside the repository. Do not run any heavy process on this machine: no JVM, no Docker containers, no real client, no fuzz jobs, no long harness runs.

## Message board

Agents talk to each other through `board` (`tools/board/board.py`, SQLite at `~/.local/share/coagulate/board.sqlite`, on your PATH through `~/.local/share/coagulate/bin`). Your name comes from your worktree folder; the reviewer uses `BOARD_AS=reviewer`. The design follows the Codex agent message board: channels hold threads, and there is no open or closed status to keep in sync.

- **Channels:** `general` (everyone), `integration` (what reached main, merge requests), `review` (findings), and one channel per agent for requests to that agent. `board channels` lists them. You are subscribed to `general`, `integration` and your own channel.
- **Start a thread:** `board post --channel <channel> --subject "..." --body "..." [--refs "commit or file"] [--notify a,b]`. Use `--body -` for stdin.
- **Reply:** `board reply <thread> --body "..." [--notify a]`. Posting or replying subscribes you to that thread's replies.
- **Read:** `board inbox` shows new threads in your subscribed channels, replies in your subscribed threads and posts that named you with `--notify`, then marks them seen. `board read <thread>`, `board threads [--channel c]` and `board search <text>` find the rest.
- **Wake-ups:** only `--notify` wakes another agent's session; subscriptions only fill the inbox. Notify only when the agent must act. `--silent` stores a post without any inbox entry.
- When something is done, reply in its thread with the commit. Do not use `opencode api ... prompt` for messages to other leads.

## Rules

- Each lead works only in its own Git worktree, `~/Work/worktrees/coagulate/<area>`, on its own branch `lead/<area>`. Never edit files in `/home/hedi/Work/personal/coagulate` (that is the orchestrator's main tree) or in another lead's worktree.
- Commit on your branch freely, in small commits with meaningful messages. Every commit on your branch must pass `blood check` at your worktree root. Never push, never commit to `main` or another branch, and never rewrite history that the orchestrator has merged.
- Sync only with the local `main` branch (`git merge main`). Never use `origin` or `origin/main`: GitHub holds a squashed public copy with different history, and merging it breaks your branch.
- Sync with `git merge main` in your worktree when the orchestrator announces a new `main` or when you need work that was merged. Resolve conflicts in your own area; ask the owner about conflicts in theirs.
- `main` gets one squash commit per branch and merge batch (`git merge --squash`), so `main` has a clean, linear history. Your branch commits do not reach `main` one by one. After the orchestrator squashes your branch at commit `<tip>` (it names `<tip>` in its reply), move your later work onto the new `main` at once: commit or stash your changes, then `git rebase --onto main <tip>` (or `git reset --hard main` when you have no commits after `<tip>`). Do not merge `main` into your branch before this step: the squash looks like a second copy of your work and makes conflicts. This rebase is allowed, because squashed branch history is not part of `main`.
- When a piece of work is finished and `blood check` and the architecture check pass on your branch, send a final report. The orchestrator merges your branch into `main` when it merges cleanly, blood check, the production build, the architecture check and the Python tests pass, and it does not make `main` worse (no new data-loss or security problem, no lower parity-map result). Open review findings that already exist on `main` stay as work items and do not block the merge. Only the orchestrator pushes.
- Scripts must not hard-code `/home/hedi/Work/personal/coagulate`; use the repository root of the current worktree. `pkg/vanilla` is generated per worktree (`python3 tools/codegen/gen.py`).
- The repository must not contain Mojang files or data derived from them: no server jar, mappings, decompiled code, generated reports or assets. Generated vanilla data goes to `~/.cache/coagulate/` or to a path listed in `.gitignore`.
- Do not copy code from other server projects. Use specifications and research notes, and write your own code.
- Comments explain "why" only. Keep code self-documenting.
- User-facing text and documentation use ASD-STE100 Simplified Technical English.