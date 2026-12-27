package coagulate.oracle;

import java.io.PrintStream;
import net.minecraft.core.BlockPos;
import net.minecraft.world.level.EmptyBlockGetter;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.shapes.Shapes;
import net.minecraft.world.phys.shapes.VoxelShape;

/// Checks that each block collision shape equals the OR fold of its boxes (what pkg/entity
/// rebuilds from the box lists in pkg/vanilla), and writes the exact shapes.
public final class BlockShapes {
    public static void run(PrintStream out) throws Exception {
        int states = 0, differ = 0;
        for (BlockState s : Block.BLOCK_STATE_REGISTRY) {
            int id = Block.BLOCK_STATE_REGISTRY.getId(s);
            VoxelShape shape = s.getCollisionShape(EmptyBlockGetter.INSTANCE, BlockPos.ZERO);
            VoxelShape rebuilt = Shapes.empty();
            for (AABB b : shape.toAabbs()) rebuilt = Shapes.or(rebuilt, Shapes.create(b));
            String a = ShapeVectors.shapeJson(shape), b = ShapeVectors.shapeJson(rebuilt);
            states++;
            if (id % 7 == 0 || !a.equals(b)) {
                differ++;
                StringBuilder bx = new StringBuilder("[");
                for (AABB q : shape.toAabbs()) { if (bx.length() > 1) bx.append(','); bx.append(ShapeVectors.aabbJson(q)); }
                bx.append(']');
                out.println("{\"state\":" + id + ",\"boxes\":" + bx + ",\"same\":" + a.equals(b) + ",\"name\":\"" + s.toString().replace("\"", "") + "\",\"exact\":" + a + ",\"rebuilt\":" + b + "}");
            }
        }
        System.err.println("block shapes: " + states + " states, " + differ + " differ from the OR fold");
    }
}
