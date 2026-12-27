package coagulate.oracle;

import java.io.PrintStream;
import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import net.minecraft.core.Direction;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.shapes.BooleanOp;
import net.minecraft.world.phys.shapes.CubePointRange;
import net.minecraft.world.phys.shapes.CubeVoxelShape;
import net.minecraft.world.phys.shapes.DiscreteVoxelShape;
import net.minecraft.world.phys.shapes.Shapes;
import net.minecraft.world.phys.shapes.VoxelShape;

/// Test vectors for pkg/entity shape code: random shapes, moves, collisions and join tests,
/// computed by the vanilla classes. The output is vanilla behaviour: it stays in the cache.
public final class ShapeVectors {
    static Field shapeField;

    static DiscreteVoxelShape disc(VoxelShape s) throws Exception {
        if (shapeField == null) {
            shapeField = VoxelShape.class.getDeclaredField("shape");
            shapeField.setAccessible(true);
        }
        return (DiscreteVoxelShape) shapeField.get(s);
    }

    static String bits(double d) { return Long.toString(Double.doubleToRawLongBits(d)); }

    static void coords(StringBuilder b, VoxelShape s, Direction.Axis a) {
        var c = s.getCoords(a);
        if (c instanceof CubePointRange) {
            b.append("{\"cube\":").append(c.size() - 1).append('}');
        } else {
            b.append('[');
            for (int i = 0; i < c.size(); i++) {
                if (i > 0) b.append(',');
                b.append('"').append(bits(c.getDouble(i))).append('"');
            }
            b.append(']');
        }
    }

    public static String shapeJson(VoxelShape s) throws Exception {
        StringBuilder b = new StringBuilder("{");
        DiscreteVoxelShape d = disc(s);
        b.append("\"cube\":").append(s instanceof CubeVoxelShape);
        b.append(",\"block\":").append(s == Shapes.block());
        b.append(",\"empty\":").append(s == Shapes.empty());
        int sx = d.getXSize(), sy = d.getYSize(), sz = d.getZSize();
        b.append(",\"size\":[").append(sx).append(',').append(sy).append(',').append(sz).append(']');
        b.append(",\"min\":[").append(d.firstFull(Direction.Axis.X)).append(',').append(d.firstFull(Direction.Axis.Y)).append(',').append(d.firstFull(Direction.Axis.Z)).append(']');
        b.append(",\"max\":[").append(d.lastFull(Direction.Axis.X)).append(',').append(d.lastFull(Direction.Axis.Y)).append(',').append(d.lastFull(Direction.Axis.Z)).append(']');
        b.append(",\"full\":\"");
        for (int x = 0; x < sx; x++) for (int y = 0; y < sy; y++) for (int z = 0; z < sz; z++) b.append(d.isFull(x, y, z) ? '1' : '0');
        b.append("\",\"xs\":"); coords(b, s, Direction.Axis.X);
        b.append(",\"ys\":"); coords(b, s, Direction.Axis.Y);
        b.append(",\"zs\":"); coords(b, s, Direction.Axis.Z);
        return b.append('}').toString();
    }

    static double coord(Random r) {
        switch (r.nextInt(4)) {
            case 0: return r.nextInt(17) / 16.0;
            case 1: return r.nextInt(9) / 8.0;
            case 2: return r.nextDouble();
            default: return r.nextInt(3) / 2.0;
        }
    }

    static VoxelShape randomShape(Random r) {
        int k = r.nextInt(8);
        if (k == 0) return Shapes.block();
        if (k == 1) return Shapes.empty();
        VoxelShape s = Shapes.empty();
        int n = 1 + r.nextInt(3);
        for (int i = 0; i < n; i++) {
            double x0 = coord(r), x1 = coord(r), y0 = coord(r), y1 = coord(r), z0 = coord(r), z1 = coord(r);
            s = Shapes.or(s, Shapes.box(Math.min(x0, x1), Math.min(y0, y1), Math.min(z0, z1), Math.max(x0, x1), Math.max(y0, y1), Math.max(z0, z1)));
        }
        return s;
    }

    public static String aabbJson(AABB a) {
        return "[\"" + bits(a.minX) + "\",\"" + bits(a.minY) + "\",\"" + bits(a.minZ) + "\",\"" + bits(a.maxX) + "\",\"" + bits(a.maxY) + "\",\"" + bits(a.maxZ) + "\"]";
    }

    public static void run(PrintStream out, long seed, int count) throws Exception {
        Random r = new Random(seed);
        for (int i = 0; i < count; i++) {
            VoxelShape base = randomShape(r);
            int bx = r.nextInt(5) - 2, by = r.nextInt(5) - 2, bz = r.nextInt(5) - 2;
            VoxelShape moved = base.move(bx, by, bz);
            double w = 0.1 + r.nextDouble() * 1.4, h = 0.1 + r.nextDouble() * 2.0;
            double cx = (r.nextDouble() * 6 - 3), cy = (r.nextDouble() * 6 - 3), cz = (r.nextDouble() * 6 - 3);
            if (r.nextInt(3) == 0) { cx = Math.round(cx * 16) / 16.0; cy = Math.round(cy * 16) / 16.0; cz = Math.round(cz * 16) / 16.0; }
            AABB box = new AABB(cx - w / 2, cy, cz - w / 2, cx + w / 2, cy + h, cz + w / 2);
            Direction.Axis axis = Direction.Axis.values()[r.nextInt(3)];
            double dist = r.nextDouble() * 6 - 3;
            double res = moved.collide(axis, box, dist);
            boolean join = Shapes.joinIsNotEmpty(moved, Shapes.create(box), BooleanOp.AND);
            VoxelShape boxShape = Shapes.create(box);
            StringBuilder b = new StringBuilder("{");
            b.append("\"shape\":").append(shapeJson(base));
            b.append(",\"move\":[").append(bx).append(',').append(by).append(',').append(bz).append(']');
            b.append(",\"box\":").append(aabbJson(box));
            b.append(",\"axis\":").append(axis.ordinal());
            b.append(",\"dist\":\"").append(bits(dist)).append('"');
            b.append(",\"collide\":\"").append(bits(res)).append('"');
            b.append(",\"join\":").append(join);
            b.append(",\"box_shape\":").append(shapeJson(boxShape));
            b.append(",\"aabbs\":[");
            List<AABB> boxes = base.toAabbs();
            for (int j = 0; j < boxes.size(); j++) { if (j > 0) b.append(','); b.append(aabbJson(boxes.get(j))); }
            b.append("]}");
            out.println(b);
        }
    }
}
