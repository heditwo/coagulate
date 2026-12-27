# 01 — Blood Language Overview

Research date: 2026-12-26. All facts come from primary sources unless marked **[unverified]** or **[secondary]**.

## Summary

Blood is a new systems programming language from Anomaly (AnomalyCo, the company behind OpenCode). It compiles to native code (through Clang/LLVM) and to WebAssembly. It has no garbage collector. Memory safety comes from a compile-time ownership checker with no lifetime parameters. Side effects are typed in function signatures: `needs { S }` lists the services (capabilities) a function uses, and `fails { E }` lists its error types. The compiler is self-hosting and written in Blood. The repository is public under MIT and contains the compiler, the standard library, about 23 first-party package groups, about 25 CLI apps, editor support and agent skills.

Blood is very young. The repository was created on 2026-12-12. The first public release, v0.0.19, came out on 2026-12-22. The latest release, v0.0.24, came out on 2026-12-26 (the same day as this research): six releases in five days. Every release has breaking changes, and the project states "no backward compatibility before 1.0". The README, the release notes and the security policy all call it **early pre-alpha**. The ownership checker "still accepts some unsafe programs". Cryptography and TLS are unaudited and the project says "do not use them in production". There is no public roadmap (open issue #2186).

**Verdict for Coagulate:** Blood is mature enough for a prototype and for evaluation, but not for a production networked server. It has real HTTP/1.1, HTTP/2, WebSocket, gRPC and QUIC packages and structured concurrency. But daily breaking changes, known soundness gaps in the ownership checker, unaudited TLS, and no ecosystem or registry make it a moving target.

## Key findings

### Identity and status

| Item | Value | Source |
|---|---|---|
| Owner | Anomaly (anomalyco), MIT license, Copyright 2026 Anomaly | GitHub API, repo LICENSE |
| Repo created | 2026-12-12 | GitHub API |
| First public release | v0.0.19, 2026-12-22 | GitHub Releases |
| Latest release | v0.0.24, 2026-12-26 19:17 UTC | GitHub Releases API |
| Release cadence | v0.0.19 (Dec 22), v0.0.20 and v0.0.21 (Dec 23), v0.0.22 (Dec 24), v0.0.23 (Dec 25), v0.0.24 (Dec 26) | Releases API |
| Popularity | 13,373 stars, 510 forks, 2,775 open issues | GitHub API, 2026-12-26 |
| Contribution model | Issues welcome; **outside pull requests not accepted** (`collaborators_only`); security reports private through GitHub Advisories | README, GitHub API |
| Maturity label | "early pre-alpha", "will change a lot, with no backward compatibility before 1.0" | README, releases |
| Code size claim | "Blood's own 3.6 million lines" | README |

### Compiler, binaries and what is public today

- **Compiler source is public:** `compiler/` and `std/` are written in Blood and compile to native code. Release notes describe a 3-stage self-hosting bootstrap (B2 == B3) run in public CI for Linux x86-64, Linux arm64 and macOS arm64. GitHub lists the repo's main language as C, which is consistent with a C bootstrap stage **[unverified: exact bootstrap split]**.
- **Prebuilt archives on GitHub Releases:** `blood-0.0.24-linux-x86_64.tar.gz` (139.9 MB), `linux-arm64` (137.9 MB), `macos-arm64` (135.7 MB), `windows-x86_64.zip` (124.0 MB, experimental). Each release also ships `UPGRADE.md`, `api-diff.txt`, `api-sigs.tar.gz` and `SHA256SUMS.txt`. Releases are immutable.
- **Installer:** `tools/install/install.sh` (POSIX sh). It checks SHA-256 against `SHA256SUMS.txt` before extracting, verifies archive members, and publishes atomically to `~/.blood`. It downloads with `curl` or `gh`, not with `pkg/tls`. `blood update` installs the latest release on macOS/Linux.
- **Platform prerequisites:** macOS 15+ arm64 (Xcode CLT), Linux x86-64 (glibc 2.27+, Clang 16+, Haswell/Zen or newer CPU; release builds use `x86-64-v3`), Linux arm64 (Graviton2 / Raspberry Pi 5 or newer), Windows 10/11 x86-64 (experimental). musl is supported only for cross-compilation; the release compiler does not use musl. WebAssembly builds need `wasm-ld`. `BLOOD_CPU=generic` builds for older CPUs.
- **Targets:** `macos-arm64`, `linux-x64`, `linux-arm64`, `windows-x64` (experimental), `windows-arm64` (cross only), `wasm32-unknown` and `wasm32-wasi` (cross), plus iOS/tvOS/visionOS/watchOS/Android via cross-compilation.
- **The five CLI tools:** The website and `blood-tools` present five shipped command-line tools as drop-in replacements for standard Unix tools. `blood-tools shim` writes `PATH` wrappers so agents and scripts use them automatically:

| Standard | Blood tool | Tier | Note |
|---|---|---|---|
| `rg` | `bgrep` | ready | ripgrep-compatible output; site claims 2.37x faster than ripgrep on a 50 MB log |
| `fd` | `bfd` | ready | `fd`-compatible CLI |
| `du` | `bdu` | preview | disk usage analyzer |
| `jq` | `bjq` | preview | jq-style JSON filter |
| `awk` | `bawk` / `bawk2` | preview | POSIX awk interpreter |

  Distribution: Homebrew tap `anomalyco/tap/blood-tools`, AUR `blood-tools-bin`, and `anoma.ly/release`. The repo's `apps/` directory (about 25 apps: `bbat`, `bcsv`, `bdiff`, `bfzf`, `bhash`, `bmd`, `bsed`, `bsqlite`, `bterm`, `btoml`, `bwc`, `bdev`, `bbench`, `bpm`, `blood-loc`, `blood-sd`, `bproto`, `bsort`, `blood-tools`, ...) is a larger set than the five shimmed tools **[unverified whether all apps ship in the compiler archive or only through `blood-tools`]**.
- **Self-hosting repository workflow:** the repo has a `bdev` developer utility for self-hosting verification, and `skills/blood/` contains instructions plus checked examples for coding agents.

### Syntax and language features (official guide)

- **Files and namespaces:** each `.blood` file belongs to one package. `namespace a.b` runs to the next `namespace` or to the end of the file. The language has **no imports**: names are written as dot paths (`p.thing`), and only `@prelude` items (`Vec`, `Option`, `Result`, `Map`, `Eq`) are bare. No `::`. Comments are `//` and `///` only (no block comments). Semicolons are omitted.
- **Declarations:** `pub` exports; `priv` hides (rules differ for fields, items and methods). `struct` fields can have defaults. Struct update syntax is `Row { n: 6, ..old }`. `enum` variants use dot syntax (`.Some(x)`, `.Paid { at }`). A `T.f` function that takes `T` first is a method. Constructors follow `T.new`, `T.from_*`, `T.open`.
- **Bindings and calls:** `let` bindings are mutable by default (no `mut` needed). Parameters are read borrows unless marked `mut` or `move`; call sites repeat `mut`/`move` (automatic for a `mut` dot receiver). Labels after positional arguments fill one struct parameter.
- **Types:** `u8..u64`, `i8..i64`, `f32`, `f64`, `bool`, `str`, `[T]`, `[T; N]`, `Vec<T>`, `Option<T>`, `Box<T>`, tuples, `view T`, `Result`, `Map`. There is no `dyn`, no associated types, no generic trait methods, no generic arithmetic overloads and no `as` (use `x.to_u64()`).
- **Refinement types:** `type Percent = u64 where self <= 100`. A violation **traps at run time**; `Percent.check(n)` returns an `Option`. Contracts `requires`/`ensures` are also checked at run time, not proved. `pkg/verify` adds finite-state model checking for tests.
- **Pattern matching:** `is`, `match` (exhaustive), `let ... else`, guards (read-only). There are no range or slice patterns.
- **Loops:** `for i in 0..n`, `for x in xs` (borrow), `for x in mut xs`, `for x in move xs`, and a stateful `loop (state) { ... continue(...) }`. No guaranteed tail calls.
- **Generics and traits:** `fn twice<T>(x: T, f: T -> T from { f }) -> T`. Plain `<T>` requires `Discard`; `?Discard` accepts linear values. Operator traits are only `==`/`!=` (`std.Eq`) and ordering (`std.Ord`).
- **Closures:** first-class closures go straight into calls and can capture (`xs.filter { x => x.ok }`). Stored closures are `fn(T) -> R` and **cannot capture**. A stored closure cannot name failures.
- **Metaprogramming:** `@derive(Json, cli.Command, std.SoA, http.Api, sql.Row, Copy, Eq, Show, ...)` calls a Blood function at compile time to generate code from a struct/enum/service. Attributes include `@budget`, `@overflow(wrap)`, `@std.Json(rename: ...)`.
- **Testability:** `test "name" (seed: u64, mut random: std.Tape) { ... }` gives property-based tests with shrinking and `--replay`. Services are replaced with `provide { std.sys.MemFs, std.sys.Clock.Fixed } { ... }` in tests.

### Ownership model

- **One writer or many readers; no lifetime syntax.** The checker computes where each view came from (its "origins"). There are no hidden reference counts and no copy-on-write.
- **Words:** an *owner* frees (and `.clone()` duplicates). A *view* is a read-only borrow (`view T`, `view str`, slices). A *holder* keeps a view alive until its last use. `.to_owned()`/`.to_vec()` move a view to an owner.
- **Call-site rules:** `x: T` is a read borrow, `mut x: T` is an exclusive borrow, `move x: T` takes ownership. Moving a value makes it unusable until reassigned (`use_after_move`).
- **Aliasing rules:** a live view blocks writes to its place (but sibling fields stay writable). `mut` calls conflict only with the places the callee changes. A view cannot outlive its lender's block; returned views carry their sources' origins (`from { a, b }`).
- **Default is affine:** values can be dropped or moved once. `@derive(Copy)` makes a type copyable. `linear` types (e.g. `Shared<T>`, `std.os.Fd`, `Task<T,E>`, `kv.KvDb`) must be consumed exactly once (`linear_not_consumed`). `defer`/`errdefer` run in reverse order on structured exits.
- **Memory layout:** `Vec<T>` is 24 bytes `{ ptr, len, cap }`, `Box<T>` is 8 bytes, `str` is 24 bytes with inline storage up to 23 bytes. Static and borrowed text is never freed in place.
- **No arenas without confinement:** arena slices cannot escape their `provide { std.mem.Arena }` block (`region_escape_return`).
- **Known gaps (from `.github/SECURITY.md`):** "the ownership checker is early pre-alpha and still accepts some unsafe programs". Safe code that crashes or corrupts memory is a reportable vulnerability. Release v0.0.20 "fixes several memory-safety bugs in the ownership checker"; v0.0.24 further tightens ownership for borrowed handles, callbacks, constants and read-only results. Unsafe operations need `std.Unsafe`, which only `std`, the compiler and local `ffi` packages can use.

### Typed effects

**Important distinction:** in official Blood, "typed effects" means two row-like clauses in the function signature (**needs** = services/capabilities, **fails** = error types). It does **not** mean general algebraic effect handlers (`effect E { op }` / `handle`). Those appear only in a third-party GitHub fork (`jkindrix/blood`, "Algebraic Effects") and are **[unverified] / [secondary]**. Blood's official guide instead has `service S default L`, `layer S.Live: S`, and `provide { ... }`.

```blood
fn write_line(path: str, line: str) -> () needs { std.sys.Fs } fails { std.sys.IoError } {
    let fd: std.os.Fd = std.sys.Fs.open(path, std.sys.OpenHow.Truncate)?
    defer std.sys.Fs.close_quiet(move fd)
    std.sys.Fs.write_all(fd, line)?
}
```

- **`needs { S }`:** the services (bundles of operations) the body uses. Roots (`main`, tests) supply them with `provide { L } { ... }`. `main` leaves out the services it provides itself. The compiler resolves service calls at compile time.
- **`fails { E }`:** the error types. `fail .Bad { code: 42 }` infers the type from the unique `fails` variant. `?` propagates, `??` gives a default, `try { ... } catch { E { .. } => v }` handles errors. Uncaught failures print `blood failure:` and exit 1.
- **`defer` / `errdefer`:** run in reverse order on fallthrough, `return`, `?`, `fail`, `break`, `continue`. Traps skip defers. `errdefer` runs only on failure and cannot fail.
- **Tests replace services:** `provide { std.sys.MemFs, std.sys.Clock.Fixed }` gives deterministic file system and clock. `std.sim.SimDisk` injects I/O faults.
- **Limits:** a layer cannot capture a `mut` borrow (`layer_captures_borrow`); a service needs a provider at some `provide` (`missing_provider`, `service_wiring`); `catch` guards must be pure read-only.

### Concurrency (relevant to a server)

- Task code `needs { std.tasks.Tasks }`. `main` provides `std.tasks.PoolTasks` (OS threads). `blood test --engine vm` runs `std.tasks.Tasks.Deterministic` on fibers with virtual time.
- Structured concurrency: `scope { ... }` joins on exit; `fork { expr }` returns a linear `Task<T,E>`; `all { a(), b() }` cancels siblings on failure; `race` cancels and joins siblings on the first result; `with_timeout(d) { ... }` cancels and fails `std.tasks.Timeout`.
- Primitives: `std.sync.Channel<T>` (linear MPMC FIFO), `Mutex<T>`, `Shared<T>` (atomic reference count), `Atomic<T>`, `WaitFlag`, `CancelToken`, `Semaphore` (no cancellation wake for `acquire`), `Latch`.
- Parallel CPU work: `par_map`, `par_for`, `par_map_dynamic`, `par_for_chunks_mut`.
- **WebAssembly limits:** tasks run in turn. A `Channel.recv` that needs a later task never returns, even in `with_timeout`. `PoolTasks` runs inline with `width() == 1`.

### Modules, packages and toolchain

- **No central registry.** Publishing is "push to Git and tag it". `blood pkg add csv` fetches a first-party package at the compiler's `vX.Y.Z` tag. `blood pkg add github:owner/repo@v1.0.0` fetches a Git tag or 40-hex commit SHA. `blood pkg add ../local-lib` adds a workspace member.
- **`package.blood` manifest:** `name`, `entry`, `deps` (with `source: .Blood | .Path | .Git` and optional `caps`), `test_deps`, `grants`, optional `toolchain`, `version`, `batches`, `windows`. `workspace.blood` lists `members` (globs such as `pkg/*`).
- **Capabilities:** `caps` limits host access to `.Fs .Net .Process .Env .Stdio .Tty .Clock .Random .Db .Scheduler` (or `[]` for none). Downloaded packages are checked: `blood check` refuses functions that need ungranted access. A direct dependency gets at most its `Dep { caps }`; further access needs an explicit `Grant { via: [...], caps: [...] }`.
- **Caveats:** `caps` limits a workspace package only if that package's own `package.blood` sets it; `caps` does not limit services passed in by a caller; `allow_ffi: true` is "not a sandbox".
- **Compiler pinning:** `toolchain: "X.Y.Z"` in `workspace.blood` or `package.blood`. `blood toolchain use|install|default|list`. `BLOOD_TOOLCHAIN=X.Y.Z` overrides; `BLOOD_TOOLCHAIN=local` ignores the pin. Downloads ask first and fail in CI or under agents unless `BLOOD_TOOLCHAIN_AUTO=1`.
- **CLI surface:** `blood new` (`--lib`, `--workspace`), `check`, `test`, `build`, `run`, `lint`, `bench`, `profile`, `map`, `show`, `guide`, `lsp`, `pkg`, `toolchain`, `update`, `rewrite`, `cache`, `daemon`. `blood --json check` prints `{ ok, diagnostics }`.
- **Incremental checking:** `blood check` reuses earlier results; `blood test` skips tests whose results cannot have changed. README claims a one-line change to a compiler function checks in about 0.2 s on the 3.6-million-line codebase (project claim).

### Ecosystem shipped in the repository

- **Networking:** `http` (HTTP/1.1 and HTTP/2 clients and servers, routing, SSE, WebSockets), `grpc` (clients and servers), `jsonrpc` (early), `http.h3` (early, over `quic`), `quic` (early, through ngtcp2 and OpenSSL), `tls`/`tls.io`/`http.tls` (unaudited), `mcp` (early).
- **Databases:** `bsqlite` (SQLite 3 in Blood), `sql` + `sql.sqlite` + `sql.pg`, `pg` (PostgreSQL client), `redis` (early), `kv`.
- **Other:** `ui` (native GPU UI), `tui`, `terminal`, `regex`, `json`, `toml`, `yaml`, `csv`, `cbor`, `msgpack`, `proto`, `zip`, `tar`, `image`, `audio`, `math`, `otel`, `metrics`, `log`.
- **Service/HTTP derive:** `@derive(http.Api)` generates a router and a typed client from one `service` definition; `layer Users.Live: Users { ... }` provides the live implementation; `provide { Users.Live, Users.Http.App, http.Call.Loopback }` tests it without a socket.
- **Security caveats (official):** `std.crypto`, BLAKE3 in `std.hash`, `pkg/bls`, `pkg/jwt`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`, `pkg/tls`, `pkg/tls/io`, `pkg/http/tls` are early pre-alpha and unaudited. For production TLS the project says to terminate TLS in front of Blood (Caddy, nginx, HAProxy, Cloudflare) or link an audited native library over FFI. `std.Map` has a predictable hash; use `std.SecureMap` for untrusted keys. Build caches (.blood/`) from untrusted repos are a risk.

### Documentation, roadmap and community

- **Built-in docs:** `blood guide` (start), `blood guide std`, and 14 topic cards in `docs/guide/`: language, ownership, effects, bytes, packages, concurrency, testing, ui, perf, ffi, style, naming, traps, upgrading. The cards work offline. `blood map --sig std/FILE.blood` prints public signatures and `blood map 'csv.*' --docs` lists package docs.
- **Repo docs:** `README.md` (also zh), `docs/` (targets, compiler workflow, windows bootstrap, releasing), `examples/`, `skills/blood/SKILL.md`, `editors/` (VS Code, Zed, Neovim, Sublime Text), `tree-sitter-blood`.
- **Web docs:** `blood-lang.org`, `blood-lang.org/llms.txt` (agent-oriented index), `blood-lang.org/changelog`, `api-diff.txt` and `UPGRADE.md` per release.
- **No formal language spec in the official repo** in the files reviewed. A `SPECIFICATION.md` and `FORMAL_SEMANTICS.md` exist only in a third-party fork (`jkindrix/blood`) and are **[unverified]**. The `docs/guide/` cards are the closest official reference.
- **Roadmap:** **none public.** Issue #2186 ("Publish a 1.0 roadmap, prior-art comparison, and community design process", opened 2026-12-23) is still open. It asks for 1.0 milestones (closing ownership gaps, crypto/TLS audit, stable toolchain and package ecosystem) and a community participation model.
- **Channels:** GitHub Issues (bugs and ideas; no outside PRs), Discord `discord.gg/blood-lang` (linked from blood-lang.org), X/Twitter (`@kitlangton`, author posts), Hacker News launch thread (2026-12-22, ~296 comments), and the changelog page. **Community-run [secondary]:** blood.school (interactive lessons), thebookofblood.org (community book), useblood.dev (project directory, 392 entries), buildwithblood.com (showcase), devhints.io/blood cheatsheet.
- **Changelog lag:** the website changelog showed "5 releases, latest v0.0.23" on 2026-12-26 even though v0.0.24 was already published on GitHub. GitHub Releases is the authoritative source.

### Is Blood mature enough for a networked server?

| Area | What Blood offers | Gap / risk |
|---|---|---|
| Language stability | Working compiler, tests, incremental checks | Pre-alpha; breaking changes in each of 6 releases in 5 days; v0.0.24 needs 135 migration rules; no backward-compatibility promise before 1.0 |
| Memory safety | Ownership checker, views, linear types, no GC | Checker "still accepts some unsafe programs"; memory-safety fixes shipped in v0.0.20 and v0.0.24; unsafe code is gated behind `std.Unsafe` |
| Network stack | `http` HTTP/1.1 + HTTP/2 server and client, WebSockets, SSE, routing; `grpc`; `quic`/`http.h3` early | TLS, QUIC, HTTP/3 and auth-adjacent packages are early/unaudited; no evidence of production load or fuzzing at scale **[unverified]** |
| Concurrency | Structured scopes, fork/join, race, timeouts, cancellation, channels, Mutex, Shared, atomics, work-stealing `par_map` | Cancellation does not wake `Semaphore.acquire` or `Latch.wait`; WASM channels can block forever; cancellation quirks around blocking syscalls |
| Errors | Typed `fails` sets, `?`, `try/catch`, `defer`/`errdefer` | `catch` guards are pure read-only; no user-defined effect handlers |
| Dependencies | 100+ first-party packages, Git dependencies, lockfile, capability `caps`/`grants` | No central registry; API churn breaks packages every release; downloaded packages are restricted but `allow_ffi` is not a sandbox |
| Tooling | `blood check/test/build/run/lint/bench/profile`, `blood lsp`, LSP editors, agent skill | No formal spec; roadmap absent; changelog lag; Windows experimental; docs evolve with the language |
| Crypto/TLS | `std.crypto`, `pkg/tls`, `pkg/jwt`, etc. | **Unaudited.** Project says terminate TLS in front of Blood or link an audited library |
| Deployment | Native binaries on Linux x86-64/arm64 and macOS arm64; WASM | No musl release compiler (glibc 2.27+ only); binary x86-64-v3 baseline; no long-term support |

**Bottom line:** Blood can build a networked server today as a **prototype** (the HTTP + `@derive(http.Api)` + `provide` stack is real and tested in-repo). It is **not ready** for a production game server. The main blockers are: (1) soundness gaps in the ownership checker, (2) unaudited crypto/TLS, (3) breaking changes on a near-daily cadence, (4) no public roadmap or 1.0 date. Treat every Blood dependency as pinned to an exact release/commit and expect rewrites.

```mermaid
flowchart TD
  subgraph Public["Public today (anomalyco/blood, MIT)"]
    C["compiler/ (Blood, self-hosting, 3-stage bootstrap)"]
    S["std/ (standard library)"]
    P["pkg/ (~100 first-party packages)"]
    A["apps/ (~25 CLI tools; five shimmed: bgrep, bfd, bdu, bjq, bawk)"]
    D["docs/guide + blood guide + skills/blood"]
    E["editors/: VS Code, Zed, Neovim, Sublime, LSP"]
  end
  R["GitHub Releases v0.0.24 (2026-12-26)<br/>linux-x86_64, linux-arm64, macos-arm64,<br/>windows-x86_64 (experimental)"] --> CLI["blood CLI<br/>check, test, build, run, lint,<br/>pkg, toolchain, rewrite, lsp"]
  CLI -- "needs { std.sys.Fs, Net, ... } + provide { Layers }" --> APP["Coagulate server"]
  APP --> NET["http / grpc / WebSockets / quic<br/>(TLS unaudited -> terminate TLS in front)"]
```

```mermaid
flowchart LR
  subgraph Effects["Typed effects = needs + fails"]
    F["fn f(x: T) -> U<br/>needs { S }<br/>fails { E }"]
    P1["main: provide { std.sys.Host, std.tasks.PoolTasks,<br/>Users.Live, Users.Http.App }"]
    P2["test: provide { std.sys.MemFs, std.sys.Clock.Fixed,<br/>Users.Live, http.Call.Loopback }"]
  end
  P1 --> F
  P2 --> F
```

## Resources

- https://github.com/anomalyco/blood — official repository: compiler, std, packages, apps, docs (MIT).
- https://github.com/anomalyco/blood/releases — authoritative releases; latest v0.0.24 (2026-12-26), archives and checksums.
- https://github.com/anomalyco/blood/releases/tag/v0.0.19 — first public pre-alpha release notes; self-hosting and targets.
- https://blood-lang.org/ — official website: claims, benchmarks, install, typed-effects demo.
- https://blood-lang.org/llms.txt — agent-oriented index of docs and checked examples.
- https://blood-lang.org/changelog — rendered changelog (was one release behind on 2026-12-26).
- https://github.com/anomalyco/blood/blob/dev/README.md — main README: platforms, packages, tools, warnings.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/language.md — syntax, types, visibility, generics, closures.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/ownership.md — ownership, views, call-site rules, linear types, clone ladder.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/effects.md — `needs`/`fails`/`provide`, `?`, `try/catch`, `defer`, diagnostics.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/concurrency.md — scopes, tasks, channels, Mutex, Shared, atomics, WASM limits.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/packages.md — `package.blood`, `workspace.blood`, `caps`/`grants`, `blood pkg`, toolchain pinning.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/traps.md — traps, refusals, "Not here yet" gaps.
- https://github.com/anomalyco/blood/blob/dev/.github/SECURITY.md — scope, "what Blood does and doesn't protect", unaudited crypto list.
- https://github.com/anomalyco/blood/blob/dev/pkg/README.md — list of first-party packages and "early" markers.
- https://github.com/anomalyco/blood/blob/dev/apps/README.md — all CLI apps; https://github.com/anomalyco/blood/blob/dev/apps/blood-tools/README.md — five shimmed tools.
- https://github.com/anomalyco/blood/blob/dev/docs/targets.md — supported targets and their status.
- https://github.com/anomalyco/blood/issues/2186 — open request for a 1.0 roadmap and governance (no public roadmap exists).
- https://discord.gg/blood-lang — official Discord linked from blood-lang.org.
- https://useblood.dev/projects — **[secondary]** community project directory (392 entries) and official tool index.
- https://blood.school/ — **[secondary]** interactive Blood lessons and in-browser playground.
- https://thebookofblood.org/ — **[secondary]** independent community book.
- https://www.bitdoze.com/blood-programming-language — **[secondary]** hands-on review of 0.0.22 on Ubuntu 24.04.
- https://github.com/jkindrix/blood — **[secondary/unverified]** third-party fork with SPECIFICATION.md and algebraic-effects docs; not official.

## Open questions

1. **What are the exact ownership-checker gaps?** SECURITY.md says some unsafe programs are accepted, and releases mention fixes, but no public list of open holes exists.
2. **When is the cryptography/TLS audit planned?** No public date; issue #2186 asks for it.
3. **What is the 1.0 roadmap and timeline?** None public. Issue #2186 is open with no maintainer answer in the data reviewed.
4. **How stable is the `needs`/`fails`/`provide` API between releases?** Each release changes std/pkg APIs (`http.Pool` removed in 0.0.24, `with_try` removed in 0.0.21). Pin exact versions and expect churn.
5. **How does `http`/`grpc`/`quic` behave under load, slow clients and hostile input?** No public benchmarks or fuzzing results for server performance were found.
6. **What is the bootstrap chain and trust story for the compiler?** Release notes mention a 3-stage bootstrap and a public `compiler-release.yml` workflow; v0.0.19 archives were built by private CI and "not byte-for-byte reproducible". Current reproducibility status is **[unverified]**.
7. **Are the five CLI tools bundled with the compiler archive, or installed separately?** `blood-tools` distributes via Homebrew/AUR/anoma.ly; the archive contents were not inspected.
8. **Is the website changelog generated automatically?** It lagged v0.0.24 by one release on the research date.
9. **Are the performance claims (2.37x ripgrep, 15x jq, smaller WASM) third-party verified?** They are project self-benchmarks on the official site. **[unverified]**
10. **What is the difference between the official language and the `jkindrix/blood` fork's algebraic-effects story?** The official docs use services + `provide` layers, not `effect`/`handler`. Confirm before using any third-party tutorial.

## Recommendations for Coagulate

1. **Do not target Blood for a production server now.** Use it for a prototype or spike only, with a hard fallback (Rust, Go, Java, or C++ server stack) if the rewrite stalls.
2. **Pin the toolchain exactly.** Put `toolchain: "0.0.24"` in `workspace.blood`, commit `package.lock`, and run `blood pkg lock`. Never use `latest` in CI. Re-pin only after reading `UPGRADE.md`, `api-diff.txt` and running `blood rewrite --to <new> --from <old>`.
3. **Terminate TLS in front of Blood.** Run Caddy, nginx, HAProxy or Cloudflare in front and keep `pkg/tls`/`pkg/http/tls` out of the critical path until an audit exists. Keep the Minecraft client protocol and the admin/HTTP API behind that proxy.
4. **Design around the gaps from day one.** Use `needs { std.sys.Net, std.sys.Fs, std.sys.Clock }` and `fails { ... }` on all I/O. Provide `std.sys.MemFs`, `Clock.Fixed` and loopback HTTP in tests. Use `std.SecureMap` for untrusted player-supplied keys. Expect to audit every ownership-heavy module by hand and to write tests for memory-safety edge cases.
5. **Keep the server as a workspace of small packages.** For example: `protocol`, `world`, `entity`, `net`, `auth`, `admin`. Set `caps` in every package's `package.blood` (only then is it enforced), and give the protocol parser `caps: []`. Limit `allow_ffi` to nothing initially.
6. **Use structured concurrency deliberately.** One `scope` per connection or per tick, `with_timeout` on every external call, and avoid `Semaphore.acquire`/`Latch.wait` where cancellation matters. Do not depend on WASM targets for the server.
7. **Prefer `http` + `@derive(http.Api)` for the admin API only after a spike.** HTTP/1.1 and HTTP/2 servers, WebSockets and `grpc` exist, but check them against your load profile before committing. Minecraft's TCP protocol is binary, so plan to use `std.sys.Net` directly and treat the HTTP packages as optional.
8. **Add a repository-level compatibility guard.** Record the exact compiler version and commit SHA, keep a smoke benchmark and `blood test` in CI, and budget time for a breaking-change migration every time you bump the toolchain.
9. **Track issue #2186 and the Discord.** Ask the maintainers about the 1.0 roadmap, the open ownership-checker gaps and the TLS audit plan before any larger investment.
10. **Do not rely on non-official documentation for language semantics.** Learn from `blood-lang.org`, `blood guide`, `docs/guide/` and `skills/blood/`. Treat community books, forks and cheatsheets as introductions only.
