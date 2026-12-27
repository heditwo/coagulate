# 03 — Blood toolchain on Linux (Arch host): install, build, editor, and testing

> Research date: 2026-12-26. Sources: official repository at `anomalyco/blood`, default branch `dev`, docs and
> SKILL.md at HEAD, AUR metadata, and one third-party article. Blood is pre-alpha and the repository changes
> daily; treat every version, flag, and path in this report as a snapshot. Items marked **Unverified** were not
> confirmed from primary sources.

## Summary

- Blood ships as one self-contained CLI, `blood`. It is the compiler, build system, test runner, benchmark
> runner, profiler, package manager, toolchain manager, and language server. No external build file
> (Make, Cargo, BOM) is needed.
- The official Linux install is `tools/install/install.sh`, which installs `blood` and its sealed `std-store`
> into `~/.blood`. The Linux host requirements are glibc 2.27+, Clang 16+, and an x86-64-v3 CPU (Intel
> Haswell or AMD Zen) on x86-64. Arch x86-64 has no official-repository package. AUR has community
> packages: `blood-lang` (builds from source), `blood-lang-bin` (stale), and `blood-lang-git`.
- A project is defined by `package.blood`; a workspace is defined by `workspace.blood`; `package.lock`
> pins dependencies. Packages are fetched from Git tags, not from a central registry. The compiler
> version is pinned with `toolchain: "X.Y.Z"` in the root manifest.
- Editor support: `blood lsp` over stdio (diagnostics, hover, go to definition, symbols, folding; no
> completion, rename, references, or formatting). Neovim 0.11+ has a complete setup guide. Zed uses a dev
> extension. VS Code, Cursor, and VSCodium get a TextMate grammar and CodeLLDB debugging, but no LSP.
> Sublime Text gets highlighting only.
- Testing is built into the language and the CLI:
  - Unit tests: `test "name" { ... }` with `assert`, `@tag`, `@skip`, `@timeout`, `@target`, and
    `blood test` filters. The runner caches verdicts and skips tests whose inputs cannot have changed.
  - Service substitution: `provide { ... } { ... }` replaces the file system, clock, environment, stdio,
    randomness, and task scheduler with test layers (`std.sys.MemFs`, `Clock.Fixed`, `Clock.Test`,
    `Stdio.Capture`, `std.tasks.Tasks.Deterministic`, and others).
  - Property-based testing: a test with `(seed: u64)` runs seeds 0..7; a test with
    `(seed: u64, mut t: std.Tape)` draws inputs from a tape, runs in the VM, shrinks a failed assertion, and
    prints a `bt1_` replay token. `--fuzz N|Ns` searches for a failing input.
  - Differential testing and shrinking wrappers live in `pkg/verify` (`verify.property`, `verify.check`,
    `verify.compare`).
  - Model checking lives in `pkg/verify`: `verify.Model`, `verify.Temporal`, `Spec.explore`,
    `Spec.liveness`, `Spec.conform`, `Spec.refine`, `Spec.linearizable`, `Spec.campaign`, `Spec.sweep`,
    `Spec.walk`, `verify.breaks` mutation gates, and `ReachTracker`. Verdicts are typed
    (`Proved`, `Bounded`, `Sampled`, `Violated`, `Unknown`).
  - Benchmarks: `blood bench` runs every `pub fn bench_*(mut b: std.perf.Bencher) -> u64`.
    `blood profile` compares runs and exits 2 on an instruction, allocation, or copy regression.
    `@budget(max_steps:, max_heap_allocs:, max_buffer_copies:)` enforces resource budgets.
- CI guidance exists: `.github/actions/setup-blood` installs the pinned toolchain and caches the toolchain
  and package cache. CI must install the pinned version first or set `BLOOD_TOOLCHAIN_AUTO=1`; otherwise
  toolchain downloads refuse to run without a terminal.

## Key findings

### 1. Installing the compiler on Arch Linux

| Method | Command / source | Status |
| --- | --- | --- |
| Official installer (recommended) | `curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh`, then `export PATH="$HOME/.blood/bin:$PATH"` | Documented in README and SKILL.md. Verifies SHA-256 against `SHA256SUMS.txt`, rejects unsafe archive entries, stages atomically, then smoke-runs `blood --version`. |
| Official manual tarball | Download `blood-<ver>-linux-x86_64.tar.gz` and `SHA256SUMS.txt` from `https://github.com/anomalyco/blood/releases/download/v<ver>/`, verify, extract to `~/.local/blood` | Documented in SKILL.md. Keeps `blood` and `std-store` together. |
| AUR `blood-lang` | `https://aur.archlinux.org/packages/blood-lang` (version 0.0.23-1 at research time) | Unofficial community package. Builds the stage-1 compiler from source with a pinned seed, adds `blood-dev`, `std-store`, and `share` under `/usr/lib/blood`. Depends on `clang`, `glibc`; optional `git`, `lld`, `perf`, `samply`. |
| AUR `blood-lang-bin` | Version 0.0.19-1 at research time | Unofficial. It was older than the source package at research time. |
| AUR `blood-lang-git` | Version 0.0.21.r202.g339a341-1 at research time | Unofficial VCS package. |
| AUR `blood-tools-bin` | Version 0.2.1-1 | Installs PATH shims for Blood CLI drop-in tools (`bgrep`, `bfd`, etc.), not the compiler. |
| Arch official repositories | `archlinux.org/packages/search/json/?q=blood` returned zero results | No official Arch package at research time. |

Warnings:

- AUR `blood-bin` is an unrelated shell project (`navid-m/blood`). It conflicts with the Blood language
  packages. Do not install it by mistake.
- The `blood-lang` source package compiles the compiler and `bdev` tool. Upstream CI uses 16 vCPU / 64 GB
  runners for stage-1 builds and reports a build peak near 10 GB. On a small machine, prefer the prebuilt
  installer.
- The AUR packages are community maintained. For reproducibility, prefer the official installer with a
  pinned SHA-256.

Host requirements (Linux x86-64):

| Requirement | Detail | Source |
| --- | --- | --- |
| C library | glibc 2.27 or newer | README |
| C compiler | Clang 16+ (`$BLOOD_CC` overrides the compiler); `pkg/ui` native apps need Clang 19+ | README, SKILL.md |
| CPU | x86-64-v3 default: Intel Haswell or AMD Zen or newer (AVX2). Set `BLOOD_CPU=generic` for older CPUs or portable binaries. | README, SKILL.md, perf.md |
| Linux arm64 | glibc 2.27+, AWS Graviton2 or Raspberry Pi 5 or newer | README |
| Optional tools | `git` for Git package dependencies; `lld` (`ld.lld`) for `--lto thin` and LTO; `wasm-ld` for WebAssembly; `perf` or `samply` for profiling | packages guide, perf guide, AUR optdepends |
| Native UI (`pkg/ui`) | Vulkan driver, `wgpu-native` v29 in `/usr/local`, development packages for Wayland, XCB, xkbcommon, FreeType, HarfBuzz, Fontconfig | README (**Unverified** on exact Arch package names) |
| Disk cache | `~/.cache/blood` (`$XDG_CACHE_HOME/blood`), auto-pruned at 85% when over 10 GiB | compiler-workflow |

Arch notes:

- Arch's `clang` package satisfies "Clang 16+". Install `clang`, `lld`, and `git` with pacman.
- Arch's `x86_64` baseline is x86-64-v1. The prebuilt compiler requires x86-64-v3 hardware. If the host has
  an older CPU, use `BLOOD_CPU=generic` and check releases for a baseline archive.
- `blood` is a single binary plus a companion `std-store` directory. Keep them together. If you copy or
  cache the compiler, copy the whole toolchain directory.

#### Toolchain selection and updates

```sh
blood update --check        # 0 current, 1 update available, 2 error
blood update                # install latest stable under ~/.blood/toolchains and set default
blood toolchain use X.Y.Z   # write toolchain pin into workspace.blood or package.blood
blood toolchain install X.Y.Z
blood toolchain default X.Y.Z
blood toolchain list        # * marks the active version
```

- `blood` checks the current directory and parents for `toolchain: "X.Y.Z"` before loading code.
- If the pinned version is missing, `blood` asks before it downloads. Without a terminal, in CI, or under
  agents it fails. Set `BLOOD_TOOLCHAIN_AUTO=1` to skip the question, or pre-install the version.
- `BLOOD_TOOLCHAIN=X.Y.Z` overrides the pin. `BLOOD_TOOLCHAIN=local` ignores it. `BLOOD_OFFLINE=1`,
  `--offline`, and `--frozen` refuse downloads.
- Blood runs no telemetry and never checks for updates by itself.

```mermaid
flowchart TD
    A[Arch Linux host] --> B{Install method}
    B -->|Official| C["install.sh -> ~/.blood"]
    B -->|Manual verified tarball| D["archive -> ~/.local/blood"]
    B -->|Unofficial AUR| E["blood-lang / blood-lang-git / blood-lang-bin"]
    C --> F["blood + std-store + ~/.blood/bin in PATH"]
    D --> F
    E --> F
    F --> G{Manifest has toolchain: pin?}
    G -->|No| J[Use default compiler]
    G -->|Yes, installed| H[Use pinned compiler]
    G -->|Yes, missing| I["Download: blood toolchain install; needs terminal or BLOOD_TOOLCHAIN_AUTO=1"]
    I --> H
```

Useful environment variables (from packages, perf, and testing guides):

| Variable | Effect |
| --- | --- |
| `BLOOD_CC` | C compiler used to link and build C parts; defaults to Clang discovery |
| `BLOOD_CPU` | `native`, `generic`, or a Clang CPU name. Default is `x86-64-v3` on x86-64. |
| `BLOOD_TOOLCHAIN` | Override the manifest toolchain pin; `local` ignores the pin |
| `BLOOD_TOOLCHAIN_AUTO=1` | Allow missing-version downloads without a prompt (CI and agents) |
| `BLOOD_OFFLINE=1` | Refuse network access for toolchain and packages |
| `BLOOD_CACHE_DIR` | Relocate the store and object cache (absolute path outside the checkout) |
| `BLOOD_STD_STORE` | Path to a precompiled standard library store, or `0`/`off`/`none` to disable |
| `BLOOD_PKG_CACHE` | Package cache; documented default `~/.cache/blood/v1/pkgs` |
| `BLOOD_THREADS` | `PoolTasks` worker width (1..=4096) |
| `BLOOD_JOBS` | Compiler worker count |
| `BLOOD_OBJ_CACHE=0` | Disable the object cache |
| `BLOOD_NO_VERDICT_CACHE=1` | Force test re-execution instead of using cached verdicts (from verify README) |
| `BLOOD_TEST_ALL_REACHING=1` | Equivalent of `--all-reaching` for wide test selections |

### 2. Build system and project layout

The `blood` CLI is the build system. Manifests are Blood-like configuration files.

Minimal binary package (generated by `blood new`):

```blood
Package {
    name: "app"
    version: "0.1.0"
    entry: "app.main"
}
```

Workspace:

```blood
Workspace {
    members: ["app", "pkg/*"]
}
```

`blood new PATH` generates:

| File | Content |
| --- | --- |
| `package.blood` | `Package { name, version, entry }` for a binary; `--lib` omits `entry` |
| `main.blood` or `lib.blood` | `namespace <pkg>`, a `pub fn greet()`, and one inline `test "greets" { assert ... }` |
| `.gitignore` | `.blood/` (legacy store folder), object files, and the default executable name |
| `.gitattributes` | `* text=auto eol=lf` |
| `AGENTS.md` | Three-line workflow pointer for coding agents |
| `workspace.blood` | Only with `--workspace`; starts with `members: []` |

Package manifest fields (from the packages guide):

- `deps` and `test_deps`: lists of `Dep { name, source, caps }`.
  - `source: .Blood` fetches the package from `anomalyco/blood` at the compiler's `vX.Y.Z` tag.
  - `source: .Path { path: "../shared" }` or a member name resolves a workspace folder.
  - `source: .Git { url, tag | branch | rev, path? }` fetches an external repository.
  - `package.lock` pins contents.
- `caps`: limits host access for the package (`.Fs .Net .Process .Env .Stdio .Tty .Clock .Random .Db
  .Scheduler`); `[]` grants none. `test_caps` allows extra access for tests. A package without `caps`
  may use all capabilities.
- `grants`: grants capabilities to transitive dependencies through a `via` chain. They belong in
  `workspace.blood` or a standalone `package.blood`.
- `batches`: defines which files load together. Test files without `batches` go in their own batch that
  normal builds skip.
- `toolchain`: pins the compiler version (no leading `v`). Put it in the root `workspace.blood` or
  `package.blood`.
- `version`, `trust`, `src`, `windows`.

Example manifest with the verification library as a test dependency:

```blood
Package {
    name: "coagulate"
    entry: "coagulate.main"
    deps: [
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
    test_deps: [
        Dep { name: "verify", source: .Blood }
    ]
}
```

Add packages with the CLI, then lock them:

```sh
blood pkg add verify --test
blood pkg add ../local-lib
blood pkg add github:owner/repo@v1.0.0
blood pkg lock
blood pkg update
blood pkg why NAME
```

Publishing is Git-only: push a repository and tag it (`git tag v0.1.0`). There is no central registry.

Folder and naming rules (style guide):

- `Package { name: "ui.desktop" }` in `pkg/ui/desktop` matches `namespace ui.desktop` and the folder.
- Internal subfolders keep the parent namespace and need no manifest. A child `package.blood` marks only
  capability, FFI, or optional-dependency boundaries.
- Fold three or more `x_*` files into an `x/` folder.
- Test files use `*_tests.blood`. `*_spec.blood`, `tests.blood`, and inline `test` also work.
- Stutter is avoided in names; `Error`/`Owner.Error`/`FooError` conventions apply.

```mermaid
flowchart TD
    W["workspace.blood (members, toolchain pin, grants)"] --> P1["package.blood (name, entry, deps, caps)"]
    W --> P2["member package"]
    P1 --> S["main.blood / lib.blood (source, namespace)"]
    P1 --> T["sibling *_tests.blood (tests, provide, ?)"]
    P1 --> L["package.lock (pinned deps)"]
    P1 --> C["optional blood-lint.json"]
    L --> D["~/.cache/blood/v1/pkgs (Git tag checkouts)"]
```

Main CLI commands (from SKILL.md, guide cards, and `new.blood`):

| Goal | Command |
| --- | --- |
| Learn and inspect offline | `blood guide [topic|list]`, `blood map [--sig|--docs|--callers|--expanded]`, `blood show --sig SYM` |
| Create project | `blood new [PATH] [--name PKG] [--lib | --workspace]` |
| Check types and effects | `blood check [PATH|SYM...]` |
| Lint and autofix | `blood lint [--fix [--dry-run]] [--dead [--entry NAME]]`, config `blood-lint.json` |
| Run tests | `blood test [TARGET...] [-k TEXT] ...` |
| Build | `blood build [ENTRY] [-o OUT] [--dev|--release] [--emit exe|cdylib|staticlib|dylib|ir] [--target TRIPLE]` |
| Run program | `blood run [--dev|--release] [--symbols] [ENTRY|FILE.blood] [-- ARGS...]` |
| Benchmark and profile | `blood bench [-k SUBSTR] [--samples N] [--hw] [--save TAG] [--compare REF]`, `blood profile ENTRY ...` |
| Manage packages | `blood pkg add|remove|update|lock|fetch|why|info` |
| Manage toolchains | `blood toolchain install|list|default|use <ver>`, `blood update [--check]` |
| Migrate code | `blood rewrite --list`, `blood rewrite --to X.Y.Z [--apply]` |
| Language server | `blood lsp` (stdio) |
| Editor and CI helpers | `blood cache prune`, `blood --version`, `blood --help-all`, `blood VERB -h` |

Global flags include `--json`, `--format=tty|compact|json`, `--frozen` (locked/offline), `--offline`,
`--read-only-store`, `--all-errors`, `--color` / `--no-color`, and `--self-profile[-json|-trace]`.
`blood --help-all` is the authoritative flag list for the installed version.

### 3. Editor and LSP support

`blood lsp` is a language server over stdin and stdout. It publishes diagnostics as you type and answers
hover, go to definition, document symbols, workspace symbols, and folding ranges. Completion, rename, find
references, and formatting are not available yet. It is read-only.

| Editor | Setup | What you get |
| --- | --- | --- |
| Neovim 0.11+ | Copy or register `editors/nvim` (lazy.nvim spec `{"anomalyco/blood", rtp = "editors/nvim"}` or `dir = ...`); install parser from `anomalyco/tree-sitter-blood` with nvim-treesitter; add `vim.lsp.config("blood", { cmd = { "blood", "lsp" }, filetypes = { "blood" }, root_dir = ... })` and `vim.lsp.enable("blood")` | Highlighting, folds, indentation, `gc` comments, LSP diagnostics, hover, definition, symbols, folding. Root lookup checks `workspace.blood` before `package.blood` before `.git`. |
| Zed | Run `zed: install dev extension` and select `editors/zed/` in a checkout | Highlighting, bracket/quote auto-close, comment toggle, indentation, outline. Extension is a dev extension, not a published registry extension (**Unverified** whether a registry entry exists). |
| VS Code, Cursor, Windsurf, VSCodium | `cd editors/textmate && bunx @vscode/vsce package --no-dependencies && code --install-extension blood-0.1.0.vsix`, or symlink `editors/textmate` into `~/.vscode/extensions/blood` | TextMate highlighting, bracket/quote editing, comment toggle, brace indentation, breakpoints. No LSP yet. |
| VS Code debugging | Install CodeLLDB (`vadimcn.vscode-lldb`), add a task for `blood build --dev --symbols`, add an `lldb` launch configuration | Breakpoints, step in/over/out. Numbers, bools, arrays, structs visible; `str`, tuples, enums, `Vec` contents are limited. Keep `--dev`; release inlines small functions. |
| Sublime Text | Copy `editors/sublime/blood.tmLanguage` | Highlighting only. |
| Neovim 0.10 and older | Not supported for Tree-sitter (parser uses ABI 15) | Filetype and indentation only. |

Notes:

- The Tree-sitter parser is at `https://github.com/anomalyco/tree-sitter-blood` (pre-generated ABI 15
  `src/parser.c` plus `src/scanner.c`).
- The VS Code extension manifest has no LSP client. For diagnostics in VS Code, use a generic LSP client
  extension pointed at `blood lsp` (**not documented**; verify compatibility).
- The `blood` binary must be on `PATH` in the editor's environment. With toolchains, `~/.local/bin` or
  `~/.blood/bin` must be exported in the desktop session, not only in an interactive shell.
- There is no documented `blood fmt` command. Formatting is structural (`blood rewrite` passes) and lint
  fixes (`blood lint --fix`).

### 4. Testing in Blood

#### 4.1 Unit tests and assertions

```blood
test "greets" { assert greet("blood") == "hello, blood" }

test "round trip" (seed: u64) {
    provide { std.sys.MemFs } { assert round_trip()? == "hi" }
}
```

- `assert` uses the built-in check in tests, or `std.test.Asserts` through `needs` or lexical `provide`.
  Outside tests it traps. `==` can show both values on failure.
- The testing guide says tests in `*_tests.blood` allow `provide` and `?`. The README shows a `provide` test
  pasted into `main.blood`, and `blood new` writes a plain inline `test` in `main.blood`. See Open
  questions.
- Helpers: `std.test.assert_eq(label, got, want)`, `std.test.fail_msg(label)`, `std.test.fail_tagged`.
  `verify`'s assert module uses `std.test.fail_msg`.
- `dbg(expr)` returns the value and prints it to stderr except on Wasm or with `--release` (banned in
  external dependencies). Dependencies use `std.Log`.
- Entry points: pasting a test into `main.blood` and running `blood test` and `blood run` is the documented
  starter. `blood test` checks the selected tests and what they reach; it can skip an untested `main()`.

Test attributes:

| Attribute | Effect |
| --- | --- |
| `@tag("slow")` | Select or skip with `--tag` / `--skip-tag` |
| `@skip("why")` | Skip the test; the reason is required |
| `@timeout(ms: 500)` | Per-test timeout in milliseconds (**Unverified** that the key is always `ms:`; testing guide uses `@timeout(ms: 500)`) |
| `@target(os: "macos")` (or `linux`, `windows`, `wasm`) | Run only on the named OS or target |

Test selection rules:

- `blood test` with no target tests the package or workspace.
- `blood test FILE.blood` on a non-test file runs its sibling `*_tests.blood` files and 1-hop callers.
  `--all-reaching` widens the selection to the full reaching test set. The same widening applies to bare
  names. If a bare name picks more than 500 tests, or widening exceeds 500 tests, the runner needs
  `--all-reaching` or `BLOOD_TEST_ALL_REACHING=1`.
- `blood test --list <symbol>` lists tests that reach a definition. This is useful before a change.
- Tests in a package without `batches` go in a separate test batch that normal builds skip.

`blood test` flags (from the testing guide and SKILL.md):

| Flag | Effect |
| --- | --- |
| `TARGET...` | File, directory, symbol, or test name to select |
| `-k TEXT`, `--list` | Filter tests by name; list without running |
| `--tag A,B`, `--skip-tag A` | Select by tag; skip by tag; repeat `--tag` to combine |
| `--seeds START:COUNT`, `--seed S` | Sweep seeds. `--seeds COUNT` means `0:COUNT`. Cannot combine with `--fuzz` or `--replay`. |
| `--fuzz N|Ns` | VM candidate search (N) or timed search (Ns) for random/tape tests |
| `--replay TOKEN` | Replay a `bt1_` token from a failed seeded test |
| `--engine vm|native` | Engine choice. Tape parameters and fibers need `vm`. |
| `--dev`, `--release` | Unoptimized (default) or `-O3` |
| `--guard[=underflow]` | Extra guards; rejects `--fuzz` |
| `--asan`, `--tsan`, `--ubsan` | One sanitizer at a time. `--ubsan` covers only C and Objective-C sources. |
| `--trace TEST|TOKEN` | Run one VM case and print verdict, stack frames, last 256 events, and locals on trap. Add `--seed S` for a seeded test. |
| `--show-output`, `--slowest N` | Show test output; print the N slowest tests |
| `--last`, `--failed` | Print the last report; rerun last failures |
| `--update` | May alter sources (snapshot updates). All other commands preserve files byte for byte. |
| `--timeout SEC|TEST=SEC` | Global or per-test time limit |
| `--trials N`, `--shrink-probes N` | Trial count and shrink budget where the runner supports them |

Exit codes and caching:

- Zero matching tests exits `2`. This is not a pass. CI scripts must treat exit 2 as an error.
- `blood test` skips tests whose results cannot have changed. Cacheable tests (no `needs`, no fibers) are
  remembered in the store verdict cache keyed by compiler image, target, `BLOOD_*` settings, and the
  transitive cone digest. `BLOOD_NO_VERDICT_CACHE=1` forces execution.
- Piped output is compact. Global `--json` and `--format=json` exist. The exact JSON schema for test
  results is not documented in the pages reviewed (**Unverified**).
- The store lives in `~/.cache/blood/v1/ws/<key>/` since v0.0.23. `--read-only-store` makes the store
  read-only and refuses changed files. In CI with an immutable checkout, use `--read-only-store`.

#### 4.2 Service substitution and test layers

Blood resolves services at compile time. A test replaces a service layer with `provide { ... } { ... }`.
This replaces mocks and dependency-injection containers.

```blood
fn page_size() -> u64 needs { std.sys.Fs } {
    let text = std.sys.Fs.read_text("page_size.txt") ?? ""
    std.num.parse_u64(text.trim()) ?? 25
}

test "read the page size from a file" {
    provide { std.sys.MemFs } {
        std.sys.write_text("page_size.txt", "50\n")?
        assert page_size() == 50
    }
}
```

```blood
test "the faster replica responds first" {
    provide { std.tasks.Tasks.Deterministic } {
        let source = race {
            { std.tasks.sleep(std.time.millis(40))?; "primary" },
            { std.tasks.sleep(std.time.millis(10))?; "replica" },
        }
        assert source == "replica"
    }
}
```

Available test doubles (testing guide):

| Service or helper | Use |
| --- | --- |
| `std.sys.MemFs` | In-memory `std.sys.Fs`; owned `std.r#test.MemFs.new()` has `write`, `read_text`, `list`, `remove_tree` |
| `std.r#test.TempDir` (linear) | Real temporary directory: `new()`, `with_prefix(p)`, `new_in(base, p)`, `t.path()`, `t.join(rel)`, `close(move t)`, `keep(move t) -> str` |
| `std.sys.Clock.Fixed` | Fixed clock |
| `std.sys.Clock.Test` | Fresh controllable clock with `Clock.TestControl` |
| `std.sys.Env.Test` | Controllable environment with `Env.TestControl` |
| `std.sys.Stdio.Capture` | Capture stdio with `Stdio.CaptureControl` |
| `std.sys.Stdio.Null`, `BrokenPipe`, `Full` | Stateless error-path stdio |
| `std.sys.Random.Fixed` | Deterministic randomness |
| `std.sys.Fs.Empty` | Stateless empty file system |
| `std.tasks.Tasks.Deterministic` | Deterministic task scheduling for `race`, `sleep`, and similar |

Fresh state is created per `provide`. The `provide` writable layers are sorted and dropped LIFO.

#### 4.3 Property-based testing, fuzzing, and shrinking

Two styles exist. Both are first-class in the runner.

Style A: built-in seeded and tape tests (no package needed):

```blood
fn page_count(rows: u64) -> u64 { rows / 25 }

test "all rows fit on the pages" (seed: u64, mut random: std.Tape) {
    let rows = random.pick(1000)
    assert page_count(rows) * 25 >= rows
}
```

- `(seed: u64)` runs seeds 0 to 7 by default. `--seed 5` runs one seed; `--seeds 0:64` runs a range;
  `--seeds 1000` means `0:1000`.
- `(seed: u64, mut t: std.Tape)` draws inputs from the tape. It runs only in the VM (`--engine vm`).
  The runner prints a `bt1_` replay token on failure and tries to shrink the failed `assert`.
  The README example shrinks 535 rows to 1 row. The printed `--replay` command reproduces
  `assertion_failed: 0 < 1`.
- `--fuzz N` tries N candidates in the VM; `--fuzz 30s` searches for a time. `--fuzz` is a search tool,
  not a proof.
- `std.Tape` methods (from verify README and SKILL.md): `t.draw<T>()`, `t.bool()`, `t.pick(n)`,
  `t.uint_span(lo, hi)`, `t.int_span(lo, hi)`, `t.bytes(max)`, `t.ascii(max)`, `t.utf8(max)`,
  `t.vec(max, elem)`, `t.assume(cond)`, and final-replay-only `t.show(name, val)`. Choice 0 is the
  simplest value, so lowering choices shrinks inputs.
- Replay: copy the `bt1_` token and run `blood test --replay bt1_...` with the same `--engine`. When it
  fails again, fix the bug and keep the token in a regression test with `std.tape.decode_token` and
  `std.Tape.replaying_strict`. When it passes, the test depends on thread timing or another external
  input. Find that cause; do not add a retry or sleep.

Style B: `pkg/verify` property and differential helpers:

```blood
test "zigzag round-trips" {
    verify.property(seed: 494, trials: 200) { mut t =>
        let bits = t.draw<u64>()
        zigzag_decode(zigzag_encode(bits)) == bits
    }
}

test "fast matches reference oracle" (seed: u64) {
    verify.compare<Vec<u64>, u64>(
        .{ name: "fast_max", seed, trials: 64, shrink_replays: 512 },
        { mut t: std.Tape => t.vec<u64>(16) { mut t => t.draw<u64>() } },
        { xs: Vec<u64> => max_fast(xs) },
        { xs: Vec<u64> => max_oracle(xs) },
    )
}
```

- `verify.property(seed:, trials:) { mut t => bool }` and `verify.check` run tape properties with
  ShortLex shrinking, `replay:`, and `regress:`.
- `verify.compare` and `verify.check_compare` run differential tests between a fast path and a reference
  oracle, with shrinking.
- Asserting shells like `verify.property` assert success and emit `replay token: <quoted>` on failure.
  The runner-level `blood test --replay` works only for tests whose root signature takes `(seed: u64)`
  plus optional trailing `mut t: std.Tape`, so a token produced inside a no-argument test replays through
  `replay:` or `regress:` in `TrialOptions`, `LinearOptions.replay`, `verify.replay_simulate`, or
  `Spec.replay_trace`.
- Zero accepted trials returns `Unknown` (`AllRejected` or `NoTrials`), not a pass.
- Alternative sinks: write into an owned `std.r#test.MemFs` (`write`, `read_text`, `list`, `remove_tree`),
  use `std.sys.write_text`, and use `provide { std.sys.MemFs }` for `std.sys.Fs` inside verify tests.

#### 4.4 Model checking and verification (`pkg/verify`)

`pkg/verify` is a pure Blood package with `caps: []` and `test_caps: [.Clock, .Env, .Scheduler, .Stdio]`
for its own test batch. Add it with `blood pkg add verify --test` (or in `test_deps`).

Core pieces:

- `verify.Model<S, A>`: implement `init`, `actions`, `step` (`Option<S>`), and `check` (safety invariants).
  `actions` and `check` write into caller-owned `mut Vec` buffers so walks reuse storage without
  allocating per state. `check` defaults to a no-op. `actions` is required.
- `verify.Symmetric<S>`: optional `canonical(m, s) -> S`; bind with `verify.spec<M, S, A>(model)` and
  `spec.fold()`.
- `verify.Temporal<S, A, P, K>`: liveness properties `Eventually` (`<>P`), `AlwaysEventually` (`[]<>P`),
  `EventuallyAlways` (`<>[]P`), `LeadsTo` (`P ~> Q`) under `Weak` or `Strong` fairness, decided with
  iterative Tarjan SCCs.
- `verify.spec<M, S, A>(model)` binds the model once. Drivers are methods on `Spec`:

| Driver | Purpose |
| --- | --- |
| `Spec.explore` / `try_explore` | Breadth-first exploration of the finite state space; safety invariants, deadlock, optional symmetry folding |
| `Spec.liveness` / `try_liveness` | Temporal properties under fairness; exact spaces only for the asserting form |
| `Spec.conform` / `try_conform` | Replay every reachable edge and offered illegal action from a fresh `Sut.reset` |
| `Spec.refine` / `try_refine`, `refine_out` | Explore concrete `(Snapshot, observe)` realizations; check legal edges, illegal actions, stutter, and restore soundness |
| `Spec.linearizable` / `try_linearizable` | Wing–Gong linearizability search over call histories; `Call.completed` / `Call.indeterminate`; `replay` option |
| `Spec.campaign` / `try_campaign` | Randomized tape-backed campaign over a `Spec` |
| `Spec.sweep` | Bug-harvesting sweep; moves `Spec` and requires `Exact<M, S>` |
| `Spec.walk` | One `std.Gen` tape walk over the model; returns without failing on pre-rejected, drifted, or draw-limited tapes |
| `verify.simulate`, `simulate_with`, `replay_simulate` | Simulation without a model; pure drivers |
| `verify.breaks`, `verify.assert_all_break` | Fail-first mutation gate: a non-`Violated` verdict (including `Proved`, `Sampled`, `Unknown`) is reported as `Survived` |

- `verify.spec` example, adapted from `pkg/verify/pool_protocol_tests.blood` and the verify README
  (illustrative; not compiled here):

```blood
impl verify.Model<MyState, MyAct> for MyModel {
    fn init(_m: Self, mut out: Vec<MyState>) { out.push(MyState.initial()) }
    fn actions(m: Self, s: MyState, mut out: Vec<MyAct>) {
        if m.step(s, .Tick) is .Some(_) { out.push(.Tick) }
    }
    fn step(m: Self, s: MyState, a: MyAct) -> Option<MyState> { m.step(s, a) }
    fn check(m: Self, s: MyState, mut broken: Vec<verify.FailureId>) {
        if invariant_broken(s) {
            broken.push(verify.FailureId.invariant("balance", verify.FailureKind.Custom("negative")))
        }
    }
}

test "tick protocol keeps the invariant" {
    let sp = verify.spec<MyModel, MyState, MyAct>(MyModel {})
    let space = sp.explore(.{ name: "tick_protocol", deadlock: true })
    assert space.verdict is .Proved { .. }
}
```

- Verdict type `Proof<A>`:
  - `Proved { stats: ProofStats }`: exhaustive graph proof (`Graph { states, edges, depth, folded, sccs, fair }`)
    or `Linear { calls, configs, keys }`.
  - `Bounded { states, edges, depth, reason: StopReason }`: stopped at `MaxStates` or `MaxDepth`.
    Never a proof.
  - `Sampled { accepted, rejected, masked }`: randomized trials passed. Evidence, never a proof.
  - `Violated { id: FailureId, detail, witness: Witness<A>, secondary }`.
  - `Unknown { reason: UnknownReason, detail }`: no trials, all rejected, empty properties, incomplete
    space, budget exceeded, drifted replay, folded liveness, invalid spec, or internal.
- Witness forms: `Trace`, `Lasso`, `Edge`, or `Tape` with trial origin, shrink report, and optional
  rendered input.
- The asserting drivers require `std.test.Asserts`. Tests that inspect verdicts, stats, or negative
  outcomes use `try_*`, `verify.check`, or `verify.check_compare`, then assert with
  `Proof.assert_ok()`, `assert_proved()`, `assert_violated()`, `BreakVerdict.assert_caught()`, or
  `assert_all_break`.
- Conformance and refinement require exact spaces (`Exact<M, S>`) and a `Sut<S, A>` with `reset`,
  `apply`, `observe`, and `Snapshot` save/restore. `Sut.apply` returns `()`. To check per-step outputs,
  store the latest output on the SUT, exclude it from `Sut.observe` and `Snapshot.save` identity, and
  inspect it in `refine_out`.
- `verify.ReachTracker`: Antithesis-style reachability tracking with `expect`, `always`, `sometimes`,
  `always_or_unreachable`, `reachable`, `unreachable`, `maximize`, `minimize`, `sites_len`, `merge`,
  `check_all`, `summary`. Predeclare required sites to catch vacuous passes. `SwarmMask` supports up to
  64 masked sites.
- `@derive(verify.Statechart)` projects enums or phase structs to Mermaid `stateDiagram-v2` diagrams via
  `render_enum_statechart`, `Spec.render_statechart`, `Spec.format_proof`, and `Spec.format_tape`.
- Allocation contract: `pkg/verify/budget_tests.blood` checks `@budget(max_heap_allocs: 0)` on
  `Model.actions` and `Model.check` buffer reuse, on `ReachTracker`, on `SwarmMask`, on `std.Tape.pick`,
  and on `verify.spec` / `Spec.fold` with a `Copy` model.
- Practical limits: exhaustive exploration is finite-state only. Folded spaces never return `Proved` for
  liveness. `refine` caps realizations (64 per abstract state and `max(16 * states, 4096)` total), and
  the internal concrete-state cap for folded exploration is 32,768. Budgets and state limits must be tuned
  to the model.

#### 4.5 Benchmarks, profiling, and budgets

Benchmark function shape (from perf guide):

```blood
pub fn bench_sum(mut b: std.perf.Bencher) -> u64 {
    let acc: u64 = 0u64
    while b.step() {
        acc = acc.wrapping_add(1u64)
    }
    acc
}
```

- `blood bench [-k SUBSTR] [--samples N] [--hw] [--save TAG] [--compare REF]` runs every public
  `bench_*` function in the package or workspace.
- A benchmark must be a `pub fn` taking `mut b: std.perf.Bencher` and returning `u64`. It must not use
  `needs`, `fails`, `requires`, or type parameters. If a matched benchmark declares `needs`, the run exits
  1 with `unsupported_service_needs` in `--json` before it runs any benchmark.
- Release builds keep overflow checks. Compare against a rival that also checks overflow, for example
  `rustc -O -C overflow-checks=yes`, on the same CPU.
- Build-tuning flags: `--lto thin` (needs `ld.lld` on Linux), `--opt 3`, `--pgo generate` then
  `--pgo use=merged.profdata`. Re-profile after changes.
- `blood profile ENTRY`:
  - `--lines` for source-line profile; `--callers SUBSTR` for caller attribution.
  - `--fn SUBSTR --asm` for disassembly.
  - `--alloc` for allocations; `--heap-live` for live memory at exit.
  - `--static` for remaining checks and spills; `--prove` counts checks before LLVM.
  - `--save TAG` then `--compare TAG` exits 2 if instructions, allocations, or copies rise.
  - `--against CMD` runs two programs in pairs (`--runs` even, 6 or more).
  - `blood profile` checks stdout across runs, rivals, and baselines; use `--no-checksum` if output varies.
  - `blood profile --profdata PATH` shows PGO counts instead of time.
- In-code counters: `std.perf.now_ns()`, per-thread `heap_allocs()`, `heap_bytes()`, `buffer_copies()`.
  Use `x.black_box()` to keep a number or bool alive.
- `@budget(max_steps: .., max_heap_allocs: .., max_buffer_copies: ..)`: compile-time error in `const`,
  runtime trap in `fn` (`step_budget_exceeded`, `heap_budget_exceeded`, `buffer_copy_budget_exceeded`).
  Budgets stop inlining; put them on a private test wrapper.
- `@overflow(wrap)` per function makes `+`, `-`, `*`, unary `-` wrap and masks shift counts. The default
  is `@overflow(trap)`.
- Repo-internal benchmark infrastructure (`apps/bdev` `bench-run`, `bench/manifest.json`, `bench/blood-test`)
  is used for upstream's own CLI and engine comparisons. External projects should use the user-facing
  `blood bench` and `blood profile`, not `blood-dev`.

#### 4.6 CI usage

What upstream CI and docs show:

- `.github/actions/setup-blood` is a composite GitHub Action. Inputs: `version` (defaults to the
  `toolchain:` pin in `workspace.blood` or `package.blood`), `repo` (`anomalyco/blood`), `token`,
  `cache` (`true`), and `working-directory`. Outputs: `version`, `bin-dir`.
- It downloads and installs the exact toolchain through `tools/install/install.sh`, adds
  `~/.blood/bin` to `GITHUB_PATH`, caches `~/.blood/toolchains/v<version>` and the package cache
  (`~/.cache/blood/pkgs` in the action), and optionally configures `gh` Git credentials for private
  repositories.
- It supports Linux x86_64 and macOS arm64 only. The action lives in the Blood repository, not in a
  Marketplace listing (**Unverified** whether cross-repository `uses: anomalyco/blood/.github/actions/setup-blood@<ref>`
  is accepted; test it, or copy the action steps into your workflow).
- The compiler-workflow guide recommends caching `BLOOD_CACHE_DIR` to restore `objs/` and `v1/pkgs/`.
  A fresh clone starts with an empty store. To keep a store across clones, set `BLOOD_DB` outside the
  checkout and restore it.
- `blood test` accepts `--frozen` for locked/offline runs, `--json`, `--format=json`, and
  `--read-only-store`. Upstream's own CI runs e.g. `blood test --read-only-store --all-reaching <files>`
  and runs crypto tests with `BLOOD_RT_SCRUB=1 BLOOD_RT_NOCACHE=1`.
- Pinned toolchain in CI: install the version named by the pin before invoking `blood`, or set
  `BLOOD_TOOLCHAIN=X.Y.Z` and pre-install it. Otherwise a missing version asks for a download, which
  fails without a terminal in CI. `BLOOD_TOOLCHAIN_AUTO=1` permits the download.
- No JUnit XML or other test-report format is documented. JSON output exists through global flags. Treat
  report integration as custom until verified.

Recommended CI shape for Coagulate (not copied from upstream; adapt after you confirm the action reference
and JSON schema):

```yaml
name: ci
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - name: Install pinned Blood toolchain
        # Option A: vendor the steps from anomalyco/blood .github/actions/setup-blood
        # Option B: curl the official install.sh and pass --version from workspace.blood
        run: |
          curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh
          sh install.sh --version "$(awk -F'"' '/toolchain:/ {print $2}' workspace.blood)"
          echo "$HOME/.blood/bin" >> "$GITHUB_PATH"
      - uses: actions/cache@v4
        with:
          path: |
            ~/.blood/toolchains
            ~/.cache/blood
          key: blood-${{ runner.os }}-${{ hashFiles('workspace.blood', 'package.lock') }}
      - run: blood check
      - run: blood lint
      - run: blood test --frozen
      - run: blood build --release -o coagulate
```

```mermaid
flowchart LR
    E["Edit .blood files"] --> T["blood test (inner loop)"]
    T -->|fail| D["--trace NAME / --replay bt1_ token / --last / --failed"]
    D --> E
    T -->|pass| G["Finish gate: blood check + blood lint"]
    G --> B["blood build --release"]
    G --> C["CI: blood test --frozen (+ --json)"]
    G --> BM["blood bench --save / --compare; blood profile --save / --compare"]
    G --> V["verify: property, model, conform, refine, linearizable"]
    C --> N["Nightly: --asan, --tsan, --ubsan, --fuzz, seed sweeps, campaigns"]
```

#### 4.7 Test types at a glance

```mermaid
flowchart BT
    U["Unit tests: test blocks + provide fakes"] --> P["Property tests: Tape seeds, shrink, bt1_ replay"]
    P --> F["Fuzzing: --fuzz N or Ns"]
    P --> DF["Differential: verify.compare"]
    U --> M["Model checking: verify explore, liveness, conform, refine, linearizable"]
    M --> MG["Mutation gate: verify.breaks"]
    U --> BG["Benchmarks and budgets: bench_*, blood profile, @budget"]
    U --> CI["CI: blood test --frozen; sanitizers as separate jobs"]
```

### 5. How Coagulate would write and run tests

This section applies the evidence above to a Minecraft server rewrite. The code examples are illustrative
and not compiled; the API shapes come from official docs and tests.

Suggested project layout:

```text
coagulate/
  workspace.blood          # optional at first; add when members split out
  package.blood            # name: "coagulate", entry, test_deps: [verify]
  package.lock
  blood-lint.json          # optional lint config
  src/
    main.blood
    world/
      chunk.blood
      chunk_tests.blood    # namespace coagulate.world.chunk_tests
      palette.blood
      palette_tests.blood
    net/
      packet.blood
      packet_tests.blood
    tick/
      scheduler.blood
      scheduler_tests.blood
  tests/                   # only if you choose Batch rules; sibling files are simpler
```

Test matrix by Coagulate subsystem:

| Subsystem | Test type | Blood mechanism | Suggested runner flags |
| --- | --- | --- | --- |
| NBT, varints, chunk palette, packet codecs | Unit + property + differential | Sibling `*_tests.blood`; `(seed: u64, mut t: std.Tape)`; `verify.property`; `verify.compare` against a simple reference encoder | `blood test src/..._tests.blood`, `--seeds 0:1000`, `--fuzz 30s` nightly, `--replay bt1_...` for regressions |
| Malformed packet and save-file parsing | Property + fuzz | Tape bytes/ascii draws, `t.assume`, `--fuzz`; keep `bt1_` tokens as strict replay regression tests | Nightly `--fuzz 60s` per parser target; VM engine |
| World mutation in tests | Unit with fakes | `provide { std.sys.MemFs }` or owned `std.r#test.MemFs`; `std.r#test.TempDir` for real files | Default |
| Time-based logic (redstone ticks, cooldowns) | Unit with deterministic clock | `provide { std.sys.Clock.Test }` + `Clock.TestControl`; or `Clock.Fixed` | Default |
| Concurrent tasks (tick loop, world-gen workers, network) | Unit with deterministic scheduler, plus model checking of the handoff protocol | `provide { std.tasks.Tasks.Deterministic }`; `verify.spec` + `Spec.explore` / `Spec.liveness` on a small abstract model | `--engine vm` for tape/fiber tests; model tests run natively |
| Inventory, crafting, container transactions | Model checking + linearizability | `verify.Model` safety invariants (item conservation, slot bounds); `Spec.linearizable` for concurrent containers; `verify.breaks` mutation gate on planted bugs | Exact model first; symmetry folding for large state sets; cap `max_states` / `max_depth` |
| Storage engine (blocks, entities) | Conformance and refinement | `Spec.conform` and `Spec.refine` with `Sut` and `Snapshot` over an in-memory implementation; `refine_out` to check step outputs | Use `try_*` when you need to inspect `ProofStats` |
| Chunk load/unload and player tracking lifecycle | Model checking + liveness | Abstract states for loaded, unloading, saved; `Spec.liveness` under fairness for eventual save/unload | Liveness needs exact spaces |
| Network connection state machine | Model checking | Abstract connection states and actions; safety invariants for no state jumps; deadlock check | Small action set |
| Chunk generation, lighting, tick loop, packet encode | Benchmarks + regressions | `pub fn bench_* (mut b: std.perf.Bencher) -> u64`; `blood bench --save TAG` / `--compare`; `blood profile --save` / `--compare`; `@budget` on private test wrappers | Release build with overflow checks; stable quiet runner; separate workflow |
| Hot path allocation checks | Unit + budget | `@budget(max_heap_allocs: 0)` wrapper; `heap_allocs()`, `buffer_copies()` after warmup | Default or release; budgets stop inlining |

Worked test examples:

Unit test with fakes (adapted from official docs):

```blood
namespace coagulate.world.chunk_tests

test "palette round-trips through a memory file" {
    provide { std.sys.MemFs } {
        std.sys.write_text("palette.bin", "oak\nstone\n")?
        let pal = load_palette("palette.bin")?
        assert pal.len() == 2u64
        assert pal[1] == "stone"
    }
}
```

Tape property test with strict regression support:

```blood
test "varint decode inverts encode" (seed: u64, mut t: std.Tape) {
    let value = t.draw<u32>() >> t.uint_span(0, 5)
    let bytes = encode_varint(value)
    let back = decode_varint(bytes) ?? 0xFFFF_FFFFu32
    assert back == value
}
```

On failure, copy the printed `bt1_` token into a CI step or into a fixed regression test that uses
`std.tape.decode_token` and `std.Tape.replaying_strict`, as the compiler-workflow guide recommends.

Differential test for an optimized codec (shape from verify README):

```blood
test "SIMD palette lookup matches scalar reference" (seed: u64) {
    verify.compare<Vec<u32>, u64>(
        .{ name: "palette_lookup", seed, trials: 64, shrink_replays: 512 },
        { mut t: std.Tape => t.vec<u32>(32) { mut t => t.uint_span(0, 4095) } },
        { xs: Vec<u32> => lookup_simd(xs) },
        { xs: Vec<u32> => lookup_scalar(xs) },
    )
}
```

Model-check a tick task handoff (shape adapted from `pkg/verify/pool_protocol_tests.blood`; fill in
`MyModel`, `MyState`, and `MyAct`):

```blood
test "scheduler handoff never loses or duplicates a task" {
    let sp = verify.spec<MyModel, MyState, MyAct>(MyModel {})
    let space = sp.explore(.{ name: "tick_handoff", deadlock: true })
    let proof = space.verdict
    assert proof is .Proved { .. }
}
```

If a refined run fails, the witness and replay token identify the minimal sequence. Keep the failing model
configuration as a permanent regression test and add a mutant with `verify.breaks` to prove the test catches
the class of bug.

Benchmark skeleton:

```blood
pub fn bench_chunk_section_serialize(mut b: std.perf.Bencher) -> u64 {
    let section = test_section()
    let acc: u64 = 0u64
    while b.step() {
        let bytes = serialize_section(section)
        acc = acc.wrapping_add(bytes.len())
    }
    acc
}
```

Run:

```sh
blood test src/world/chunk_tests.blood          # sibling tests and 1-hop callers
blood test -k varint src/net/packet_tests.blood # one test by name
blood test --list coagulate.world.palette.encode  # tests that reach a symbol
blood test --seeds 0:1000 --engine vm src/world
blood test --fuzz 30s src/net
blood test --replay bt1_replace_with_token
blood test --trace "varint decode inverts encode" --seed 5
blood test --slowest 10
blood check && blood lint && blood build --release
blood bench --save baseline && blood bench --compare baseline
blood profile coagulate.main --save base && blood profile coagulate.main --compare base
```

## Resources

| URL | Description |
| --- | --- |
| https://github.com/anomalyco/blood | Source repository (default branch `dev`), MIT license, pre-alpha warning |
| https://raw.githubusercontent.com/anomalyco/blood/HEAD/README.md | Project README: requirements, installer quick start, examples for fakes, property tests, and concurrency tests |
| https://blood-lang.org/ | Official website; links to the repository, Discord, and editor docs |
| https://github.com/anomalyco/blood/blob/dev/docs/guide/testing.md | Testing guide card: test attributes, layers, `blood test` flags, `pkg/verify` summary |
| https://github.com/anomalyco/blood/blob/dev/docs/guide/packages.md | Manifests, workspaces, capabilities, grants, package commands, toolchain pin, environment variables |
| https://github.com/anomalyco/blood/blob/dev/docs/guide/perf.md | Profiling, `blood bench`, `@budget`, `@overflow`, hidden copies, budget traps |
| https://github.com/anomalyco/blood/blob/dev/docs/guide/effects.md | Services, `provide`, `needs`, `fails`, `?`, `try`/`catch`, diagnostic codes |
| https://github.com/anomalyco/blood/blob/dev/docs/guide/style.md | Folder, file, namespace, and test-file naming conventions; lint config |
| https://github.com/anomalyco/blood/blob/dev/docs/guide/upgrading.md | `blood update`, toolchain commands, `blood rewrite`, package lock updates |
| https://github.com/anomalyco/blood/blob/dev/docs/guide/README.md | Index of built-in `blood guide` topics |
| https://github.com/anomalyco/blood/blob/dev/docs/compiler-workflow.md | Store layout, cache behavior, test loop, debugging tests, CI cache advice, build flags |
| https://github.com/anomalyco/blood/blob/dev/docs/targets.md | Supported build targets and `--target` names |
| https://github.com/anomalyco/blood/blob/dev/pkg/verify/README.md | Complete `pkg/verify` API: models, liveness, conformance, refinement, linearizability, reachability, mutation gates, proof types |
| https://github.com/anomalyco/blood/blob/dev/skills/blood/SKILL.md | Agent skill: CLI table, stdlib signatures, idioms, install methods, test pitfalls |
| https://github.com/anomalyco/blood/blob/dev/tools/install/install.sh | Official POSIX installer: SHA-256 verification, archive validation, atomic install |
| https://github.com/anomalyco/blood/blob/dev/.github/actions/setup-blood/action.yml | Composite CI action: pinned toolchain install, caches, optional Git auth |
| https://github.com/anomalyco/blood/blob/dev/.github/workflows/ci.yml | Upstream CI: test selection, compiler tests, stage builds, benchmark and sanitizer patterns |
| https://github.com/anomalyco/blood/blob/dev/editors/README.md | Editor matrix and Tree-sitter layout |
| https://github.com/anomalyco/blood/blob/dev/editors/nvim/README.md | Neovim setup: filetype, Tree-sitter, `blood lsp` configuration |
| https://github.com/anomalyco/blood/blob/dev/editors/textmate/README.md | VS Code TextMate extension packaging and CodeLLDB debugging setup |
| https://github.com/anomalyco/blood/blob/dev/editors/zed/extension.toml | Zed dev extension manifest for the Blood grammar |
| https://github.com/anomalyco/tree-sitter-blood | Pre-generated Tree-sitter parser mirror (ABI 15) |
| https://github.com/anomalyco/blood/blob/dev/compiler/drive/cli/new.blood | `blood new` scaffold source: generated files, package templates, validation |
| https://github.com/anomalyco/blood/blob/dev/tools/bconform/README.md | Upstream black-box conformance runner for CLI tools (process, differential, contract suites) |
| https://github.com/anomalyco/blood/blob/dev/apps/bdev/README.md | Upstream `bdev` developer utility (repo-internal gates, bench runner, release checks) |
| https://github.com/anomalyco/blood/blob/dev/bench/README.md | Upstream benchmark registry and `bench-run` harness; patterns for ABBA and parity gates |
| https://aur.archlinux.org/packages/blood-lang | Unofficial AUR source package (0.0.23-1), depends `clang` and `glibc`, includes `blood-dev` |
| https://aur.archlinux.org/packages/blood-lang-bin | Unofficial AUR binary package (0.0.19-1 at research time) |
| https://aur.archlinux.org/packages/blood-lang-git | Unofficial AUR VCS package |
| https://aur.archlinux.org/packages/blood-tools-bin | Unofficial AUR package for Blood Unix tool drop-ins (not the compiler) |
| https://flaviocopes.com/blood/ | Third-party overview of Blood design and pre-alpha limits (updated 2026-12-26) |
| https://news.ycombinator.com/item?id=51013015 | Hacker News discussion of the announcement; mostly qualitative reactions |

## Open questions

1. **Latest version and release status.** SKILL.md, guide cards, and the AUR `blood-lang` package align on
   0.0.23 (2026-12-24/26), but the GitHub Releases API returned HTTP 403 (rate limit) during research, so
   the latest release asset list was not checked directly. **Unverified.**
2. **Where `provide` and `?` are allowed in tests.** `docs/guide/testing.md` says only tests in
   `*_tests.blood` allow `provide` and `?`. The README shows a `provide` test pasted into `main.blood`.
   The compiler's actual rule needs a quick compile test.
3. **Machine-readable test report.** Is there a documented JSON schema for `blood test --json` or
   `--format=json`? No JUnit XML or other reporter is documented. Confirm before wiring CI annotations.
4. **`setup-blood` cross-repository reference.** The action is not a Marketplace action. Confirm whether
   `uses: anomalyco/blood/.github/actions/setup-blood@<commit>` works, or vendor the action's steps.
5. **Cache path mismatch.** `setup-blood` caches `~/.cache/blood/pkgs`. The packages guide gives the default
   package cache as `~/.cache/blood/v1/pkgs`, and the compiler workflow mentions `v1/pkgs/` under
   `BLOOD_CACHE_DIR`. Verify which directories to cache for a given version.
6. **AUR trust and freshness.** `blood-lang` builds a compiler from source with high memory needs.
   `blood-lang-bin` lagged at 0.0.19. `blood-bin` is a different shell project that conflicts with Blood
   packages. Decide whether Coagulate depends on the official installer only.
7. **Native UI dependencies on Arch.** Exact Arch package names for `wgpu-native` v29 and the Wayland,
   XCB, xkbcommon, FreeType, HarfBuzz, and Fontconfig development packages are not documented for Arch.
8. **Test isolation and ordering.** Parallel test execution, ordering guarantees, per-test working
   directories, and environment isolation between tests are not documented in the pages reviewed.
   Determine whether shared temp paths or global state can collide.
9. **Coverage and formatting.** No coverage tool and no `blood fmt` are documented. Confirm whether
   `blood lint` or `blood rewrite` covers formatting needs for Coagulate.
10. **Model-checking scale.** Default `max_states` and `max_depth`, exploration speed, and memory use for
    Coagulate-sized models are unknown. `Proved` requires exact spaces; folding reduces states but cannot
    prove liveness. Run a pilot model for inventory and chunk lifecycle before committing to full coverage.
11. **VS Code LSP integration.** The official VS Code extension has no LSP client. Check whether a generic
    LSP client extension can start `blood lsp` successfully.
12. **Exit code 2 in CI.** `blood test` exits 2 on zero matches. Decide whether Coagulate should treat any
    selection that can be empty as an error, and add guard scripts or explicit test paths.
13. **Debugger and LSP stability.** The debugger limitations (`str`, tuples, enums, `Vec` contents not
    shown) and the missing completion and rename in `blood lsp` may change quickly. Re-check per release.
14. **Cross-compilation and runner CPUs.** GitHub-hosted Linux runners may or may not support x86-64-v3
    execution and AVX2 for default builds. Test `BLOOD_CPU=generic` vs default in the chosen CI runner.

## Recommendations for Coagulate

1. **Install from the official installer and pin the version.** On the Arch workstation, run
   `install.sh` and put `$HOME/.blood/bin` in `PATH`. Install `clang`, `lld`, and `git` with pacman.
   Do not use the source-building AUR package for day-to-day work. Write the exact compiler version in the
   root manifest with `blood toolchain use X.Y.Z` and commit that pin.
2. **Treat Blood as a moving pre-alpha target.** Expect breaking changes between releases with no
   backward-compatibility promise. Keep upgrades deliberate:
   `blood update --check`, `blood update`, `blood rewrite --to X.Y.Z`, `blood pkg update`,
   `blood check`, `blood test`. Budget time for each upgrade, keep the number of dependencies small, and
   avoid deep reliance on unstable APIs in core game logic. Keep crypto and TLS away from production use
   (unaudited), and review the documented ownership-checker gaps.
3. **Use the `blood` CLI as the only build system.** Do not add Make, Cargo, CMake, or shell build wrappers.
   Start with one package, `coagulate`, and split into a workspace only when member boundaries help. Set
   `caps: []` on pure core packages and grant the minimum host capabilities. Put `verify` in
   `test_deps` and commit `package.lock`.
4. **Adopt the sibling test layout.** Put tests in `src/<area>/<module>_tests.blood` with matching
   `namespace coagulate.<area>.<module>_tests`. Keep unit tests fast and deterministic. Tag slow, fuzz,
   and model tests so CI can split them with `--tag` and `--skip-tag`. Avoid relying on untagged large
   sweeps in the default `blood test` run.
5. **Use the inner-loop workflow from the agent skill.** Edit, then run `blood test` on the affected file
   or with `-k`. Do not run `blood check` on every edit; `blood test` checks the selected tests and what
   they reach. At the finish gate run `blood check`, `blood lint`, and `blood build`. Use `--list
   <symbol>` before changing a shared function, and `--slowest N`, `--last`, `--failed`, `--trace` to
   debug.
6. **Make property tests the default for all codecs and parsers.** Cover varints, NBT, chunk palettes,
   block states, packet frame and payload codecs, and config parsing with `(seed: u64, mut t: std.Tape)`
   or `verify.property`. Use `verify.compare` against simple reference implementations for optimized
   paths. Keep every `bt1_` token that found a bug as a strict replay regression test. Run `--fuzz` and
   wide `--seeds` sweeps nightly, not on every edit.
7. **Use `pkg/verify` model checking for high-risk state machines.** Start with small abstract models for
   the tick scheduler handoff, connection states, chunk load/unload/save lifecycle, and inventory or
   crafting transactions. Use safety invariants first, then liveness where fairness is clear, then
   `conform` and `refine` against the in-memory implementation. Add `verify.breaks` mutation gates for
   each critical invariant. Inspect `try_*` verdicts and never treat `Bounded` or `Sampled` as proof.
   Use `ReachTracker` to catch vacuous properties and `@derive(verify.Statechart)` for Mermaid diagrams in
   design docs.
8. **Replace mocks with services and test layers.** Design I/O, time, randomness, and task scheduling
   behind `needs` services. In tests, use `provide` with `MemFs`, `Clock.Fixed`/`Clock.Test`, `Env.Test`,
   `Stdio.Capture`, `Random.Fixed`, and `Tasks.Deterministic`. Use `std.r#test.TempDir` only when a real
   file system is required, and close or keep it explicitly (it is linear).
9. **Set benchmarks and budgets early.** Write `bench_*` functions for chunk generation, section
   serialization, lighting, packet encode/decode, and tick-loop work. Store `blood bench --save` and
   `blood profile --save` baselines per release tag and compare in a separate scheduled job. Add
   `@budget(max_heap_allocs: 0)` test wrappers on hot serialization paths to catch hidden copies and
   allocations. Benchmark with overflow checks on, and choose a quiet runner.
10. **Build a lean, strict CI pipeline.** Use GitHub Actions `ubuntu-24.04`. Install the pinned toolchain
    (setup-blood or `install.sh`), cache `~/.blood/toolchains` and `~/.cache/blood`, then run
    `blood check`, `blood lint`, `blood test --frozen`, and `blood build --release`. Use
    `--read-only-store` when the checkout must not change. Set `BLOOD_TOOLCHAIN` explicitly or pre-install
    the pin; do not rely on prompts. Add separate scheduled jobs for sanitizers (`--asan`, `--tsan`,
    `--ubsan`), fuzzing, seed sweeps, and verify campaigns. Verify JSON output or parse the compact text
    until a stable report format is confirmed.
11. **Plan the editor setup around Neovim plus `blood lsp`.** Neovim 0.11+ with `editors/nvim` and
    `anomalyco/tree-sitter-blood` is the only documented fully configured LSP path. For VS Code users,
    package the TextMate extension and add CodeLLDB for `blood build --dev --symbols` debugging. Do not
    promise completion, rename, or find references in `blood lsp`, because they are absent.
12. **Keep a small Blood-specific guard layer and expect to re-verify this report.** The findings rest on
    repository HEAD as of 2026-12-26. Before each Coagulate milestone, run `blood --version`,
    `blood --help-all`, `blood guide testing`, and `blood guide packages` in the pinned version. Check the
    open questions above, especially test placement, JSON output, cache paths, and verify state
    limits.
