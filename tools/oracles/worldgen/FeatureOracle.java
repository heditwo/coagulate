import java.io.PrintWriter;
import java.lang.reflect.Field;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.function.Function;
import java.util.function.Predicate;
import java.util.function.Supplier;
import java.util.stream.Collectors;

import it.unimi.dsi.fastutil.ints.IntArraySet;
import it.unimi.dsi.fastutil.ints.IntSet;
import it.unimi.dsi.fastutil.objects.ObjectArraySet;
import it.unimi.dsi.fastutil.shorts.ShortList;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderSet;
import net.minecraft.core.QuartPos;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistryAccess;
import net.minecraft.core.SectionPos;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.resources.Identifier;
import net.minecraft.server.Bootstrap;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.dedicated.DedicatedServer;
import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.ServerChunkCache;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.sounds.SoundEvent;
import net.minecraft.sounds.SoundSource;
import net.minecraft.util.RandomSource;
import net.minecraft.world.DifficultyInstance;
import net.minecraft.world.attribute.EnvironmentAttributeReader;
import net.minecraft.world.attribute.EnvironmentAttributeSystem;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.flag.FeatureFlagSet;
import net.minecraft.world.level.BlockGetter;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.StructureManager;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.WorldGenLevel;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.BiomeGenerationSettings;
import net.minecraft.world.level.biome.FeatureSorter;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.EntityBlock;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.border.WorldBorder;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.chunk.LightChunk;
import net.minecraft.world.level.chunk.LightChunkGetter;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.UpgradeData;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.chunk.status.WorldGenContext;
import net.minecraft.world.level.dimension.DimensionType;
import net.minecraft.world.level.entity.EntityTypeTest;
import net.minecraft.world.level.gameevent.GameEvent;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.levelgen.XoroshiroRandomSource;
import net.minecraft.world.level.levelgen.placement.PlacedFeature;
import net.minecraft.world.level.levelgen.placement.PlacementContext;
import net.minecraft.world.level.levelgen.placement.PlacementModifier;
import net.minecraft.world.level.levelgen.structure.BoundingBox;
import net.minecraft.world.level.levelgen.structure.Structure;
import net.minecraft.world.level.levelgen.structure.StructureStart;
import net.minecraft.world.level.lighting.LevelLightEngine;
import net.minecraft.world.level.material.Fluid;
import net.minecraft.world.level.material.FluidState;
import net.minecraft.world.level.storage.LevelData;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.ticks.LevelTickAccess;
import net.minecraft.world.ticks.ProtoChunkTicks;
import net.minecraft.world.ticks.SavedTick;
import net.minecraft.world.ticks.WorldGenTickAccess;
import org.jspecify.annotations.Nullable;
import sun.misc.Unsafe;

/// Writes vanilla chunks after the FEATURES step. See README.md, section "Feature oracle".
public final class FeatureOracle {
    public static void main(String[] args) throws Exception {
        if (args.length == 1 && args[0].equals("trig")) {
            writeTrig();
            return;
        }
        if (args.length < 5) {
            System.err.println("usage: FeatureOracle full|single|counts|terrain|survey DIMENSION SEED CX CZ [CX CZ ...] [nostructures] [name=TAG]");
            System.exit(2);
        }
        String mode = args[0];
        String dimension = args[1];
        long seed = Long.parseLong(args[2]);
        List<String> rest = new ArrayList<>(List.of(args).subList(3, args.length));
        boolean structures = !rest.remove("nostructures");
        // "name=TAG" adds TAG to the output file name, so that target sets do not replace each other.
        String tag = rest.stream().filter(a -> a.startsWith("name=")).map(a -> "-" + a.substring(5)).findFirst().orElse("");
        rest.removeIf(a -> a.startsWith("name="));
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        ChunkOracle.World world = new ChunkOracle.World(dimension, seed);
        Decorator decorator = new Decorator(world, seed, structures);
        List<String> out = new ArrayList<>();
        out.add("meta " + mode + " " + dimension + " " + seed + " " + world.height.getMinY() + " " + world.height.getHeight() + " "
            + (structures ? "structures" : "nostructures") + " nbt");
        for (int i = 0; i + 1 < rest.size(); i += 2) {
            int cx = Integer.parseInt(rest.get(i)), cz = Integer.parseInt(rest.get(i + 1));
            world.chunks.clear();
            world.stages.clear();
            out.add("target " + cx + " " + cz);
            switch (mode) {
                case "full" -> {
                    for (int dx = -1; dx <= 1; dx++) {
                        for (int dz = -1; dz <= 1; dz++) decorator.decorate(cx + dx, cz + dz, null);
                    }
                    decorator.dump(world.chunk(cx, cz), out);
                }
                case "terrain" -> {
                    for (int dx = -1; dx <= 1; dx++) {
                        for (int dz = -1; dz <= 1; dz++) decorator.terrain(cx + dx, cz + dz);
                    }
                    for (int dx = -1; dx <= 1; dx++) {
                        for (int dz = -1; dz <= 1; dz++) decorator.dump(world.chunk(cx + dx, cz + dz), out);
                    }
                }
                case "survey" -> {
                    List<String> lines = new ArrayList<>();
                    decorator.decorate(cx, cz, lines);
                    for (String line : lines) {
                        String[] f = line.split(" ");
                        if (f[0].equals("structure") || Integer.parseInt(f[4]) > 0) out.add(line);
                    }
                }
                case "single", "counts" -> {
                    decorator.decorate(cx, cz, mode.equals("counts") ? out : null);
                    for (int dx = -1; dx <= 1; dx++) {
                        for (int dz = -1; dz <= 1; dz++) decorator.dump(world.chunk(cx + dx, cz + dz), out);
                    }
                }
                default -> throw new IllegalArgumentException("unknown mode " + mode);
            }
            System.err.println("done " + cx + " " + cz);
        }
        Path file = Path.of("feature-" + mode + "-" + dimension + "-" + seed + (structures ? "" : "-nostructures") + tag + ".txt");
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(file))) {
            for (String line : out) w.println(line);
        }
        System.err.println("wrote " + file.toAbsolutePath());
        System.exit(0);
    }

    /// Math.sin, Math.cos and Math.pow (raw bits) for the arguments that generation uses and for the
    /// special cases of the HotSpot stubs.
    static void writeTrig() throws Exception {
        java.util.Random random = new java.util.Random(42L);
        List<String> out = new ArrayList<>();
        for (int i = 0; i < 24000; i++) {
            double x;
            if (i < 10000) x = random.nextFloat() * (float)Math.PI;
            else if (i < 20000) x = (random.nextDouble() - 0.5) * 20.0;
            else if (i < 22000) x = (random.nextDouble() - 0.5) * 2.0e6;
            else if (i < 23000) x = (random.nextDouble() - 0.5) * Math.pow(10.0, random.nextInt(300));
            else x = Double.longBitsToDouble(random.nextLong());
            out.add("trig " + Double.doubleToRawLongBits(x) + " " + Double.doubleToRawLongBits(Math.sin(x)) + " " + Double.doubleToRawLongBits(Math.cos(x)));
        }
        double[] special = {0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 2.0, -2.0, 3.0, -3.0, 2.5, -2.5, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY, Double.NaN,
            1e308, -1e308, 1e-308, Double.MIN_VALUE, -Double.MIN_VALUE, 0.9999999999999999, 1.0000000000000002, 1023.0, 1075.0, -1075.0, 1e10, -1e10, Math.E, 4.0e15, 9.007199254740993e15};
        for (double x : special) {
            for (double y : special) pow(out, x, y);
        }
        for (int i = 0; i < 70000; i++) {
            double x, y;
            int kind = i / 10000;
            if (kind == 0) { x = random.nextDouble() * 0.384; y = i % 2 == 0 ? 1.3333333333333333 : 0.6666666666666666; }
            else if (kind == 1) { x = Math.E; y = -(random.nextDouble() * 400.0) / 16.0; }
            else if (kind == 2) { x = Math.exp((random.nextDouble() - 0.5) * 100.0) * (random.nextBoolean() ? 1 : -1); y = (random.nextDouble() - 0.5) * 40.0; }
            else if (kind == 3) { x = (random.nextDouble() - 0.5) * 20.0; y = random.nextInt(41) - 20; }
            else if (kind == 4) { x = 1.0 + (random.nextDouble() - 0.5) * 0.2; y = (random.nextDouble() - 0.5) * 2000.0; }
            else if (kind == 5) { x = Math.exp((random.nextDouble() - 0.5) * 60.0); y = (random.nextDouble() - 0.5) * 100.0; }
            else { x = Double.longBitsToDouble(random.nextLong()); y = random.nextBoolean() ? Double.longBitsToDouble(random.nextLong()) : random.nextInt(9) - 4; }
            pow(out, x, y);
        }
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(Path.of("feature-trig.txt")))) {
            for (String line : out) w.println(line);
        }
    }

    private static void pow(List<String> out, double x, double y) {
        out.add("pow " + Double.doubleToRawLongBits(x) + " " + Double.doubleToRawLongBits(y) + " " + Double.doubleToRawLongBits(Math.pow(x, y)));
    }

    static final class Decorator {
        final ChunkOracle.World world;
        final long seed;
        final boolean structures;
        final ChunkOracle.OracleStructureManager structureManager;
        final FakeServerLevel serverLevel;
        final Supplier<List<FeatureSorter.StepFeatureData>> featuresPerStep;
        final Function<Holder<Biome>, BiomeGenerationSettings> generationSettings;
        final net.minecraft.world.level.biome.BiomeManager uncachedBiomes;

        @SuppressWarnings("unchecked")
        Decorator(ChunkOracle.World world, long seed, boolean structures) throws Exception {
            this.world = world;
            this.seed = seed;
            this.structures = structures;
            this.structureManager = new ChunkOracle.OracleStructureManager(world, new WorldOptions(seed, structures, false));
            this.serverLevel = FakeServerLevel.create(world, seed, structures, this.structureManager);
            this.uncachedBiomes = new net.minecraft.world.level.biome.BiomeManager(
                world.generator.getBiomeSource().createUncachedResolver(world.randomState), net.minecraft.world.level.biome.BiomeManager.obfuscateSeed(seed));
            this.featuresPerStep = (Supplier<List<FeatureSorter.StepFeatureData>>)field(ChunkGenerator.class, "featuresPerStep").get(world.generator);
            this.generationSettings = (Function<Holder<Biome>, BiomeGenerationSettings>)field(ChunkGenerator.class, "generationSettingsGetter").get(world.generator);
        }

        /// The chunk after TERRAIN, with heightmaps primed as ChunkStatusTasks.buildTerrain does.
        /// Without structures, no chunk gets structure starts, as in a world with generate-structures=false.
        ProtoChunk terrain(int x, int z) throws Exception {
            long key = ChunkPos.pack(x, z);
            if (this.world.stages.getOrDefault(key, 0) >= 5) return this.world.chunk(x, z);
            if (!this.structures) {
                for (int sx = x - 8; sx <= x + 8; sx++) {
                    for (int sz = z - 8; sz <= z + 8; sz++) {
                        long k = ChunkPos.pack(sx, sz);
                        if (this.world.stages.getOrDefault(k, 0) < 1) {
                            this.world.chunk(sx, sz).setPersistedStatus(ChunkStatus.STRUCTURE_STARTS);
                            this.world.stages.put(k, 1);
                        }
                    }
                }
            }
            ProtoChunk chunk = this.world.reach(x, z, 2);
            this.world.reach(x, z, 4);
            this.world.buildTerrain(chunk, true);
            Heightmap.primeHeightmaps(chunk, ChunkStatus.FINAL_HEIGHTMAPS);
            Heightmap.copyHeightmap(chunk, Heightmap.Types.WORLD_SURFACE, Heightmap.Types.WORLD_SURFACE_WG);
            Heightmap.copyHeightmap(chunk, Heightmap.Types.OCEAN_FLOOR, Heightmap.Types.OCEAN_FLOOR_WG);
            return chunk;
        }

        /// The FEATURES step of one chunk. With `counts`, the decoration loop is run here (same logic as
        /// ChunkGenerator.applyBiomeDecoration and FeaturePlacer) and one line per placed feature is added.
        void decorate(int x, int z, @Nullable List<String> counts) throws Exception {
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) this.terrain(x + dx, z + dz);
            }
            ProtoChunk chunk = this.world.chunk(x, z);
            chunk.setNoiseBiomeChunk(null);
            OracleRegion region = new OracleRegion(this, chunk);
            if (counts == null) {
                this.world.generator.applyBiomeDecoration(region, chunk, this.structureManager);
            } else {
                this.decorateCounted(region, chunk, counts);
            }
            chunk.setPersistedStatus(ChunkStatus.FEATURES);
            this.world.stages.put(ChunkPos.pack(x, z), 6);
        }

        private void decorateCounted(OracleRegion region, ProtoChunk chunk, List<String> counts) {
            ChunkPos center = chunk.getPos();
            SectionPos sectionPos = SectionPos.of(center, region.getMinSectionY());
            BlockPos origin = sectionPos.origin();
            Registry<Structure> structureRegistry = this.world.access.lookupOrThrow(Registries.STRUCTURE);
            Registry<PlacedFeature> placedRegistry = this.world.access.lookupOrThrow(Registries.PLACED_FEATURE);
            Map<Integer, List<Structure>> structuresByStep = structureRegistry.stream().collect(Collectors.groupingBy(s -> s.step().ordinal()));
            List<FeatureSorter.StepFeatureData> featureList = this.featuresPerStep.get();
            WorldgenRandom random = new WorldgenRandom(new XoroshiroRandomSource(0L));
            long decorationSeed = random.setDecorationSeed(this.seed, origin.getX(), origin.getZ());
            Set<Holder<Biome>> possibleBiomes = new ObjectArraySet<>();
            ChunkPos.rangeClosed(center, 1).forEach(p -> region.getChunk(p.x(), p.z()).collectBiomesInPalette(possibleBiomes));
            possibleBiomes.retainAll(this.world.generator.getBiomeSource().possibleBiomes());
            int steps = Math.max(11, featureList.size());
            for (int step = 0; step < steps; step++) {
                int index = 0;
                if (this.structures) {
                    for (Structure structure : structuresByStep.getOrDefault(step, Collections.emptyList())) {
                        random.setFeatureSeed(decorationSeed, index, step);
                        int before = region.sets;
                        List<StructureStart> starts = this.structureManager.startsForStructure(sectionPos.x(), sectionPos.z(), structure);
                        for (StructureStart start : starts) {
                            start.placeInChunk(region, this.structureManager, this.world.generator, random, writableArea(chunk), center);
                        }
                        if (!starts.isEmpty()) {
                            counts.add("structure " + step + " " + index + " " + structureRegistry.getKey(structure) + " " + starts.size() + " " + (region.sets - before));
                        }
                        index++;
                    }
                }
                if (step >= featureList.size()) continue;
                IntSet possible = new IntArraySet();
                FeatureSorter.StepFeatureData data = featureList.get(step);
                for (Holder<Biome> biome : possibleBiomes) {
                    List<HolderSet<PlacedFeature>> features = this.generationSettings.apply(biome).features();
                    if (step < features.size()) features.get(step).stream().map(Holder::value).forEach(f -> possible.add(data.indexMapping().applyAsInt(f)));
                }
                int[] indices = possible.toIntArray();
                Arrays.sort(indices);
                for (int k : indices) {
                    PlacedFeature feature = data.features().get(k);
                    random.setFeatureSeed(decorationSeed, k, step);
                    int before = region.sets;
                    int[] positions = new int[1];
                    boolean placed = placeCounted(region, feature, random, origin, positions);
                    counts.add("feature " + step + " " + k + " " + placedRegistry.getKey(feature) + " " + positions[0] + " " + (region.sets - before) + " " + placed);
                }
            }
        }

        /// FeaturePlacer.placeWithBiomeCheck, counting the positions that reach the feature.
        private boolean placeCounted(OracleRegion region, PlacedFeature placed, RandomSource random, BlockPos origin, int[] positions) {
            PlacementContext context = new PlacementContext(region, this.world.generator, Optional.of(placed));
            var feature = placed.feature().value();
            List<PlacementModifier> placement = placed.placement();
            if (placement.isEmpty()) {
                positions[0]++;
                return feature.place(region, this.world.generator, random, origin);
            }
            boolean placedAny = false;
            List<BlockPos> stack = new ArrayList<>();
            List<Integer> stackIndex = new ArrayList<>();
            stack.add(origin);
            stackIndex.add(0);
            List<BlockPos> modified = new ArrayList<>();
            while (!stack.isEmpty()) {
                BlockPos pos = stack.removeLast();
                int index = stackIndex.removeLast();
                modified.clear();
                placement.get(index).modify(context, random, pos, modified::add);
                if (index + 1 < placement.size()) {
                    for (int i = modified.size() - 1; i >= 0; i--) {
                        stack.add(modified.get(i));
                        stackIndex.add(index + 1);
                    }
                } else {
                    for (BlockPos p : new ArrayList<>(modified)) {
                        positions[0]++;
                        placedAny |= feature.place(region, this.world.generator, random, p);
                    }
                }
            }
            return placedAny;
        }

        private static BoundingBox writableArea(ChunkAccess chunk) {
            ChunkPos pos = chunk.getPos();
            int minY = chunk.getHeightAccessorForGeneration().getMinY() + 1;
            int maxY = chunk.getHeightAccessorForGeneration().getMaxY();
            return new BoundingBox(pos.getMinBlockX(), minY, pos.getMinBlockZ(), pos.getMinBlockX() + 15, maxY, pos.getMinBlockZ() + 15);
        }

        void dump(ProtoChunk chunk, List<String> out) {
            ChunkPos pos = chunk.getPos();
            String head = pos.x() + " " + pos.z();
            StringBuilder blocks = new StringBuilder("blocks " + head);
            Rle rle = new Rle(blocks);
            Map<BlockState, String> names = new HashMap<>();
            BlockPos.MutableBlockPos p = new BlockPos.MutableBlockPos();
            for (int y = chunk.getMinY(); y <= chunk.getMaxY(); y++) {
                for (int z = 0; z < 16; z++) {
                    for (int x = 0; x < 16; x++) {
                        rle.add(names.computeIfAbsent(chunk.getBlockState(p.set(pos.getMinBlockX() + x, y, pos.getMinBlockZ() + z)), ChunkOracle::stateName));
                    }
                }
            }
            rle.flush();
            out.add(blocks.toString());
            for (Heightmap.Types type : Heightmap.Types.values()) {
                if (!chunk.hasPrimedHeightmap(type)) continue;
                Heightmap map = chunk.getOrCreateHeightmapUnprimed(type);
                StringBuilder sb = new StringBuilder("heightmap " + head + " " + type.name());
                Rle h = new Rle(sb);
                for (int z = 0; z < 16; z++) {
                    for (int x = 0; x < 16; x++) h.add(Integer.toString(map.getFirstAvailable(x, z)));
                }
                h.flush();
                out.add(sb.toString());
            }
            List<String> post = new ArrayList<>();
            ShortList[] lists = chunk.getPostProcessing();
            for (int i = 0; i < lists.length; i++) {
                if (lists[i] == null) continue;
                for (int j = 0; j < lists[i].size(); j++) {
                    BlockPos b = ProtoChunk.unpackOffsetCoordinates(lists[i].getShort(j), chunk.getSectionYFromSectionIndex(i), pos);
                    post.add(b.getX() + "," + b.getY() + "," + b.getZ());
                }
            }
            out.add(listRecord("post " + head, post));
            List<String> ticks = new ArrayList<>();
            for (SavedTick<Block> t : ((ProtoChunkTicks<Block>)chunk.getBlockTicks()).scheduledTicks()) {
                ticks.add(t.pos().getX() + "," + t.pos().getY() + "," + t.pos().getZ() + "," + BuiltInRegistries.BLOCK.getKey(t.type()) + "," + t.priority().getValue());
            }
            out.add(listRecord("ticks " + head, ticks));
            List<String> fluidTicks = new ArrayList<>();
            for (SavedTick<Fluid> t : ((ProtoChunkTicks<Fluid>)chunk.getFluidTicks()).scheduledTicks()) {
                fluidTicks.add(t.pos().getX() + "," + t.pos().getY() + "," + t.pos().getZ() + "," + BuiltInRegistries.FLUID.getKey(t.type()) + "," + t.priority().getValue());
            }
            out.add(listRecord("fluidticks " + head, fluidTicks));
            List<BlockPos> entities = new ArrayList<>(chunk.getBlockEntitiesPos());
            entities.sort(Comparator.comparingInt((BlockPos b) -> b.getY()).thenComparingInt(b -> b.getZ()).thenComparingInt(b -> b.getX()));
            List<String> be = new ArrayList<>();
            for (BlockPos b : entities) be.add(b.getX() + "," + b.getY() + "," + b.getZ());
            out.add(listRecord("blockentities " + head, be));
            // The saved NBT of each block entity and each entity, one record each (SNBT ends the line).
            for (BlockPos b : entities) {
                CompoundTag tag = chunk.getBlockEntityNbtForSaving(b, this.world.access);
                out.add("benbt " + head + " " + b.getX() + "," + b.getY() + "," + b.getZ() + " " + tag);
            }
            List<CompoundTag> saved = chunk.getEntities();
            out.add("entities " + head + " " + saved.size());
            for (int i = 0; i < saved.size(); i++) out.add("entity " + head + " " + i + " " + saved.get(i));
        }
    }

    private static String listRecord(String head, List<String> entries) {
        StringBuilder sb = new StringBuilder(head + " " + entries.size());
        for (String e : entries) sb.append(' ').append(e);
        return sb.toString();
    }

    static final class Rle {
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

    static Field field(Class<?> c, String name) throws Exception {
        Field f = c.getDeclaredField(name);
        f.setAccessible(true);
        return f;
    }

    static final Unsafe UNSAFE;

    static {
        try {
            Field f = Unsafe.class.getDeclaredField("theUnsafe");
            f.setAccessible(true);
            UNSAFE = (Unsafe)f.get(null);
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    @SuppressWarnings("deprecation")
    static void put(Object target, Class<?> owner, String name, Object value) throws Exception {
        Field f = owner.getDeclaredField(name);
        UNSAFE.putObject(target, UNSAFE.objectFieldOffset(f), value);
    }

    /// A ServerLevel that is never constructed: it only answers the few calls that features make on
    /// `getLevel()` (template manager, chunk generator, entity creation).
    static final class FakeServerLevel extends ServerLevel {
        RegistryAccess access;
        DimensionType type;
        int seaLevel;
        long seed;
        StructureManager structures;

        private FakeServerLevel() {
            super(null, null, null, null, null, null, null, false);
        }

        static FakeServerLevel create(ChunkOracle.World world, long seed, boolean structures, StructureManager structureManager) throws Exception {
            FakeServerLevel level = (FakeServerLevel)UNSAFE.allocateInstance(FakeServerLevel.class);
            level.access = world.access;
            level.type = world.access.lookupOrThrow(Registries.DIMENSION_TYPE).getValueOrThrow(
                net.minecraft.resources.ResourceKey.create(Registries.DIMENSION_TYPE, world.levelKey.identifier().equals(Identifier.withDefaultNamespace("overworld"))
                    ? Identifier.withDefaultNamespace("overworld") : world.levelKey.identifier()));
            level.seaLevel = world.generator.getSeaLevel();
            level.seed = seed;
            level.structures = structureManager;
            // Mobs that structures spawn get equipment, so item components must be bound as after a data load.
            net.minecraft.core.registries.BuiltInRegistries.DATA_COMPONENT_INITIALIZERS.build(world.access).forEach(c -> c.apply());
            MinecraftServer server = (MinecraftServer)UNSAFE.allocateInstance(DedicatedServer.class);
            put(server, MinecraftServer.class, "structureTemplateManager", world.templates);
            put(server, MinecraftServer.class, "worldGenSettings", new net.minecraft.world.level.levelgen.WorldGenSettings(new WorldOptions(seed, structures, false), null));
            put(level, ServerLevel.class, "server", server);
            ChunkMap chunkMap = (ChunkMap)UNSAFE.allocateInstance(ChunkMap.class);
            put(chunkMap, ChunkMap.class, "worldGenContext", new WorldGenContext(level, world.generator, world.templates, null, null, null));
            put(chunkMap, ChunkMap.class, "randomState", world.randomState);
            ServerChunkCache cache = (ServerChunkCache)UNSAFE.allocateInstance(ServerChunkCache.class);
            put(cache, ServerChunkCache.class, "chunkMap", chunkMap);
            put(level, ServerLevel.class, "chunkSource", cache);
            return level;
        }

        @Override
        public StructureManager structureManager() { return this.structures; }

        @Override
        public LevelData getLevelData() { return OracleRegion.NEW_WORLD; }

        EnvironmentAttributeSystem attributes;

        // Villager brains read the time of day while they are made.
        @Override
        public EnvironmentAttributeSystem environmentAttributes() {
            if (this.attributes == null) this.attributes = EnvironmentAttributeSystem.builder().addStaticLayers(this).build();
            return this.attributes;
        }

        @Override
        public int getNextEntityId() { return 1; }

        @Override
        public FeatureFlagSet enabledFeatures() { return WorldDataConfiguration.DEFAULT.enabledFeatures(); }

        @Override
        public RegistryAccess registryAccess() { return this.access; }

        @Override
        public DimensionType dimensionType() { return this.type; }

        @Override
        public int getSeaLevel() { return this.seaLevel; }

        @Override
        public long getSeed() { return this.seed; }

        @Override
        public net.minecraft.world.level.gamerules.GameRules getGameRules() { return new net.minecraft.world.level.gamerules.GameRules(this.enabledFeatures()); }
    }

    /// A WorldGenLevel over the oracle chunks with the behaviour of WorldGenRegion during FEATURES: chunks
    /// at distance 1 are the TERRAIN chunks of the oracle world, chunks at distance 2 to 8 are empty chunks at
    /// STRUCTURE_STARTS (vanilla can see other states there, depending on timing), and writes are limited to
    /// distance 1. Light comes from a light engine with no lit chunk, as before INITIALIZE_LIGHT.
    static class OracleRegion implements WorldGenLevel {
        final Decorator decorator;
        final ProtoChunk center;
        final int centerX;
        final int centerZ;
        final RandomSource random;
        final Map<Long, ProtoChunk> far = new HashMap<>();
        final WorldGenTickAccess<Block> blockTicks = new WorldGenTickAccess<>(pos -> this.getChunk(pos).getBlockTicks());
        final WorldGenTickAccess<Fluid> fluidTicks = new WorldGenTickAccess<>(pos -> this.getChunk(pos).getFluidTicks());
        final LevelLightEngine light;
        final EnvironmentAttributeSystem environmentAttributes;
        long subTicks;
        int sets;

        OracleRegion(Decorator decorator, ProtoChunk center) {
            this.decorator = decorator;
            this.center = center;
            this.centerX = center.getPos().x();
            this.centerZ = center.getPos().z();
            this.random = decorator.world.randomState.getOrCreateRandomFactory(Identifier.withDefaultNamespace("worldgen_region_random"))
                .at(center.getPos().getWorldPosition());
            OracleRegion region = this;
            LightChunkGetter lightChunks = new LightChunkGetter() {
                @Nullable
                @Override
                public LightChunk getChunkForLighting(final int x, final int z) {
                    return region.distance(x, z) <= 8 ? region.getChunk(x, z) : null;
                }

                @Override
                public BlockGetter getLevel() { return region; }
            };
            this.light = new LevelLightEngine(lightChunks, true, decorator.serverLevel.type.hasSkyLight());
            this.environmentAttributes = EnvironmentAttributeSystem.builder().addStaticLayers(this).build();
        }

        private int distance(int x, int z) {
            return Math.max(Math.abs(x - this.centerX), Math.abs(z - this.centerZ));
        }

        @Override
        public ChunkAccess getChunk(final int chunkX, final int chunkZ) {
            return this.getChunk(chunkX, chunkZ, ChunkStatus.EMPTY);
        }

        @Nullable
        @Override
        public ChunkAccess getChunk(final int chunkX, final int chunkZ, final ChunkStatus targetStatus, final boolean loadOrGenerate) {
            int d = this.distance(chunkX, chunkZ);
            if (d <= 1 && targetStatus.isOrBefore(ChunkStatus.TERRAIN)) return this.decorator.world.chunk(chunkX, chunkZ);
            if (d <= 8 && d > 1 && targetStatus.isOrBefore(ChunkStatus.STRUCTURE_STARTS)) {
                return this.far.computeIfAbsent(ChunkPos.pack(chunkX, chunkZ), k -> {
                    ProtoChunk c = new ProtoChunk(new ChunkPos(chunkX, chunkZ), UpgradeData.EMPTY, this.decorator.world.height, this.decorator.world.containers, null);
                    c.setPersistedStatus(ChunkStatus.STRUCTURE_STARTS);
                    return c;
                });
            }
            throw new IllegalStateException("Requested chunk unavailable during world generation: " + chunkX + ", " + chunkZ + " at " + targetStatus);
        }

        @Override
        public boolean hasChunk(final int chunkX, final int chunkZ) {
            return this.distance(chunkX, chunkZ) <= 8;
        }

        @Override
        public BlockState getBlockState(final BlockPos pos) {
            return this.getChunk(SectionPos.blockToSectionCoord(pos.getX()), SectionPos.blockToSectionCoord(pos.getZ())).getBlockState(pos);
        }

        @Override
        public FluidState getFluidState(final BlockPos pos) {
            return this.getChunk(SectionPos.blockToSectionCoord(pos.getX()), SectionPos.blockToSectionCoord(pos.getZ())).getFluidState(pos);
        }

        @Nullable
        @Override
        public Player getNearestPlayer(final double x, final double y, final double z, final double maxDist, @Nullable final Predicate<Entity> predicate) {
            return null;
        }

        @Override
        public int getSkyDarken() { return 0; }

        @Override
        public Holder<Biome> getUncachedBiome(final int x, final int y, final int z) {
            return this.decorator.uncachedBiomes.getBiome(x, y, z);
        }

        @Override
        public LevelLightEngine getLightEngine() { return this.light; }

        @Override
        public boolean destroyBlock(final BlockPos pos, final boolean dropResources, @Nullable final Entity breaker, final int updateLimit) {
            return this.getBlockState(pos).isAir() ? false : this.setBlock(pos, Blocks.AIR.defaultBlockState(), 3, updateLimit);
        }

        @Nullable
        @Override
        public BlockEntity getBlockEntity(final BlockPos pos) {
            ChunkAccess chunk = this.getChunk(pos);
            BlockEntity existing = chunk.getBlockEntity(pos);
            if (existing != null) return existing;
            CompoundTag tag = chunk.getBlockEntityNbt(pos);
            BlockState state = chunk.getBlockState(pos);
            if (tag == null) return null;
            BlockEntity made;
            if ("DUMMY".equals(tag.getStringOr("id", ""))) {
                if (!state.hasBlockEntity()) return null;
                made = ((EntityBlock)state.getBlock()).newBlockEntity(pos, state);
            } else {
                made = BlockEntity.loadStatic(pos, state, tag, this.registryAccess());
            }
            if (made != null) chunk.setBlockEntity(made);
            return made;
        }

        @Override
        public boolean ensureCanWrite(final BlockPos pos) {
            int d = this.distance(SectionPos.blockToSectionCoord(pos.getX()), SectionPos.blockToSectionCoord(pos.getZ()));
            return d <= 1;
        }

        @Override
        public boolean setBlock(final BlockPos pos, final BlockState blockState, @Block.UpdateFlags final int updateFlags, final int updateLimit) {
            if (!this.ensureCanWrite(pos)) return false;
            ChunkAccess chunk = this.getChunk(pos);
            BlockState oldState = chunk.setBlockState(pos, blockState, updateFlags);
            this.sets++;
            if (blockState.hasBlockEntity()) {
                CompoundTag tag = new CompoundTag();
                tag.putInt("x", pos.getX());
                tag.putInt("y", pos.getY());
                tag.putInt("z", pos.getZ());
                tag.putString("id", "DUMMY");
                chunk.setBlockEntityNbt(tag);
            } else if (oldState != null && oldState.hasBlockEntity()) {
                chunk.removeBlockEntity(pos);
            }
            if ((updateFlags & 16) == 0) {
                BlockPos post = blockState.getPostProcessPos(this, pos);
                if (post != null) this.getChunk(post).markPosForPostProcessing(post);
            }
            return true;
        }

        @Override
        public boolean addFreshEntity(final Entity entity) {
            // As WorldGenRegion: the chunk keeps the saved entity (after finalizeSpawn).
            this.getChunk(SectionPos.blockToSectionCoord(entity.getBlockX()), SectionPos.blockToSectionCoord(entity.getBlockZ())).addEntity(entity);
            return true;
        }

        @Override
        public boolean removeBlock(final BlockPos pos, final boolean movedByPiston) {
            return this.setBlockAndUpdate(pos, Blocks.AIR.defaultBlockState());
        }

        @Override
        public WorldBorder getWorldBorder() { return new WorldBorder(); }

        @Override
        public boolean isClientSide() { return false; }

        @Override
        public ServerLevel getLevel() { return this.decorator.serverLevel; }

        @Override
        public RegistryAccess registryAccess() { return this.decorator.world.access; }

        @Override
        public FeatureFlagSet enabledFeatures() { return WorldDataConfiguration.DEFAULT.enabledFeatures(); }

        @Override
        public LevelData getLevelData() { return NEW_WORLD; }

        /// A new world at game time 0 with the default difficulty. Proto chunk ticks keep no time, so the value does not show in the dump.
        static final LevelData NEW_WORLD = new LevelData() {
            @Override
            public LevelData.RespawnData getRespawnData() { return LevelData.RespawnData.DEFAULT; }

            @Override
            public long getGameTime() { return 0L; }

            @Override
            public boolean isHardcore() { return false; }

            @Override
            public net.minecraft.world.Difficulty getDifficulty() { return net.minecraft.world.Difficulty.EASY; }

            @Override
            public boolean isDifficultyLocked() { return false; }
        };

        @Override
        public DifficultyInstance getCurrentDifficultyAt(final BlockPos pos) {
            // A new world: game time 0, no inhabited time, the default difficulty.
            net.minecraft.world.level.MoonPhase phase = this.environmentAttributes.getValue(net.minecraft.world.attribute.EnvironmentAttributes.MOON_PHASE, pos);
            return new DifficultyInstance(net.minecraft.world.Difficulty.EASY, 0L, 0L, DimensionType.MOON_BRIGHTNESS_PER_PHASE[phase.index()]);
        }

        @Nullable
        @Override
        public MinecraftServer getServer() { return this.decorator.serverLevel.getServer(); }

        @Override
        public ServerChunkCache getChunkSource() { return this.decorator.serverLevel.getChunkSource(); }

        @Override
        public long getSeed() { return this.decorator.seed; }

        @Override
        public LevelTickAccess<Block> getBlockTicks() { return this.blockTicks; }

        @Override
        public LevelTickAccess<Fluid> getFluidTicks() { return this.fluidTicks; }

        @Override
        public int getSeaLevel() { return this.decorator.world.generator.getSeaLevel(); }

        @Override
        public RandomSource getRandom() { return this.random; }

        @Override
        public int getHeight(final Heightmap.Types type, final int x, final int z) {
            return this.getChunk(SectionPos.blockToSectionCoord(x), SectionPos.blockToSectionCoord(z)).getHeight(type, x & 15, z & 15) + 1;
        }

        @Override
        public void playSound(@Nullable final Entity except, final BlockPos pos, final SoundEvent sound, final SoundSource source, final float volume, final float pitch) {
        }

        @Override
        public void addParticle(final ParticleOptions particle, final double x, final double y, final double z, final double xd, final double yd, final double zd) {
        }

        @Override
        public void levelEvent(@Nullable final Entity source, final int type, final BlockPos pos, final int data) {
        }

        @Override
        public void gameEvent(final Holder<GameEvent> gameEvent, final Vec3 position, final GameEvent.Context context) {
        }

        @Override
        public DimensionType dimensionType() { return this.decorator.serverLevel.type; }

        @Override
        public boolean isStateAtPosition(final BlockPos pos, final Predicate<BlockState> predicate) {
            return predicate.test(this.getBlockState(pos));
        }

        @Override
        public boolean isFluidAtPosition(final BlockPos pos, final Predicate<FluidState> predicate) {
            return predicate.test(this.getFluidState(pos));
        }

        @Override
        public <T extends Entity> List<T> getEntities(final EntityTypeTest<Entity, T> type, final AABB bb, final Predicate<? super T> selector) {
            return Collections.emptyList();
        }

        @Override
        public List<Entity> getEntities(@Nullable final Entity except, final AABB bb, @Nullable final Predicate<? super Entity> selector) {
            return Collections.emptyList();
        }

        @Override
        public List<Player> players() { return Collections.emptyList(); }

        @Override
        public int getMinY() { return this.decorator.world.height.getMinY(); }

        @Override
        public int getHeight() { return this.decorator.world.height.getHeight(); }

        @Override
        public long nextSubTickCount() { return this.subTicks++; }

        @Override
        public EnvironmentAttributeReader environmentAttributes() { return this.environmentAttributes; }
    }
}
