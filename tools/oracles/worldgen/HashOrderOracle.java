import java.io.PrintWriter;
import java.util.HashSet;
import java.util.Random;

// Iteration order of java.util.HashSet for block-position-like keys, to check the tree
// position sets of pkg/worldgen. The key hash is the vanilla Vec3i.hashCode formula.
public class HashOrderOracle {
    record Pos(int x, int y, int z) {
        @Override public int hashCode() { return (y + z * 31) * 31 + x; }
    }

    public static void main(String[] args) throws Exception {
        Random random = new Random(12345L);
        try (PrintWriter out = new PrintWriter(args[0])) {
            for (int n = 0; n < 300; n++) {
                int cx = random.nextInt(60000000) - 30000000;
                int cy = random.nextInt(380) - 64;
                int cz = random.nextInt(60000000) - 30000000;
                int count = 1 + random.nextInt(n < 200 ? 120 : 900);
                int spread = 1 + random.nextInt(16);
                HashSet<Pos> set = new HashSet<>();
                StringBuilder inserted = new StringBuilder();
                for (int i = 0; i < count; i++) {
                    Pos p = new Pos(cx + random.nextInt(spread * 2 + 1) - spread, cy + random.nextInt(spread * 2 + 1) - spread, cz + random.nextInt(spread * 2 + 1) - spread);
                    inserted.append(' ').append(p.x).append(',').append(p.y).append(',').append(p.z);
                    set.add(p);
                }
                out.println("insert" + inserted);
                StringBuilder order = new StringBuilder();
                for (Pos p : set) order.append(' ').append(p.x).append(',').append(p.y).append(',').append(p.z);
                out.println("order" + order);
            }
        }
    }
}