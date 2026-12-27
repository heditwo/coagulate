import java.io.PrintWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.SectionPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.EntityTypes;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.EmptyBlockGetter;
import net.minecraft.world.level.LightLayer;
import net.minecraft.world.level.NaturalSpawner;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.chunk.LevelChunkSection;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.LegacyRandomSource;
import net.minecraft.world.level.levelgen.RandomSupport;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.pathfinder.PathComputationType;

/// Ground truth for the SPAWN chunk status (NoiseBasedChunkGenerator.spawnOriginalMobs and
/// NaturalSpawner.spawnMobsForChunkGeneration).
///
/// Mode `chunks` makes the 3 x 3 chunks around each target to FEATURES, lights them as the chunk map
/// does before SPAWN (INITIALIZE_LIGHT for the 3 x 3 chunks, then LIGHT for the target), and runs the
/// vanilla spawn step on the target. It writes the blocks and heightmaps of the 9 chunks, each light
/// value that the step reads, and the mobs that it adds.
///
/// Mode `blocks` writes the block-state predicates that the step uses, for every block state.
public final class SpawnChunkOracle {
    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        if (args.length == 1 && args[0].equals("blocks")) {
            // Loading a world binds the block tags of the vanilla data pack.
            new ChunkOracle.World("overworld", 0L);
            writeBlocks();
            return;
        }
        if (args.length == 6 && args[0].equals("find")) {
            find(args[1], Long.parseLong(args[2]), Integer.parseInt(args[3]), Integer.parseInt(args[4]), Integer.parseInt(args[5]));
            return;
        }
        if (args.length < 5 || !args[0].equals("chunks")) {
            System.err.println("usage: SpawnChunkOracle chunks DIMENSION SEED CX CZ [CX CZ ...] [sparse] | blocks | find DIMENSION SEED RADIUS STEP PER_BIOME");
            System.exit(2);
        }
        String dimension = args[1];
        long seed = Long.parseLong(args[2]);
        List<String> rest = new ArrayList<>(List.of(args).subList(3, args.length));
        // With `sparse`, a target where the step tried no place is written only for one target in ten.
        boolean sparse = rest.remove("sparse");
        ChunkOracle.World world = new ChunkOracle.World(dimension, seed);
        // Without structures: some structure blocks need registries that the oracle does not bind. The
        // spawn step only reads the blocks, which the output gives.
        FeatureOracle.Decorator decorator = new FeatureOracle.Decorator(world, seed, false);
        List<String> out = new ArrayList<>();
        out.add("meta spawn " + dimension + " " + seed + " " + world.height.getMinY() + " " + world.height.getHeight());
        for (int i = 0; i + 1 < rest.size(); i += 2) {
            int cx = Integer.parseInt(rest.get(i)), cz = Integer.parseInt(rest.get(i + 1));
            world.chunks.clear();
            world.stages.clear();
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) decorator.decorate(cx + dx, cz + dz, null);
            }
            SpawnRegion region = new SpawnRegion(decorator, world.chunk(cx, cz));
            region.light(cx, cz);
            spawnOriginalMobs(region, world.chunk(cx, cz).getPos(), seed);
            if (sparse && region.lightReads.isEmpty() && region.spawns.isEmpty() && (i / 2) % 10 != 0) continue;
            out.add("target " + cx + " " + cz);
            dumpArea(region, world.chunk(cx, cz), out);
            for (Map.Entry<Long, Integer> e : region.lightReads.entrySet()) {
                BlockPos p = BlockPos.of(e.getKey());
                out.add("light " + p.getX() + " " + p.getY() + " " + p.getZ() + " " + e.getValue());
            }
            for (String s : region.spawns) out.add(s);
            System.err.println("done " + cx + " " + cz + ": " + region.spawns.size() + " mobs");
        }
        Path file = Path.of("spawn-chunks-" + dimension + "-" + seed + ".txt");
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(file))) {
            for (String line : out) w.println(line);
        }
        System.err.println("wrote " + file.toAbsolutePath());
        System.exit(0);
    }

    /// The blocks of the target chunk and of the ring of blocks around it (`area X0 Z0 TOKENS`: 18 x 18
    /// columns from X0, Z0, y from the bottom outermost, then z, then x), and the heightmaps of the target.
    private static void dumpArea(SpawnRegion region, ProtoChunk chunk, List<String> out) {
        int x0 = chunk.getPos().getMinBlockX() - 1, z0 = chunk.getPos().getMinBlockZ() - 1;
        StringBuilder sb = new StringBuilder("area " + x0 + " " + z0);
        FeatureOracle.Rle rle = new FeatureOracle.Rle(sb);
        Map<BlockState, String> names = new java.util.HashMap<>();
        BlockPos.MutableBlockPos p = new BlockPos.MutableBlockPos();
        for (int y = chunk.getMinY(); y <= chunk.getMaxY(); y++) {
            for (int z = 0; z < 18; z++) {
                for (int x = 0; x < 18; x++) rle.add(names.computeIfAbsent(region.getBlockState(p.set(x0 + x, y, z0 + z)), ChunkOracle::stateName));
            }
        }
        rle.flush();
        out.add(sb.toString());
        String head = chunk.getPos().x() + " " + chunk.getPos().z();
        for (Heightmap.Types type : Heightmap.Types.values()) {
            if (!chunk.hasPrimedHeightmap(type)) continue;
            Heightmap map = chunk.getOrCreateHeightmapUnprimed(type);
            StringBuilder h = new StringBuilder("heightmap " + head + " " + type.name());
            FeatureOracle.Rle hr = new FeatureOracle.Rle(h);
            for (int z = 0; z < 16; z++) {
                for (int x = 0; x < 16; x++) hr.add(Integer.toString(map.getFirstAvailable(x, z)));
            }
            hr.flush();
            out.add(h.toString());
        }
    }

    /// NoiseBasedChunkGenerator.spawnOriginalMobs: the generator takes a WorldGenRegion, so its three
    /// lines are repeated here with the oracle region.
    private static void spawnOriginalMobs(SpawnRegion region, ChunkPos center, long seed) {
        BlockPos sourcePos = center.getWorldPosition().atY(region.getMaxY());
        WorldgenRandom random = new WorldgenRandom(new LegacyRandomSource(RandomSupport.generateUniqueSeed()));
        random.setDecorationSeed(seed, center.getMinBlockX(), center.getMinBlockZ());
        NaturalSpawner.spawnMobsForChunkGeneration(region, sourcePos, center, random);
    }

    /// Prints, for each biome, up to PER_BIOME chunks (on a grid of STEP chunks within RADIUS chunks of
    /// 0, 0) whose top corner block is in the biome: `find BIOME CX CZ`.
    private static void find(String dimension, long seed, int radius, int step, int perBiome) throws Exception {
        ChunkOracle.World world = new ChunkOracle.World(dimension, seed);
        var biomes = new net.minecraft.world.level.biome.BiomeManager(
            world.generator.getBiomeSource().createUncachedResolver(world.randomState), net.minecraft.world.level.biome.BiomeManager.obfuscateSeed(seed));
        int top = world.height.getMinY() + world.height.getHeight() - 1;
        Map<String, Integer> found = new LinkedHashMap<>();
        List<String> out = new ArrayList<>();
        for (int cx = -radius; cx <= radius; cx += step) {
            for (int cz = -radius; cz <= radius; cz += step) {
                String biome = biomes.getBiome(cx * 16, top, cz * 16).unwrapKey().orElseThrow().identifier().getPath();
                int n = found.merge(biome, 1, Integer::sum);
                if (n <= perBiome) out.add("find " + biome + " " + cx + " " + cz);
            }
        }
        Files.write(Path.of("spawn-find-" + dimension + "-" + seed + ".txt"), out);
        System.err.println("biomes " + found);
        System.exit(0);
    }

    /// The oracle region during SPAWN: it records the light that the step reads and the mobs it adds.
    static final class SpawnRegion extends FeatureOracle.OracleRegion {
        final Map<Long, Integer> lightReads = new LinkedHashMap<>();
        final List<String> spawns = new ArrayList<>();

        SpawnRegion(FeatureOracle.Decorator decorator, ProtoChunk center) {
            super(decorator, center);
        }

        /// ThreadedLevelLightEngine.initializeLight for the 3 x 3 chunks in one batch, then lightChunk
        /// for the center.
        void light(int cx, int cz) {
            List<ProtoChunk> chunks = new ArrayList<>();
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) chunks.add((ProtoChunk)this.getChunk(cx + dx, cz + dz));
            }
            for (ProtoChunk chunk : chunks) {
                chunk.initializeLightSources();
                LevelChunkSection[] sections = chunk.getSections();
                for (int i = 0; i < chunk.getSectionsCount(); i++) {
                    if (!sections[i].hasOnlyAir()) this.light.updateSectionStatus(SectionPos.of(chunk.getPos(), chunk.getSectionYFromSectionIndex(i)), false);
                }
            }
            this.light.runLightUpdates();
            for (ProtoChunk chunk : chunks) {
                this.light.setLightEnabled(chunk.getPos(), false);
                this.light.retainData(chunk.getPos(), false);
            }
            this.light.propagateLightSources(new ChunkPos(cx, cz));
            this.light.runLightUpdates();
        }

        @Override
        public int getRawBrightness(final BlockPos pos, final int darkening) {
            int v = super.getRawBrightness(pos, darkening);
            if (darkening == 0) this.lightReads.putIfAbsent(pos.asLong(), v);
            else throw new IllegalStateException("raw brightness with sky darkening " + darkening);
            return v;
        }

        @Override
        public int getBrightness(final LightLayer layer, final BlockPos pos) {
            throw new IllegalStateException("light layer read during SPAWN at " + pos);
        }

        /// Mobs as `spawn` lines; the passengers that finalizeSpawn adds as `passenger` lines.
        @Override
        public boolean addFreshEntity(final Entity entity) {
            this.spawns.add((entity.isPassenger() ? "passenger " : "spawn ") + BuiltInRegistries.ENTITY_TYPE.getKey(entity.getType()) + " " + Double.doubleToRawLongBits(entity.getX()) + " "
                + Double.doubleToRawLongBits(entity.getY()) + " " + Double.doubleToRawLongBits(entity.getZ()) + " " + Float.floatToRawIntBits(entity.getYRot()));
            return true;
        }
    }

    /// One line per block state: `state ID BITS BLOCK`. Bit 0 is isPathfindable(LAND); then for each probe
    /// type (pig, ocelot, polar bear, strider, fox) one bit for isValidSpawn and one bit for
    /// NaturalSpawner.isValidEmptySpawnBlock, in that order.
    private static void writeBlocks() throws Exception {
        EntityType<?>[] probes = {EntityTypes.PIG, EntityTypes.OCELOT, EntityTypes.POLAR_BEAR, EntityTypes.STRIDER, EntityTypes.FOX};
        List<String> out = new ArrayList<>();
        for (BlockState state : Block.BLOCK_STATE_REGISTRY) {
            int bits = state.isPathfindable(PathComputationType.LAND) ? 1 : 0;
            int bit = 1;
            for (EntityType<?> type : probes) {
                if (state.isValidSpawn(EmptyBlockGetter.INSTANCE, BlockPos.ZERO, type)) bits |= 1 << bit;
                if (NaturalSpawner.isValidEmptySpawnBlock(EmptyBlockGetter.INSTANCE, BlockPos.ZERO, state, state.getFluidState(), type)) bits |= 1 << (bit + 1);
                bit += 2;
            }
            out.add("state " + Block.BLOCK_STATE_REGISTRY.getId(state) + " " + bits + " " + BuiltInRegistries.BLOCK.getKey(state.getBlock()));
        }
        Files.write(Path.of("spawn-blocks.txt"), out);
        System.err.println("wrote " + out.size() + " states");
        System.exit(0);
    }
}