import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.levelgen.NoiseGeneratorSettings;
import net.minecraft.world.level.levelgen.NoiseSpawnFinder;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;

/// Writes spawn-vectors.txt: the NoiseSpawnFinder result for some seeds and noise settings.
public final class SpawnOracle {
    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        HolderLookup.Provider lookup = VanillaRegistries.createWorldLookup();
        long[] seeds = {0L, 1L, -1L, 12345L, 42L, 7046029254386353131L, Long.MIN_VALUE, 2026L};
        List<String> out = new ArrayList<>();
        for (String name : new String[]{"overworld", "large_biomes", "amplified"}) {
            NoiseGeneratorSettings settings = lookup.lookupOrThrow(Registries.NOISE_SETTINGS)
                .getOrThrow(ResourceKey.create(Registries.NOISE_SETTINGS, Identifier.withDefaultNamespace(name))).value();
            for (long seed : seeds) {
                RandomState state = RandomState.createForTesting(lookup.lookupOrThrow(Registries.NOISE), seed, settings);
                SamplerContext context = SamplerContext.builder().enableCaches().build();
                BlockPos pos = NoiseSpawnFinder.findSpawnPosition(settings.spawnTarget(), state.samplersWithContext(context));
                out.add("spawn " + name + " " + seed + " " + pos.getX() + " " + pos.getZ());
            }
        }
        Files.write(Path.of("spawn.txt"), out);
        System.out.println("wrote " + out.size() + " lines");
    }
}
