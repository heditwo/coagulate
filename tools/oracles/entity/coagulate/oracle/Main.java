package coagulate.oracle;

import java.io.FileOutputStream;
import java.io.PrintStream;
import net.minecraft.SharedConstants;
import net.minecraft.server.Bootstrap;

/// Writes test vectors from the vanilla classes: oracle.sh OUT_DIR.
public final class Main {
    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        String dir = args[0];
        try (PrintStream out = new PrintStream(new FileOutputStream(dir + "/shapes.jsonl"))) {
            ShapeVectors.run(out, 1, 4000);
        }
        try (PrintStream out = new PrintStream(new FileOutputStream(dir + "/math.json"))) {
            MathVectors.run(out);
        }
        try (PrintStream out = new PrintStream(new FileOutputStream(dir + "/block_shape_differences.jsonl"))) {
            BlockShapes.run(out);
        }
    }
}
