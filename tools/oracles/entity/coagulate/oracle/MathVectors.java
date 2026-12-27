package coagulate.oracle;

import java.io.PrintStream;
import java.util.Random;
import net.minecraft.util.Mth;

/// Vectors for Mth: the SIN table, atan2 and fastInvSqrt, from the vanilla class.
public final class MathVectors {
    public static void run(PrintStream out) {
        StringBuilder b = new StringBuilder("{\"sin\":[");
        for (int i = 0; i < 65536; i++) {
            if (i > 0) b.append(',');
            b.append(Float.floatToRawIntBits(Mth.sin(i / 10430.378350470453)));
        }
        b.append("],\"atan2\":[");
        Random r = new Random(7);
        for (int i = 0; i < 20000; i++) {
            double y = (r.nextDouble() - 0.5) * Math.pow(10, r.nextInt(6) - 3);
            double x = (r.nextDouble() - 0.5) * Math.pow(10, r.nextInt(6) - 3);
            if (i % 50 == 0) y = 0.0;
            if (i % 70 == 0) x = 0.0;
            if (i > 0) b.append(',');
            b.append("[\"").append(Double.doubleToRawLongBits(y)).append("\",\"").append(Double.doubleToRawLongBits(x)).append("\",\"").append(Double.doubleToRawLongBits(Mth.atan2(y, x))).append("\"]");
        }
        b.append("],\"asin_tab\":[");
        try {
            java.lang.reflect.Field fa = Mth.class.getDeclaredField("ASIN_TAB");
            java.lang.reflect.Field fc = Mth.class.getDeclaredField("COS_TAB");
            fa.setAccessible(true);
            fc.setAccessible(true);
            double[] as = (double[]) fa.get(null);
            double[] cs = (double[]) fc.get(null);
            for (int i = 0; i < as.length; i++) { if (i > 0) b.append(','); b.append('"').append(Double.doubleToRawLongBits(as[i])).append('"'); }
            b.append("],\"cos_tab\":[");
            for (int i = 0; i < cs.length; i++) { if (i > 0) b.append(','); b.append('"').append(Double.doubleToRawLongBits(cs[i])).append('"'); }
        } catch (Exception e) { throw new RuntimeException(e); }
        b.append("]}");
        out.println(b);
    }
}
