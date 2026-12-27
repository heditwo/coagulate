package coagulate.oracle;

import java.io.BufferedWriter;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HexFormat;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongUnaryOperator;

public final class SeedTrace {
    private static final StackWalker WALKER = StackWalker.getInstance();
    private static final ThreadLocal<Boolean> REDIRECTED = new ThreadLocal<>();
    private static BufferedWriter out;
    private static long index;
    private static long unique;
    private static long gameplay;

    public static void open(Path directory) throws IOException {
        out = Files.newBufferedWriter(Files.createTempFile(directory, "seeds-", ".tsv"));
        out.write("index\tunix_ms\tthread\tfactory\tsequence\tseed_hex\tcaller1\tcaller2\tcaller3\n");
        out.flush();
    }

    public static synchronized long unique(AtomicLong counter, LongUnaryOperator update) {
        return record(counter.updateAndGet(update), "generateUniqueSeed", ++unique, 3);
    }

    public static synchronized long gameplay(AtomicLong counter, long delta) {
        REDIRECTED.set(true);
        return record(counter.addAndGet(delta), "createThreadLocalInstance.gameplay", ++gameplay, 2);
    }

    public static synchronized long local(long seed, boolean explicit) {
        if (explicit && REDIRECTED.get() != null) {
            REDIRECTED.remove();
            return seed;
        }
        return record(seed, explicit ? "createThreadLocalInstance.explicit" : "createThreadLocalInstance.shared", 0, 3);
    }

    private static long record(long seed, String factory, long sequence, int skip) {
        String[] frames = WALKER.walk(stream -> stream.skip(skip).limit(3)
            .map(frame -> frame.getClassName() + "." + frame.getMethodName()).toArray(String[]::new));
        String value = HexFormat.of().toHexDigits(seed);
        for (String frame : frames) {
            if (frame.startsWith("net.minecraft.util.crypto.")) value = "redacted";
        }
        try {
            out.write(++index + "\t" + System.currentTimeMillis() + "\t" + Thread.currentThread().getName()
                + "\t" + factory + "\t" + sequence + "\t" + value);
            for (int i = 0; i < 3; i++) out.write("\t" + (i < frames.length ? frames[i] : ""));
            out.newLine();
            out.flush();
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
        return seed;
    }
}
