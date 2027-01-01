# datapack

Data packs of Minecraft Java Edition 26.4.1: the pack repository, `pack.mcmeta`, and the pack selection of a world. The behaviour follows the vanilla classes in `net.minecraft.server.packs` and `MinecraftServer.configurePackRepository`. Function execution is in `pkg/commands`.

Dependencies: `core`, `vanilla`, `nbt`, `loot`, `component`, `gameplay`, `commands`. Caps: none (tests: `.Fs`).

## Use from the server

```blood
let found = datapack.discover_server_packs_with(feature_dir, world_datapacks_dir, datapack.SymlinkPolicy.none())  // log found.log
let repo = datapack.PackRepository.new()
repo.reload(found.packs)
let initial = if level_dat_exists {
    datapack.configuration_from_level(level)                       // DataPacks, enabled_features
} else {
    datapack.new_world_configuration(initial_enabled, initial_disabled)  // server.properties
}
let mode = datapack.LoadMode { new_world: !level_dat_exists, safe_mode }
let configured = datapack.configure_pack_repository(mut repo, initial, mode)?
// log configured.log; save with datapack.put_configuration(mut level, configured.config)
let resources = datapack.ResourceManager.new([p.open() for p in selected_packs])  // repo.selected order
let data = datapack.load_reloadable_data(mut resources, schemas, tree, function_permission_level)
state.functions = data.functions
```

`feature_dir` is the `data/minecraft/datapacks` folder of the vanilla jar. The repository does not contain it.

## Pack ids

| Source | Id | `/datapack list` |
|---|---|---|
| built-in | `vanilla` | `[vanilla (built-in)]` |
| feature | the folder name | `[trade_rebalance (feature)]` |
| world | `file/<folder name>` | `[file/demo (world)]` |

## Files

| File | Vanilla |
|---|---|
| `format.blood` | `PackFormat`, `PackCompatibility`, the current format 129.0 |
| `gson.blood` | Gson strict reading of one object; `LazilyParsedNumber.intValue` |
| `mcmeta.blood` | `Pack.readPackMetadata`, `PackMetadataSection`, `OverlayMetadataSection`, `FeatureFlagsMetadataSection` |
| `features.blood` | `FeatureFlags`, `FeatureFlagRegistry.toNames` order |
| `repository.blood` | `Pack`, `PackSource`, `Pack.Position`, `PackRepository` |
| `discover.blood` | `ServerPacksSource`, `BuiltInPackSource`, `FolderRepositorySource`, `PackDetector` |
| `resources.blood` | `MultiPackResourceManager`, `FallbackResourceManager`, `PathPackResources`, `OverlayedPackResources`, `VanillaPackResources` (from `vanilla.data`) |
| `filter.blood`, `regex.blood` | `ResourceFilterSection`, `IdentifierPattern`; a `java.util.regex` subset with `find` |
| `tags.blood` | `TagFile`, `TagEntry`, `TagLoader.load` and `build`, `DependencySorter` |
| `functions.blood` | `ServerFunctionLibrary.reload` into `commands.FunctionLibrary` (compiled with the pack registries) |
| `pack_command.blood` | `DataPackCommand` (list, enable, disable), `ReloadCommand`, `Pack.getChatLink` |
| `pack_create.blood` | `DataPackCommand.createPack`, `FileUtil` name checks, Gson pretty JSON |
| `zip.blood` | `ZipFile` central directory (Zip64), stored and deflated entries; `FilePackResources` |
| `json_files.blood` | `SimpleJsonResourceReloadListener.prepare` up to the codec, `FileToIdConverter` |
| `symlinks.blood` | `allowed_symlinks.txt` (`PathAllowList`), `DirectoryValidator` |
| `registry_loader.blood` | `RegistryDataLoader` for the eight reloadable registries (`ResourceManagerRegistryLoadTask`) |
| `reload_data.blood` | `ReloadableServerResources.loadResources`: reloadable registries (loot tables, predicates, context providers, item modifiers, slot sources, advancements, recipes), pack tags, recipes, advancements, functions |
| `registry_tags.blood` | `TagLoader.loadTagsForExistingRegistries`, and the tag overrides added to `loot.RegistryData` |
| `javahash.blood` | Java HashMap iteration order |
| `configure.blood` | `DataPackConfig` (`PackConfig`), `WorldDataConfiguration`, `configurePackRepository` |

## Gaps

- The regex subset has a compile budget and a match step budget; a filter pattern over a budget fails or does not match, where Java has no limit.
- Gson strict JSON is checked by `strict_json_valid` (lexical strictness, surrogate pairs, one complete document); duplicate keys take the last value as in Gson. Per-resource `.mcmeta` metadata is client-asset data and is not read.