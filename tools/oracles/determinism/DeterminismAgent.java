package coagulate.oracle;

import java.lang.classfile.ClassFile;
import java.lang.classfile.ClassTransform;
import java.lang.classfile.CodeBuilder;
import java.lang.classfile.CodeElement;
import java.lang.classfile.CodeTransform;
import java.lang.classfile.instruction.InvokeInstruction;
import java.lang.constant.ClassDesc;
import java.lang.constant.MethodTypeDesc;
import java.lang.instrument.ClassFileTransformer;
import java.lang.instrument.Instrumentation;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.ProtectionDomain;
import java.util.Set;
import java.util.concurrent.atomic.AtomicLong;

import static java.lang.constant.ConstantDescs.*;

public final class DeterminismAgent implements ClassFileTransformer {
    private static final String SUPPORT = "net/minecraft/world/level/levelgen/RandomSupport";
    private static final ClassDesc SEEDS = ClassDesc.ofInternalName(SUPPORT);
    private static final ClassDesc SOURCE = ClassDesc.of("net.minecraft.util.RandomSource");
    private static final ClassDesc TRACE = ClassDesc.of("coagulate.oracle.SeedTrace");
    private static final boolean TRACING = Boolean.getBoolean("coagulate.traceSeeds");
    private static final ClassDesc COUNTER = AtomicLong.class.describeConstable().orElseThrow();
    private static final String FIELD = "coagulateGameplaySeeds";
    private static final Set<String> GAMEPLAY = Set.of(
        "net/minecraft/server/commands/SpreadPlayersCommand",
        "net/minecraft/server/level/PlayerSpawnFinder",
        "net/minecraft/world/entity/monster/warden/AngerManagement",
        "net/minecraft/world/level/Level"
    );

    private final Path evidence;

    private DeterminismAgent(Path evidence) {
        this.evidence = evidence;
    }

    public static void premain(String options, Instrumentation instrumentation) throws IOException {
        Path file = options == null ? null : Files.createTempFile(Path.of(options), "sites-", ".txt");
        if (TRACING) SeedTrace.open(Path.of(options));
        instrumentation.addTransformer(new DeterminismAgent(file));
    }

    @Override
    public byte[] transform(ClassLoader loader, String name, Class<?> type,
                            ProtectionDomain domain, byte[] bytes) {
        boolean source = TRACING && "net/minecraft/util/RandomSource".equals(name);
        if (name == null || !(source || SUPPORT.equals(name) || GAMEPLAY.contains(name))) {
            return null;
        }
        try {
            var format = ClassFile.of();
            var model = format.parse(bytes);
            var changes = new int[1];
            ClassTransform transform = source ? localFactories(changes) : SUPPORT.equals(name)
                ? seedSupport(changes) : gameplayCalls(changes);
            byte[] result = format.transformClass(model, transform);
            if (changes[0] != (source ? 2 : 1)) {
                throw new IllegalStateException("Unexpected seed site count " + changes[0] + " in " + name);
            }
            System.err.println("[coagulate] deterministic seeds: " + name);
            if (evidence != null) {
                Files.writeString(evidence, name + "\n", StandardOpenOption.APPEND);
            }
            return result;
        } catch (RuntimeException | IOException e) {
            // The JVM ignores transformer exceptions. Reject an incompatible lab run.
            e.printStackTrace();
            return new byte[0];
        }
    }

    private static ClassTransform localFactories(int[] changes) {
        return ClassTransform.transformingMethodBodies(
            method -> method.methodName().equalsString("createThreadLocalInstance"),
            (code, element) -> {
                code.with(element);
                boolean explicit = element instanceof java.lang.classfile.instruction.LoadInstruction load
                    && load.typeKind() == java.lang.classfile.TypeKind.LONG;
                if (explicit || element instanceof InvokeInstruction call && call.name().equalsString("nextLong")) {
                    changes[0]++;
                    if (explicit) code.iconst_1();
                    else code.iconst_0();
                    code.invokestatic(TRACE, "local", MethodTypeDesc.of(CD_long, CD_long, CD_boolean));
                }
            });
    }

    private static ClassTransform seedSupport(int[] changes) {
        ClassTransform field = ClassTransform.endHandler(builder ->
            builder.withField(FIELD, COUNTER, ClassFile.ACC_PUBLIC | ClassFile.ACC_STATIC | ClassFile.ACC_FINAL));
        ClassTransform init = ClassTransform.transformingMethodBodies(
            method -> method.methodName().equalsString("<clinit>"),
            new CodeTransform() {
                public void atStart(CodeBuilder code) {
                    code.new_(COUNTER).dup()
                        .invokespecial(COUNTER, INIT_NAME, MTD_void)
                        .putstatic(SEEDS, FIELD, COUNTER);
                }

                public void accept(CodeBuilder code, CodeElement element) {
                    code.with(element);
                }
            });
        ClassTransform clock = ClassTransform.transformingMethodBodies(
            method -> method.methodName().equalsString("generateUniqueSeed")
                && method.methodType().equalsString("()J"),
            (code, element) -> {
                if (element instanceof InvokeInstruction call
                        && call.owner().asSymbol().equals(ClassDesc.of("java.lang.System"))
                        && call.name().equalsString("nanoTime")
                        && call.type().equalsString("()J")) {
                    changes[0]++;
                    code.lconst_0();
                } else if (TRACING && element instanceof InvokeInstruction call
                        && call.owner().asSymbol().equals(COUNTER) && call.name().equalsString("updateAndGet")) {
                    code.invokestatic(TRACE, "unique", call.typeSymbol().insertParameterTypes(0, COUNTER));
                } else {
                    code.with(element);
                }
            });
        return field.andThen(init).andThen(clock);
    }

    private static ClassTransform gameplayCalls(int[] changes) {
        return ClassTransform.transformingMethodBodies((code, element) -> {
            if (element instanceof InvokeInstruction call
                    && call.owner().asSymbol().equals(SOURCE)
                    && call.name().equalsString("createThreadLocalInstance")
                    && call.typeSymbol().equals(MethodTypeDesc.of(SOURCE))) {
                changes[0]++;
                code.getstatic(SEEDS, FIELD, COUNTER).ldc(0x9e3779b97f4a7c15L);
                if (TRACING) code.invokestatic(TRACE, "gameplay", MethodTypeDesc.of(CD_long, COUNTER, CD_long));
                else code.invokevirtual(COUNTER, "addAndGet", MethodTypeDesc.of(CD_long, CD_long));
                code.invokestatic(SOURCE, "createThreadLocalInstance", MethodTypeDesc.of(SOURCE, CD_long), true);
            } else {
                code.with(element);
            }
        });
    }
}
