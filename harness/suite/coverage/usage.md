# Vanilla server coverage

Use Python 3 and Java 25. Run the JVM on x570. Keep all recordings and reports outside Git.
Run these commands from the repository root on the lab host.

```sh
coverage=harness/suite/coverage
cache=${COAGULATE_CACHE:-$HOME/.cache/coagulate}
python3 -m harness.suite.coverage.prepare
dir="$cache/suite/runs/example"
mkdir -p "$dir"
```

`prepare.py` checks the SHA-256 of the JaCoCo 0.8.14 agent (`suite/jacoco.jar`)
and CLI (`suite/jacococli.jar`). It downloads missing or damaged files from
Maven Central. A valid cache works offline.

Add this JVM option before `-jar` for each vanilla run:

```sh
"-javaagent:$cache/suite/jacoco.jar=destfile=$dir/run-01.exec,includes=net.minecraft.*,append=false,dumponexit=true"
```

Use paths that the JVM can access. Mount the agent for read access and the
output directory for write access. Use a separate file for each JVM.
Stop each server normally so the agent writes its data. A forced stop can lose data.

```sh
python3 -m harness.suite.coverage.report "$dir"
python3 -m unittest discover -s "$coverage" -t . -v
```

Each file must contain one JaCoCo session and at least one executed probe
in a Minecraft class. Duplicate session IDs fail the report.
The reader decodes session IDs from Java modified UTF-8. It rejects IDs
that cannot appear in XML.
The XML report must list each recorded session exactly once. During replay
the suite also compares the saved summary with the XML counters for the
server, packages and classes.

Methods and nested classes can share source lines. A shared line counts
as covered if any part covers it. Thus a package can have fewer missed
lines than one of its classes. Its total line count and its covered line
count must each be at least as large as the corresponding count for
each class. The same rules apply to a class and its methods.

The report combines all top-level `*.exec` files in the directory. Use a fresh
directory for each suite. The script checks the SHA-256 of the inner server JAR
from `datagen/26.4.1/versions/26.4.1/server-26.4.1.jar` in the cache. If that
file is absent, it reads the same JAR from `jars/26.4.1/server.jar`.
Run `python3 tools/vanilla/fetch-jar.py` if both files are absent.

Only classes under `net/minecraft/` count. The script prints totals and writes:

- `index.html`: area, package and class tables. Each package contributes to one
  suggested area. The package counts must add up to the server totals. Shared
  packages can contain code for several teams. The page also lists the largest
  untested methods for each suggested area. Open it locally.
- `summary.json`: covered and missed classes, methods, lines, branches and
  instructions for the server, each package and each class.
- `coverage.xml`: JaCoCo counters for packages, classes and methods. For each
  source file, `line` gives the line number (`nr`), missed and covered
  instructions (`mi`, `ci`) and branches (`mb`, `cb`). A line with both
  missed and covered instructions counts as covered.
- `gaps.csv`: methods with missed instructions, sorted by missed lines, then
  missed instructions, largest first. Use the descriptor to identify overloads.
  Zero covered instructions means the method did not run.

A failed report leaves previous results in place. Check the exit status.
Coverage includes server startup and shutdown. It does not measure parity.

Compare class line counts before and after you add scenarios:

```sh
python3 -m harness.suite.coverage.changes BASE/record RUN/record --prefix net.minecraft.world.entity.
```

Positive numbers show a net gain in covered lines. The total uses package
counts because two classes can share a source line. If the prefix selects
only part of a package, the command omits the total. Check the line numbers in
the XML files to identify the exact paths. Use the same profile for both runs.
The command fails if the prefix selects no classes. A zero change can mean
that the same number of lines ran in each capture.
