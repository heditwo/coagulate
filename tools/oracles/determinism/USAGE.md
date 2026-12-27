# Repeatable gameplay seeds for the vanilla lab

Use this test agent only in an isolated Minecraft 26.4.1 lab. On x570, use a
JDK 25 on `PATH`. Outside the repository, set
`export PATH="$HOME/.local/share/mise/installs/java/temurin-25/bin:$PATH"`.
Run `./build.sh` in this directory. The script writes
`~/.cache/coagulate/suite/agent.jar`. Mount that directory at `/suite` and put
`-javaagent:/suite/agent.jar` before `-jar` in the server command.
Check stderr for `[coagulate] deterministic seeds:` and the class names as
they load. The agent changes classes in memory. It needs no extra libraries.
To record the classes in a file for each JVM, use
`-javaagent:/suite/agent.jar=/evidence`. Mount a writable directory at
`/evidence`. The suite checks that each run transformed RandomSupport.

Run `./test.sh` on x570 to build and test twice in fresh JVMs. The test
uses `~/.cache/coagulate/codegen-lab` by default. You can supply an absolute
path to another lab with `versions/26.4.1/server-26.4.1.jar` and `libraries/`.

## Trace startup and one join

Run `x570-run python3 -m harness.suite.seed_join` with Java 25 on the lab
path. The command uses the default profile, world seed 123456789, one
background worker and one online player named Probe. It runs no prelude.
Use `--profile flat` for the offline interaction world or `--profile flat-online`
for the same terrain with authentication. Compare factory sequence numbers
within each profile. World generation can consume seeds before the other
dimensions start.
Open `seed-join.tsv` in the printed folder. The last row is at or before
the end of the join step, including its settle time. The original JVM trace
is in `evidence/seeds-*.tsv`. The capture is separate from parity tests.

Each row gives a one-based global index, Unix time in milliseconds, thread,
factory, one-based sequence index, 64-bit hexadecimal seed and up to three
callers, nearest first. The shared and explicit thread-local factories
have sequence index zero. Their seeds do not advance either test counter.
The recorder withholds the seed value for session cryptography.
The gameplay redirect records one row per call. The exporter verifies both
counter sequences. The order across threads applies to this run only.

For a manual capture, add `-Xbootclasspath/a:/suite/agent.jar` and
`-Dcoagulate.traceSeeds=true` to the JVM options with the evidence agent.
The bootstrap path lets the isolated server class loader find the recorder.
Keep tracing off for normal tests. It serializes seed collection and adds I/O.

## Sequence

Use wrapping 64-bit arithmetic. Each JVM starts with fresh counters.

- `RandomSupport.generateUniqueSeed()` starts with `s = 8682522807148012`.
  Each call sets `s = s * 1181783497276652981` and returns the new `s`.
  The agent replaces the time input to the XOR with zero. `RandomSource.create()`,
  `createThreadSafe()` and direct callers share this sequence. The first five
  results in hexadecimal are `2fd89ddcd351e3dc`, `d72bcc3aedda868c`,
  `7e5bfab66f0d7cfc`, `b750d96441b26a2c`, `92cc8c52d6068d1c`.
- A separate counter starts at zero. Each call adds `0x9e3779b97f4a7c15`
  and passes the new value to `RandomSource.createThreadLocalInstance(long)`.
  This applies only to no-argument calls in `Level`, `PlayerSpawnFinder`,
  `SpreadPlayersCommand` and `AngerManagement`.

The shared thread-local factory, query challenge, session key exchange,
explicit seeds and JDK random generators stay unchanged. Supply the same
world seed and inputs for each run. The counters are atomic. Thread scheduling
can change which caller gets each value. World generation can consume main
sequence values before gameplay starts. The agent does not control tick timing.
