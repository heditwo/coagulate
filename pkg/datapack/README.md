# datapack

This package finds data packs for Minecraft Java Edition 26.4.1.

The current data pack format is 129.0. A pack is a directory with a `pack.mcmeta` file. The built-in pack id is `vanilla`. A world pack id is `file/<directory name>`. A feature pack id is the directory name.

A vanilla 26.4.1 probe showed these list names: `[vanilla (built-in)]`, `[trade_rebalance (feature)]`, `[file/demo (world)]`. A new directory in `world/datapacks` is enabled on the first start. A pack with format 130 is still a pack. A bad `pack.mcmeta` is not a pack. The vanilla log line is `Failed to read pack file/<name> metadata`.

This package reads `pack.mcmeta`. It does not run functions. The commands package runs functions.

Discovery does not use the vanilla load order. The enabled list in `level.dat` is the load order. That list is a later item.

## Files

| File | Content |
|---|---|
| `format.blood` | Format 129.0 and range checks |
| `mcmeta.blood` | The `pack.mcmeta` parser |
| `discover.blood` | The built-in pack and directory packs |