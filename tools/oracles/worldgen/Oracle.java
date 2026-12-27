import java.io.PrintWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;

import net.minecraft.SharedConstants;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderGetter;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.util.Mth;
import net.minecraft.util.RandomSource;
import net.minecraft.core.QuartPos;
import com.mojang.serialization.Lifecycle;
import net.minecraft.core.MappedRegistry;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistrationInfo;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.LevelHeightAccessor;
import net.minecraft.world.level.biome.CachedChunkBiomeResolver;
import net.minecraft.world.level.chunk.PalettedContainerFactory;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.UpgradeData;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.BiomeManager;
import net.minecraft.world.level.biome.BiomeSource;
import net.minecraft.world.level.biome.Climate;
import net.minecraft.world.level.biome.MultiNoiseBiomeSource;
import net.minecraft.world.level.biome.MultiNoiseBiomeSourceParameterLists;
import net.minecraft.world.level.biome.NoiseBiomeResolver;
import net.minecraft.world.level.biome.TheEndBiomeSource;
import net.minecraft.world.level.levelgen.LegacyRandomSource;
import net.minecraft.world.level.levelgen.NoiseGeneratorSettings;
import net.minecraft.world.level.levelgen.NoiseRouter;
import net.minecraft.world.level.levelgen.PositionalRandomFactory;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.RandomSupport;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.levelgen.XoroshiroRandomSource;
import net.minecraft.world.level.levelgen.densityfunction.DensityBuffer;
import net.minecraft.world.level.levelgen.densityfunction.DensityFunction;
import net.minecraft.world.level.levelgen.densityfunction.DensityFunctions;
import net.minecraft.world.level.levelgen.densityfunction.DensitySampler;
import net.minecraft.world.level.levelgen.densityfunction.DensityVolume;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;
import net.minecraft.world.level.levelgen.synth.Noise;
import net.minecraft.world.level.levelgen.synth.NormalNoise;

/// Writes worldgen test vectors from the vanilla classes. See README.md.
public final class Oracle {
    private static final long[] SEEDS = {0L, 1L, -1L, Long.MIN_VALUE, Long.MAX_VALUE, 12345L, 7046029254386353131L, -4658895280553007687L};
    private static final int[] BOUNDS = {1, 2, 3, 7, 16, 100, 1000, 1073741825, 2147483647};

    public static void main(String[] args) throws Exception {
        if (args.length == 0) {
            System.err.println("usage: Oracle rng | math | noise SEED | density SEED SETTINGS | biome SEED DIMENSION");
            System.exit(2);
        }
        switch (args[0]) {
            case "rng" -> write("rng.txt", Oracle::rng);
            case "math" -> write("math.txt", Oracle::math);
            case "noise" -> {
                long seed = Long.parseLong(args[1]);
                write("noise-" + seed + ".txt", () -> noise(seed));
            }
            case "density" -> {
                long seed = Long.parseLong(args[1]);
                String settings = args[2];
                write("density-" + settings + "-" + seed + ".txt", () -> density(seed, settings));
            }
            case "biome" -> {
                long seed = Long.parseLong(args[1]);
                String dimension = args[2];
                write("biome-" + dimension + "-" + seed + ".txt", () -> biome(seed, dimension));
            }
            default -> {
                System.err.println("unknown mode " + args[0]);
                System.exit(2);
            }
        }
    }

    private static void write(String name, Supplier<List<String>> body) throws Exception {
        List<String> lines = body.get();
        Files.write(Path.of(name), lines);
        System.out.println("wrote " + lines.size() + " lines to " + Path.of(name).toAbsolutePath());
    }

    private static String f(float v) { return Integer.toString(Float.floatToRawIntBits(v)); }

    private static String d(double v) { return Long.toString(Double.doubleToRawLongBits(v)); }

    private static RandomSource make(String kind, long seed) {
        return switch (kind) {
            case "legacy" -> new LegacyRandomSource(seed);
            case "xoroshiro" -> new XoroshiroRandomSource(seed);
            case "worldgen_legacy" -> new WorldgenRandom(new LegacyRandomSource(seed));
            case "worldgen_xoroshiro" -> new WorldgenRandom(new XoroshiroRandomSource(seed));
            default -> throw new IllegalArgumentException(kind);
        };
    }

    private static List<String> rng() {
        List<String> out = new ArrayList<>();
        String[] kinds = {"legacy", "xoroshiro", "worldgen_legacy", "worldgen_xoroshiro"};
        for (long seed : SEEDS) {
            out.add("mix " + seed + " " + RandomSupport.mixStafford13(seed));
            RandomSupport.Seed128bit up = RandomSupport.upgradeSeedTo128bit(seed);
            out.add("upgrade " + seed + " " + up.seedLo() + " " + up.seedHi());
            for (String kind : kinds) {
                StringBuilder sb;
                RandomSource r = make(kind, seed);
                sb = new StringBuilder(kind + " " + seed + " int");
                for (int i = 0; i < 16; i++) sb.append(' ').append(r.nextInt());
                out.add(sb.toString());
                for (int bound : BOUNDS) {
                    r = make(kind, seed);
                    sb = new StringBuilder(kind + " " + seed + " bound " + bound);
                    for (int i = 0; i < 8; i++) sb.append(' ').append(r.nextInt(bound));
                    out.add(sb.toString());
                }
                r = make(kind, seed);
                sb = new StringBuilder(kind + " " + seed + " long");
                for (int i = 0; i < 8; i++) sb.append(' ').append(r.nextLong());
                out.add(sb.toString());
                r = make(kind, seed);
                sb = new StringBuilder(kind + " " + seed + " float");
                for (int i = 0; i < 8; i++) sb.append(' ').append(f(r.nextFloat()));
                out.add(sb.toString());
                r = make(kind, seed);
                sb = new StringBuilder(kind + " " + seed + " double");
                for (int i = 0; i < 8; i++) sb.append(' ').append(d(r.nextDouble()));
                out.add(sb.toString());
                r = make(kind, seed);
                sb = new StringBuilder(kind + " " + seed + " bool");
                for (int i = 0; i < 16; i++) sb.append(' ').append(r.nextBoolean() ? 1 : 0);
                out.add(sb.toString());
                r = make(kind, seed);
                sb = new StringBuilder(kind + " " + seed + " gaussian");
                for (int i = 0; i < 8; i++) sb.append(' ').append(d(r.nextGaussian()));
                out.add(sb.toString());
                r = make(kind, seed);
                r.consumeCount(262);
                out.add(kind + " " + seed + " consume262 " + r.nextLong());
                r = make(kind, seed);
                RandomSource forked = r.fork();
                out.add(kind + " " + seed + " fork " + forked.nextLong() + " " + forked.nextLong() + " " + r.nextLong());
                r = make(kind, seed);
                PositionalRandomFactory p = r.forkPositional();
                out.add(kind + " " + seed + " at " + p.at(1, 2, 3).nextLong() + " " + p.at(-30000000, 320, 29999999).nextLong() + " " + r.nextLong());
                out.add(kind + " " + seed + " hash " + p.fromHashOf("minecraft:continentalness").nextLong() + " " + p.fromHashOf("octave_-7").nextLong() + " " + p.fromHashOf("\u00e9\ud83d\ude00").nextLong());
                out.add(kind + " " + seed + " fromseed " + p.fromSeed(99L).nextLong() + " " + p.fromSeed(-5L).nextLong());
            }
            WorldgenRandom w = new WorldgenRandom(new XoroshiroRandomSource(0L));
            long deco = w.setDecorationSeed(seed, 13, -7);
            out.add("decoration " + seed + " " + deco + " " + w.nextLong());
            w.setFeatureSeed(deco, 5, 3);
            out.add("feature " + seed + " " + w.nextLong());
            w.setLargeFeatureSeed(seed, -100, 250);
            out.add("largefeature " + seed + " " + w.nextLong());
            w.setLargeFeatureWithSalt(seed, -3, 9, 14357617);
            out.add("salt " + seed + " " + w.nextInt(24) + " " + w.nextInt(24));
            WorldgenRandom wl = new WorldgenRandom(new LegacyRandomSource(0L));
            wl.setLargeFeatureWithSalt(seed, -3, 9, 14357617);
            out.add("salt_legacy " + seed + " " + wl.nextInt(24) + " " + wl.nextInt(24));
        }
        int[][] positions = {{0, 0, 0}, {1, 2, 3}, {-37, -51, 119}, {30000000, 320, -30000000}, {-1, -1, -1}, {123456, -64, 654321}};
        for (int[] pos : positions) {
            out.add("getseed " + pos[0] + " " + pos[1] + " " + pos[2] + " " + Mth.getSeed(pos[0], pos[1], pos[2]));
        }
        String[] names = {"", "minecraft:continentalness", "octave_-7", "\u00e9\ud83d\ude00"};
        for (String name : names) {
            RandomSupport.Seed128bit h = RandomSupport.seedFromHashOf(name);
            out.add("md5 " + name.hashCode() + " " + h.seedLo() + " " + h.seedHi());
        }
        return out;
    }

    private static List<String> math() {
        List<String> out = new ArrayList<>();
        StringBuilder sb = new StringBuilder("sin");
        for (int i = 0; i < 65536; i++) sb.append(' ').append(f(Mth.sin(i / 10430.378350470453)));
        out.add(sb.toString());
        java.util.Random r = new java.util.Random(7);
        sb = new StringBuilder("log");
        StringBuilder in = new StringBuilder("login");
        for (int i = 0; i < 2000; i++) {
            double x = i < 1000 ? r.nextDouble() : r.nextDouble() * 1.0E-3;
            in.append(' ').append(d(x));
            sb.append(' ').append(d(Math.log(x)));
        }
        out.add(in.toString());
        out.add(sb.toString());
        return out;
    }

    private static int[][] positions() {
        List<int[]> list = new ArrayList<>(List.of(
            new int[]{0, 0, 0}, new int[]{1, 2, 3}, new int[]{16, 64, 32}, new int[]{-37, -51, 119},
            new int[]{1000, 200, -1000}, new int[]{12345, 7, -54321}, new int[]{-29999999, 319, 29999999}
        ));
        java.util.Random r = new java.util.Random(42);
        for (int i = 0; i < 120; i++) {
            int range = i < 60 ? 2000 : 30000000;
            list.add(new int[]{r.nextInt(2 * range) - range, r.nextInt(384) - 64, r.nextInt(2 * range) - range});
        }
        return list.toArray(int[][]::new);
    }

    private static HolderLookup.Provider lookup() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        return VanillaRegistries.createWorldLookup();
    }

    private static final DensityVolume[] VOLUMES = {
        new DensityVolume(5, 9, 5, 0, -64, 0, 4, 8, 4),
        new DensityVolume(4, 16, 4, -1003, 40, 517, 1, 1, 1),
        new DensityVolume(3, 5, 2, 123456, -60, -7777, 4, 8, 4),
        new DensityVolume(16, 1, 16, -48, 0, 96, 1, 1, 1),
        new DensityVolume(2, 3, 2, 5, 7, 9, 3, 5, 2)
    };

    private static List<String> noise(long seed) {
        HolderLookup.Provider lookup = lookup();
        HolderGetter<NormalNoise> noises = lookup.lookupOrThrow(Registries.NOISE);
        NoiseGeneratorSettings settings = lookup.lookupOrThrow(Registries.NOISE_SETTINGS).getOrThrow(NoiseGeneratorSettings.OVERWORLD).value();
        RandomState state = RandomState.createForTesting(noises, seed, settings);
        int[][] positions = positions();
        List<String> out = new ArrayList<>();
        lookup.lookupOrThrow(Registries.NOISE).listElements().forEach(holder -> {
            String key = holder.key().identifier().toString();
            Noise noise = state.getOrCreateNoise(holder.key());
            dumpNoise(out, key, noise, positions);
        });
        for (String name : new String[]{"nether/temperature", "nether/vegetation"}) {
            Holder<NormalNoise> holder = noises.getOrThrow(ResourceKey.create(Registries.NOISE, Identifier.withDefaultNamespace(name)));
            Noise legacy = holder.value().createForLegacyNetherBiome(new LegacyRandomSource(seed + (name.endsWith("vegetation") ? 1L : 0L)));
            dumpNoise(out, "legacy:" + name, legacy, positions);
        }
        return out;
    }

    private static void dumpNoise(List<String> out, String key, Noise noise, int[][] positions) {
        StringBuilder sb = new StringBuilder("noise3 " + key);
        for (int[] p : positions) sb.append(' ').append(f(noise.get(p[0] * 0.9, p[1] * 1.3, p[2] * 0.7)));
        out.add(sb.toString());
        sb = new StringBuilder("noise2 " + key);
        for (int[] p : positions) sb.append(' ').append(f(noise.get(p[0] * 0.25, p[2] * 0.25)));
        out.add(sb.toString());
        for (int v = 0; v < VOLUMES.length; v++) {
            DensityVolume volume = VOLUMES[v];
            DensityBuffer buffer = DensityBuffer.createUnpooled(volume.size());
            buffer.fill(0.5F);
            noise.addToVolume(buffer, volume, 0.37, 1.9, 0.75F);
            sb = new StringBuilder("noisevol " + key + " " + v);
            for (int i = 0; i < volume.size(); i++) sb.append(' ').append(f(buffer.get(i)));
            out.add(sb.toString());
        }
    }

    private static List<String> density(long seed, String settingsName) {
        HolderLookup.Provider lookup = lookup();
        HolderGetter<NormalNoise> noises = lookup.lookupOrThrow(Registries.NOISE);
        NoiseGeneratorSettings settings = lookup.lookupOrThrow(Registries.NOISE_SETTINGS)
            .getOrThrow(ResourceKey.create(Registries.NOISE_SETTINGS, Identifier.withDefaultNamespace(settingsName))).value();
        RandomState state = RandomState.createForTesting(noises, seed, settings);
        int[][] positions = positions();
        List<String> out = new ArrayList<>();
        NoiseRouter router = settings.noiseRouter();
        dumpDensity(out, state, "router:temperature", router.temperature(), positions);
        dumpDensity(out, state, "router:vegetation", router.vegetation(), positions);
        dumpDensity(out, state, "router:continents", router.continents(), positions);
        dumpDensity(out, state, "router:erosion", router.erosion(), positions);
        dumpDensity(out, state, "router:depth", router.depth(), positions);
        dumpDensity(out, state, "router:ridges", router.ridges(), positions);
        dumpDensity(out, state, "router:chunk_surface_level", router.chunkSurfaceLevel(), positions);
        dumpDensity(out, state, "router:final_density", router.finalDensity(), positions);
        lookup.lookupOrThrow(Registries.DENSITY_FUNCTION).listElements().forEach(holder -> {
            DensityFunction fn = new DensityFunctions.HolderHolder(holder);
            dumpDensity(out, state, holder.key().identifier().toString(), fn, positions);
        });
        return out;
    }

    private static void dumpDensity(List<String> out, RandomState state, String key, DensityFunction fn, int[][] positions) {
        DensitySampler sampler = state.getSampler(fn);
        StringBuilder sb = new StringBuilder("value " + key);
        for (int[] p : positions) sb.append(' ').append(f(sampler.sampleValue(SamplerContext.EMPTY_UNCACHED, p[0], p[1], p[2])));
        out.add(sb.toString());
        for (int v = 0; v < VOLUMES.length; v++) {
            DensityVolume volume = VOLUMES[v];
            DensityBuffer buffer = DensityBuffer.createUnpooled(volume.size());
            sampler.sampleVolume(SamplerContext.EMPTY_UNCACHED, buffer, volume);
            sb = new StringBuilder("volume " + key + " " + v);
            for (int i = 0; i < volume.size(); i++) sb.append(' ').append(f(buffer.get(i)));
            out.add(sb.toString());
        }
    }
    private static final int[][] BIOME_CHUNKS = {{0, 0}, {-1, 3}, {100, -37}, {-70, 0}, {31250, -62500}};

    private static List<String> biome(long seed, String dimension) {
        HolderLookup.Provider lookup = lookup();
        HolderGetter<NormalNoise> noises = lookup.lookupOrThrow(Registries.NOISE);
        HolderGetter<Biome> biomes = lookup.lookupOrThrow(Registries.BIOME);
        String settingsName = switch (dimension) {
            case "overworld", "large_biomes", "amplified" -> dimension;
            case "nether" -> "nether";
            case "end" -> "end";
            default -> throw new IllegalArgumentException(dimension);
        };
        NoiseGeneratorSettings settings = lookup.lookupOrThrow(Registries.NOISE_SETTINGS)
            .getOrThrow(ResourceKey.create(Registries.NOISE_SETTINGS, Identifier.withDefaultNamespace(settingsName))).value();
        BiomeSource source = switch (dimension) {
            case "nether" -> MultiNoiseBiomeSource.createFromPreset(
                lookup.lookupOrThrow(Registries.MULTI_NOISE_BIOME_SOURCE_PARAMETER_LIST).getOrThrow(MultiNoiseBiomeSourceParameterLists.NETHER));
            case "end" -> TheEndBiomeSource.create(biomes);
            default -> MultiNoiseBiomeSource.createFromPreset(
                lookup.lookupOrThrow(Registries.MULTI_NOISE_BIOME_SOURCE_PARAMETER_LIST).getOrThrow(MultiNoiseBiomeSourceParameterLists.OVERWORLD));
        };
        RandomState state = RandomState.createForTesting(noises, seed, settings);
        int minY = settings.noiseSettings().minY();
        int height = settings.noiseSettings().height();
        List<String> out = new ArrayList<>();
        out.add("height " + minY + " " + height);
        long zoomSeed = BiomeManager.obfuscateSeed(seed);
        out.add("zoomseed " + zoomSeed);
        int[][] positions = positions();

        Climate.Sampler uncached = state.createClimateSampler(SamplerContext.EMPTY_UNCACHED);
        for (int[] p : positions) {
            int qx = QuartPos.fromBlock(p[0]), qy = QuartPos.fromBlock(p[1]), qz = QuartPos.fromBlock(p[2]);
            Climate.TargetPoint t = uncached.sample(qx, qy, qz);
            out.add("climate " + qx + " " + qy + " " + qz + " " + t.temperature() + " " + t.humidity() + " " + t.continentalness() + " " + t.erosion() + " " + t.depth() + " " + t.weirdness());
        }

        // Queries keep this order, because the R-tree remembers its last result.
        NoiseBiomeResolver point = source.createResolver(uncached);
        for (int[] p : positions) {
            int qx = QuartPos.fromBlock(p[0]), qy = QuartPos.fromBlock(p[1]), qz = QuartPos.fromBlock(p[2]);
            out.add("noise " + qx + " " + qy + " " + qz + " " + name(point.getNoiseBiome(qx, qy, qz)));
        }
        java.util.Random r = new java.util.Random(99);
        for (int i = 0; i < 400; i++) {
            int qx = r.nextInt(1000) - 500, qz = r.nextInt(1000) - 500, qy = QuartPos.fromBlock(minY) + r.nextInt(height / 4);
            out.add("noise " + qx + " " + qy + " " + qz + " " + name(point.getNoiseBiome(qx, qy, qz)));
        }

        BiomeManager manager = new BiomeManager(point, zoomSeed);
        for (int[] p : positions) {
            out.add("zoom " + p[0] + " " + p[1] + " " + p[2] + " " + name(manager.getBiome(p[0], p[1], p[2])));
        }
        for (int i = 0; i < 400; i++) {
            int x = r.nextInt(4000) - 2000, z = r.nextInt(4000) - 2000, y = minY + r.nextInt(height);
            out.add("zoom " + x + " " + y + " " + z + " " + name(manager.getBiome(x, y, z)));
        }

        int quartHeight = height / 4;
        MappedRegistry<Biome> registry = new MappedRegistry<>(Registries.BIOME, Lifecycle.stable());
        lookup.lookupOrThrow(Registries.BIOME).listElements().forEach(h -> registry.register(h.key(), h.value(), RegistrationInfo.BUILT_IN));
        registry.freeze();
        PalettedContainerFactory containers = PalettedContainerFactory.create(registry);
        for (int[] c : BIOME_CHUNKS) {
            Map<Long, Holder<Biome>[]> noiseChunks = new HashMap<>();
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) {
                    int cx = c[0] + dx, cz = c[1] + dz;
                    noiseChunks.put(chunkKey(cx, cz), noiseChunk(source, state, cx, cz, minY, height));
                }
            }
            Holder<Biome>[] own = noiseChunks.get(chunkKey(c[0], c[1]));
            StringBuilder sb = new StringBuilder("chunknoise " + c[0] + " " + c[1]);
            for (Holder<Biome> b : own) sb.append(' ').append(name(b));
            out.add(sb.toString());
            int minQuartY = QuartPos.fromBlock(minY);
            NoiseBiomeResolver around = (qx, qy, qz) -> {
                Holder<Biome>[] chunk = noiseChunks.get(chunkKey(QuartPos.toSection(qx), QuartPos.toSection(qz)));
                int y = Math.clamp((long)(qy - minQuartY), 0, quartHeight - 1);
                return chunk[noiseIndex(qx & 3, y, qz & 3)];
            };
            ProtoChunk chunk = new ProtoChunk(new ChunkPos(c[0], c[1]), UpgradeData.EMPTY, LevelHeightAccessor.create(minY, height), containers, null);
            NoiseBiomeResolver ownHolders = (qx, qy, qz) -> registry.getOrThrow(around.getNoiseBiome(qx, qy, qz).unwrapKey().orElseThrow());
            chunk.fillBiomes(new CachedChunkBiomeResolver(chunk, ownHolders, zoomSeed));
            chunk.setPersistedStatus(net.minecraft.world.level.chunk.status.ChunkStatus.BIOMES);
            sb = new StringBuilder("chunkblocks " + c[0] + " " + c[1]);
            for (int y = minY; y < minY + height; y++) {
                for (int z = 0; z < 16; z++) {
                    for (int x = 0; x < 16; x++) {
                        sb.append(' ').append(name(chunk.getBiome(c[0] * 16 + x, y, c[1] * 16 + z)));
                    }
                }
            }
            out.add(sb.toString());
        }
        return out;
    }

    private static long chunkKey(int x, int z) { return ((long)x << 32) ^ (z & 0xFFFFFFFFL); }

    /// Index of the noise biome in a chunk in the order NoiseBiomeChunk fills it: section, x, y, z.
    private static int noiseIndex(int x, int quartY, int z) {
        int section = quartY >> 2;
        return section * 64 + (x * 4 + (quartY & 3)) * 4 + z;
    }

    @SuppressWarnings("unchecked")
    private static Holder<Biome>[] noiseChunk(BiomeSource source, RandomState state, int cx, int cz, int minY, int height) {
        SamplerContext context = SamplerContext.builder().enableCaches().build();
        Climate.Sampler sampler = state.createClimateSampler(context);
        int minQuartX = QuartPos.fromBlock(cx * 16), minQuartY = QuartPos.fromBlock(minY), minQuartZ = QuartPos.fromBlock(cz * 16);
        NoiseBiomeResolver resolver = source.createResolverForChunk(sampler, minQuartX, minQuartY, minQuartZ, 4, height / 4, 4);
        Holder<Biome>[] result = new Holder[height / 4 * 16];
        for (int section = 0; section < height / 16; section++) {
            for (int x = 0; x < 4; x++) {
                for (int y = 0; y < 4; y++) {
                    for (int z = 0; z < 4; z++) {
                        int qy = section * 4 + y;
                        result[noiseIndex(x, qy, z)] = resolver.getNoiseBiome(minQuartX + x, minQuartY + qy, minQuartZ + z);
                    }
                }
            }
        }
        context.clearCaches();
        return result;
    }

    private static String name(Holder<Biome> biome) {
        return biome.unwrapKey().orElseThrow().identifier().getPath();
    }
}
