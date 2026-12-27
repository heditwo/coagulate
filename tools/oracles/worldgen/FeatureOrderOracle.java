import java.lang.reflect.Field;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Supplier;

import net.minecraft.SharedConstants;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.FeatureSorter;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.WorldDimensions;
import net.minecraft.world.level.levelgen.placement.PlacedFeature;
import net.minecraft.world.level.levelgen.presets.WorldPresets;

/// Writes feature-order.txt: the possible biomes of each dimension in vanilla order, and the
/// sorted placed features of each decoration step (FeatureSorter).
public final class FeatureOrderOracle {
    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        HolderLookup.Provider lookup = VanillaRegistries.createWorldLookup();
        WorldDimensions dimensions = WorldPresets.createNormalWorldDimensions(lookup);
        List<String> out = new ArrayList<>();
        HolderLookup.RegistryLookup<PlacedFeature> placed = lookup.lookupOrThrow(Registries.PLACED_FEATURE);
        for (var entry : dimensions.dimensions().entrySet()) {
            String dim = entry.getKey().identifier().toString();
            ChunkGenerator generator = entry.getValue().generator();
            StringBuilder sb = new StringBuilder("biomes " + dim);
            for (Holder<Biome> b : generator.getBiomeSource().possibleBiomes()) sb.append(' ').append(b.unwrapKey().orElseThrow().identifier());
            out.add(sb.toString());
            Field f = ChunkGenerator.class.getDeclaredField("featuresPerStep");
            f.setAccessible(true);
            @SuppressWarnings("unchecked")
            List<FeatureSorter.StepFeatureData> steps = ((Supplier<List<FeatureSorter.StepFeatureData>>) f.get(generator)).get();
            for (int step = 0; step < steps.size(); step++) {
                sb = new StringBuilder("step " + dim + " " + step);
                for (PlacedFeature p : steps.get(step).features()) {
                    String id = placed.listElements().filter(h -> h.value() == p).findFirst().map(h -> h.key().identifier().toString()).orElse("inline");
                    sb.append(' ').append(id);
                }
                out.add(sb.toString());
            }
        }
        Files.write(Path.of("feature-order.txt"), out);
        System.out.println("wrote " + out.size() + " lines");
    }
}
