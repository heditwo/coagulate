package coagulate.vectors;

import com.google.common.hash.HashCode;
import com.google.gson.stream.JsonWriter;
import com.mojang.serialization.Codec;
import com.mojang.serialization.DataResult;
import io.netty.buffer.ByteBuf;
import io.netty.buffer.Unpooled;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.StringWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import net.minecraft.SharedConstants;
import net.minecraft.commands.Commands;
import net.minecraft.core.LayeredRegistryAccess;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistryAccess;
import net.minecraft.core.component.DataComponentType;
import net.minecraft.core.component.TypedDataComponent;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.NbtOps;
import net.minecraft.nbt.StringTagVisitor;
import net.minecraft.nbt.Tag;
import net.minecraft.nbt.TagParser;
import net.minecraft.network.HashedPatchMap;
import net.minecraft.network.HashedStack;
import net.minecraft.network.RegistryFriendlyByteBuf;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.RegistryOps;
import net.minecraft.server.Bootstrap;
import net.minecraft.server.RegistryLayer;
import net.minecraft.server.WorldLoader;
import net.minecraft.server.packs.repository.PackRepository;
import net.minecraft.server.packs.repository.ServerPacksSource;
import net.minecraft.server.permissions.LevelBasedPermissionSet;
import net.minecraft.util.HashOps;
import net.minecraft.util.Util;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.WorldDataConfiguration;

/// Writes test vectors for data components and item stacks: the codec form, the CRC32C hash and
/// the network bytes of each input. The registries are loaded as the dedicated server loads them,
/// so the network ids are the ids that the server sends in Registry Data.
public final class Vectors {
    private static RegistryAccess access;
    private static RegistryOps<Tag> nbtOps;
    private static HashedPatchMap.HashGenerator hasher;
    private static final Set<String> seen = new HashSet<>();
    private static final List<String[]> validSamples = new ArrayList<>();
    private static final TreeMap<String, Integer> samplesPerComponent = new TreeMap<>();

    private interface Body {
        void write(JsonWriter w) throws IOException;
    }

    public static void main(String[] args) throws Exception {
        Path out = Path.of(args[0]);
        Path samples = Path.of(args[1]);
        Files.createDirectories(out);
        // Identity hash codes come from a per-thread sequence. A warm-up moves the sequence, so a
        // second run with a warm-up shows which vector bytes depend on identity hash codes.
        int warmup = Integer.getInteger("coagulate.vectors.warmup", 0);
        for (int i = 0; i < warmup; i++) {
            new Object().hashCode();
        }
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        access = loadServerRegistries();
        nbtOps = access.createSerializationContext(NbtOps.INSTANCE);
        RegistryOps<HashCode> hashOps = access.createSerializationContext(HashOps.CRC32C_INSTANCE);
        hasher = component -> component.encodeValue(hashOps).getOrThrow().asInt();

        writeRegistries(out.resolve("registries.json"));

        List<String[]> sampleLines = new ArrayList<>();
        List<String> stackSamples = new ArrayList<>();
        for (String line : Files.readAllLines(samples)) {
            String trimmed = line.strip();
            if (trimmed.isEmpty() || trimmed.startsWith("#")) continue;
            int space = trimmed.indexOf(' ');
            if (space < 0) throw new IllegalArgumentException("bad sample line: " + line);
            String name = trimmed.substring(0, space);
            String snbt = trimmed.substring(space + 1).strip();
            if (name.equals("stack")) stackSamples.add(snbt);
            else sampleLines.add(new String[] {name.contains(":") ? name : "minecraft:" + name, snbt});
        }

        int components = 0;
        try (BufferedWriter file = Files.newBufferedWriter(out.resolve("components.jsonl"))) {
            for (Item item : BuiltInRegistries.ITEM) {
                for (TypedDataComponent<?> c : item.components()) {
                    components += writeDefault(file, c);
                }
            }
            for (String[] s : sampleLines) {
                components += writeSample(file, s[0], s[1]);
            }
        }

        try (BufferedWriter file = Files.newBufferedWriter(out.resolve("items.jsonl"))) {
            for (Item item : BuiltInRegistries.ITEM) {
                writeItemDefaults(file, item);
            }
        }

        int stacks = 0;
        try (BufferedWriter file = Files.newBufferedWriter(out.resolve("stacks.jsonl"))) {
            stacks += writeStack(file, ItemStack.EMPTY);
            for (Item item : BuiltInRegistries.ITEM) {
                ItemStack stack = item.getDefaultInstance();
                if (stack.isEmpty()) continue;
                stacks += writeStack(file, stack);
                if (stack.getMaxStackSize() > 1) stacks += writeStack(file, stack.copyWithCount(stack.getMaxStackSize()));
            }
            for (String[] sample : validSamples) {
                stacks += writeSampleStack(file, sample[0], sample[1]);
            }
            stacks += writeComboStacks(file);
            for (String snbt : stackSamples) {
                try {
                    Tag tag = reparse(TagParser.create(NbtOps.INSTANCE).parseFully(snbt));
                    stacks += writeStack(file, ItemStack.OPTIONAL_CODEC.parse(nbtOps, tag).getOrThrow());
                } catch (Exception e) {
                    System.err.println("stack sample failed: " + snbt + ": " + e.getMessage());
                }
            }
        }

        for (DataComponentType<?> type : BuiltInRegistries.DATA_COMPONENT_TYPE) {
            String name = componentName(type);
            int n = samplesPerComponent.getOrDefault(name, 0);
            if (n < 2) System.err.println("few valid inputs (" + n + "): " + name);
        }
        System.out.println("components.jsonl: " + components + " lines, stacks.jsonl: " + stacks + " lines");
    }

    private static RegistryAccess loadServerRegistries() {
        PackRepository packs = ServerPacksSource.createVanillaTrustedRepository();
        WorldLoader.InitConfig config = new WorldLoader.InitConfig(
            new WorldLoader.PackConfig(packs, WorldDataConfiguration.DEFAULT, false, true),
            Commands.CommandSelection.DEDICATED,
            LevelBasedPermissionSet.ALL
        );
        LayeredRegistryAccess<RegistryLayer> layers = WorldLoader.<Object, LayeredRegistryAccess<RegistryLayer>>load(
            config,
            context -> new WorldLoader.DataLoadOutput<>(null, context.datapackDimensions()),
            (resources, managers, registries, cookie) -> registries,
            Util.backgroundExecutor(),
            Runnable::run
        ).join();
        return layers.compositeAccess();
    }

    private static void writeRegistries(Path path) throws IOException {
        try (JsonWriter w = new JsonWriter(Files.newBufferedWriter(path))) {
            w.setIndent(" ");
            w.beginObject();
            for (RegistryAccess.RegistryEntry<?> entry : access.registries().toList()) {
                w.name(entry.key().identifier().toString());
                w.beginArray();
                writeIds(w, entry.value());
                w.endArray();
            }
            w.endObject();
        }
        Path lines = path.resolveSibling("registries.jsonl");
        try (BufferedWriter file = Files.newBufferedWriter(lines)) {
            for (RegistryAccess.RegistryEntry<?> entry : access.registries().toList()) {
                String name = entry.key().identifier().toString();
                line(file, w -> {
                    w.name("registry").value(name);
                    w.name("entries").beginArray();
                    writeIds(w, entry.value());
                    w.endArray();
                });
            }
        }
    }

    private static <T> void writeIds(JsonWriter w, Registry<T> registry) throws IOException {
        for (int i = 0; i < registry.size(); i++) {
            Identifier key = registry.getKey(registry.byId(i));
            w.value(key == null ? "" : key.toString());
        }
    }

    private static int line(BufferedWriter file, Body body) throws IOException {
        StringWriter text = new StringWriter();
        JsonWriter w = new JsonWriter(text);
        w.beginObject();
        body.write(w);
        w.endObject();
        w.close();
        file.write(text.toString());
        file.write('\n');
        return 1;
    }

    private static String snbt(Tag tag) {
        StringTagVisitor visitor = new StringTagVisitor();
        tag.accept(visitor);
        return visitor.build();
    }

    private static String hex(ByteBuf buf) {
        StringBuilder sb = new StringBuilder();
        while (buf.isReadable()) sb.append(String.format("%02x", buf.readByte() & 0xFF));
        return sb.toString();
    }

    private static RegistryFriendlyByteBuf buffer() {
        return new RegistryFriendlyByteBuf(Unpooled.buffer(), access);
    }

    private static String componentName(DataComponentType<?> type) {
        return BuiltInRegistries.DATA_COMPONENT_TYPE.getKey(type).toString();
    }

    @SuppressWarnings("unchecked")
    private static <T> String wire(DataComponentType<T> type, Object value) {
        RegistryFriendlyByteBuf buf = buffer();
        ((StreamCodec<RegistryFriendlyByteBuf, T>) type.streamCodec()).encode(buf, (T) value);
        return hex(buf);
    }

    private static <T> int writeDefault(BufferedWriter file, TypedDataComponent<T> c) throws IOException {
        String name = componentName(c.type());
        Codec<T> codec = c.type().codec();
        if (codec == null) {
            String bytes = wire(c.type(), c.value());
            if (!seen.add(name + " transient " + bytes)) return 0;
            return line(file, w -> {
                w.name("component").value(name);
                w.name("source").value("default");
                w.name("transient").value(true);
                w.name("wire").value(bytes);
            });
        }
        Tag input = codec.encodeStart(nbtOps, c.value()).getOrThrow();
        return writeValue(file, name, c.type(), input, "default");
    }

    private static int writeSample(BufferedWriter file, String name, String text) throws IOException {
        DataComponentType<?> type = BuiltInRegistries.DATA_COMPONENT_TYPE.getValue(Identifier.parse(name));
        if (type == null) {
            System.err.println("unknown component in samples: " + name);
            return 0;
        }
        if (type.codec() == null) {
            System.err.println("component has no codec, sample ignored: " + name);
            return 0;
        }
        Tag input;
        try {
            input = TagParser.create(NbtOps.INSTANCE).parseFully(text);
        } catch (Exception e) {
            System.err.println("bad SNBT for " + name + ": " + text + ": " + e.getMessage());
            return 0;
        }
        return writeValue(file, name, type, input, "sample");
    }

    /// The tests read the SNBT, whose compound keys are sorted. The value is decoded from a tag
    /// parsed from that SNBT, so that each CompoundTag (a HashMap) gets its keys in the same order
    /// as in the tests. Entries in the same HashMap bucket keep this order.
    private static Tag reparse(Tag tag) {
        try {
            return TagParser.create(NbtOps.INSTANCE).parseFully(snbt(tag));
        } catch (Exception e) {
            throw new IllegalStateException("cannot parse printed SNBT " + snbt(tag), e);
        }
    }

    private static <T> int writeValue(BufferedWriter file, String name, DataComponentType<T> type, Tag original, String source) throws IOException {
        Tag input = reparse(original);
        String inputText = snbt(input);
        if (!seen.add(name + " " + inputText)) return 0;
        Codec<T> codec = type.codec();
        DataResult<T> decoded = codec.parse(nbtOps, input);
        if (decoded.isError()) {
            String message = decoded.error().get().message();
            return line(file, w -> {
                w.name("component").value(name);
                w.name("source").value(source);
                w.name("input").value(inputText);
                w.name("error").value(message);
            });
        }
        T value = decoded.getOrThrow();
        String codecText;
        int hash;
        String bytes;
        try {
            codecText = snbt(codec.encodeStart(nbtOps, value).getOrThrow());
            hash = hasher.apply(new TypedDataComponent<>(type, value));
            bytes = wire(type, value);
        } catch (Exception e) {
            System.err.println("encode failed for " + name + " " + inputText + ": " + e.getMessage());
            return 0;
        }
        validSamples.add(new String[] {name, inputText});
        samplesPerComponent.merge(name, 1, Integer::sum);
        return line(file, w -> {
            w.name("component").value(name);
            w.name("source").value(source);
            w.name("input").value(inputText);
            w.name("codec").value(codecText);
            w.name("hash").value(hash);
            w.name("wire").value(bytes);
        });
    }

    /// The default components of an item in codec form, without the components that have no codec.
    private static void writeItemDefaults(BufferedWriter file, Item item) throws IOException {
        net.minecraft.nbt.CompoundTag defaults = new net.minecraft.nbt.CompoundTag();
        for (TypedDataComponent<?> c : item.components()) {
            if (c.type().codec() == null) continue;
            defaults.put(componentName(c.type()), c.encodeValue(nbtOps).getOrThrow());
        }
        String name = BuiltInRegistries.ITEM.getKey(item).toString();
        String text = snbt(defaults);
        line(file, w -> {
            w.name("item").value(name);
            w.name("components").value(text);
        });
    }

    private static int writeStack(BufferedWriter file, ItemStack original) throws IOException {
        // The order of the patch comes from the decoded CompoundTag. Entries that equal a default
        // are dropped, but they still change the HashMap. Decode the stack again from the printed
        // codec form, so that the order follows from what the tests read.
        Tag encoded = reparse(ItemStack.OPTIONAL_CODEC.encodeStart(nbtOps, original).getOrThrow());
        ItemStack stack = ItemStack.OPTIONAL_CODEC.parse(nbtOps, encoded).getOrThrow();
        String codec = snbt(ItemStack.OPTIONAL_CODEC.encodeStart(nbtOps, stack).getOrThrow());
        // The tests read the printed form: decode exactly that text, so that the HashMap of the
        // patch has the same capacity as the one the tests rebuild.
        try {
            Tag printed = TagParser.create(NbtOps.INSTANCE).parseFully(codec);
            stack = ItemStack.OPTIONAL_CODEC.parse(nbtOps, printed).getOrThrow();
            codec = snbt(ItemStack.OPTIONAL_CODEC.encodeStart(nbtOps, stack).getOrThrow());
        } catch (Exception e) {
            throw new IOException("cannot read back " + codec, e);
        }
        final String codecText = codec;
        if (!seen.add("stack " + codecText)) return 0;
        RegistryFriendlyByteBuf trusted = buffer();
        ItemStack.OPTIONAL_STREAM_CODEC.encode(trusted, stack);
        RegistryFriendlyByteBuf untrusted = buffer();
        ItemStack.OPTIONAL_UNTRUSTED_STREAM_CODEC.encode(untrusted, stack);
        RegistryFriendlyByteBuf hashed = buffer();
        HashedStack.STREAM_CODEC.encode(hashed, HashedStack.create(stack, hasher));
        return line(file, w -> {
            w.name("codec").value(codecText);
            w.name("wire").value(hex(trusted));
            w.name("untrusted").value(hex(untrusted));
            w.name("hashed").value(hex(hashed));
        });
    }

    private static final String[] STACK_ITEMS = {"minecraft:stone", "minecraft:diamond_sword", "minecraft:written_book"};

    private static int writeSampleStack(BufferedWriter file, String name, String value) throws IOException {
        for (String item : STACK_ITEMS) {
            ItemStack stack = parseStack(item, 1, Map.of(name, value));
            if (stack != null) return writeStack(file, stack);
        }
        return 0;
    }

    /// Stacks with many components test the order of the patch on the wire. Vanilla keeps the
    /// order of the decoded CompoundTag, which is a HashMap. The components go into the compound in
    /// key order, which is also the order of the SNBT that the tests read.
    private static int writeComboStacks(BufferedWriter file) throws IOException {
        TreeMap<String, String> pool = new TreeMap<>();
        for (String[] sample : validSamples) pool.putIfAbsent(sample[0], sample[1]);
        int written = 0;
        for (int size : new int[] {5, 12, 13, 20, 40}) {
            TreeMap<String, String> chosen = new TreeMap<>();
            for (Map.Entry<String, String> e : pool.entrySet()) {
                if (chosen.size() >= size) break;
                TreeMap<String, String> attempt = new TreeMap<>(chosen);
                attempt.put(e.getKey(), e.getValue());
                if (parseStack("minecraft:diamond_sword", 1, attempt) != null) chosen = attempt;
            }
            TreeMap<String, String> withRemovals = new TreeMap<>(chosen);
            withRemovals.put("!minecraft:max_damage", "{}");
            withRemovals.put("!minecraft:attribute_modifiers", "{}");
            for (Map<String, String> m : List.of(chosen, withRemovals)) {
                ItemStack stack = parseStack("minecraft:diamond_sword", 1, m);
                if (stack != null) written += writeStack(file, stack);
            }
        }
        return written;
    }

    private static ItemStack parseStack(String item, int count, Map<String, String> components) {
        StringBuilder sb = new StringBuilder("{id:\"").append(item).append("\",count:").append(count).append(",components:{");
        boolean first = true;
        for (Map.Entry<String, String> e : new TreeMap<>(components).entrySet()) {
            if (!first) sb.append(',');
            first = false;
            sb.append('"').append(e.getKey()).append("\":").append(e.getValue());
        }
        sb.append("}}");
        try {
            Tag tag = reparse(TagParser.create(NbtOps.INSTANCE).parseFully(sb.toString()));
            DataResult<ItemStack> r = ItemStack.CODEC.parse(nbtOps, tag);
            return r.isError() ? null : r.getOrThrow();
        } catch (Exception e) {
            return null;
        }
    }
}