import java.io.DataInputStream;
import java.io.PrintWriter;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.Executor;
import java.util.concurrent.ForkJoinPool;
import java.util.function.Consumer;
import java.util.function.Predicate;
import java.util.stream.Stream;

import com.google.common.collect.ImmutableList;
import it.unimi.dsi.fastutil.longs.LongSet;
import it.unimi.dsi.fastutil.objects.ObjectOpenHashSet;
import it.unimi.dsi.fastutil.shorts.ShortList;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.LayeredRegistryAccess;
import net.minecraft.core.QuartPos;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistryAccess;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtIo;
import net.minecraft.nbt.NbtOps;
import net.minecraft.nbt.Tag;
import net.minecraft.resources.Identifier;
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
import net.minecraft.util.context.ContextMap;
import net.minecraft.util.datafix.DataFixers;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.LevelHeightAccessor;
import net.minecraft.world.level.StructureManager;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.NoiseBiomeChunk;
import net.minecraft.world.level.biome.NoiseBiomeResolver;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.Property;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;
import net.minecraft.world.level.chunk.PalettedContainer;
import net.minecraft.world.level.chunk.PalettedContainerFactory;
import net.minecraft.world.level.chunk.PalettedContainerRO;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.UpgradeData;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.chunk.storage.RegionFile;
import net.minecraft.world.level.chunk.storage.RegionStorageInfo;
import net.minecraft.world.level.dimension.DimensionType;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.ChunkTerrainBuilder;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.NoiseChunk;
import net.minecraft.world.level.levelgen.NoiseGeneratorSettings;
import net.minecraft.world.level.levelgen.NoiseSettings;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.WorldDimensions;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.blending.Blender;
import net.minecraft.world.level.levelgen.densityfunction.DensityVolume;
import net.minecraft.world.level.levelgen.presets.WorldPreset;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.level.levelgen.structure.Structure;
import net.minecraft.world.level.levelgen.structure.StructureStart;
import net.minecraft.world.level.levelgen.structure.TerrainAdjustment;
import net.minecraft.world.level.levelgen.structure.templatesystem.StructureTemplateManager;
import net.minecraft.world.level.storage.LevelStorageSource;

/// Writes vanilla chunk data at intermediate generation stages. See README.md.
public final class ChunkOracle {
    private static final int STARTS = 1;
    private static final int REFERENCES = 2;
    private static final int NOISE_BIOMES = 3;
    private static final int BIOMES = 4;
    private static final int TERRAIN = 5;

    private static ChunkStatus statusOf(int stage) {
        return switch (stage) {
            case STARTS -> ChunkStatus.STRUCTURE_STARTS;
            case REFERENCES -> ChunkStatus.STRUCTURE_REFERENCES;
            case NOISE_BIOMES -> ChunkStatus.NOISE_BIOMES;
            case BIOMES -> ChunkStatus.BIOMES;
            case TERRAIN -> ChunkStatus.TERRAIN;
            default -> ChunkStatus.EMPTY;
        };
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: ChunkOracle biomes|terrain|noise DIMENSION SEED CX CZ [CX CZ ...]");
            System.err.println("       ChunkOracle compare DIMENSION SEED WORLD_DIR [MAX_CHUNKS]");
            System.err.println("DIMENSION: overworld | large_biomes | amplified | nether | end");
            System.exit(2);
        }
        String mode = args[0];
        String dimension = args[1];
        long seed = Long.parseLong(args[2]);
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        World world = new World(dimension, seed);
        if (mode.equals("compare")) {
            int max = args.length > 4 ? Integer.parseInt(args[4]) : 200;
            List<String> flags = List.of(args).subList(Math.min(5, args.length), args.length);
            System.exit(world.compare(Path.of(args[3]), max, flags.contains("nofeatures"), !flags.contains("nocarvers")) ? 0 : 1);
        }
        List<String> out = new ArrayList<>();
        out.add("meta " + mode + " " + dimension + " " + seed + " " + world.height.getMinY() + " " + world.height.getHeight());
        for (int i = 3; i + 1 < args.length; i += 2) {
            int cx = Integer.parseInt(args[i]), cz = Integer.parseInt(args[i + 1]);
            switch (mode) {
                case "biomes" -> {
                    ProtoChunk chunk = world.reach(cx, cz, BIOMES);
                    out.add(noiseBiomeRecord(world, cx, cz));
                    out.add(biomeRecord(chunk));
                }
                case "terrain", "noise" -> {
                    ProtoChunk chunk = world.reach(cx, cz, REFERENCES);
                    world.reach(cx, cz, BIOMES);
                    out.add(world.structureRecord(chunk));
                    world.buildTerrain(chunk, mode.equals("noise"));
                    out.add(blockRecord(chunk));
                    out.add(postRecord(chunk));
                }
                default -> throw new IllegalArgumentException("unknown mode " + mode);
            }
            System.err.println("done " + cx + " " + cz);
        }
        Path file = Path.of("chunk-" + mode + "-" + dimension + "-" + seed + ".txt");
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(file))) {
            for (String line : out) w.println(line);
        }
        System.err.println("wrote " + file.toAbsolutePath());
        System.exit(0);
    }

    /// The generator settings of the "flat_features" dimension.
    static final String FLAT_FEATURES = "{\"layers\":[{\"block\":\"minecraft:bedrock\",\"height\":1},{\"block\":\"minecraft:stone\",\"height\":3},"
        + "{\"block\":\"minecraft:dirt\",\"height\":2},{\"block\":\"minecraft:grass_block\",\"height\":1}],\"biome\":\"minecraft:plains\","
        + "\"features\":true,\"lakes\":true,\"structure_overrides\":[\"minecraft:villages\"]}";

    static final class World {
        final RegistryAccess.Frozen access;
        final ChunkGenerator generator;
        final LevelHeightAccessor height;
        final RandomState randomState;
        final ChunkGeneratorStructureState structureState;
        final StructureTemplateManager templates;
        final PalettedContainerFactory containers;
        final ResourceKey<Level> levelKey;
        final OracleStructureManager structureManager;
        final Map<Long, ProtoChunk> chunks = new HashMap<>();
        final Map<Long, Integer> stages = new HashMap<>();

        World(String dimension, long seed) throws Exception {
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
            // ReloadableServerResources.updateComponentsAndStaticRegistryTags binds the static tags (block tags and others).
            staticTags.forEach(Registry.PendingTags::apply);
            this.access = layers.compositeAccess();

            LevelStem stem = this.access.lookupOrThrow(Registries.LEVEL_STEM).getValueOrThrow(stemKey);
            DimensionType type = stem.type().value();
            if (dimension.equals("flat_features")) {
                // A flat world with features and lakes; pkg/worldgen tests use the same settings.
                var ops = net.minecraft.resources.RegistryOps.create(com.mojang.serialization.JsonOps.INSTANCE, this.access);
                var settings = net.minecraft.world.level.levelgen.flat.FlatLevelGeneratorSettings.CODEC
                    .parse(ops, com.google.gson.JsonParser.parseString(FLAT_FEATURES)).getOrThrow();
                this.generator = new net.minecraft.world.level.levelgen.FlatLevelSource(settings);
            } else {
                this.generator = stem.generator();
            }
            this.height = LevelHeightAccessor.create(type.minY(), type.height());
            this.containers = PalettedContainerFactory.create(this.access);
            // As ChunkMap and ServerLevel do.
            this.randomState = RandomState.createForGenerator(this.access.lookupOrThrow(Registries.NOISE), seed, this.generator, this.height);
            this.structureState = this.generator.createState(this.access.lookupOrThrow(Registries.STRUCTURE_SET), this.randomState, seed);
            this.structureState.ensureStructuresGenerated();
            Path scratch = Path.of(System.getProperty("user.home"), ".cache/coagulate/worldgen-oracle/scratch");
            Files.createDirectories(scratch);
            LevelStorageSource.LevelStorageAccess storage = LevelStorageSource.createDefault(scratch).createAccess("templates");
            this.templates = new StructureTemplateManager(resources, storage, DataFixers.getDataFixer(), this.access.lookupOrThrow(Registries.BLOCK));
            this.structureManager = new OracleStructureManager(this, new WorldOptions(seed, true, false));
        }

        ProtoChunk chunk(int x, int z) {
            return this.chunks.computeIfAbsent(ChunkPos.pack(x, z),
                k -> new ProtoChunk(new ChunkPos(x, z), UpgradeData.EMPTY, this.height, this.containers, null));
        }

        /// Runs the generation steps of ChunkPyramid.GENERATION_PYRAMID up to the stage, with their neighbour requirements.
        ProtoChunk reach(int x, int z, int stage) {
            ProtoChunk chunk = this.chunk(x, z);
            long key = ChunkPos.pack(x, z);
            int current = this.stages.getOrDefault(key, 0);
            for (int next = current + 1; next <= stage; next++) {
                switch (next) {
                    case STARTS -> this.generator.createStructures(this.access, this.structureState, this.structureManager, chunk, this.templates, this.levelKey).join();
                    case REFERENCES -> {
                        for (int sx = x - 8; sx <= x + 8; sx++) {
                            for (int sz = z - 8; sz <= z + 8; sz++) this.reach(sx, sz, STARTS);
                        }
                        createReferences(chunk);
                    }
                    case NOISE_BIOMES -> this.generator.createNoiseBiomes(this.randomState, Blender.empty(), chunk, this.containers).join();
                    case BIOMES -> {
                        for (int nx = x - 1; nx <= x + 1; nx++) {
                            for (int nz = z - 1; nz <= z + 1; nz++) this.reach(nx, nz, NOISE_BIOMES);
                        }
                        this.generator.createBiomes(this.noiseBiomeResolver(), this.randomState, chunk).join();
                    }
                    default -> throw new IllegalStateException();
                }
                chunk.setPersistedStatus(statusOf(next));
                this.stages.put(key, next);
            }
            return chunk;
        }

        /// Same as ChunkGenerator.createReferences.
        private void createReferences(ProtoChunk chunk) {
            ChunkPos pos = chunk.getPos();
            int minX = pos.getMinBlockX(), minZ = pos.getMinBlockZ();
            for (int sx = pos.x() - 8; sx <= pos.x() + 8; sx++) {
                for (int sz = pos.z() - 8; sz <= pos.z() + 8; sz++) {
                    long sourceKey = ChunkPos.pack(sx, sz);
                    for (StructureStart start : this.chunk(sx, sz).getAllStarts().values()) {
                        if (start.getBoundingBox().intersects(minX, minZ, minX + 15, minZ + 15)) {
                            this.structureManager.addReferenceForStructure(start.getStructure(), sourceKey, chunk);
                        }
                    }
                }
            }
        }

        /// Same as ChunkStatusTasks.makeNoiseBiomeResolver, for neighbours that all have their noise biomes.
        private NoiseBiomeResolver noiseBiomeResolver() {
            return (qx, qy, qz) -> {
                NoiseBiomeChunk noise = this.chunk(QuartPos.toSection(qx), QuartPos.toSection(qz)).getNoiseBiomeChunk();
                return noise.getNoiseBiome(qx, qy, qz);
            };
        }

        void buildTerrain(ProtoChunk chunk, boolean carvers) throws Exception {
            Set<Holder<Biome>> possibleBiomes = chunk.collectBiomesInPalette(new ObjectOpenHashSet<>());
            if (carvers) {
                this.generator.buildTerrain(chunk, Blender.empty(), this.randomState, this.structureManager, null, possibleBiomes).join();
            } else {
                buildTerrainWithoutCarvers(chunk, possibleBiomes);
            }
            chunk.setPersistedStatus(ChunkStatus.TERRAIN);
            this.stages.put(ChunkPos.pack(chunk.getPos().x(), chunk.getPos().z()), TERRAIN);
        }

        /// NoiseBasedChunkGenerator.buildTerrain with a null carving mask.
        private void buildTerrainWithoutCarvers(ProtoChunk chunk, Set<Holder<Biome>> possibleBiomes) throws Exception {
            if (!(this.generator instanceof NoiseBasedChunkGenerator noiseGenerator)) return;
            NoiseGeneratorSettings settings = noiseGenerator.generatorSettings().value();
            NoiseSettings noiseSettings = settings.noiseSettings().clampToHeightAccessor(chunk.getHeightAccessorForGeneration());
            if (noiseSettings.height() <= 0 || SharedConstants.debugVoidTerrain(chunk.getPos())) return;
            Class<NoiseBasedChunkGenerator> c = NoiseBasedChunkGenerator.class;
            Method chunkVolume = c.getDeclaredMethod("chunkVolume", ChunkAccess.class, NoiseSettings.class);
            Method samplerFields = c.getDeclaredMethod("chunkSamplerFields", ChunkAccess.class, Blender.class, StructureManager.class, DensityVolume.class);
            Method createNoiseChunk = c.getDeclaredMethod("createNoiseChunk", RandomState.class, DensityVolume.class, ContextMap.class);
            chunkVolume.setAccessible(true);
            samplerFields.setAccessible(true);
            createNoiseChunk.setAccessible(true);
            DensityVolume volume = (DensityVolume)chunkVolume.invoke(null, chunk, noiseSettings);
            ContextMap fields = (ContextMap)samplerFields.invoke(null, chunk, Blender.empty(), this.structureManager, volume);
            try (NoiseChunk noiseChunk = (NoiseChunk)createNoiseChunk.invoke(noiseGenerator, this.randomState, volume, fields)) {
                ChunkTerrainBuilder builder = new ChunkTerrainBuilder(
                    this.randomState, noiseChunk.cachingSamplers(), noiseChunk.volumeWithBlocks(), settings.materialRule().value(), chunk, possibleBiomes
                );
                builder.fillChunk(chunk, noiseChunk, null);
            }
        }

        /// The structure starts that the Beardifier of this chunk reads.
        String structureRecord(ProtoChunk chunk) {
            ChunkPos pos = chunk.getPos();
            List<StructureStart> starts = this.structureManager.startsForStructure(pos.x(), pos.z(), s -> s.terrainAdaptation() != TerrainAdjustment.NONE);
            Registry<Structure> registry = this.access.lookupOrThrow(Registries.STRUCTURE);
            TreeSet<String> names = new TreeSet<>();
            for (StructureStart start : starts) {
                names.add(registry.getKey(start.getStructure()) + "@" + start.getChunkPos().x() + "," + start.getChunkPos().z());
            }
            StringBuilder sb = new StringBuilder("structures " + pos.x() + " " + pos.z() + " " + names.size());
            for (String n : names) sb.append(' ').append(n);
            return sb.toString();
        }

        /// Compares oracle output with the chunks that a vanilla server saved.
        /// With nofeatures, the world was made with -DMC_DEBUG_ENABLED=true -DMC_DEBUG_DISABLE_FEATURES=true: every proto chunk at
        /// TERRAIN or later keeps its terrain blocks. Without it, only TERRAIN chunks with no FEATURES neighbour are compared.
        boolean compare(Path worldDir, int max, boolean noFeatures, boolean carvers) throws Exception {
            Path regionDir = DimensionType.getStorageFolder(this.levelKey, worldDir).resolve("region");
            Map<Long, CompoundTag> saved = new HashMap<>();
            RegionStorageInfo info = new RegionStorageInfo("oracle", this.levelKey, "chunk");
            try (var files = Files.list(regionDir)) {
                for (Path file : files.filter(p -> p.toString().endsWith(".mca")).sorted().toList()) {
                    try (RegionFile region = new RegionFile(info, file, regionDir, false)) {
                        String[] parts = file.getFileName().toString().split("\\.");
                        int rx = Integer.parseInt(parts[1]), rz = Integer.parseInt(parts[2]);
                        for (int i = 0; i < 32; i++) {
                            for (int j = 0; j < 32; j++) {
                                ChunkPos pos = new ChunkPos(rx * 32 + i, rz * 32 + j);
                                if (!region.hasChunk(pos)) continue;
                                try (DataInputStream in = region.getChunkDataInputStream(pos)) {
                                    if (in != null) saved.put(ChunkPos.pack(pos.x(), pos.z()), NbtIo.read(in));
                                }
                            }
                        }
                    }
                }
            }
            System.err.println("saved chunks: " + saved.size());
            List<Long> keys = new ArrayList<>(saved.keySet());
            keys.sort(Comparator.comparingLong(k -> (long)ChunkPos.getX(k) * ChunkPos.getX(k) + (long)ChunkPos.getZ(k) * ChunkPos.getZ(k)));
            int biomeChecked = 0, biomeFailed = 0, blockChecked = 0, blockFailed = 0, withStructures = 0;
            List<long[]> pristine = new ArrayList<>();
            for (long key : keys) {
                CompoundTag tag = saved.get(key);
                ChunkStatus status = status(tag);
                int x = ChunkPos.getX(key), z = ChunkPos.getZ(key);
                if (status.isOrAfter(ChunkStatus.BIOMES) && biomeChecked < max) {
                    biomeChecked++;
                    ProtoChunk chunk = this.reach(x, z, BIOMES);
                    String diff = compareBiomes(chunk, tag);
                    if (diff != null) {
                        biomeFailed++;
                        System.out.println("biome mismatch " + x + " " + z + " " + status + ": " + diff);
                    }
                }
                boolean proto = status.isOrAfter(ChunkStatus.TERRAIN) && !status.isOrAfter(ChunkStatus.FULL);
                if (noFeatures ? proto : status == ChunkStatus.TERRAIN && isPristine(saved, x, z)) pristine.add(new long[]{x, z});
            }
            System.out.println("biomes: checked " + biomeChecked + " chunks, " + biomeFailed + " different");
            for (long[] p : pristine) {
                if (blockChecked >= max) break;
                int x = (int)p[0], z = (int)p[1];
                ProtoChunk chunk = this.reach(x, z, REFERENCES);
                this.reach(x, z, BIOMES);
                String structures = this.structureRecord(chunk);
                if (!structures.endsWith(" 0")) withStructures++;
                this.buildTerrain(chunk, carvers);
                blockChecked++;
                String diff = compareBlocks(chunk, saved.get(ChunkPos.pack(x, z)));
                if (diff != null) {
                    blockFailed++;
                    System.out.println("block mismatch " + x + " " + z + " (" + structures + "): " + diff);
                }
            }
            System.out.println("blocks (" + (carvers ? "noise" : "terrain") + " mode): checked " + blockChecked + " pristine terrain chunks (" + withStructures + " near structures), " + blockFailed + " different");
            return biomeFailed == 0 && blockFailed == 0;
        }

        private static ChunkStatus status(CompoundTag tag) {
            Identifier id = Identifier.parse(tag.getStringOr("status", "minecraft:empty"));
            return BuiltInRegistries.CHUNK_STATUS.getValue(id);
        }

        /// A saved chunk at TERRAIN is unchanged only when no neighbour has run FEATURES (features write one chunk wide).
        private static boolean isPristine(Map<Long, CompoundTag> saved, int x, int z) {
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) {
                    CompoundTag n = saved.get(ChunkPos.pack(x + dx, z + dz));
                    if (n != null && status(n).isOrAfter(ChunkStatus.FEATURES)) return false;
                }
            }
            return true;
        }

        private String compareBiomes(ProtoChunk chunk, CompoundTag tag) {
            int found = 0;
            for (Tag t : tag.getListOrEmpty("sections")) {
                CompoundTag section = (CompoundTag)t;
                int sy = section.getByteOr("Y", (byte)0);
                if (sy < chunk.getMinSectionY() || sy > chunk.getMaxSectionY()) continue;
                CompoundTag biomesTag = section.getCompound("biomes").orElse(null);
                if (biomesTag == null) continue;
                PalettedContainerRO<Holder<Biome>> savedBiomes = this.containers.biomeContainerCodec().parse(NbtOps.INSTANCE, biomesTag).getOrThrow();
                found++;
                PalettedContainerRO<Holder<Biome>> own = chunk.getSection(chunk.getSectionIndexFromSectionY(sy)).getBiomes();
                for (int y = 0; y < 16; y++) {
                    for (int z = 0; z < 16; z++) {
                        for (int x = 0; x < 16; x++) {
                            String a = biomeName(own.get(x, y, z)), b = biomeName(savedBiomes.get(x, y, z));
                            if (!a.equals(b)) return "section " + sy + " at " + x + "," + y + "," + z + ": oracle " + a + ", saved " + b;
                        }
                    }
                }
            }
            return found == chunk.getSectionsCount() ? null : "only " + found + " sections with biomes";
        }

        private String compareBlocks(ProtoChunk chunk, CompoundTag tag) {
            int found = 0;
            for (Tag t : tag.getListOrEmpty("sections")) {
                CompoundTag section = (CompoundTag)t;
                int sy = section.getByteOr("Y", (byte)0);
                if (sy < chunk.getMinSectionY() || sy > chunk.getMaxSectionY()) continue;
                CompoundTag statesTag = section.getCompound("block_states").orElse(null);
                if (statesTag == null) continue;
                PalettedContainer<BlockState> savedStates = this.containers.blockStatesContainerCodec().parse(NbtOps.INSTANCE, statesTag).getOrThrow();
                found++;
                PalettedContainer<BlockState> own = chunk.getSection(chunk.getSectionIndexFromSectionY(sy)).getStates();
                for (int y = 0; y < 16; y++) {
                    for (int z = 0; z < 16; z++) {
                        for (int x = 0; x < 16; x++) {
                            BlockState a = own.get(x, y, z), b = savedStates.get(x, y, z);
                            if (a != b) return "section " + sy + " at " + x + "," + y + "," + z + ": oracle " + stateName(a) + ", saved " + stateName(b);
                        }
                    }
                }
            }
            if (found != chunk.getSectionsCount()) return "only " + found + " sections with blocks";
            List<String> savedPost = new ArrayList<>();
            ListTag post = tag.getListOrEmpty("PostProcessing");
            for (int i = 0; i < post.size(); i++) {
                ListTag offsets = post.getList(i).orElse(null);
                if (offsets == null) continue;
                for (int j = 0; j < offsets.size(); j++) savedPost.add(i + ":" + offsets.getShortOr(j, (short)0));
            }
            List<String> ownPost = new ArrayList<>();
            ShortList[] lists = chunk.getPostProcessing();
            for (int i = 0; i < lists.length; i++) {
                if (lists[i] == null) continue;
                for (int j = 0; j < lists[i].size(); j++) ownPost.add(i + ":" + lists[i].getShort(j));
            }
            if (!new TreeSet<>(savedPost).equals(new TreeSet<>(ownPost))) {
                return "post-processing differs: oracle " + ownPost.size() + ", saved " + savedPost.size();
            }
            return null;
        }
    }

    /// The vanilla StructureManager reads chunks from a level. This one reads the oracle chunks; the logic is the same.
    static final class OracleStructureManager extends StructureManager {
        private final World world;

        OracleStructureManager(World world, WorldOptions options) {
            super(null, options, null);
            this.world = world;
        }

        @Override
        public net.minecraft.core.RegistryAccess registryAccess() { return this.world.access; }

        @Override
        public Map<Structure, LongSet> getAllStructuresAt(final int x, final int y, final int z) {
            return this.world.chunk(x >> 4, z >> 4).getAllReferences();
        }

        @Override
        public List<StructureStart> startsForStructure(final int sectionX, final int sectionZ, final Predicate<Structure> matcher) {
            Map<Structure, LongSet> allReferences = this.world.chunk(sectionX, sectionZ).getAllReferences();
            ImmutableList.Builder<StructureStart> result = ImmutableList.builder();
            for (Map.Entry<Structure, LongSet> entry : allReferences.entrySet()) {
                if (matcher.test(entry.getKey())) this.fillStartsForStructure(entry.getKey(), entry.getValue(), result::add);
            }
            return result.build();
        }

        @Override
        public List<StructureStart> startsForStructure(final int sectionX, final int sectionZ, final Structure structure) {
            ImmutableList.Builder<StructureStart> result = ImmutableList.builder();
            this.fillStartsForStructure(structure, this.world.chunk(sectionX, sectionZ).getReferencesForStructure(structure), result::add);
            return result.build();
        }

        @Override
        public void fillStartsForStructure(final Structure structure, final LongSet referencesForStructure, final Consumer<StructureStart> consumer) {
            for (long key : referencesForStructure) {
                StructureStart start = this.getStartForStructure(structure, this.world.chunk(ChunkPos.getX(key), ChunkPos.getZ(key)));
                if (start != null) consumer.accept(start);
            }
        }
    }

    private static String biomeName(Holder<Biome> biome) {
        return biome.unwrapKey().orElseThrow().identifier().toString();
    }

    static String stateName(BlockState state) {
        StringBuilder sb = new StringBuilder(BuiltInRegistries.BLOCK.getKey(state.getBlock()).toString());
        List<Property<?>> properties = new ArrayList<>(state.getProperties());
        if (properties.isEmpty()) return sb.toString();
        properties.sort(Comparator.comparing(Property::getName));
        sb.append('[');
        for (int i = 0; i < properties.size(); i++) {
            if (i > 0) sb.append(',');
            sb.append(propertyValue(state, properties.get(i)));
        }
        return sb.append(']').toString();
    }

    private static <T extends Comparable<T>> String propertyValue(BlockState state, Property<T> property) {
        return property.getName() + "=" + property.getName(state.getValue(property));
    }

    private static final class Rle {
        private final StringBuilder sb;
        private String last;
        private int count;

        Rle(StringBuilder sb) { this.sb = sb; }

        void add(String value) {
            if (value.equals(this.last)) {
                this.count++;
                return;
            }
            this.flush();
            this.last = value;
            this.count = 1;
        }

        void flush() {
            if (this.last != null) this.sb.append(' ').append(this.count).append('*').append(this.last);
            this.last = null;
        }
    }

    private static String noiseBiomeRecord(World world, int cx, int cz) {
        NoiseBiomeChunk noise = world.chunk(cx, cz).getNoiseBiomeChunk();
        int minQuartY = QuartPos.fromBlock(world.height.getMinY());
        int quartHeight = QuartPos.fromBlock(world.height.getHeight());
        StringBuilder sb = new StringBuilder("noisebiomes " + cx + " " + cz);
        Rle rle = new Rle(sb);
        for (int qy = 0; qy < quartHeight; qy++) {
            for (int qz = 0; qz < 4; qz++) {
                for (int qx = 0; qx < 4; qx++) rle.add(biomeName(noise.getNoiseBiome(QuartPos.fromSection(cx) + qx, minQuartY + qy, QuartPos.fromSection(cz) + qz)));
            }
        }
        rle.flush();
        return sb.toString();
    }

    private static String biomeRecord(ProtoChunk chunk) {
        ChunkPos pos = chunk.getPos();
        StringBuilder sb = new StringBuilder("biomes " + pos.x() + " " + pos.z());
        Rle rle = new Rle(sb);
        for (int y = chunk.getMinY(); y <= chunk.getMaxY(); y++) {
            for (int z = 0; z < 16; z++) {
                for (int x = 0; x < 16; x++) rle.add(biomeName(chunk.getBiome(pos.getMinBlockX() + x, y, pos.getMinBlockZ() + z)));
            }
        }
        rle.flush();
        return sb.toString();
    }

    private static String blockRecord(ProtoChunk chunk) {
        ChunkPos pos = chunk.getPos();
        StringBuilder sb = new StringBuilder("blocks " + pos.x() + " " + pos.z());
        Rle rle = new Rle(sb);
        Map<BlockState, String> names = new HashMap<>();
        BlockPos.MutableBlockPos p = new BlockPos.MutableBlockPos();
        for (int y = chunk.getMinY(); y <= chunk.getMaxY(); y++) {
            for (int z = 0; z < 16; z++) {
                for (int x = 0; x < 16; x++) {
                    BlockState state = chunk.getBlockState(p.set(pos.getMinBlockX() + x, y, pos.getMinBlockZ() + z));
                    rle.add(names.computeIfAbsent(state, ChunkOracle::stateName));
                }
            }
        }
        rle.flush();
        return sb.toString();
    }

    private static String postRecord(ProtoChunk chunk) {
        ChunkPos pos = chunk.getPos();
        List<String> entries = new ArrayList<>();
        ShortList[] lists = chunk.getPostProcessing();
        for (int i = 0; i < lists.length; i++) {
            if (lists[i] == null) continue;
            for (int j = 0; j < lists[i].size(); j++) {
                BlockPos b = ProtoChunk.unpackOffsetCoordinates(lists[i].getShort(j), chunk.getSectionYFromSectionIndex(i), pos);
                entries.add(b.getX() + "," + b.getY() + "," + b.getZ());
            }
        }
        StringBuilder sb = new StringBuilder("post " + pos.x() + " " + pos.z() + " " + entries.size());
        for (String e : entries) sb.append(' ').append(e);
        return sb.toString();
    }
}
