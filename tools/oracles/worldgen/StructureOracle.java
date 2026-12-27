import java.io.PrintWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Executor;
import java.util.concurrent.ForkJoinPool;
import java.util.stream.Stream;

import net.minecraft.SharedConstants;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.LayeredRegistryAccess;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistryAccess;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.world.level.levelgen.structure.pieces.StructurePieceType;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.resources.RegistryDataLoader;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.RegistryLayer;
import net.minecraft.server.packs.PackType;
import net.minecraft.server.packs.repository.PackRepository;
import net.minecraft.server.packs.repository.ServerPacksSource;
import net.minecraft.server.packs.resources.CloseableResourceManager;
import net.minecraft.server.packs.resources.MultiPackResourceManager;
import net.minecraft.tags.TagLoader;
import net.minecraft.util.datafix.DataFixers;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.LevelHeightAccessor;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.biome.Climate;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;
import net.minecraft.world.level.dimension.DimensionType;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.WorldDimensions;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;
import net.minecraft.world.level.levelgen.presets.WorldPreset;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.level.levelgen.structure.BoundingBox;
import net.minecraft.world.level.levelgen.structure.StructurePiece;
import net.minecraft.world.level.levelgen.structure.StructureSet;
import net.minecraft.world.level.levelgen.structure.StructureStart;
import net.minecraft.world.level.levelgen.structure.pieces.StructurePieceSerializationContext;
import net.minecraft.world.level.levelgen.structure.placement.ConcentricRingsStructurePlacement;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;
import net.minecraft.world.level.levelgen.structure.placement.StructurePlacement;
import net.minecraft.world.level.levelgen.structure.templatesystem.StructureTemplateManager;
import net.minecraft.world.level.storage.LevelStorageSource;

/// Writes vanilla structure placement and structure start vectors. See README.md.
public final class StructureOracle {
    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: StructureOracle placement DIMENSION SEED RADIUS");
            System.err.println("       StructureOracle find DIMENSION SEED SET COUNT MAX_REGION_RADIUS");
            System.err.println("       StructureOracle area DIMENSION SEED MIN_CX MIN_CZ MAX_CX MAX_CZ");
            System.exit(2);
        }
        String mode = args[0];
        String dimension = args[1];
        long seed = Long.parseLong(args[2]);
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        World world = new World(dimension, seed);
        List<String> out = new ArrayList<>();
        out.add("meta " + mode + " " + dimension + " " + seed + " " + world.height.getMinY() + " " + world.height.getHeight());
        String file;
        switch (mode) {
            case "placement" -> {
                world.placement(Integer.parseInt(args[3]), out);
                file = "structure-placement-" + dimension + "-" + seed + ".txt";
            }
            case "find" -> {
                String set = args[3];
                if (set.equals("all")) {
                    for (Holder<StructureSet> s : world.structureState.possibleStructureSets()) {
                        String name = id(s).replace("minecraft:", "");
                        List<String> part = new ArrayList<>();
                        part.add(out.get(0));
                        world.find(name, Integer.parseInt(args[4]), Integer.parseInt(args[5]), part);
                        write("structure-find-" + dimension + "-" + seed + "-" + name + ".txt", part);
                    }
                    System.exit(0);
                }
                world.find(set, Integer.parseInt(args[4]), Integer.parseInt(args[5]), out);
                file = "structure-find-" + dimension + "-" + seed + "-" + set.replace("minecraft:", "") + ".txt";
            }
            case "area" -> {
                world.area(Integer.parseInt(args[3]), Integer.parseInt(args[4]), Integer.parseInt(args[5]), Integer.parseInt(args[6]), out);
                file = "structure-area-" + dimension + "-" + seed + "-" + args[3] + "_" + args[4] + ".txt";
            }
            default -> throw new IllegalArgumentException("unknown mode " + mode);
        }
        write(file, out);
        System.exit(0);
    }

    static void write(String file, List<String> out) throws Exception {
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(Path.of(file)))) {
            for (String line : out) w.println(line);
        }
        System.err.println("wrote " + Path.of(file).toAbsolutePath() + " (" + out.size() + " lines)");
    }

    static String id(Holder<?> holder) {
        return holder.unwrapKey().map(k -> k.identifier().toString()).orElse("?");
    }

    static String box(BoundingBox b) {
        return b.minX() + " " + b.minY() + " " + b.minZ() + " " + b.maxX() + " " + b.maxY() + " " + b.maxZ();
    }

    static final class World {
        final RegistryAccess.Frozen access;
        final ChunkGenerator generator;
        final LevelHeightAccessor height;
        final RandomState randomState;
        final ChunkGeneratorStructureState structureState;
        final StructureTemplateManager templates;
        final ResourceKey<Level> levelKey;
        final Climate.Sampler climate;
        final StructurePieceSerializationContext context;
        final long seed;

        World(String dimension, long seed) throws Exception {
            this.seed = seed;
            ResourceKey<WorldPreset> presetKey = switch (dimension) {
                case "large_biomes" -> WorldPresets.LARGE_BIOMES;
                case "amplified" -> WorldPresets.AMPLIFIED;
                case "flat", "flat_features" -> WorldPresets.FLAT;
                default -> WorldPresets.NORMAL;
            };
            ResourceKey<LevelStem> stemKey = switch (dimension) {
                case "overworld", "large_biomes", "amplified", "flat", "flat_features" -> LevelStem.OVERWORLD;
                case "nether" -> LevelStem.NETHER;
                case "end" -> LevelStem.END;
                default -> throw new IllegalArgumentException("unknown dimension " + dimension);
            };
            this.levelKey = ResourceKey.create(Registries.DIMENSION, stemKey.identifier());
            // Same order of steps as WorldLoader.load for a new world with the default data packs.
            PackRepository packs = ServerPacksSource.createVanillaTrustedRepository();
            MinecraftServer.configurePackRepository(packs, WorldDataConfiguration.DEFAULT, true, false);
            CloseableResourceManager resources = new MultiPackResourceManager(PackType.SERVER_DATA, packs.openAllSelected());
            LayeredRegistryAccess<RegistryLayer> initialLayers = RegistryLayer.createRegistryAccess();
            List<Registry.PendingTags<?>> staticTags = TagLoader.loadTagsForExistingRegistries(resources, initialLayers.getLayer(RegistryLayer.STATIC));
            RegistryAccess.Frozen worldLoadContext = initialLayers.getAccessForLoading(RegistryLayer.WORLD);
            List<HolderLookup.RegistryLookup<?>> worldContext = TagLoader.buildUpdatedLookups(worldLoadContext, staticTags);
            Executor executor = ForkJoinPool.commonPool();
            RegistryAccess.Frozen worldRegistries = RegistryDataLoader.load(resources, worldContext, RegistryDataLoader.WORLD_REGISTRIES, executor).join();
            List<HolderLookup.RegistryLookup<?>> dimensionContext = Stream.concat(worldContext.stream(), worldRegistries.listRegistries()).toList();
            RegistryAccess.Frozen datapackDimensions = RegistryDataLoader.load(resources, dimensionContext, RegistryDataLoader.DIMENSION_REGISTRIES, executor).join();
            HolderLookup.Provider dimensionProvider = HolderLookup.Provider.create(dimensionContext.stream());
            WorldDimensions dimensions = dimensionProvider.lookupOrThrow(Registries.WORLD_PRESET).getOrThrow(presetKey).value().createWorldDimensions();
            WorldDimensions.Complete complete = dimensions.bake(datapackDimensions.lookupOrThrow(Registries.LEVEL_STEM));
            LayeredRegistryAccess<RegistryLayer> layers = initialLayers.replaceFrom(RegistryLayer.WORLD, worldRegistries, complete.dimensionsRegistryAccess());
            staticTags.forEach(Registry.PendingTags::apply);
            this.access = layers.compositeAccess();
            LevelStem stem = this.access.lookupOrThrow(Registries.LEVEL_STEM).getValueOrThrow(stemKey);
            DimensionType type = stem.type().value();
            if (dimension.equals("flat_features")) {
                var ops = net.minecraft.resources.RegistryOps.create(com.mojang.serialization.JsonOps.INSTANCE, this.access);
                var settings = net.minecraft.world.level.levelgen.flat.FlatLevelGeneratorSettings.CODEC
                    .parse(ops, com.google.gson.JsonParser.parseString(ChunkOracle.FLAT_FEATURES)).getOrThrow();
                this.generator = new net.minecraft.world.level.levelgen.FlatLevelSource(settings);
            } else {
                this.generator = stem.generator();
            }
            this.height = LevelHeightAccessor.create(type.minY(), type.height());
            this.randomState = RandomState.createForGenerator(this.access.lookupOrThrow(Registries.NOISE), seed, this.generator, this.height);
            this.structureState = this.generator.createState(this.access.lookupOrThrow(Registries.STRUCTURE_SET), this.randomState, seed);
            this.structureState.ensureStructuresGenerated();
            Path scratch = Path.of(System.getProperty("user.home"), ".cache/coagulate/worldgen-oracle/scratch");
            Files.createDirectories(scratch);
            LevelStorageSource.LevelStorageAccess storage = LevelStorageSource.createDefault(scratch).createAccess("templates");
            this.templates = new StructureTemplateManager(resources, storage, DataFixers.getDataFixer(), this.access.lookupOrThrow(Registries.BLOCK));
            // As ChunkGenerator.createStructuresForSets.
            this.climate = this.randomState.createClimateSampler(SamplerContext.builder().enableCaches().build());
            this.context = new StructurePieceSerializationContext(this.access, this.templates);
        }

        /// The possible structure sets, ring positions and, for each chunk of the square, the sets that pass `isStructureChunk`.
        void placement(int radius, List<String> out) {
            for (Holder<StructureSet> set : this.structureState.possibleStructureSets()) {
                out.add("set " + id(set));
                if (set.value().placement() instanceof ConcentricRingsStructurePlacement rings) {
                    List<ChunkPos> positions = this.structureState.getRingPositionsFor(rings);
                    StringBuilder b = new StringBuilder("ring " + id(set));
                    if (positions != null) {
                        for (ChunkPos p : positions) b.append(' ').append(p.x()).append(' ').append(p.z());
                    }
                    out.add(b.toString());
                }
            }
            for (int x = -radius; x <= radius; x++) {
                for (int z = -radius; z <= radius; z++) {
                    for (Holder<StructureSet> set : this.structureState.possibleStructureSets()) {
                        if (set.value().placement().isStructureChunk(this.structureState, x, z)) out.add("pc " + id(set) + " " + x + " " + z);
                    }
                }
            }
        }

        /// The candidate chunks of one set, nearest regions first, until COUNT starts exist.
        void find(String setName, int count, int maxRadius, List<String> out) {
            Holder<StructureSet> set = null;
            for (Holder<StructureSet> s : this.structureState.possibleStructureSets()) {
                if (id(s).equals(setName) || id(s).equals("minecraft:" + setName)) set = s;
            }
            if (set == null) throw new IllegalArgumentException("set not possible in this dimension: " + setName);
            StructurePlacement placement = set.value().placement();
            List<ChunkPos> candidates = new ArrayList<>();
            if (placement instanceof ConcentricRingsStructurePlacement rings) {
                candidates.addAll(this.structureState.getRingPositionsFor(rings));
            } else {
                RandomSpreadStructurePlacement spread = (RandomSpreadStructurePlacement)placement;
                for (int r = 0; r <= maxRadius; r++) {
                    for (int gx = -r; gx <= r; gx++) {
                        for (int gz = -r; gz <= r; gz++) {
                            if (Math.max(Math.abs(gx), Math.abs(gz)) != r) continue;
                            candidates.add(spread.getPotentialStructureChunk(this.seed, gx * spread.spacing(), gz * spread.spacing()));
                        }
                    }
                }
            }
            int found = 0;
            for (ChunkPos c : candidates) {
                if (found >= count) break;
                if (!placement.isStructureChunk(this.structureState, c.x(), c.z())) continue;
                StructureStart start = this.start(set, c);
                if (start == null) {
                    out.add("none " + id(set) + " " + c.x() + " " + c.z());
                } else {
                    this.write(set, start, out);
                    found++;
                }
            }
        }

        /// Every start of the square (as STRUCTURE_STARTS makes them) and the references of the inner chunks.
        void area(int minX, int minZ, int maxX, int maxZ, List<String> out) {
            Map<Long, List<StructureStart>> starts = new HashMap<>();
            for (int x = minX - 8; x <= maxX + 8; x++) {
                for (int z = minZ - 8; z <= maxZ + 8; z++) {
                    ChunkPos c = new ChunkPos(x, z);
                    List<StructureStart> list = new ArrayList<>();
                    for (Holder<StructureSet> set : this.structureState.possibleStructureSets()) {
                        if (!set.value().placement().isStructureChunk(this.structureState, x, z)) continue;
                        StructureStart start = this.start(set, c);
                        if (start == null) continue;
                        list.add(start);
                        if (x >= minX && x <= maxX && z >= minZ && z <= maxZ) this.write(set, start, out);
                    }
                    starts.put(ChunkPos.pack(x, z), list);
                }
            }
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    StringBuilder b = new StringBuilder("refs " + x + " " + z);
                    for (int sx = x - 8; sx <= x + 8; sx++) {
                        for (int sz = z - 8; sz <= z + 8; sz++) {
                            for (StructureStart s : starts.get(ChunkPos.pack(sx, sz))) {
                                if (s.getBoundingBox().intersects(x * 16, z * 16, x * 16 + 15, z * 16 + 15)) {
                                    b.append(' ').append(this.structureId(s)).append(' ').append(sx).append(' ').append(sz);
                                }
                            }
                        }
                    }
                    out.add(b.toString());
                    // The References compound of the chunk: LongOpenHashSet per structure, filled in createReferences order.
                    Map<String, it.unimi.dsi.fastutil.longs.LongOpenHashSet> sets = new java.util.TreeMap<>();
                    for (int sx = x - 8; sx <= x + 8; sx++) {
                        for (int sz = z - 8; sz <= z + 8; sz++) {
                            for (StructureStart s : starts.get(ChunkPos.pack(sx, sz))) {
                                if (s.getBoundingBox().intersects(x * 16, z * 16, x * 16 + 15, z * 16 + 15)) {
                                    sets.computeIfAbsent(this.structureId(s), k -> new it.unimi.dsi.fastutil.longs.LongOpenHashSet()).add(ChunkPos.pack(sx, sz));
                                }
                            }
                        }
                    }
                    for (Map.Entry<String, it.unimi.dsi.fastutil.longs.LongOpenHashSet> e : sets.entrySet()) {
                        StringBuilder r = new StringBuilder("refset " + x + " " + z + " " + e.getKey());
                        for (long v : e.getValue().toLongArray()) r.append(' ').append(v);
                        out.add(r.toString());
                    }
                }
            }
        }

        StructureStart start(Holder<StructureSet> set, ChunkPos c) {
            return set.value().tryGenerateStartInChunk(this.generator, this.access, this.structureState, c, this.height, this.templates, this.levelKey, this.climate);
        }

        String structureId(StructureStart start) {
            return this.access.lookupOrThrow(Registries.STRUCTURE).getKey(start.getStructure()).toString();
        }

        void write(Holder<StructureSet> set, StructureStart start, List<String> out) {
            ChunkPos c = start.getChunkPos();
            out.add("start " + id(set) + " " + this.structureId(start) + " " + c.x() + " " + c.z() + " " + start.getPieces().size() + " " + box(start.getBoundingBox()));
            for (StructurePiece piece : start.getPieces()) {
                CompoundTag tag = piece.createTag(this.context);
                out.add("piece " + tag);
            }
            // The same pieces after a save and a load, as a chunk read from disk has them.
            for (StructurePiece piece : start.getPieces()) {
                CompoundTag tag = piece.createTag(this.context);
                StructurePieceType type = BuiltInRegistries.STRUCTURE_PIECE.getValue(Identifier.parse(tag.getStringOr("id", "")));
                out.add("reload " + type.load(this.context, tag).createTag(this.context));
            }
        }
    }
}
