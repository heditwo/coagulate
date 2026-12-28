import java.io.PrintWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import net.minecraft.SharedConstants;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.ChunkPos;

/// Runs the vanilla FEATURES step on chunks in a given order (one shared world, as the chunk
/// system does) and writes the chunks of an area after each step. See README.md.
public final class FeatureStepsOracle {
    public static void main(String[] args) throws Exception {
        if (args.length < 8) {
            System.err.println("usage: FeatureStepsOracle DIMENSION SEED X0 Z0 X1 Z1 CX CZ [CX CZ ...] [name=TAG]");
            System.exit(2);
        }
        String dimension = args[0];
        long seed = Long.parseLong(args[1]);
        List<String> rest = new ArrayList<>(List.of(args).subList(2, args.length));
        String tag = rest.stream().filter(a -> a.startsWith("name=")).map(a -> "-" + a.substring(5)).findFirst().orElse("");
        rest.removeIf(a -> a.startsWith("name="));
        int x0 = Integer.parseInt(rest.get(0)), z0 = Integer.parseInt(rest.get(1));
        int x1 = Integer.parseInt(rest.get(2)), z1 = Integer.parseInt(rest.get(3));
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        ChunkOracle.World world = new ChunkOracle.World(dimension, seed);
        FeatureOracle.Decorator decorator = new FeatureOracle.Decorator(world, seed, true);
        List<String> out = new ArrayList<>();
        out.add("meta steps " + dimension + " " + seed + " " + world.height.getMinY() + " " + world.height.getHeight() + " structures nbt");
        int step = 0;
        for (int i = 4; i + 1 < rest.size(); i += 2) {
            int cx = Integer.parseInt(rest.get(i)), cz = Integer.parseInt(rest.get(i + 1));
            decorator.decorate(cx, cz, null);
            step++;
            out.add("step " + step + " " + cx + " " + cz);
            for (int x = x0; x <= x1; x++) {
                for (int z = z0; z <= z1; z++) {
                    if (world.stages.getOrDefault(ChunkPos.pack(x, z), 0) >= 5) decorator.dump(world.chunk(x, z), out);
                }
            }
            System.err.println("done " + cx + " " + cz);
        }
        Path file = Path.of("feature-steps-" + dimension + "-" + seed + tag + ".txt");
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(file))) {
            for (String line : out) w.println(line);
        }
        System.err.println("wrote " + file.toAbsolutePath());
        System.exit(0);
    }
}