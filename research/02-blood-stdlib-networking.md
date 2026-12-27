# 02 — Blood standard library for servers: sockets, async I/O, effects, concurrency

**Status:** research note for Coagulate (Minecraft Java Edition server rewrite in Blood)
**Date:** 2026-12-26
**Sources read:** primary sources in `anomalyco/blood` on the `dev` branch (raw files fetched 2026-12-26). Latest GitHub release shown is `v0.0.24`. Some docs reference `v0.0.23`.
**Labels:** **[V]** = verified in Blood source/docs. **[X]** = external fact (Minecraft protocol, general systems knowledge). **[?]** = not verified.

---

## Summary

Blood's standard library is much stronger for server work than its "pre-alpha" label suggests, but it gives you *primitives, not a server runtime*.

- **Capabilities are the architecture.** Networking, polling, the clock, the filesystem, DNS, signals, randomness and the scheduler are all `service`s that functions list in `needs { ... }`, with machine layers supplied at `main` via `provide { ... }` and replaceable in tests (**[V]**). Effect rows are resolved at compile time, so a library function cannot open a socket or read a file without the caller knowing.
- **There is no `async`/`await` and no async socket API in `std`.** Socket calls in `std.sys.Net` are ordinary functions that either block the calling thread or are driven by a readiness loop you own. The scalable path is an explicit reactor built on `std.sys.Poll` (`epoll` / `kqueue` / `WSAPoll`), or optionally Linux `io_uring` through `std.sys.Uring`, with a timer heap and a cross-thread `Waker`. That is exactly how the first-party `pkg/http` server works (**[V]**).
- **Structured concurrency is built in.** `scope`, `fork`, `all`, `race`, `race_ok`, `with_timeout`; linear `Task<T,E>` handles; cancellation tokens; channels, mutexes, atomics, `Shared<T>`, `WaitFlag`; a work-stealing `PoolTasks` layer (**[V]**). Blocking I/O in tasks is limited by a carrier cap of roughly **254 (1–16 CPUs) to 510 (32 CPUs)** runnable slots, each reserving an **8 MiB stack**; the docs explicitly say *"For many concurrent sockets, prefer `std.sys.Poll`"* (**[V]**).
- **Timers are adequate for a 20 TPS loop.** `std.sys.Clock` gives monotonic nanoseconds and a blocking sleep (about microsecond resolution natively); `std.sys.TimerHeap` + `Poll.wait_timers` give a per-loop deadline queue with no extra thread or kernel timer object (**[V]**). There is no global timer service and no built-in tick scheduler.
- **Files and sockets are separate worlds.** `io_uring` support covers sockets only (`accept`, multishot `recv`, `send`, `poll`, timeouts, cancels). File I/O in `std.sys.Fs` is blocking; use a bounded worker pool or `mmap_ro` for large reads (**[V]**).
- **Everything Minecraft-specific is missing.** No NBT, no Anvil/region files, no Minecraft packet codec, no VarInt in Minecraft's exact form, and no AES/CFB8 or RSA key exchange. Zlib, SHA-1/SHA-256, HMAC, JSON, UUID and zstd are present (**[V]**).
- **Sharp edges are real.** Runtime traps (bounds checks, overflow, UTF-8 slicing) end the whole process with exit code 101; there is no per-connection trap isolation. TLS and crypto are unaudited. There is no `Drop`, no `dyn`, and no backward-compatibility promise before 1.0 (**[V]**).

**Bottom line for Coagulate:** Blood can host a Minecraft server architecture cleanly, but Coagulate must write its own network reactor (copy the `pkg/http` reactor design, not its HTTP code), its own protocol/crypto layer, and its own tick scheduler. Budget for those as first-class components.

---

## Key findings

### 1. How typed effects model I/O and concurrency

**Services and `needs`.** The declaration form is `fn f(x: T) -> U needs { S } fails { E }` (**[V]**, `docs/guide/effects.md`). A service is an open interface you obtain only by listing it. Relevant services:

| Service | Purpose | Layer bundle in `std.sys.Host`? |
| --- | --- | --- |
| `std.sys.Net` | TCP/UDP sockets, listen, accept, connect, send/recv, shutdown | Yes (`Net.Live`) |
| `std.sys.Poll` | Readiness queue: `epoll` / `kqueue` / `WSAPoll`, plus `Waker` | Yes (`Poll.Live`) |
| `std.sys.Fs` | Whole-file and descriptor file I/O, directories, mmap | Yes (`SystemFs`) |
| `std.sys.Clock` | Monotonic `now()`, wall clock, time zone, `sleep()` | Yes (`Clock.Live`) |
| `std.sys.Dns` | Blocking `getaddrinfo` wrapper | Yes (`Dns.Live`) |
| `std.sys.Signals` | Signal watching (Ctrl-C, TERM) | Yes (`Signals.Live`) |
| `std.sys.Random` | Randomness | Yes (`Random.Live`) |
| `std.sys.Unix` | Unix-domain sockets | Yes (`Unix.Live`) |
| `std.sys.Process` | Process info, spawning | Yes (`SystemProcess`) |
| `std.tasks.Tasks` | `scope`/`fork`/`join`/`cancel` runtime | **No.** Provide `std.tasks.PoolTasks` by name; `main` leaves `Tasks` out of its `needs` |
| `std.sys.Threads` | Dedicated joinable OS threads | **No.** Gated by `.Scheduler`, not in `Host` |
| `std.sys.Uring` | Linux `io_uring` ring (not a service; linear value built from a listener) | No (optional, probe first) |
| `std.sys.Caps` | Runtime probe of optional kernel features (`IoUring`, `Epoll`, `Iocp`, …) | Not in `Host` |

Sources: `std/sys/host.blood` (`layer std.sys.Host = { ... }`), `std/sys/thread.blood`, `std/tasks.blood`, `std/sys/caps.blood` (**[V]**).

**Packages carry capability ceilings.** `pkg/http/package.blood` declares `caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler]` and per-dependency `caps` (**[V]**). A Coagulate package can be audited for "can this code touch the network?" at the manifest level.

**Errors are typed values, not panics.** `fails { std.sys.IoError }` with `IoKind` variants including `WouldBlock`, `TimedOut`, `BrokenPipe`, `UnexpectedEof`, `Invalid`, `Other { code }`; `?`, `??`, `try { } catch { }` handle them (**[V]**, `std/sys.blood`, `docs/guide/effects.md`). Runtime traps are the separate, fatal category (section 10).

**Testing is the payoff.** `provide` swaps machine layers for in-memory or deterministic ones without touching calling code: `std.sys.Poll.Test`, `std.sys.MemFs`, `std.sim.Net` (plus `std.sim.Fs`, `std.sim.Env`), `std.sys.Dns.Memory`, `std.sys.Clock.Fixed`/`Clock.Test`, and `std.tasks.Tasks.Deterministic` under the VM engine (**[V]**, `std/sys/README.md`, `docs/guide/testing.md`, `docs/guide/concurrency.md`).

### 2. TCP and UDP sockets (`std.sys.Net`)

`std.sys.Net` is a `shareable service` with default layer `Net.Live` (POSIX sockets on Linux/Darwin, Winsock2 on Windows). Verified operations (**[V]**, `std/sys/net.blood`):

| Area | Operations |
| --- | --- |
| Create / listen | `socket(family, kind)`, `listen(addr, ListenOptions) -> Fd`, `local_port(fd)`, `bind`, `connect_fd` |
| Accept | `accept` (blocking), `accept_nonblocking` (sets non-blocking, returns `WouldBlock` when none) |
| Connect | `connect(addr, timeout: Option<Timespec>)`, `connect_start(addr) -> TcpConnectStart` (non-blocking), `connect_finish(fd)` |
| Stream I/O | `send(fd, [u8])` (all-or-nothing; writes through), `send_from(fd, Bytes, from) -> u64` (one partial write), `send_vectored2`, `try_sendfile_os`, `recv_upto(fd, mut Bytes, max) -> u64`, `readable(fd)`, `shutdown_write` |
| Datagram I/O | `send_to`, `recv_from`, `set_broadcast`, `set_mark`, `join_multicast_v4` |
| Options | `set_nonblocking(fd, on)`, `set_v6_only`, `ListenOptions { reuse_addr = true, reuse_port = false, backlog = 128, v6_only }` |
| Lifecycle | `close(move fd)`, `Net.close_quiet(move fd)`, `native_fd(fd) -> Option<NativeSocketFd>` |

Important details (**[V]**, doc comments in `std/sys/net.blood`):

- Accepted and connected TCP sockets get `TCP_NODELAY` automatically. `send`/`send_from` suppress `SIGPIPE` (`MSG_NOSIGNAL` / `SO_NOSIGPIPE`), so a write to a closed peer fails `EPIPE` and does not touch the process-wide signal.
- `send` on a **non-blocking** socket can send part of the buffer and then fail `WouldBlock` *without saying how much went out*. The doc says to use `send_from` there. A reactor must track its own write offset and never call `send` on non-blocking descriptors.
- `recv_upto(fd, mut into, max_bytes)` appends into a `Bytes` buffer (no separate scratch-to-copy step).
- Errors from `listen`, `connect`, `connect_start` and `bind` carry the address in `IoError.path`.
- WASM has no sockets (`ENOSYS`), so a WASM build cannot be a network server.
- `std.sys.Net` is raw sockets only. There is no buffered stream, TLS wrapper, or framing helper in `std`. TLS lives in `pkg/tls` (sans-I/O) and `pkg/tls/io`; the `pkg/tls` README warns it is **early pre-alpha and unaudited** (**[V]**).

### 3. Non-blocking and "async" I/O: Poll, Uring, and what tasks can and cannot do

**`std.sys.Poll`** (**[V]**, `std/sys/poll.blood`, `docs/guide/perf.md`):

- One owned `Poller` per caller. The service registers descriptors under your own `Token` (a `u64` tag returned unchanged by the kernel), so a ready event names the connection or timer directly with no lookup map. `Interest` flags: `Readable`, `Writable`, optional `Edge` (edge-triggered).
- Linux backend is `epoll` using nanosecond `epoll_pwait2` with a transparent fallback on older kernels; Darwin is `kqueue` (`kevent64`); Windows is `WSAPoll`. `Poll.Test` is an in-memory layer for tests.
- Wait batch: 64 events by default; `Poll.Live` uses 512 on Linux (`batch_capacity()`).
- `Poller.waker(token)` returns a `Waker` (`eventfd` on Linux, `EVFILT_USER` on Darwin) so another thread can wake the loop; `Waker.share()`/`release()` manage its refcount. This is the cross-thread doorbell a tx queue from the tick thread would use.
- A wait ends early when the task scope is cancelled (the queue's own wake channel fires), before any `Waker.wake` call.

**`std.sys.Uring` (Linux only)** (**[V]**, `std/sys/uring.blood`):

- Single-threaded completion ring: `IORING_SETUP_SINGLE_ISSUER | DEFER_TASKRUN` when supported, fallback `COOP_TASKRUN`, then plain. SQ 512 entries, CQ 2048 entries.
- Registered provided-buffer ring: **128 buffers × 16 KiB**. Operations: `push_accept`, multishot `push_recv_mshot`, `push_send`, `push_poll_mshot`, `push_poll_wake`, `push_timeout`, `push_cancel_{raw,recv,accept,send,any}`, `submit_and_wait`, `pop_cqe`, `commit_cq`, `recycle_buf`.
- `Uring.open(listener)` returns `None` on non-Linux, under non-native `Net` layers, when `io_uring_setup` is blocked (default Docker seccomp, older kernels), or when `PBUF_RING` is unsupported. Callers must fall back to `Poll`.
- **Socket-only.** There are no file-read/write SQEs. The 128-buffer ring also means io_uring cannot keep thousands of multishot receives armed at once; the `pkg/http` io_uring reactor works around this by waiting with `push_poll_mshot` on every connection (zero pbuf slots pinned) and doing a non-blocking `recv_upto` when readable (**[V]**, `pkg/http/server/uring_reactor.blood`).

**What tasks do (and do not) give you** (**[V]**, `docs/guide/concurrency.md`, `std/tasks.blood`):

- `fork { ... }` creates a job on the `PoolTasks` work-stealing pool; `join` waits on that task's own scope. A thread about to park (channel, mutex, `WaitFlag`, `Poll.wait`, `Signals.wait`, or a join out of its own work) **lends its token to a carrier** while one is available. Channels, `Mutex`, and "most `std.sys` waits" lend their token.
- The ceiling is `Tasks.carrier_limit()`: about `max(256, 16 × CPUs) − 2` slots up to 4096; the docs quote ~254 on 1–16 CPUs and ~510 on 32 CPUs. **Each carrier reserves an 8 MiB stack.** Values `std.os`, `Bytes.read_from_fd` and C calls generally do **not** lend the token.
- `Tasks.width()` is the runnable parallelism (CPU count by default, settable with `BLOOD_THREADS`, 1..4096).
- The doc's own guidance: *"For blocking work, choose a modest `scope(max_concurrency = N)` or fixed worker count… For many concurrent sockets, prefer `std.sys.Poll`."*

So the model is **thread-per-blocked-task with token lending up to a few hundred**, not goroutines or green threads. Thousands of connections need a reactor. (The VM's cooperative fibers are a test engine, not the production runtime: natively `Tasks.Deterministic` runs forks inline.)

**`std.sync.IoSlot` and `wait_any`** (**[V]**, `std/sync/io_slot.blood`, `std/sync/wait_any.blood`) are the low-level "wait for the first of several sources (descriptors, deadlines, inboxes, channel receives) or cancellation" machinery behind `with_timeout`, `race` and channels. An `IoSlot` also backs a pool worker's event-loop turn. This is the closest thing to a generic event-loop primitive in `std`; it is lower level than `Poll`.

### 4. Structured concurrency, threads, channels

**Scopes and tasks** (**[V]**, `docs/guide/concurrency.md`):

- `scope { ... }` joins every child on exit. `scope(max_concurrency = N)` bounds children (literal `N`; use `std.tasks.for_n_bounded` for a runtime limit).
- `all { a(), b() }` cancels siblings on first failure; `race` takes the first result and cancels/joins the rest; `race_ok` waits for the first success; `with_timeout(d) { ... }` raises `std.tasks.Timeout`.
- Cancellation is **cooperative and scope-bound**. Cancelling wakes `sleep`, `CancelToken.wait`, `WaitFlag.wait_cancel`, channel `send`/`recv`, and — except on VM fibers — `wait_any`. Waits on `std.sys.Net`/`std.sys.Unix` sockets normally stop too, failing with `IoError` whose kind is `Other { code: ECANCELED }`; **calls inside `defer`/`errdefer` are not cancellable**. `Semaphore.acquire` and `Latch.wait` are not woken by cancel; use their `_timeout` variants.

**Threads** (**[V]**, `std/sys/thread.blood`):

- `std.sys.Threads` is a separate, sealed service for dedicated joinable OS threads outside the pool. `Thread.spawn` requires an entry that captures **zero locals** and uses only `shareable` ambient services backed by stateless layers (plus `Tasks`). `Thread<T>` is returned and joined explicitly. A trap in a thread aborts the process in standalone executables.
- `Threads` is excluded from `std.sys.Host` and gated by the `.Scheduler` capability. Long-lived reactor shards would either run on these threads or be forked as long-lived tasks on the pool.

**Channels and synchronization** (**[V]**, `docs/guide/concurrency.md`, `std/sync/*`):

- `std.sync.Channel<T>` is a **linear** MPMC FIFO for `T: ?Discard + std.Portable`; `Channel.new(cap)` with `cap == 0` meaning unbounded. `try_send` returns `.Full { item }` or `.Closed { item }`; `send`/`recv` block and answer "closed" in a cancelled scope. Sinks (`ch.sink()`, `Sink.share`) let many producers feed one consumer; `Sink.release` closes when the last sink goes.
- `std.sync.Mutex<T>` (inline, zero-heap, linear; re-entry or poison traps, a failure unlocks), `std.sync.Shared<T>` (linear atomic reference count; `share()` for forks; `new_mutex`/`with_mutex` for shared state), `Atomic<T>` (inline `Portable + Shareable` ints/bools with `Ordering`), `Semaphore`, `Latch`, `Barrier`, `WaitFlag` (a no-file-descriptor signal with `wait_timeout`), `CachePadded<T>`.
- `par_map`, `par_for`, `par_map_dynamic` (work-stealing), `par_for_chunks_mut` run CPU work across pool workers. Workers reach only `shareable` services and state.

### 5. Timers and a 20 TPS tick loop

Available timer tools (**[V]**):

| Tool | What it does | Fit for a tick loop |
| --- | --- | --- |
| `std.sys.Clock.now() -> u64` | Monotonic nanoseconds | Yes; measure tick start/end and deadline arithmetic |
| `std.sys.Clock.sleep(Duration)` | Blocks the thread "for at least about `d` (microsecond resolution natively)"; zero or less returns at once; cancelled by scope when used through tasks | Yes for a dedicated tick thread |
| `std.tasks.sleep(d) -> () fails { Cancelled }` | Cancellable sleep on a task (virtual time under VM fibers) | For timeouts inside tasks |
| `std.sys.TimerHeap` | Indexed 4-ary min-heap, one optional absolute `u64` deadline per caller-owned slot; O(log n) arm/move/cancel, O(1) next; equal deadlines fire in slot order | Per-reactor deadlines (keep-alive, read timeouts, tick events) |
| `std.sys.Poll.wait_timers(poller, timers, out, timeout_ns)` | Bounds a poll wait by the earliest deadline and reports due timers as ordinary `PollEvent`s tagged `timer_token(slot)` | Yes: one loop with no extra thread or `timerfd` |
| `pkg/http` `TimerWheel` | 2-tier 64 × 250 ms timing wheel for per-connection deadlines | Reference implementation; HTTP-internal |
| `pkg/schedule` | Pure schedules (retry, repeat, cron, jitter) and runners over `Clock` | Useful for restarts/backups/cron-like jobs, not per-tick |

There is **no** global timer service, no `setInterval`, and no tick scheduler in `std`. The tick loop is yours: read `Clock.now()`, run tick work, compute the next 50 ms boundary, and sleep the remainder (or let a reactor's `wait_timers` deadline be the next tick). `std.sys.Clock` is a fakeable service, so tick timing and catch-up logic can be tested deterministically with `Clock.Test` (**[V]**).

### 6. File I/O (`std.sys.Fs`)

Verified surface (**[V]**, `std/sys/fs.blood`): whole-file `read`, `read_into`, `read_text`, `write`; directories `list`, `make_dir_all`, `remove_tree`, `rename`, `remove`, `stat`, `exists`; descriptor calls `open(path, OpenHow) -> Fd`, `read_some`, `write_all`, `read_at`, `write_at`, `truncate`, `size`, `sync(fd, SyncMode)`, `lock`, `close(move fd)`; `copy_file_with`; `mmap_ro_os`/`mmap_ro_fd` (private read map, for files nobody else writes) and `mmap_shm_ro_fd` (shared). Every call retries `EINTR`; a failed call closes any descriptor it opened.

**All of these block.** `io_uring` does not cover files, and there is no async file layer (**[V]**). The `perf` guide recommends `mmap_ro_os`/`mmap_ro_fd` for read-heavy immutable files. For Coagulate this means chunk load/save, player data, and region-file compaction belong on a bounded worker pool, not on the tick thread or a network shard. `std.fs_ops` adds `write_atomic`, `walk_dir`, `TempFile`, and `ensure_parent` (**[V]**).

### 7. Byte buffers, codecs and compression

**Buffers** (**[V]**, `docs/guide/bytes.md`):

- `str` (24 bytes, ≤23 bytes inline), `Vec<u8>`, `[u8]` views, and `std.bytes.Bytes` (growable byte buffer; `with_capacity`, `zeroed`, `push_byte`, `push_bytes`, `push_u64`, `push_hex`, `clear()` keeps capacity, `consume(count)` drops a prefix in O(1) for the whole buffer, `slice_mut`, `view_range`, `into_vec()` zero-copy, `write_spare`). `bind` has `ByteSink`; `Bytes` has `read_from_fd` (blocks, keeps the task token).
- `std.bytes.Reader.new(src)` borrows a `[u8]`, is `Copy`, zero-allocation: `u8()`, `u16_le/be`, `u32_le/be`, `u64_le/be`, `take(n) -> Option<[u8]>`, `skip(n) -> Option<()>`, `pos()`, `remaining()`. Failed `take`/`skip` leave the cursor unchanged.
- `std.bytes.Writer.new()` / `with_capacity`: `push_u8`, `push_u16_le`, `push_u32_be`, `push_u64_be`, `push_bytes`, `push_hex`, `view_of()`, `into_vec()`.
- Framing is manual: write a placeholder length, append payload, patch with `put_u32_be(at, len)` (the guide shows this idiom).
- `std.io.FdLineReader` is the only buffered-reader helper: blocking line reads over an `Fd`, plus `try_next_line_bytes` that drains a non-blocking descriptor and returns `NeedMore` on `EAGAIN`. It is line-oriented, not a general stream buffer.

**Encodings that matter for Minecraft** (**[V]** unless marked):

| Need | Blood has | Gap |
| --- | --- | --- |
| Unsigned/signed LEB128 | `pkg/binfmt`: `read_uleb128`/`read_sleb128` on `SpanCursor`, `push_uleb128`/`push_sleb128` on `ByteSink` | Minecraft VarInt/VarLong are this family, but with protocol-specific limits: **max 5 bytes** for VarInt, **packet length VarInt max 3 bytes**, packet max `2^21 − 1 = 2,097,151` bytes, and over-long encodings at ≤3 bytes are allowed **[X]** (minecraft.wiki protocol pages). Write a dedicated checked codec. |
| Canonical varint + ZigZag | `bind.Pack` (`bind.varint_len`, `bind.put_u64_varint`, `bind.reader`, `bind.finished`) | **Not** Minecraft-compatible: ZigZag applies to all `i8`–`i64`, and the encoding rejects non-canonical forms. Do not reuse for packets. |
| zlib / deflate / gzip | `std.compress.deflate`: `deflate_zlib_level_into`, `inflate_zlib_into`, `inflate_zlib`, raw DEFLATE, gzip; hard `max_out` bound on every decoder; `CompressScratch` reusable scratch | Present and bounded. Whole-buffer API, which fits Minecraft's per-packet zlib above a threshold. |
| zstd | `std.compress.zstd` (decode + encode) | Speaks the wire format, not what Java Edition uses |
| Hashes / MACs | `std.crypto`: `sha1`, `sha256`, `sha512`, `md5`, `hmac`, `hkdf`, `pbkdf2`, BLAKE2/3, ChaCha20-Poly1305, AES-GCM, X25519, Ed25519 | Sufficient for offline-mode UUIDs (MD5 of `OfflinePlayer:<name>` **[X]**), Mojang hasJoined server hash (SHA-1 **[X]**), and Velocity modern forwarding (HMAC-SHA256 **[X]**). Crypto is unaudited. |
| AES/CFB8 | **Not present.** `std.crypto.aes` is an internal core backing AES-GCM; its only public items are key/block-length constants. No file or symbol matches "cfb". | Minecraft Java login encryption is AES-128/CFB8 with the shared secret as both key and IV **[X]** (minecraft.wiki Encryption). Must be written in Blood or reached through FFI. |
| RSA key exchange | No RSA in `std.crypto`. `pkg/tls` deals with RSA-PSS *signing* and X.509 parsing, not PKCS#1 v1.5 *decryption* or key generation (**[?]** for any hidden public helper) | Minecraft login needs a 1024-bit RSA keypair and PKCS#1 v1.5 decryption of the shared secret and verify token **[X]**. |
| JSON | `std.json` with `@derive(std.Json)` | Present |
| NBT, Anvil (`.mca`), chunk format, Minecraft packet IDs | Nothing in the repo (no path contains nbt/anvil/minecraft/chunk) | All to be written. |
| UUID | `std.uuid` | Present |

**Third-party note.** A blog deep-dive (`essamamdani.com`) and the HN thread repeat the project claims; a separate blog (`clankerblog.com`) says effects use `setjmp`/`longjmp` and that "there is no async or generators yet". That matches what the std source shows (no async syntax; traits cannot be `dyn`), but treat that blog as secondary and possibly stale **[?]**.

### 8. Reference architecture already in the repo: `pkg/http`

`pkg/http` is the best available blueprint for a Coagulate network layer. It is HTTP, so the code is not directly reusable for Minecraft packets, but its structure is precisely the "thousands of connections" pattern the task asks about (**[V]**, `pkg/http/README.md`, `pkg/http/server/*.blood`):

- **`Reactor`** (Poll backend): one thread, non-blocking listener, each accepted descriptor gets a dense slab slot and is registered under that slot's token; a turn touches only descriptors the queue reported and deadlines that came due. Deadlines live in one `TimerWheel`; `Reactor.wait` sleeps until the earliest one. `Transport` is a small trait (`accept`, `read`, `write`, `shutdown_write`, `close`) so the reactor logic is testable against `Poll.Test` and simulated transports.
- **io_uring reactor** (Linux): used by default when `Net.native_fd` succeeds and `Poll.open` is kernel-backed; falls back to the Poll reactor when `Uring.open` returns `None`. Uses poll-multishot plus non-blocking `recv_upto` to respect the 128-slot provided-buffer ring, recycles buffer ids immediately, and does cancel-before-close with generational slot ids.
- **Offload to workers**: `OffloadGate` (lock-free atomic ceiling, default `max_in_flight = 64`) plus a bounded `std.sync.Channel` and a `Waker`; excess requests are shed immediately with `503 Service Unavailable` + `Retry-After` *before* touching the task pool. `WorkerPool` runs handlers on `std.tasks.Tasks` workers (default 4) inside a `scope`; `WorkerLane.None` degrades cleanly. The docs are explicit that single-threaded reactor shards must keep blocking work (DB, filesystem, hashing, codecs) off the readiness loop.
- **Graceful shutdown**: `ServerHandle.shutdown`, drain deadlines (`drain_ms`, default 5 s), `Signals` watchers, and `ServerHandle.wait` built on `WaitFlag`.
- It also shows the costs: `Exchange` is deliberately **not** `shareable` so a reactor handler can keep local caches without a `Mutex`; handles that cross threads are `Shared`/`linear` and need explicit `share`/`release`.

### 9. Gap analysis for a Minecraft server

| Minecraft server need | Blood today | Gap / work for Coagulate |
| --- | --- | --- |
| Accept thousands of TCP connections | `Net.listen`/`accept_nonblocking`, `Poll` (`epoll`/`kqueue`), optional `Uring`, slab/token pattern, `Waker` | Write a Minecraft reactor (Poll first, Uring later). Do not rely on blocking task-per-connection: ~254–510 carrier slots and 8 MiB stacks. |
| Per-connection read/write buffering, packet framing | `Bytes`, `Reader`, `Writer`, `send_from`/`recv_upto` | No `ByteBuf`-style pooled buffer or pipeline abstraction; build one (per-slot `Bytes` with retained capacity, length-prefix state machine). |
| 20 TPS tick loop | `Clock.now`, `Clock.sleep`, `std.time.Duration`, `TimerHeap` | Write the tick scheduler: 50 ms boundaries, catch-up cap, overrun metrics, next-tick deadlines in the reactor/timer heap. |
| Timers (keep-alive, timeouts, cooldowns, scheduled tasks) | `TimerHeap` + `Poll.wait_timers`, `tasks.sleep`, `with_timeout`, `pkg/schedule` | Per-reactor heap or wheel; no global timer service to plug into. |
| World state shared between tick thread and network shards | `Shared<T>`, `Mutex<T>`, `Atomic<T>`, `Channel<T>`, `WaitFlag`, `IoSlot` | Prefer single-writer tick thread + bounded channels (request/response) over fine-grained locking; channels are linear and need explicit close/drain discipline. |
| Chunk load/save, region files | `Fs` blocking calls, `mmap_ro_fd`, zlib, `Fs.lock` | No Anvil reader/writer, no async file I/O. Worker pool + mmap for read-only region snapshots; bounded admission; atomic writes via `fs_ops.write_atomic`. |
| Packet codec (VarInt/VarLong, strings, NBT, positions, UUIDs) | `std.bytes`, `binfmt` LEB128, `std.uuid` | Minecraft VarInt rules, string cap (n×3 bytes / 32767 chars **[?]**), NBT (network and disk variants), slot/component data. All new. |
| Compression above threshold | zlib in `std.compress.deflate` with `max_out` bounds and scratch reuse | Present. Verify inflate of untrusted data stays bounded and returns typed errors (it fails `Error`, not a trap). |
| Login encryption (AES/CFB8), RSA key exchange, Mojang session auth | AES-GCM core (not exposed as a block cipher), SHA-1, HTTP client (`pkg/http`) | **Missing.** Either implement AES-CFB8 + RSA PKCS#1 v1.5 over safe Blood (blocked partly by private AES core), or use FFI/C shim with `allow_ffi` (as `pkg/quic` does), or run behind a proxy that terminates encryption (Velocity modern forwarding: HMAC-SHA256 available). |
| Hostile-input safety | Checked arithmetic (traps), `Option` readers, `checked_add`, typed `fails` | Traps kill the process (exit 101), they are not catchable. Every decoder path from client bytes must avoid trap-capable operations on unvalidated numbers (slicing `d[a..b]`, `+`, casts that wrap). Fuzz decoders with `verify.property` under the VM engine. |
| Observability | `std.log`, `pkg/metrics`, `pkg/otel`, `std.perf` | Present; adapt to tick timing (time per tick, per packet type, per chunk). |
| Graceful shutdown and reload | `Signals`, `ServerHandle` pattern, `WaitFlag`, drain deadlines | Build the equivalent of `ServerHandle` for the game server (save players/chunks within a drain budget). |
| Cross-platform servers | Linux `epoll`/`io_uring`, macOS `kqueue`, Windows `WSAPoll` | Windows has no `IOCP` for sockets in the Poll path (`Cap.Iocp` exists in `Caps` but the fallback text for sockets is `WSAPoll`). Treat Windows as second-class **[?]** for throughput. |

### 10. Risks and sharp edges (all **[V]** unless noted)

1. **Traps are fatal.** Bounds checks, integer overflow (still on in release builds), `utf8_boundary`, contract violations and `assert` in non-test code trap. Built programs exit **101**, the runtime prints to stderr and **skips `defer` and graceful drain**; open connections close. In `pkg/http` a trap in any handler "exits the entire server process… even on a WorkerPool". There is no `catch_unwind`.
2. **No `Drop` trait.** Linear handles (`Fd`, `Uring`, `Channel`, `Task`) must be consumed explicitly; use `defer close(move fd)`. Abandoned linear handles on an unwind are not closed by user code.
3. **Cancellation has holes.** Socket waits in `defer`/`errdefer` are not cancellable; `Semaphore.acquire` and `Latch.wait` ignore cancel. On WebAssembly a `Channel.recv` that needs a later task never returns, even inside `with_timeout`.
4. **Blocking calls inside a reactor turn stall everything.** `Fs`, DNS (`getaddrinfo`), `Net.send` on a non-blocking socket, compression on huge inputs, and task joins on reactor-owned state all break the single-threaded shard invariant.
5. **Pre-alpha churn.** README: "early pre-alpha and will change a lot, with no backward compatibility before 1.0." The ownership checker has known gaps (`.github/SECURITY.md`), and cryptography and TLS are unaudited. No imports (full paths only), no `dyn` traits, no associated types, no generic trait methods, no `String` type.
6. **Uring limits.** 128 provided buffers × 16 KiB, SQ 512, single-threaded ring, Linux only, frequently unavailable in containers. The Poll path is the baseline; Uring is an optimization.
7. **Trait objects absent** means heterogeneous connection pipelines need enums or services-with-layers rather than `Box<dyn Pipeline>`.

---

## Diagrams

### Coagulate target architecture over Blood services

```mermaid
flowchart LR
    subgraph Main["main: provide std.sys.Host, std.tasks.PoolTasks, std.sys.Threads.Live"]
        direction LR
        subgraph NetShards["Network shards (1 OS thread each)"]
            R1["Reactor shard 0<br/>std.sys.Poll.Live (epoll/kqueue)<br/>slab + tokens + TimerHeap"]
            R2["Reactor shard N<br/>optional std.sys.Uring"]
        end
        subgraph Game["Game core"]
            TICK["Tick thread<br/>20 TPS loop: Clock.now + Clock.sleep<br/>world state single writer"]
        end
        subgraph Work["Worker pool"]
            WP["std.tasks.PoolTasks<br/>bounded scope max_concurrency=N<br/>Fs chunk IO, zlib, NBT, auth HTTP"]
        end
    end
    C["Minecraft clients<br/>TCP"] --> R1
    C --> R2
    R1 -- "bounded Channel Inbound" --> TICK
    TICK -- "Waker / Channel Outbound" --> R1
    R2 --> TICK
    TICK -- "offload requests (bounded gate)" --> WP
    WP -- "completions via Channel + Waker" --> TICK
    WP -- "std.sys.Fs: read_at/write_at/mmap_ro" --> DISK[("Region files .mca")]
```

### One tick plus reactor turns (conceptual)

```mermaid
sequenceDiagram
    participant C as Clients
    participant RS as Reactor shard (Poll)
    participant T as Tick thread
    participant W as Worker pool (PoolTasks)
    C->>RS: bytes (non-blocking recv_upto into per-slot Bytes)
    RS->>RS: frame VarInt length + packet id, decode bounded fields
    RS->>T: send(Inbound) on bounded Channel
    RS->>RS: loop: Poll.wait_timers(earliest deadline), handle reads/writes
    loop every 50 ms
        T->>T: now = Clock.now(); run tick (world, entities)
        T->>W: fork chunk save/load (bounded, off tick)
        W-->>T: completion (Channel + Waker)
        T->>RS: send(Outbound) on bounded Channel; Waker.wake()
        T->>T: sleep until start + 50 ms (catch-up capped)
    end
    RS->>C: send_from(tx, offset) until WouldBlock; re-arm Writable
```

### Effect wiring for one shard

```mermaid
flowchart TB
    Main["main (needs nothing it provides)"] --> Host["provide std.sys.Host, std.tasks.PoolTasks"]
    Host --> ReactorFn["fn run_shard(...) needs Poll, Net, Clock, Channel, Tasks fails IoError"]
    ReactorFn --> Layer1["Poll.Live (epoll_pwait2 / kqueue / WSAPoll)"]
    ReactorFn --> Layer2["Net.Live (sockets)"]
    ReactorFn --> Layer3["Clock.Live"]
    Test["tests"] --> TestLayers["provide Poll.Test, std.sim.Net, Clock.Test, Tasks.Deterministic"]
    TestLayers -.-> ReactorFn
```

---

## Resources

### Blood primary sources (read on `dev`, 2026-12-26)

- https://github.com/anomalyco/blood — main repository; README, warnings (pre-alpha, unaudited crypto/TLS), platform support, batteries-included package list.
- https://blood-lang.org — official site; feature overview, checked examples, warning banner.
- https://blood-lang.org/llms.txt — machine-readable index of checked example files.
- https://blood-lang.org/concurrency.blood.txt — official structured-concurrency example (`service Network`, `all`, `race`, `race_ok`, `scope(max_concurrency = 2)`, `fiber_sleep`).
- https://blood-lang.org/changelog — release notes; entries on io_uring servers, Poll/gates and std changes (used for context).
- https://github.com/anomalyco/blood/blob/dev/docs/guide/effects.md — `needs`/`fails`/`provide`, layers, `?`, `try/catch`, `defer`/`errdefer`, diagnostic codes.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/concurrency.md — the definitive short reference for tasks, scopes, cancellation, channels, atomics, shared state.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/bytes.md — `Bytes`, `Reader`, `Writer`, framing, UTF-8, `bind.Pack`, `binfmt`.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/perf.md — `Poll` backends, `io_uring` fallback, `connect_start`, `mmap_ro`, `caps_snapshot`, budgets.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/traps.md — traps vs failures, "Not here yet" list (no `dyn`, no imports, no `String`).
- https://github.com/anomalyco/blood/blob/dev/docs/guide/ffi.md — `extern service`, `@export`, C builds, `allow_ffi`; how a C crypto/zlib shim would be integrated.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/testing.md — `provide` test layers, VM engine, `verify.property`.
- https://github.com/anomalyco/blood/blob/dev/std/sys.blood — `std.sys.Clock`, `IoKind`, `IoError`, process helpers.
- https://github.com/anomalyco/blood/blob/dev/std/sys/README.md — map of `std/sys` modules, test layers, `Host` notes.
- https://github.com/anomalyco/blood/blob/dev/std/sys/net.blood — `std.sys.Net` service, `ListenOptions`, `connect_start`, `send_from`/`recv_upto`, `TCP_NODELAY`, SIGPIPE handling.
- https://github.com/anomalyco/blood/blob/dev/std/sys/poll.blood — `Poller`, `Token`, `Interest`, `PollEvent`, `Waker`, `Poll.Live`/`Poll.Test`, batch sizes.
- https://github.com/anomalyco/blood/blob/dev/std/sys/uring.blood — Linux `io_uring` ring, 128 × 16 KiB pbuf ring, push ops, fallback conditions.
- https://github.com/anomalyco/blood/blob/dev/std/sys/timer_heap.blood — `TimerHeap`, `TIMER_SLOTS`, `timer_token`, `Poll.wait_timers`.
- https://github.com/anomalyco/blood/blob/dev/std/sys/thread.blood — `Threads`, `Thread.spawn`, restrictions (zero captures, stateless shareable services).
- https://github.com/anomalyco/blood/blob/dev/std/sys/fs.blood — `std.sys.Fs` (whole-file, fd, mmap) contract.
- https://github.com/anomalyco/blood/blob/dev/std/sys/host.blood — `std.sys.Host` layer bundle contents.
- https://github.com/anomalyco/blood/blob/dev/std/sys/caps.blood — `Cap` enum (`IoUring`, `Epoll`, `Kqueue`, `Iocp`, …) and fallbacks.
- https://github.com/anomalyco/blood/blob/dev/std/sys/dns.blood — `Dns` service, `Dns.Live` (getaddrinfo), `Dns.Memory`.
- https://github.com/anomalyco/blood/blob/dev/std/tasks.blood — `Tasks` service, `PoolTasks`, `carrier_limit()`, token lending rules, cancellation.
- https://github.com/anomalyco/blood/blob/dev/std/sync/channel.blood — `Channel`, sinks, send/recv semantics.
- https://github.com/anomalyco/blood/blob/dev/std/sync/io_slot.blood — `IoSlot`: slab of wait sources for event-loop turns and `wait_any`.
- https://github.com/anomalyco/blood/blob/dev/std/sync/wait_any.blood — wait for first of descriptors/deadlines/inboxes/channels or cancel.
- https://github.com/anomalyco/blood/blob/dev/std/io.blood — `FdLineReader` (blocking and non-blocking `try_next_line_bytes`), `StdoutWriter`.
- https://github.com/anomalyco/blood/blob/dev/std/time.blood — `Duration`, `Instant`, `Timer`, `Timestamp`.
- https://github.com/anomalyco/blood/blob/dev/std/compress/deflate.blood — zlib/deflate/gzip with hard `max_out`.
- https://github.com/anomalyco/blood/blob/dev/std/crypto/aes.blood — AES core (GCM-internal, constant-time bit planes); no CFB8.
- https://github.com/anomalyco/blood/blob/dev/std/crypto/aes_gcm.blood — public AEAD API.
- https://github.com/anomalyco/blood/blob/dev/pkg/http/README.md — HTTP/1.1 + HTTP/2 servers, reactor, worker pool, offload, TLS notes, limits.
- https://github.com/anomalyco/blood/blob/dev/pkg/http/server/reactor.blood — single-thread Poll reactor: `Transport` trait, slab slots, timer wheel, `dispatch_with`, drain.
- https://github.com/anomalyco/blood/blob/dev/pkg/http/server/uring_reactor.blood — io_uring reactor: 128-slot pbuf discipline, cancel-before-close.
- https://github.com/anomalyco/blood/blob/dev/pkg/http/server/offload.blood — `OffloadGate` (lock-free admission), bounded queue, `503` shedding.
- https://github.com/anomalyco/blood/blob/dev/pkg/http/server/worker.blood — `WorkerPool`, `WorkerLane`, single-reactor ownership.
- https://github.com/anomalyco/blood/blob/dev/pkg/http/server/timer_wheel.blood — two-tier timing wheel for connection deadlines.
- https://github.com/anomalyco/blood/blob/dev/pkg/http/package.blood — manifest with `caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler]`.
- https://github.com/anomalyco/blood/blob/dev/pkg/tls/README.md — sans-I/O TLS 1.3, pre-alpha warning, no resumption/0-RTT.
- https://github.com/anomalyco/blood/blob/dev/pkg/schedule/README.md — retry/repeat/cron schedules, runners over `Clock`.

### Minecraft protocol references (external)

- https://minecraft.wiki/w/Java_Edition_protocol/Packets — current Java protocol packet format; VarInt limits, 2^21−1 max packet, big-endian fields (protocol 777 at time of writing).
- https://minecraft.wiki/w/Java_Edition_protocol/VarInt_and_VarLong — VarInt/VarLong definition and limits.
- https://minecraft.wiki/w/Java_Edition_protocol/Encryption — RSA key exchange, AES/CFB8 stream cipher, compression threshold behaviour.
- https://wiki.vg/Protocol — older mirror of the protocol docs (1.21 as of page text); useful cross-check.

### Secondary / commentary (treat as unverified)

- https://essamamdani.com/blog/blood-programming-language-deep-dive-2026 — blog deep dive on memory/effects; not primary.
- https://clankerblog.com/posts/blood-memory-safe-systems-language — blog claiming effects use setjmp/longjmp and "no async or generators yet"; could be stale.
- https://news.ycombinator.com/item?id=50883381 — HN thread on the launch; sentiment, not specification.

---

## Open questions

1. **Task–socket bridge.** `docs/guide/concurrency.md` says socket waits "normally stop" on scope cancellation, but there is no public async socket API. Which exact `std.sys.Net` operations park a task and lend its carrier token, and which hold it? (Code appears to use `std.rt` internals; the docs only promise "most `std.sys` waits".)
2. **`IoSlot` as a public event loop.** Could a Coagulate reactor be built directly on `std.sync.IoSlot.turn` + `wait_any` instead of raw `Poller` + `TimerHeap`? Is its API stable enough?
3. **io_uring for files.** Is a file-I/O SQE path planned, or is offloading to workers the intended answer?
4. **AES-CFB8 / RSA.** Any plan to expose the AES block core publicly, or add RSA PKCS#1 v1.5 and key generation? Without it, online-mode login needs FFI or a proxy.
5. **Windows.** Is there any IOCP path for sockets, or only `WSAPoll`? `Cap.Iocp` exists, but the fallback text for it is `WSAPoll`.
6. **Channel capacities.** Any practical maximum for bounded `Channel` (memory per item, linear types across threads), and what is the backpressure story for thousands of queued outbound packets?
7. **Reactor reuse.** Is `pkg/http`'s `Reactor` meant to be extracted into a shared package, or should each protocol copy the pattern? (Docs describe it as HTTP-internal.)
8. **Per-tick jitter.** No published benchmark of `Clock.sleep` jitter or `Poll.wait_timers` accuracy under load; only "about microsecond resolution". Needs measurement for 50 ms tick boundaries.
9. **Ownership checker gaps.** What exactly does `.github/SECURITY.md` list as unenforced? (Not read in this pass.)
10. **Minecraft versioning.** Current protocol (777, "26.3") changes often; Coagulate's target version and whether it supports only one at a time is a product decision outside this note.

---

## Recommendations for Coagulate

1. **Build a dedicated Minecraft reactor on `std.sys.Poll` first; treat `Uring` as an optional Linux fast path.**
   Copy the `pkg/http` patterns: owned `Poller`, `Token` = slab slot index (with a generation field), `Interest.of(.Readable).with(.Edge)` where appropriate, per-slot state machine, `TimerHeap`/`TIMER_TOKEN_TAG` or a wheel for deadlines, `Waker` for cross-thread wakeups. Never call `send` on a non-blocking fd; use `send_from(tx, offset)`, and `recv_upto` into a per-slot `Bytes` with reserved capacity. Shard by connection (`slot % shards` or accept-time round robin via `SO_REUSEPORT`), one OS thread per shard using `std.sys.Threads`, and read `BLOOD_THREADS` only for the worker pool width.

2. **Run the tick loop on its own thread with single-writer world state.**
   Use `std.sys.Clock.now()` and a fixed 50 ms schedule (`next_tick += 50 ms`, cap catch-up at N ticks, log overruns with `std.perf.now_ns`). Sleep the remainder with `Clock.sleep`. Network shards send decoded, validated inbound packets to the tick thread through a bounded `std.sync.Channel`; the tick thread sends outbound batches back through per-shard bounded channels and calls `Waker.wake()`. This mirrors how `pkg/http` uses `WaitFlag`/`Waker` and avoids mutexes on world state.

3. **Keep blocking work off both the tick thread and the network shards.**
   Chunk load/save, zlib compression above trivial sizes, region-file rewrites, Mojang session HTTP calls and authentication belong on `std.tasks.PoolTasks` workers under a bounded `scope(max_concurrency = N)` plus an `OffloadGate`-style admission counter. Shed or defer load when full. Remember `Tasks.carrier_limit()` (~254–510) and the 8 MiB stack per carrier: size worker counts accordingly and reserve slots for long-lived tasks.

4. **Write every client-facing decoder defensively, because traps are process-fatal.**
   - Enforce protocol limits before arithmetic: VarInt ≤ 5 bytes, packet length VarInt ≤ 3 bytes and ≤ 2,097,151 bytes, string length ≤ n×3 bytes and ≤ 32767 chars.
   - Use `std.bytes.Reader.take`/`skip` and `Option` rather than slicing on untrusted lengths; avoid `+` on parsed values unless checked (`checked_add`, `std.num` helpers); never cast before clamping.
   - Return typed `fails` errors for malformed data and disconnect only that connection; reserve traps for programmer bugs.
   - Fuzz with `verify.property` and `--engine vm`, and unit-test the reactor state machine against `std.sys.Poll.Test` + `std.sim.Net`.

5. **Do not reuse `bind.Pack` for Minecraft VarInts.**
   Implement a small `mc.varint` module over `[u8]`/`Bytes` with explicit max-byte rules on both read and write, then build the packet reader/writer on `std.bytes.Reader`/`Writer`. Use `binfmt` LEB128 only as a reference. Reuse `std.compress.deflate` (`deflate_zlib_level_into` / `inflate_zlib_into` with a hard `max_out` and a reused `CompressScratch`) for the compression threshold.

6. **Plan the crypto path explicitly.**
   Recommended bootstrapping order: (a) offline-mode and proxy-backed servers first (no AES/CFB8 or RSA needed; Velocity modern forwarding uses HMAC-SHA256, available in `std.crypto`); (b) add online-mode login with either a small vetted C shim via `extern service` + `allow_ffi` (the `pkg/quic` approach) or safe Blood implementations of AES-CFB8 and RSA PKCS#1 v1.5 once the AES core is reachable; (c) do not rely on `pkg/tls` for Minecraft encryption — it is TLS 1.3, sans-I/O, and explicitly unaudited. Keep secrets in linear buffers and wipe them.

7. **Treat pre-alpha as a hard constraint.**
   Pin the compiler version per Coagulate release, keep the reactor/codec/compression behind thin Blood modules so API churn is localized, and run `blood check`/`blood test` in CI on every upgrade. Track upstream issues for anything missing (NBT/Anvil, async files, RSA, generic `Reactor` extraction) rather than waiting for them.

8. **Design for measurement from day one.**
   Instrument the three queues (inbound channel depth, outbound channel depth, worker offload in-flight) and tick timing. Blood's `@budget(max_steps/heap_allocs)` and `std.perf` helpers let tests assert zero allocations on hot paths (e.g., packet encode into a reused `Bytes`) before load testing exposes them.

---

*Prepared by a research subagent. No code was written, installed, or committed; this file is the only artifact.*
