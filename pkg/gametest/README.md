# gametest

Use `Instance.builtin` for a generated test or `parse_instance` for a test
with a named environment. Use `Instance.layout` to calculate the structure
origin and bounds. After placement, call `Grid.placed` to advance the grid
for that dimension.

Call `select_groups` with the instances selected by the command. A manual
test runs only if all selected tests are manual. Use `Group.batches` to
repeat the selection. Each call to `Batches.next` returns at most 50
indices into the original selection. Batch numbers start at zero for
each environment and dimension.

The default is one attempt.
A limit of zero or less permits unlimited attempts. If the halt option is
set, the first failure stops the run even when attempts remain.

The clock waits for all structure chunks to tick. It starts the test at
tick zero and enters overtime after the last allowed tick.

Call `Instance.loaded` after structure placement. Supply the previous
attempt counts for a retry. Call `Run.advance` once per game tick. For
`Trigger`, activate the start block first. For both `Trigger` and
`CheckBlocks`, read the signals and call `Run.check_blocks` in the same
tick. For `LogAndReset`, log each triggered log block and reset it.
Read the first failure in structure scan order. An accept signal takes
priority over a failure. Report a failure on the next tick.
Use `summarize` with the current `Run.progress` values to get the progress
bar and the indices of failed tests. A failure can appear before the run
is complete.

The caller must place blocks, send block updates, and remove barriers
after a pass. The package does not modify the world.

Call `Sequence.next` until it returns a wait, a failure, or a terminal
result. For `Check`, run the assertion. On success, use the result of
`assertion_passed` as the next step. On failure, retry on the next tick
or report the failure in overtime. For `RunAndWait`, run the action once
and resume on the next tick.
