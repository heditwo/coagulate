import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Holder;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.biome.Biome;

/// Writes biome-weather.txt: Biome.coldEnoughToSnow and Biome.getPrecipitationAt for every biome
/// of the vanilla data pack at a fixed set of positions and sea levels. One line per value:
/// `weather BIOME X Y Z SEA_LEVEL COLD PRECIPITATION` with COLD 0 or 1 and PRECIPITATION 0 (none),
/// 1 (rain) or 2 (snow). The positions cover low and high y, the sea level + 17 boundary of the
/// height adjustment, negative coordinates, and many columns for the frozen temperature modifier.
public final class BiomeWeatherOracle {
    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        ChunkOracle.World world = new ChunkOracle.World("overworld", 0L);
        List<Holder.Reference<Biome>> biomes = new ArrayList<>(world.access.lookupOrThrow(Registries.BIOME).listElements().toList());
        biomes.sort(Comparator.comparing(h -> h.key().identifier().toString()));
        java.util.Random random = new java.util.Random(12345L);
        List<int[]> columns = new ArrayList<>();
        int[][] fixed = {{0, 0}, {1, -1}, {-1, 1}, {100, -200}, {-3000, 2999}, {29999999, -29999999}, {-30000000, 30000000}, {123456, 654321}};
        for (int[] c : fixed) columns.add(c);
        for (int i = 0; i < 40; i++) columns.add(new int[]{random.nextInt(20001) - 10000, random.nextInt(20001) - 10000});
        int[] ys = {-64, -1, 0, 62, 63, 64, 79, 80, 81, 82, 100, 160, 255, 319};
        List<String> out = new ArrayList<>();
        for (Holder.Reference<Biome> holder : biomes) {
            Biome biome = holder.value();
            String name = holder.key().identifier().toString();
            for (int seaLevel : new int[]{63, 32}) {
                // Biome.getTemperature caches by position only (one cache per thread), so each sea
                // level runs on a new thread.
                List<String> part = new ArrayList<>();
                Thread t = new Thread(() -> {
                    for (int[] c : columns) {
                        for (int y : ys) {
                            BlockPos pos = new BlockPos(c[0], y, c[1]);
                            int cold = biome.coldEnoughToSnow(pos, seaLevel) ? 1 : 0;
                            int precipitation = biome.getPrecipitationAt(pos, seaLevel).ordinal();
                            part.add("weather " + name + " " + c[0] + " " + y + " " + c[1] + " " + seaLevel + " " + cold + " " + precipitation);
                        }
                    }
                });
                t.start();
                t.join();
                out.addAll(part);
            }
            // The frozen modifier changes the temperature in patches: dense columns near sea level.
            for (int i = 0; i < 300; i++) {
                int x = random.nextInt(4001) - 2000;
                int z = random.nextInt(4001) - 2000;
                int y = 50 + random.nextInt(40);
                BlockPos pos = new BlockPos(x, y, z);
                out.add("weather " + name + " " + x + " " + y + " " + z + " 63 " + (biome.coldEnoughToSnow(pos, 63) ? 1 : 0) + " " + biome.getPrecipitationAt(pos, 63).ordinal());
            }
        }
        Files.write(Path.of("biome-weather.txt"), out);
        System.err.println("wrote " + out.size() + " values for " + biomes.size() + " biomes");
        System.exit(0);
    }
}