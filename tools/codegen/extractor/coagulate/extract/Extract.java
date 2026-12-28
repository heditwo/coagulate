package coagulate.extract;

import com.google.gson.stream.JsonWriter;
import java.io.FileWriter;
import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.effect.MobEffect;
import net.minecraft.world.entity.EntityDimensions;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.ai.attributes.Attribute;
import net.minecraft.world.entity.ai.attributes.RangedAttribute;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.Item;
import net.minecraft.world.level.EmptyBlockGetter;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.SupportType;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.material.FluidState;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.shapes.VoxelShape;

/**
 * Dumps vanilla data that the data generator reports do not contain. Run it with the vanilla
 * server jar on the class path. The output is Mojang-derived: keep it out of Git.
 */
public final class Extract {
    private static final EmptyBlockGetter LEVEL = EmptyBlockGetter.INSTANCE;
    private static final BlockPos ORIGIN = BlockPos.ZERO;

    private final Map<String, Integer> shapeIndex = new HashMap<>();

    public static void main(String[] args) throws Exception {
        Path out = Path.of(args[0]);
        Files.createDirectories(out);
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        Extract e = new Extract();
        e.data = Path.of(args[1]);
        e.run(out);
    }

    private Path data;

    private void run(Path out) throws Exception {
        // A vanilla server always has its data pack tags bound; block state checks such as
        // is(BlockTags.FENCES) and the path types are false without them.
        bindTags(BuiltInRegistries.BLOCK, net.minecraft.core.registries.Registries.BLOCK, "block");
        bindTags(BuiltInRegistries.FLUID, net.minecraft.core.registries.Registries.FLUID, "fluid");
        bindTags(BuiltInRegistries.ITEM, net.minecraft.core.registries.Registries.ITEM, "item");
        blocks(out.resolve("blocks.json"));
        items(out.resolve("items.json"));
        entities(out.resolve("entities.json"));
        attributes(out.resolve("attributes.json"));
        effects(out.resolve("effects.json"));
        potions(out.resolve("potions.json"));
        entityDetails(out.resolve("entity_details.json"));
        gameRules(out.resolve("game_rules.json"));
        componentsAndParticles(out.resolve("components_particles.json"));
        recipes(out.resolve("recipes.json"), data);
        soundSets(out.resolve("sound_sets.json"));
        commandOrder(out.resolve("commands_order.json"));
        registryNbt(out.resolve("registry_nbt.json"));
        enums(out.resolve("enums.json"));
    }

    private void componentsAndParticles(Path path) throws Exception {
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginObject();
            Class<?> fallback = net.minecraft.network.codec.ByteBufCodecs.fromCodecWithRegistries(com.mojang.serialization.Codec.INT).getClass();
            w.name("components").beginArray();
            for (int id = 0; id < BuiltInRegistries.DATA_COMPONENT_TYPE.size(); id++) {
                net.minecraft.core.component.DataComponentType<?> t = BuiltInRegistries.DATA_COMPONENT_TYPE.byId(id);
                Object stream;
                try {
                    stream = t.streamCodec();
                } catch (RuntimeException e) {
                    stream = null;
                }
                w.beginObject();
                w.name("name").value(BuiltInRegistries.DATA_COMPONENT_TYPE.getKey(t).toString());
                w.name("network").value(stream != null);
                w.name("nbt_fallback").value(stream != null && stream.getClass() == fallback);
                w.name("transient").value(t.isTransient());
                w.name("ignore_swap_animation").value(t.ignoreSwapAnimation());
                w.endObject();
            }
            w.endArray();
            Map<Object, String> optionClass = new HashMap<>();
            for (Field f : net.minecraft.core.particles.ParticleTypes.class.getDeclaredFields()) {
                if (!java.lang.reflect.Modifier.isStatic(f.getModifiers())) {
                    continue;
                }
                f.setAccessible(true);
                Object v = f.get(null);
                if (v instanceof net.minecraft.core.particles.SimpleParticleType) {
                    optionClass.put(v, null);
                } else if (v instanceof net.minecraft.core.particles.ParticleType<?>
                        && f.getGenericType() instanceof java.lang.reflect.ParameterizedType pt) {
                    java.lang.reflect.Type arg = pt.getActualTypeArguments()[0];
                    optionClass.put(v, arg instanceof Class<?> c ? c.getSimpleName() : arg.getTypeName());
                }
            }
            w.name("particles").beginArray();
            for (int id = 0; id < BuiltInRegistries.PARTICLE_TYPE.size(); id++) {
                net.minecraft.core.particles.ParticleType<?> t = BuiltInRegistries.PARTICLE_TYPE.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.PARTICLE_TYPE.getKey(t).toString());
                w.name("options").value(optionClass.get(t));
                w.name("override_limiter").value(t.getOverrideLimiter());
                w.endObject();
            }
            w.endArray();
            w.endObject();
        }
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    /** The MinMaxBounds of an integer rule (IntegerArgument.bounds): only the limits that are set. */
    private static void writeIntegerBounds(JsonWriter w, net.minecraft.world.level.gamerules.GameRule<?> rule) throws IOException {
        try {
            Field argument = net.minecraft.world.level.gamerules.GameRule.class.getDeclaredField("argument");
            argument.setAccessible(true);
            if (!(argument.get(rule) instanceof net.minecraft.commands.arguments.IntegerArgument integer)) {
                return;
            }
            Field boundsField = net.minecraft.commands.arguments.IntegerArgument.class.getDeclaredField("bounds");
            boundsField.setAccessible(true);
            net.minecraft.advancements.predicates.MinMaxBounds.Bounds<?> bounds = (net.minecraft.advancements.predicates.MinMaxBounds.Bounds<?>) boundsField.get(integer);
            if (bounds.min().isPresent()) {
                w.name("min").value((Integer) bounds.min().get());
            }
            if (bounds.max().isPresent()) {
                w.name("max").value((Integer) bounds.max().get());
            }
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException(e);
        }
    }

    private void gameRules(Path path) throws IOException {
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (int id = 0; id < BuiltInRegistries.GAME_RULE.size(); id++) {
                net.minecraft.world.level.gamerules.GameRule rule = BuiltInRegistries.GAME_RULE.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.GAME_RULE.getKey(rule).toString());
                w.name("id").value(rule.id());
                w.name("type").value(rule.gameRuleType().name().toLowerCase());
                w.name("category").value(rule.category().toString());
                w.name("default").value(rule.serialize(rule.defaultValue()));
                w.name("default_command_result").value(rule.getCommandResult(rule.defaultValue()));
                w.name("vanilla_enabled").value(rule.requiredFeatures().isSubsetOf(net.minecraft.world.flag.FeatureFlags.DEFAULT_FLAGS));
                writeIntegerBounds(w, rule);
                w.endObject();
            }
            w.endArray();
        }
    }

    private static final net.minecraft.core.Direction.Axis[] AXES = {
        net.minecraft.core.Direction.Axis.X, net.minecraft.core.Direction.Axis.Y, net.minecraft.core.Direction.Axis.Z};
    private static Field discreteField;

    /** One shape: boxes, the vanilla grid (class, sizes, coordinates, full cells) and identity flags. */
    private record ShapeData(List<double[]> boxes, String kind, int[] size, double[][] coords, String full,
                             boolean isBlock, boolean isEmpty, int[] firstFull, int[] lastFull, boolean[] cubeRange) {}

    private final List<ShapeData> shapeData = new ArrayList<>();

    private int shape(VoxelShape s) {
        try {
            if (discreteField == null) {
                discreteField = VoxelShape.class.getDeclaredField("shape");
                discreteField.setAccessible(true);
            }
            net.minecraft.world.phys.shapes.DiscreteVoxelShape d =
                (net.minecraft.world.phys.shapes.DiscreteVoxelShape) discreteField.get(s);
            int[] size = new int[3];
            int[] firstFull = new int[3];
            int[] lastFull = new int[3];
            double[][] coords = new double[3][];
            boolean[] cubeRange = new boolean[3];
            Class<?> cubePointRange = Class.forName("net.minecraft.world.phys.shapes.CubePointRange");
            for (int i = 0; i < 3; i++) {
                cubeRange[i] = cubePointRange.isInstance(s.getCoords(AXES[i]));
                size[i] = d.getSize(AXES[i]);
                firstFull[i] = d.firstFull(AXES[i]);
                lastFull[i] = d.lastFull(AXES[i]);
                coords[i] = s.getCoords(AXES[i]).toDoubleArray();
            }
            java.util.BitSet bits = new java.util.BitSet();
            for (int x = 0; x < size[0]; x++) {
                for (int y = 0; y < size[1]; y++) {
                    for (int z = 0; z < size[2]; z++) {
                        if (d.isFull(x, y, z)) {
                            bits.set((x * size[1] + y) * size[2] + z);
                        }
                    }
                }
            }
            byte[] raw = bits.toByteArray();
            String full = java.util.HexFormat.of().formatHex(raw);
            List<double[]> boxes = new ArrayList<>();
            for (AABB box : s.toAabbs()) {
                boxes.add(new double[] {box.minX, box.minY, box.minZ, box.maxX, box.maxY, box.maxZ});
            }
            String kind = s.getClass().getSimpleName();
            boolean isBlock = s == net.minecraft.world.phys.shapes.Shapes.block();
            boolean isEmpty = s == net.minecraft.world.phys.shapes.Shapes.empty();
            StringBuilder key = new StringBuilder(kind).append('|').append(isBlock).append(isEmpty).append('|')
                .append(java.util.Arrays.toString(size)).append('|').append(full).append('|')
                .append(java.util.Arrays.toString(cubeRange)).append('|');
            for (double[] c : coords) {
                for (double v : c) {
                    key.append(Double.doubleToRawLongBits(v)).append(',');
                }
                key.append(';');
            }
            final ShapeData data = new ShapeData(boxes, kind, size, coords, full, isBlock, isEmpty, firstFull, lastFull, cubeRange);
            return shapeIndex.computeIfAbsent(key.toString(), k -> {
                shapeData.add(data);
                return shapeData.size() - 1;
            });
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException(e);
        }
    }

    private static String keyName(Object resourceKey) {
        String s = resourceKey.toString();
        int slash = s.indexOf(" / ");
        return slash >= 0 ? s.substring(slash + 3, s.length() - 1) : s;
    }

    @SuppressWarnings("unchecked")
    private static Map<Block, Integer> fireOdds(String field) throws Exception {
        Field f = Blocks.FIRE.getClass().getDeclaredField(field);
        f.setAccessible(true);
        return (Map<Block, Integer>) f.get(Blocks.FIRE);
    }

    private void blocks(Path path) throws Exception {
        Map<Block, Integer> burn = fireOdds("burnOdds");
        Map<Block, Integer> ignite = fireOdds("igniteOdds");
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginObject();
            w.name("path_types").beginArray();
            for (net.minecraft.world.level.pathfinder.PathType t : net.minecraft.world.level.pathfinder.PathType.values()) {
                w.value(t.name());
            }
            w.endArray();
            w.name("blocks").beginArray();
            for (int id = 0; id < BuiltInRegistries.BLOCK.size(); id++) {
                Block b = BuiltInRegistries.BLOCK.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.BLOCK.getKey(b).toString());
                w.name("class").value(b.getClass().getSimpleName());
                w.name("class_chain").beginArray();
                for (Class<?> c = b.getClass(); c != net.minecraft.world.level.block.state.BlockBehaviour.class; c = c.getSuperclass()) {
                    w.value(c.getSimpleName());
                }
                w.endArray();
                w.name("interfaces").beginArray();
                for (String name : allInterfaces(b.getClass())) {
                    w.value(name);
                }
                w.endArray();
                w.name("fields").value(blockFields(b));
                w.name("explosion_resistance").value(b.getExplosionResistance());
                w.name("friction").value(b.getFriction());
                w.name("speed_factor").value(b.getSpeedFactor());
                w.name("jump_factor").value(b.getJumpFactor());
                w.name("bounce_restitution").value(b.getBounceRestitution());
                w.name("dynamic_shape").value(b.hasDynamicShape());
                w.name("spawn_predicate").value(spawnPredicate(b));
                w.name("offset_type").value(offsetType(b.defaultBlockState()));
                w.name("max_horizontal_offset").value(protectedFloat(b, "getMaxHorizontalOffset"));
                w.name("max_vertical_offset").value(protectedFloat(b, "getMaxVerticalOffset"));
                w.name("burn_odds").value(burn.getOrDefault(b, 0));
                w.name("ignite_odds").value(ignite.getOrDefault(b, 0));
                w.name("item").value(BuiltInRegistries.ITEM.getKey(b.asItem()).toString());
                String blockEntity = null;
                for (int t = 0; t < BuiltInRegistries.BLOCK_ENTITY_TYPE.size(); t++) {
                    net.minecraft.world.level.block.entity.BlockEntityType<?> type = BuiltInRegistries.BLOCK_ENTITY_TYPE.byId(t);
                    if (type.isValid(b.defaultBlockState())) {
                        blockEntity = BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(type).toString();
                    }
                }
                w.name("block_entity_type").value(blockEntity);
                w.endObject();
            }
            w.endArray();
            w.name("states").beginArray();
            for (int id = 0; id < Block.BLOCK_STATE_REGISTRY.size(); id++) {
                BlockState s = Block.BLOCK_STATE_REGISTRY.byId(id);
                w.beginObject();
                w.name("collision").value(shape(s.getCollisionShape(LEVEL, ORIGIN)));
                w.name("path_type_raw").value(rawPathType(s));
                w.name("pathfindable").beginArray();
                for (net.minecraft.world.level.pathfinder.PathComputationType t : net.minecraft.world.level.pathfinder.PathComputationType.values()) {
                    w.value(s.isPathfindable(t));
                }
                w.endArray();
                w.name("heightmap_opaque").beginArray();
                for (net.minecraft.world.level.levelgen.Heightmap.Types t : net.minecraft.world.level.levelgen.Heightmap.Types.values()) {
                    w.value(t.isOpaque().test(s));
                }
                w.endArray();
                w.name("outline").value(shape(s.getShape(LEVEL, ORIGIN)));
                w.name("interaction").value(shape(s.getInteractionShape(LEVEL, ORIGIN)));
                w.name("occlusion").value(shape(s.getOcclusionShape()));
                w.name("support").value(shape(s.getBlockSupportShape(LEVEL, ORIGIN)));
                w.name("face_occlusion").beginArray();
                for (Direction d : Direction.values()) {
                    w.value(shape(s.getFaceOcclusionShape(d)));
                }
                w.endArray();
                int sturdy = 0;
                int bit = 0;
                for (Direction d : Direction.values()) {
                    for (SupportType t : SupportType.values()) {
                        if (s.isFaceSturdy(LEVEL, ORIGIN, d, t)) {
                            sturdy |= 1 << bit;
                        }
                        bit++;
                    }
                }
                w.name("face_sturdy").value(sturdy);
                w.name("hardness").value(s.getDestroySpeed(LEVEL, ORIGIN));
                w.name("light_emission").value(s.getLightEmission());
                w.name("light_dampening").value(s.getLightDampening());
                w.name("propagates_skylight_down").value(s.propagatesSkylightDown());
                w.name("use_shape_for_light_occlusion").value(s.useShapeForLightOcclusion());
                w.name("solid").value(s.isSolid());
                w.name("solid_render").value(s.isSolidRender());
                w.name("can_occlude").value(s.canOcclude());
                w.name("redstone_conductor").value(s.isRedstoneConductor(LEVEL, ORIGIN));
                w.name("suffocating").value(s.isSuffocating(LEVEL, ORIGIN));
                w.name("collision_full_block").value(s.isCollisionShapeFullBlock(LEVEL, ORIGIN));
                w.name("large_collision").value(s.hasLargeCollisionShape());
                w.name("replaceable").value(s.canBeReplaced());
                w.name("air").value(s.isAir());
                w.name("liquid").value(s.liquid());
                w.name("ignited_by_lava").value(s.ignitedByLava());
                w.name("requires_correct_tool").value(s.requiresCorrectToolForDrops());
                w.name("push_reaction").value(s.getPistonPushReaction().name().toLowerCase());
                w.name("map_color").value(s.getMapColor(LEVEL, ORIGIN).id);
                Optional<?> sounds = s.getSounds();
                w.name("sound_set").value(sounds.isPresent() ? keyName(sounds.get()) : null);
                w.name("random_ticking").value(s.isRandomlyTicking());
                w.name("block_entity").value(s.hasBlockEntity());
                w.name("signal_source").value(s.isSignalSource());
                w.name("analog_output").value(s.hasAnalogOutputSignal());
                w.name("offset").value(s.hasOffsetFunction());
                w.name("collision_context_dependent").value(contextDependent(s));
                w.name("instrument").value(s.instrument().getSerializedName());
                FluidState f = s.getFluidState();
                w.name("fluid").value(BuiltInRegistries.FLUID.getKey(f.getType()).toString());
                w.name("fluid_amount").value(f.getAmount());
                w.name("fluid_source").value(f.isSource());
                w.name("fluid_falling").value(f.isFalling());
                w.endObject();
            }
            w.endArray();
            w.name("shapes").beginArray();
            for (ShapeData d : shapeData) {
                w.beginObject();
                w.name("boxes").beginArray();
                for (double[] box : d.boxes()) {
                    w.beginArray();
                    for (double v : box) {
                        w.value(v);
                    }
                    w.endArray();
                }
                w.endArray();
                w.name("kind").value(d.kind());
                w.name("size").beginArray().value(d.size()[0]).value(d.size()[1]).value(d.size()[2]).endArray();
                w.name("coords").beginArray();
                for (double[] c : d.coords()) {
                    w.beginArray();
                    for (double v : c) {
                        w.value(v);
                    }
                    w.endArray();
                }
                w.endArray();
                w.name("full").value(d.full());
                w.name("is_block").value(d.isBlock());
                w.name("is_empty").value(d.isEmpty());
                w.name("first_full").beginArray().value(d.firstFull()[0]).value(d.firstFull()[1]).value(d.firstFull()[2]).endArray();
                w.name("last_full").beginArray().value(d.lastFull()[0]).value(d.lastFull()[1]).value(d.lastFull()[2]).endArray();
                w.name("coords_is_cube_range").beginArray().value(d.cubeRange()[0]).value(d.cubeRange()[1]).value(d.cubeRange()[2]).endArray();
                w.endObject();
            }
            w.endArray();
            w.endObject();
        }
    }

    private void items(Path path) throws Exception {
        prepareWorldLookup();
        net.minecraft.resources.RegistryOps<net.minecraft.nbt.Tag> nbtOps = worldLookup.createSerializationContext(net.minecraft.nbt.NbtOps.INSTANCE);
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (int id = 0; id < BuiltInRegistries.ITEM.size(); id++) {
                Item item = BuiltInRegistries.ITEM.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.ITEM.getKey(item).toString());
                w.name("class").value(item.getClass().getSimpleName());
                net.minecraft.world.item.ItemStackTemplate rem = item.getCraftingRemainder();
                if (rem != null) {
                    if (!rem.components().isEmpty()) {
                        throw new IllegalStateException("crafting remainder with components: " + BuiltInRegistries.ITEM.getKey(item));
                    }
                    w.name("crafting_remainder").value(rem.typeHolder().unwrapKey().orElseThrow().identifier().toString());
                    w.name("crafting_remainder_count").value(rem.count());
                }
                if (item instanceof BlockItem bi) {
                    w.name("block").value(BuiltInRegistries.BLOCK.getKey(bi.getBlock()).toString());
                }
                net.minecraft.nbt.CompoundTag components = (net.minecraft.nbt.CompoundTag) net.minecraft.core.component.DataComponentMap.CODEC
                    .encodeStart(nbtOps, item.components()).getOrThrow();
                w.name("components_snbt").value(components.toString());
                w.name("component_snbt").beginArray();
                for (String key : components.keySet()) {
                    w.beginArray().value(key).value(components.get(key).toString()).endArray();
                }
                w.endArray();
                w.endObject();
            }
            w.endArray();
        }
    }

    private void entities(Path path) throws IOException {
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (int id = 0; id < BuiltInRegistries.ENTITY_TYPE.size(); id++) {
                EntityType<?> t = BuiltInRegistries.ENTITY_TYPE.byId(id);
                EntityDimensions d = t.getDimensions();
                w.beginObject();
                w.name("name").value(BuiltInRegistries.ENTITY_TYPE.getKey(t).toString());
                w.name("width").value(d.width());
                w.name("height").value(d.height());
                w.name("eye_height").value(d.eyeHeight());
                w.name("fixed").value(d.fixed());
                try {
                    Field scale = EntityType.class.getDeclaredField("spawnDimensionsScale");
                    scale.setAccessible(true);
                    w.name("spawn_dimensions_scale").value((Float) scale.get(t));
                } catch (ReflectiveOperationException e) {
                    throw new IllegalStateException(e);
                }
                w.name("attachments").beginObject();
                for (net.minecraft.world.entity.EntityAttachment att : net.minecraft.world.entity.EntityAttachment.values()) {
                    w.name(att.name().toLowerCase()).beginArray();
                    for (int k = 0; ; k++) {
                        net.minecraft.world.phys.Vec3 v = d.attachments().getNullable(att, k, 0.0F);
                        if (v == null) {
                            break;
                        }
                        w.beginArray().value(v.x).value(v.y).value(v.z).endArray();
                    }
                    w.endArray();
                }
                w.endObject();
                w.name("tracking_range").value(t.clientTrackingRange());
                w.name("update_interval").value(t.updateInterval());
                w.name("category").value(t.getCategory().getName());
                w.name("fire_immune").value(t.fireImmune());
                w.name("can_summon").value(t.canSummon());
                w.name("can_serialize").value(t.canSerialize());
                w.name("can_spawn_far_from_player").value(t.canSpawnFarFromPlayer());
                w.name("allowed_in_peaceful").value(t.isAllowedInPeaceful());
                w.name("track_deltas").value(t.trackDeltas());
                w.name("has_update_interval").value(t.hasUpdateInterval());
                Optional<?> loot = t.getDefaultLootTable();
                w.name("loot_table").value(loot.isPresent() ? keyName(loot.get()) : null);
                w.endObject();
            }
            w.endArray();
        }
    }

    private void attributes(Path path) throws IOException {
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (int id = 0; id < BuiltInRegistries.ATTRIBUTE.size(); id++) {
                Attribute a = BuiltInRegistries.ATTRIBUTE.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.ATTRIBUTE.getKey(a).toString());
                w.name("default").value(a.getDefaultValue());
                if (a instanceof RangedAttribute r) {
                    w.name("min").value(r.getMinValue());
                    w.name("max").value(r.getMaxValue());
                }
                w.name("syncable").value(a.isClientSyncable());
                try {
                    Field sentiment = Attribute.class.getDeclaredField("sentiment");
                    sentiment.setAccessible(true);
                    w.name("sentiment").value(((Enum<?>) sentiment.get(a)).name().toLowerCase(java.util.Locale.ROOT));
                } catch (ReflectiveOperationException e) {
                    throw new IllegalStateException(e);
                }
                w.endObject();
            }
            w.endArray();
        }
    }

    /** Each potion registry entry: Potion.name() and its MobEffectInstances in order. */
    private void potions(Path path) throws IOException {
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (int id = 0; id < BuiltInRegistries.POTION.size(); id++) {
                net.minecraft.world.item.alchemy.Potion p = BuiltInRegistries.POTION.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.POTION.getKey(p).toString());
                w.name("base_name").value(p.name());
                w.name("effects").beginArray();
                for (net.minecraft.world.effect.MobEffectInstance e : p.getEffects()) {
                    w.beginObject();
                    w.name("effect").value(keyName(e.getEffect().unwrapKey().get()));
                    w.name("duration").value(e.getDuration());
                    w.name("amplifier").value(e.getAmplifier());
                    w.name("ambient").value(e.isAmbient());
                    w.name("visible").value(e.isVisible());
                    w.name("show_icon").value(e.showIcon());
                    w.endObject();
                }
                w.endArray();
                w.endObject();
            }
            w.endArray();
        }
    }

    private void effects(Path path) throws IOException {
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (int id = 0; id < BuiltInRegistries.MOB_EFFECT.size(); id++) {
                MobEffect e = BuiltInRegistries.MOB_EFFECT.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.MOB_EFFECT.getKey(e).toString());
                w.name("category").value(e.getCategory().name().toLowerCase());
                w.name("color").value(e.getColor());
                w.name("beneficial").value(e.isBeneficial());
                w.name("instantaneous").value(e.isInstantaneous());
                w.name("class").value(e.getClass().getSimpleName());
                w.name("modifiers").beginArray();
                for (int amplifier = 0; amplifier <= 1; amplifier++) {
                    final int amp = amplifier;
                    List<String[]> mods = new ArrayList<>();
                    e.createModifiers(amp, (attr, mod) -> mods.add(new String[] {
                        keyName(attr.unwrapKey().get()), mod.id().toString(), Double.toString(mod.amount()),
                        mod.operation().getSerializedName()}));
                    mods.sort((x, y) -> x[0].compareTo(y[0]));
                    for (String[] mod : mods) {
                        w.beginObject();
                        w.name("amplifier").value(amp);
                        w.name("attribute").value(mod[0]);
                        w.name("id").value(mod[1]);
                        w.name("amount").value(Double.parseDouble(mod[2]));
                        w.name("operation").value(mod[3]);
                        w.endObject();
                    }
                }
                w.endArray();
                w.endObject();
            }
            w.endArray();
        }
    }
    private static String staticFieldName(Class<?> owner, Object value) throws Exception {
        for (Field f : owner.getDeclaredFields()) {
            if (java.lang.reflect.Modifier.isStatic(f.getModifiers())) {
                f.setAccessible(true);
                if (f.get(null) == value) {
                    return f.getName().toLowerCase();
                }
            }
        }
        return null;
    }

    /** The concrete entity class, from the type argument of the EntityType constant. */
    private static Class<?> entityClass(EntityType<?> t) throws Exception {
        for (Field f : net.minecraft.world.entity.EntityTypes.class.getDeclaredFields()) {
            if (java.lang.reflect.Modifier.isStatic(f.getModifiers()) && f.getType() == EntityType.class) {
                f.setAccessible(true);
                if (f.get(null) == t && f.getGenericType() instanceof java.lang.reflect.ParameterizedType pt) {
                    java.lang.reflect.Type arg = pt.getActualTypeArguments()[0];
                    if (arg instanceof Class<?> c) {
                        return c;
                    }
                    if (arg instanceof java.lang.reflect.ParameterizedType inner) {
                        return (Class<?>) inner.getRawType();
                    }
                }
            }
        }
        throw new IllegalStateException("no class for " + BuiltInRegistries.ENTITY_TYPE.getKey(t));
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private void entityDetails(Path path) throws Exception {
        net.minecraft.core.RegistryAccess access = net.minecraft.core.RegistryAccess.fromRegistryOfRegistries(BuiltInRegistries.REGISTRY);
        Field instances = net.minecraft.world.entity.ai.attributes.AttributeSupplier.class.getDeclaredField("instances");
        instances.setAccessible(true);
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginObject();
            w.name("serializers").beginArray();
            for (int id = 0; ; id++) {
                Object s = net.minecraft.network.syncher.EntityDataSerializers.getSerializer(id);
                if (s == null) {
                    break;
                }
                w.value(staticFieldName(net.minecraft.network.syncher.EntityDataSerializers.class, s));
            }
            w.endArray();
            w.name("types").beginArray();
            for (int id = 0; id < BuiltInRegistries.ENTITY_TYPE.size(); id++) {
                EntityType<?> t = BuiltInRegistries.ENTITY_TYPE.byId(id);
                w.beginObject();
                w.name("name").value(BuiltInRegistries.ENTITY_TYPE.getKey(t).toString());
                Class<?> cls = entityClass(t);
                w.name("class").value(cls.getSimpleName());
                w.name("class_chain").beginArray();
                for (Class<?> c = cls; c != null && net.minecraft.world.entity.Entity.class.isAssignableFrom(c); c = c.getSuperclass()) {
                    w.value(c.getSimpleName());
                }
                w.endArray();
                w.name("interfaces").beginArray();
                for (String name : allInterfaces(cls)) {
                    w.value(name);
                }
                w.endArray();
                List<net.minecraft.network.syncher.EntityDataAccessor<?>> accessors = new ArrayList<>();
                w.name("data").beginArray();
                List<Class<?>> chain = new ArrayList<>();
                for (Class<?> c = cls; c != null && net.minecraft.world.entity.Entity.class.isAssignableFrom(c); c = c.getSuperclass()) {
                    chain.add(0, c);
                }
                for (Class<?> c : chain) {
                    for (Field f : c.getDeclaredFields()) {
                        if (java.lang.reflect.Modifier.isStatic(f.getModifiers())
                                && f.getType() == net.minecraft.network.syncher.EntityDataAccessor.class) {
                            f.setAccessible(true);
                            net.minecraft.network.syncher.EntityDataAccessor<?> a =
                                (net.minecraft.network.syncher.EntityDataAccessor<?>) f.get(null);
                            w.beginObject();
                            w.name("id").value(a.id());
                            w.name("field").value(f.getName());
                            w.name("owner").value(c.getSimpleName());
                            w.name("serializer").value(net.minecraft.network.syncher.EntityDataSerializers.getSerializedId(a.serializer()));
                            w.endObject();
                            accessors.add(a);
                        }
                    }
                }
                w.endArray();
                Map<Integer, String[]> first = entityDataDefaults(cls, accessors, access, 1L);
                Map<Integer, String[]> second = entityDataDefaults(cls, accessors, access, 2L);
                w.name("defaults").beginObject();
                for (Map.Entry<Integer, String[]> e : new java.util.TreeMap<>(first).entrySet()) {
                    String[] other = second.get(e.getKey());
                    w.name(Integer.toString(e.getKey())).beginObject();
                    w.name("wire").value(e.getValue()[0]);
                    w.name("text").value(e.getValue()[1]);
                    w.name("random").value(other == null || !java.util.Objects.equals(other[1], e.getValue()[1]));
                    w.endObject();
                }
                w.endObject();
                if (net.minecraft.world.entity.ai.attributes.DefaultAttributes.hasSupplier(t)) {
                    Object supplier = net.minecraft.world.entity.ai.attributes.DefaultAttributes.getSupplier((EntityType) t);
                    Map<Object, net.minecraft.world.entity.ai.attributes.AttributeInstance> map =
                        (Map<Object, net.minecraft.world.entity.ai.attributes.AttributeInstance>) instances.get(supplier);
                    List<String[]> attrs = new ArrayList<>();
                    for (net.minecraft.world.entity.ai.attributes.AttributeInstance inst : map.values()) {
                        attrs.add(new String[] {keyName(inst.getAttribute().unwrapKey().get()), Double.toString(inst.getBaseValue())});
                    }
                    attrs.sort((x, y) -> x[0].compareTo(y[0]));
                    w.name("attributes").beginArray();
                    for (String[] a : attrs) {
                        w.beginArray().value(a[0]).value(Double.parseDouble(a[1])).endArray();
                    }
                    w.endArray();
                }
                Object placement = net.minecraft.world.entity.SpawnPlacements.getPlacementType(t);
                w.name("spawn_placement").value(staticFieldName(net.minecraft.world.entity.SpawnPlacementTypes.class, placement));
                w.name("spawn_heightmap").value(net.minecraft.world.entity.SpawnPlacements.getHeightmapType(t).name().toLowerCase());
                w.endObject();
            }
            w.endArray();
            w.name("skipped_registries").beginArray();
            for (String k : SKIPPED_REGISTRIES) {
                w.value(k);
            }
            w.endArray();
            w.endObject();
        }
    }    private static final net.minecraft.world.phys.shapes.CollisionContext[] CONTEXTS = {
        net.minecraft.world.phys.shapes.CollisionContext.empty(),
        net.minecraft.world.phys.shapes.CollisionContext.emptyWithFluidCollisions(),
        net.minecraft.world.phys.shapes.CollisionContext.positionContext(-64.0),
        net.minecraft.world.phys.shapes.CollisionContext.positionContext(0.0),
        net.minecraft.world.phys.shapes.CollisionContext.positionContext(0.5),
        net.minecraft.world.phys.shapes.CollisionContext.positionContext(1.0),
        net.minecraft.world.phys.shapes.CollisionContext.positionContext(320.0),
    };

    private static boolean contextDependent(BlockState s) {
        String first = null;
        for (net.minecraft.world.phys.shapes.CollisionContext c : CONTEXTS) {
            String k = s.getCollisionShape(LEVEL, ORIGIN, c).toAabbs().toString();
            if (first == null) {
                first = k;
            } else if (!first.equals(k)) {
                return true;
            }
        }
        return false;
    }

    private static java.util.SortedSet<String> allInterfaces(Class<?> cls) {
        java.util.SortedSet<String> out = new java.util.TreeSet<>();
        java.util.ArrayDeque<Class<?>> todo = new java.util.ArrayDeque<>();
        for (Class<?> c = cls; c != null; c = c.getSuperclass()) {
            todo.addAll(List.of(c.getInterfaces()));
        }
        while (!todo.isEmpty()) {
            Class<?> i = todo.pop();
            if (out.add(i.getSimpleName())) {
                todo.addAll(List.of(i.getInterfaces()));
            }
        }
        return out;
    }

    /** Vanilla enums that the reports do not list, in ordinal order. */
    private void enums(Path path) throws Exception {
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginObject();
            w.name("path_computation_types").beginArray();
            for (net.minecraft.world.level.pathfinder.PathComputationType t : net.minecraft.world.level.pathfinder.PathComputationType.values()) {
                w.value(t.name());
            }
            w.endArray();
            w.name("mob_categories").beginArray();
            for (net.minecraft.world.entity.MobCategory c : net.minecraft.world.entity.MobCategory.values()) {
                w.beginObject();
                w.name("name").value(c.getName());
                w.name("max_per_chunk").value(c.getMaxInstancesPerChunk());
                w.name("friendly").value(c.isFriendly());
                w.name("persistent").value(c.isPersistent());
                w.name("despawn_distance").value(c.getDespawnDistance());
                w.name("no_despawn_distance").value(c.getNoDespawnDistance());
                w.endObject();
            }
            w.endArray();
            w.name("heightmap_types").beginArray();
            Field heightmapId = net.minecraft.world.level.levelgen.Heightmap.Types.class.getDeclaredField("id");
            heightmapId.setAccessible(true);
            for (net.minecraft.world.level.levelgen.Heightmap.Types t : net.minecraft.world.level.levelgen.Heightmap.Types.values()) {
                w.beginObject();
                w.name("name").value(t.getSerializationKey());
                w.name("id").value((Integer) heightmapId.get(t));
                w.name("send_to_client").value(t.sendToClient());
                w.name("keep_after_worldgen").value(t.keepAfterWorldgen());
                w.endObject();
            }
            w.endArray();
            w.name("java_enums").beginArray();
            for (String[] e : JAVA_ENUMS) {
                javaEnum(w, e[0], e[1]);
            }
            w.endArray();
            w.name("tropical_fish_common_variants").beginArray();
            for (net.minecraft.world.entity.animal.fish.TropicalFish.Variant v : net.minecraft.world.entity.animal.fish.TropicalFish.COMMON_VARIANTS) {
                w.beginArray().value(v.pattern().ordinal()).value(v.baseColor().ordinal()).value(v.patternColor().ordinal()).endArray();
            }
            w.endArray();
            w.name("constants").beginArray();
            for (String[] c : CONSTANT_CLASSES) {
                constants(w, c[0], c[1], c[2]);
            }
            w.endArray();
            w.name("memory_codecs").beginArray();
            for (int id = 0; id < BuiltInRegistries.MEMORY_MODULE_TYPE.size(); id++) {
                w.value(memoryCodec(BuiltInRegistries.MEMORY_MODULE_TYPE.byId(id)));
            }
            w.endArray();
            w.name("vibration_frequencies").beginArray();
            for (int id = 0; id < BuiltInRegistries.GAME_EVENT.size(); id++) {
                net.minecraft.world.level.gameevent.GameEvent e = BuiltInRegistries.GAME_EVENT.byId(id);
                w.value(net.minecraft.world.level.gameevent.vibrations.VibrationSystem.getGameEventFrequency(
                    BuiltInRegistries.GAME_EVENT.wrapAsHolder(e)));
            }
            w.endArray();
            w.name("resonance_events").beginArray();
            for (net.minecraft.resources.ResourceKey<net.minecraft.world.level.gameevent.GameEvent> k
                    : net.minecraft.world.level.gameevent.vibrations.VibrationSystem.RESONANCE_EVENTS) {
                w.value(k.identifier().toString());
            }
            w.endArray();
            w.name("sound_sources").beginArray();
            for (net.minecraft.sounds.SoundSource t : net.minecraft.sounds.SoundSource.values()) {
                w.value(t.getName());
            }
            w.endArray();
            w.name("path_types").beginArray();
            Field pathTypeId = net.minecraft.world.level.pathfinder.PathType.class.getDeclaredField("id");
            pathTypeId.setAccessible(true);
            for (net.minecraft.world.level.pathfinder.PathType t : net.minecraft.world.level.pathfinder.PathType.values()) {
                w.beginObject();
                w.name("name").value(t.name());
                w.name("id").value((Integer) pathTypeId.get(t));
                w.name("malus").value(t.getMalus());
                w.endObject();
            }
            w.endArray();
            w.endObject();
        }
    }

    /** Vanilla enums that the server sends or saves by ordinal, id or name: the generated namespace and the class. */
    private static final String[][] JAVA_ENUMS = {
        {"pose", "net.minecraft.world.entity.Pose"},
        {"difficulty", "net.minecraft.world.Difficulty"},
        {"equipment_slot", "net.minecraft.world.entity.EquipmentSlot"},
        {"equipment_slot_type", "net.minecraft.world.entity.EquipmentSlot$Type"},
        {"dye_color", "net.minecraft.world.item.DyeColor"},
        {"item_display_context", "net.minecraft.world.item.ItemDisplayContext"},
        {"display_billboard", "net.minecraft.world.entity.Display$BillboardConstraints"},
        {"text_display_align", "net.minecraft.world.entity.Display$TextDisplay$Align"},
        {"panda_gene", "net.minecraft.world.entity.animal.panda.Panda$Gene"},
        {"fox_variant", "net.minecraft.world.entity.animal.fox.Fox$Variant"},
        {"mooshroom_variant", "net.minecraft.world.entity.animal.cow.MushroomCow$Variant"},
        {"salmon_variant", "net.minecraft.world.entity.animal.fish.Salmon$Variant"},
        {"axolotl_variant", "net.minecraft.world.entity.animal.axolotl.Axolotl$Variant"},
        {"llama_variant", "net.minecraft.world.entity.animal.equine.Llama$Variant"},
        {"parrot_variant", "net.minecraft.world.entity.animal.parrot.Parrot$Variant"},
        {"horse_variant", "net.minecraft.world.entity.animal.equine.Variant"},
        {"horse_markings", "net.minecraft.world.entity.animal.equine.Markings"},
        {"armadillo_state", "net.minecraft.world.entity.animal.armadillo.Armadillo$ArmadilloState"},
        {"copper_golem_state", "net.minecraft.world.entity.animal.golem.CopperGolemState"},
        {"tropical_fish_pattern", "net.minecraft.world.entity.animal.fish.TropicalFish$Pattern"},
        {"tropical_fish_base", "net.minecraft.world.entity.animal.fish.TropicalFish$Base"},
    };

    /** Classes whose static final number fields are protocol or save values: namespace, class, and the
     *  text that a field name must contain (empty for every field). */
    private static final String[][] CONSTANT_CLASSES = {
        {"entity_event", "net.minecraft.world.entity.EntityEvent", ""},
        {"level_event", "net.minecraft.world.level.block.LevelEvent", ""},
        {"flag.entity", "net.minecraft.world.entity.Entity", "FLAG"},
        {"flag.living_entity", "net.minecraft.world.entity.LivingEntity", "FLAG"},
        {"flag.mob", "net.minecraft.world.entity.Mob", "FLAG"},
        {"flag.armor_stand", "net.minecraft.world.entity.decoration.ArmorStand", "FLAG"},
        {"flag.text_display", "net.minecraft.world.entity.Display$TextDisplay", "FLAG"},
        {"flag.bat", "net.minecraft.world.entity.ambient.Bat", "FLAG"},
        {"flag.bee", "net.minecraft.world.entity.animal.bee.Bee", "FLAG"},
        {"flag.abstract_horse", "net.minecraft.world.entity.animal.equine.AbstractHorse", "FLAG"},
        {"flag.fox", "net.minecraft.world.entity.animal.fox.Fox", "FLAG"},
        {"flag.panda", "net.minecraft.world.entity.animal.panda.Panda", "FLAG"},
        {"flag.snow_golem", "net.minecraft.world.entity.animal.golem.SnowGolem", "FLAG"},
        {"flag.vex", "net.minecraft.world.entity.monster.Vex", "FLAG"},
        {"flag.abstract_arrow", "net.minecraft.world.entity.projectile.arrow.AbstractArrow", "FLAG"},
        {"flag.player_input", "net.minecraft.world.entity.player.Input", "FLAG"},
    };

    /** The values of an enum in ordinal order: the Java name, getSerializedName when the enum is
     *  StringRepresentable, and the int of getId() or id() when it has one. */
    private static void javaEnum(JsonWriter w, String namespace, String className) throws Exception {
        Class<?> c = Class.forName(className);
        java.lang.reflect.Method id = null;
        for (String m : new String[] {"getId", "id"}) {
            try {
                java.lang.reflect.Method found = c.getMethod(m);
                if (found.getReturnType() == int.class) {
                    id = found;
                    break;
                }
            } catch (NoSuchMethodException e) {
                // try the other name
            }
        }
        w.beginObject();
        w.name("namespace").value(namespace);
        w.name("class").value(className);
        w.name("values").beginArray();
        for (Object v : c.getEnumConstants()) {
            Enum<?> e = (Enum<?>) v;
            w.beginObject();
            w.name("name").value(e.name());
            if (v instanceof net.minecraft.util.StringRepresentable s) {
                w.name("serialized").value(s.getSerializedName());
            }
            if (id != null) {
                id.setAccessible(true);
                w.name("id").value((Integer) id.invoke(v));
            }
            if (v instanceof net.minecraft.world.entity.animal.fish.TropicalFish.Pattern pattern) {
                w.name("packed_id").value(pattern.getPackedId());
                w.name("base").value(pattern.base().name());
            }
            if (v instanceof net.minecraft.world.entity.EquipmentSlot slot) {
                w.name("index").value(slot.getIndex());
                w.name("type").value(slot.getType().name());
            }
            w.endObject();
        }
        w.endArray();
        w.endObject();
    }

    /** The value codec of a saved memory type, or null when vanilla does not save it. The memory type
     *  keeps only the ExpirableValue codec, so the kind is the first sample value that it encodes;
     *  the unit codec ignores its value and is found with a plain Object. An unknown codec fails. */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private static String memoryCodec(net.minecraft.world.entity.ai.memory.MemoryModuleType<?> type) {
        if (type.getCodec().isEmpty()) {
            return null;
        }
        com.mojang.serialization.Codec codec = type.getCodec().get();
        net.minecraft.core.GlobalPos global = net.minecraft.core.GlobalPos.of(net.minecraft.world.level.Level.OVERWORLD, new BlockPos(1, 2, 3));
        Object[][] samples = {
            {"unit", new Object()},
            {"bool", Boolean.TRUE},
            {"int", Integer.valueOf(7)},
            {"long", Long.valueOf(7L)},
            {"uuid", new java.util.UUID(1L, 2L)},
            {"block_pos", new BlockPos(1, 2, 3)},
            {"global_pos", global},
            {"global_pos_list", List.of(global)},
            {"global_pos_set", new java.util.HashSet<>(List.of(global))},
        };
        for (Object[] s : samples) {
            try {
                Object value = net.minecraft.world.entity.ai.memory.ExpirableValue.of(s[1]);
                if (codec.encodeStart(net.minecraft.nbt.NbtOps.INSTANCE, value).result().isPresent()) {
                    return (String) s[0];
                }
            } catch (ClassCastException e) {
                // not this kind
            }
        }
        throw new IllegalStateException("unknown memory codec for " + BuiltInRegistries.MEMORY_MODULE_TYPE.getKey(type));
    }

    private static void constants(JsonWriter w, String namespace, String className, String contains) throws Exception {
        Class<?> c = Class.forName(className);
        w.beginObject();
        w.name("namespace").value(namespace);
        w.name("class").value(className);
        w.name("fields").beginArray();
        for (Field f : c.getDeclaredFields()) {
            int mod = f.getModifiers();
            Class<?> t = f.getType();
            if (!java.lang.reflect.Modifier.isStatic(mod) || !java.lang.reflect.Modifier.isFinal(mod)) continue;
            if (t != byte.class && t != short.class && t != int.class) continue;
            if (!f.getName().contains(contains)) continue;
            f.setAccessible(true);
            w.beginObject();
            w.name("name").value(f.getName());
            w.name("type").value(t.getName());
            w.name("value").value(((Number) f.get(null)).intValue());
            w.endObject();
        }
        w.endArray();
        w.endObject();
    }

    /** The Registry Data contents as vanilla sends them to a client without known packs:
     *  RegistrySynchronization.packRegistries with the registry ops of the server, each entry as
     *  network NBT (tag type and payload) in hex. */
    private void registryNbt(Path path) throws Exception {
        prepareWorldLookup();
        // The values hold holders of worldLookup, so the ops must come from it; dynamicAccess gives
        // the entries in network (sorted) order.
        net.minecraft.resources.RegistryOps<net.minecraft.nbt.Tag> ops = worldLookup.createSerializationContext(net.minecraft.nbt.NbtOps.INSTANCE);
        Map<String, List<String[]>> out = new java.util.TreeMap<>();
        net.minecraft.core.RegistrySynchronization.packRegistries(ops, dynamicAccess, java.util.Set.of(), (key, entries) -> {
            List<String[]> list = new ArrayList<>();
            for (net.minecraft.core.RegistrySynchronization.PackedRegistryEntry e : entries) {
                io.netty.buffer.ByteBuf buf = io.netty.buffer.Unpooled.buffer();
                net.minecraft.network.codec.ByteBufCodecs.TAG.encode(buf, e.data().orElseThrow());
                byte[] bytes = new byte[buf.readableBytes()];
                buf.readBytes(bytes);
                list.add(new String[] {e.id().toString(), java.util.HexFormat.of().formatHex(bytes)});
            }
            out.put(key.identifier().toString(), list);
        });
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginObject();
            for (Map.Entry<String, List<String[]>> e : out.entrySet()) {
                w.name(e.getKey()).beginArray();
                for (String[] entry : e.getValue()) {
                    w.beginArray().value(entry[0]).value(entry[1]).endArray();
                }
                w.endArray();
            }
            w.endObject();
        }
    }

    /** The child order of every node of the dedicated server's command suggestion tree, from which
     *  vanilla builds the Commands packet (SuggestionBox.toPacket walks getChildren in this order). */
    private void commandOrder(Path path) throws Exception {
        net.minecraft.commands.Commands commands = net.minecraft.commands.Commands.createVanilla(
            net.minecraft.commands.Commands.CommandSelection.DEDICATED,
            net.minecraft.commands.CommandBuildContext.simple(net.minecraft.world.flag.FeatureFlags.DEFAULT_FLAGS));
        Field f = net.minecraft.commands.CommandBox.class.getDeclaredField("dispatcher");
        f.setAccessible(true);
        com.mojang.brigadier.CommandDispatcher<?> dispatcher = (com.mojang.brigadier.CommandDispatcher<?>) f.get(commands.suggestionBox());
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            java.util.ArrayDeque<Object[]> queue = new java.util.ArrayDeque<>();
            java.util.Set<com.mojang.brigadier.tree.CommandNode<?>> seen = java.util.Collections.newSetFromMap(new java.util.IdentityHashMap<>());
            queue.add(new Object[] {dispatcher.getRoot(), List.<String>of()});
            while (!queue.isEmpty()) {
                Object[] item = queue.poll();
                com.mojang.brigadier.tree.CommandNode<?> node = (com.mojang.brigadier.tree.CommandNode<?>) item[0];
                @SuppressWarnings("unchecked") List<String> nodePath = (List<String>) item[1];
                if (!seen.add(node)) {
                    continue;
                }
                w.beginObject();
                w.name("path").beginArray();
                for (String part : nodePath) {
                    w.value(part);
                }
                w.endArray();
                w.name("children").beginArray();
                for (com.mojang.brigadier.tree.CommandNode<?> child : node.getChildren()) {
                    w.value(child.getName());
                    List<String> childPath = new ArrayList<>(nodePath);
                    childPath.add(child.getName());
                    queue.add(new Object[] {child, childPath});
                }
                w.endArray();
                w.endObject();
            }
            w.endArray();
        }
    }

    private static java.lang.reflect.Method pathTypeFromState;

    /** WalkNodeEvaluator.getPathTypeFromState for the state alone: the getter has it at every position. */
    private static String rawPathType(BlockState state) throws Exception {
        if (pathTypeFromState == null) {
            pathTypeFromState = net.minecraft.world.level.pathfinder.WalkNodeEvaluator.class
                .getDeclaredMethod("getPathTypeFromState", net.minecraft.world.level.BlockGetter.class, BlockPos.class);
            pathTypeFromState.setAccessible(true);
        }
        net.minecraft.world.level.BlockGetter one = new net.minecraft.world.level.BlockGetter() {
            public net.minecraft.world.level.block.entity.BlockEntity getBlockEntity(BlockPos pos) { return null; }
            public BlockState getBlockState(BlockPos pos) { return state; }
            public net.minecraft.world.level.material.FluidState getFluidState(BlockPos pos) { return state.getFluidState(); }
            public int getHeight() { return 384; }
            public int getMinY() { return -64; }
        };
        return ((Enum<?>) pathTypeFromState.invoke(null, one, ORIGIN)).name();
    }

    private static float protectedFloat(Block b, String name) throws Exception {
        for (Class<?> c = b.getClass(); c != null; c = c.getSuperclass()) {
            try {
                java.lang.reflect.Method m = c.getDeclaredMethod(name);
                m.setAccessible(true);
                return (Float) m.invoke(b);
            } catch (NoSuchMethodException e) {
                // keep looking in the superclass
            }
        }
        throw new NoSuchMethodException(name);
    }

    /**
     * The kind of the block's Properties.isValidSpawn predicate. Vanilla sets it with lambdas and
     * method references, which have no stable name, so the kind comes from what the predicate gives
     * for probe states (stone: sturdy, no light; air; glowstone: sturdy, light 15) and probe entity
     * types (zombie, ocelot, parrot, polar bear, blaze: fire immune). An unknown pattern fails.
     */
    private static String spawnPredicate(Block b) throws Exception {
        Field f = net.minecraft.world.level.block.state.BlockBehaviour.Properties.class.getDeclaredField("isValidSpawn");
        f.setAccessible(true);
        @SuppressWarnings("unchecked")
        net.minecraft.world.level.block.state.BlockBehaviour.StateArgumentPredicate<EntityType<?>> p =
            (net.minecraft.world.level.block.state.BlockBehaviour.StateArgumentPredicate<EntityType<?>>) f.get(b.properties());
        BlockState[] states = {
            net.minecraft.world.level.block.Blocks.STONE.defaultBlockState(),
            net.minecraft.world.level.block.Blocks.AIR.defaultBlockState(),
            net.minecraft.world.level.block.Blocks.GLOWSTONE.defaultBlockState(),
        };
        EntityType<?>[] types = {
            net.minecraft.world.entity.EntityTypes.ZOMBIE, net.minecraft.world.entity.EntityTypes.OCELOT,
            net.minecraft.world.entity.EntityTypes.PARROT, net.minecraft.world.entity.EntityTypes.POLAR_BEAR,
            net.minecraft.world.entity.EntityTypes.BLAZE,
        };
        StringBuilder bits = new StringBuilder();
        for (BlockState s : states) {
            for (EntityType<?> t : types) {
                bits.append(p.test(s, LEVEL, ORIGIN, t) ? '1' : '0');
            }
        }
        switch (bits.toString()) {
            case "111110000000000": return "default";
            case "000000000000000": return "never";
            case "111111111111111": return "always";
            case "011000110001100": return "ocelot_or_parrot";
            case "000100001000010": return "polar_bear";
            case "000010000100001": return "fire_immune";
            default: throw new IllegalStateException("unknown isValidSpawn predicate " + bits + " for " + BuiltInRegistries.BLOCK.getKey(b));
        }
    }

    private static String offsetType(BlockState s) {
        if (!s.hasOffsetFunction()) {
            return "none";
        }
        for (int x = -40; x <= 40; x += 7) {
            for (int z = -40; z <= 40; z += 5) {
                if (s.getOffset(new BlockPos(x, 64, z)).y != 0.0) {
                    return "xyz";
                }
            }
        }
        return "xz";
    }

    private static Object unsafe() throws Exception {
        Field f = Class.forName("sun.misc.Unsafe").getDeclaredField("theUnsafe");
        f.setAccessible(true);
        return f.get(null);
    }

    private static net.minecraft.core.HolderLookup.Provider worldLookup;
    private static net.minecraft.core.RegistryAccess dynamicAccess;
    private static final List<String> SKIPPED_REGISTRIES = new ArrayList<>();

    /** Binds item components and builds a registry access with the vanilla dynamic registries. */
    private static void prepareWorldLookup() throws Exception {
        if (dynamicAccess != null) {
            return;
        }
        worldLookup = net.minecraft.data.registries.VanillaRegistries.createWorldLookup();
        for (net.minecraft.core.component.DataComponentInitializers.PendingComponents<?> p
                : BuiltInRegistries.DATA_COMPONENT_INITIALIZERS.build(worldLookup)) {
            p.apply();
        }
        // Real registries: the static ones, and the dynamic ones with entries in sorted identifier
        // order, which is the order (and so the network id) a vanilla server gets from its data pack.
        List<net.minecraft.core.Registry<?>> all = new ArrayList<>();
        for (net.minecraft.core.Registry<?> r : BuiltInRegistries.REGISTRY) {
            all.add(r);
        }
        List<net.minecraft.resources.ResourceKey<? extends net.minecraft.core.Registry<?>>> keys =
            worldLookup.listRegistryKeys().toList();
        for (net.minecraft.resources.ResourceKey key : keys) {
            if (BuiltInRegistries.REGISTRY.containsKey(key.identifier())) {
                continue;
            }
            try {
                net.minecraft.core.HolderLookup.RegistryLookup<Object> lookup = worldLookup.lookupOrThrow(key);
                net.minecraft.core.MappedRegistry<Object> reg = new net.minecraft.core.MappedRegistry<>(key, com.mojang.serialization.Lifecycle.stable());
                List<net.minecraft.core.Holder.Reference<Object>> elements = new ArrayList<>(lookup.listElements().toList());
                elements.sort((x, y) -> x.key().identifier().toString().compareTo(y.key().identifier().toString()));
                for (net.minecraft.core.Holder.Reference<Object> h : elements) {
                    reg.register(h.key(), h.value(), net.minecraft.core.RegistrationInfo.BUILT_IN);
                }
                all.add(reg.freeze());
            } catch (RuntimeException e) {
                SKIPPED_REGISTRIES.add(key.identifier() + ": " + e.getMessage());
            }
        }
        dynamicAccess = new net.minecraft.core.RegistryAccess.ImmutableRegistryAccess(all);
    }

    private static String describe(Object v) {
        if (v instanceof Optional<?> o) {
            return o.isPresent() ? describe(o.get()) : "empty";
        }
        if (v instanceof net.minecraft.core.Holder<?> h) {
            return h.unwrapKey().map(Extract::keyName).orElse("direct:" + h.value());
        }
        if (v instanceof net.minecraft.world.item.ItemStack s) {
            return s.isEmpty() ? "empty" : BuiltInRegistries.ITEM.getKey(s.getItem()) + " x" + s.getCount();
        }
        return String.valueOf(v);
    }

    /** Default values of the synchronised data: data id -> [wire bytes or null, text]. */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private static Map<Integer, String[]> entityDataDefaults(Class<?> cls, List<net.minecraft.network.syncher.EntityDataAccessor<?>> accessors,
                                                             net.minecraft.core.RegistryAccess access, long seed) {
        Map<Integer, String[]> out = new HashMap<>();
        try {
            prepareWorldLookup();
            Class<?> concrete = java.lang.reflect.Modifier.isAbstract(cls.getModifiers())
                ? net.minecraft.server.level.ServerPlayer.class : cls;
            Object u = unsafe();
            java.lang.reflect.Method alloc = u.getClass().getMethod("allocateInstance", Class.class);
            Object entity = alloc.invoke(u, concrete);
            Object level = alloc.invoke(u, net.minecraft.server.level.ServerLevel.class);
            Field ra = net.minecraft.world.level.Level.class.getDeclaredField("registryAccess");
            ra.setAccessible(true);
            ra.set(level, dynamicAccess);
            Class<?> e = net.minecraft.world.entity.Entity.class;
            Field lf = e.getDeclaredField("level");
            lf.setAccessible(true);
            lf.set(entity, level);
            Field rf = e.getDeclaredField("random");
            rf.setAccessible(true);
            rf.set(entity, net.minecraft.util.RandomSource.create(seed));
            net.minecraft.network.syncher.SynchedEntityData.Builder builder =
                new net.minecraft.network.syncher.SynchedEntityData.Builder((net.minecraft.network.syncher.SyncedDataHolder) entity);
            // The Entity constructor defines these before defineSynchedData (checked with javap -c).
            java.lang.reflect.Method maxAir = e.getDeclaredMethod("getMaxAirSupply");
            maxAir.setAccessible(true);
            Object[][] base = {
                {"DATA_SHARED_FLAGS_ID", (byte) 0},
                {"DATA_AIR_SUPPLY_ID", maxAir.invoke(entity)},
                {"DATA_CUSTOM_NAME_VISIBLE", false},
                {"DATA_CUSTOM_NAME", Optional.empty()},
                {"DATA_SILENT", false},
                {"DATA_NO_GRAVITY", false},
                {"DATA_POSE", net.minecraft.world.entity.Pose.STANDING},
                {"DATA_TICKS_FROZEN", 0},
            };
            for (Object[] b : base) {
                Field f = e.getDeclaredField((String) b[0]);
                f.setAccessible(true);
                builder.define((net.minecraft.network.syncher.EntityDataAccessor) f.get(null), b[1]);
            }
            java.lang.reflect.Method define = e.getDeclaredMethod(
                "defineSynchedData", net.minecraft.network.syncher.SynchedEntityData.Builder.class);
            define.setAccessible(true);
            define.invoke(entity, builder);
            net.minecraft.network.syncher.SynchedEntityData data = builder.build();
            for (net.minecraft.network.syncher.EntityDataAccessor a : accessors) {
                Object value = data.get(a);
                String hex = null;
                try {
                    net.minecraft.network.RegistryFriendlyByteBuf buf = new net.minecraft.network.RegistryFriendlyByteBuf(
                        io.netty.buffer.Unpooled.buffer(), dynamicAccess);
                    net.minecraft.network.syncher.SynchedEntityData.DataValue.create(a, value).write(buf);
                    byte[] bytes = new byte[buf.readableBytes()];
                    buf.readBytes(bytes);
                    hex = java.util.HexFormat.of().formatHex(bytes);
                } catch (Throwable t) {
                    hex = null;
                }
                out.put(a.id(), new String[] {hex, describe(value)});
            }
        } catch (Throwable t) {
            Throwable c = t instanceof java.lang.reflect.InvocationTargetException && t.getCause() != null ? t.getCause() : t;
            StackTraceElement[] st = c.getStackTrace();
            out.put(-1, new String[] {null, "error: " + c + (st.length > 0 ? " at " + st[0] : "")});
        }
        return out;
    }    /** A JSON-ready description of a field value, without object hashes, so the output is stable. */
    private static Object describeField(Object v, int depth) {
        if (v == null || v instanceof Number || v instanceof Boolean || v instanceof String) {
            return v;
        }
        if (v instanceof Character c) {
            return c.toString();
        }
        if (v instanceof net.minecraft.resources.Identifier id) {
            return id.toString();
        }
        if (v instanceof Enum<?> e) {
            return e.name().toLowerCase();
        }
        if (v instanceof BlockState s) {
            return Map.of("state", Block.getId(s));
        }
        if (v instanceof Block b) {
            return Map.of("block", BuiltInRegistries.BLOCK.getKey(b).toString());
        }
        if (v instanceof Item i) {
            return Map.of("item", BuiltInRegistries.ITEM.getKey(i).toString());
        }
        if (v instanceof net.minecraft.world.level.material.Fluid f) {
            return Map.of("fluid", BuiltInRegistries.FLUID.getKey(f).toString());
        }
        if (v instanceof net.minecraft.resources.ResourceKey<?> k) {
            return Map.of("key", k.registry() + " / " + k.identifier());
        }
        if (v instanceof net.minecraft.core.Holder<?> h) {
            return h.unwrapKey().map(k -> (Object) Map.of("key", k.registry() + " / " + k.identifier()))
                .orElseGet(() -> depth < 6 ? describeField(h.value(), depth + 1) : Map.of("holder", "direct"));
        }
        if (v instanceof net.minecraft.core.particles.ParticleOptions p) {
            return Map.of("particle", BuiltInRegistries.PARTICLE_TYPE.getKey(p.getType()).toString());
        }
        if (v instanceof Optional<?> o) {
            return o.isPresent() ? describeField(o.get(), depth) : Map.of("optional", "empty");
        }
        if (depth >= 6) {
            return Map.of("class", v.getClass().getSimpleName());
        }
        if (v instanceof java.util.Collection<?> c) {
            if (c.size() > 64) {
                return Map.of("size", c.size());
            }
            List<Object> out = new ArrayList<>();
            for (Object x : c) {
                out.add(describeField(x, depth + 1));
            }
            return out;
        }
        if (v instanceof Map<?, ?> m) {
            return Map.of("map_size", m.size());
        }
        Map<String, Object> out = new java.util.TreeMap<>();
        out.put("class", v.getClass().getSimpleName());
        for (Class<?> c = v.getClass(); c != null && c != Object.class && c != Record.class && c != Enum.class; c = c.getSuperclass()) {
            if (c.getName().startsWith("java.")) {
                break;
            }
            for (Field f : c.getDeclaredFields()) {
                if (java.lang.reflect.Modifier.isStatic(f.getModifiers()) || f.isSynthetic()) {
                    continue;
                }
                try {
                    f.setAccessible(true);
                    Object x = f.get(v);
                    if (x instanceof java.util.function.Function || x instanceof java.util.function.Supplier
                            || x instanceof java.util.function.Predicate || x.getClass().isSynthetic()
                            || x.getClass().getSimpleName().contains("$$Lambda")) {
                        out.put(f.getName(), Map.of("function", true));
                    } else {
                        out.put(f.getName(), describeField(x, depth + 1));
                    }
                } catch (Exception e) {
                    out.put(f.getName(), Map.of("unreadable", true));
                }
            }
        }
        return out;
    }

    /** The declared instance fields of a block class chain below BlockBehaviour, as JSON. */
    private static String blockFields(Block b) {
        Map<String, Object> out = new java.util.TreeMap<>();
        for (Class<?> c = b.getClass(); c != null && c != Block.class
                && c != net.minecraft.world.level.block.state.BlockBehaviour.class; c = c.getSuperclass()) {
            for (Field f : c.getDeclaredFields()) {
                if (java.lang.reflect.Modifier.isStatic(f.getModifiers()) || f.isSynthetic()) {
                    continue;
                }
                try {
                    f.setAccessible(true);
                    Object x = f.get(b);
                    boolean function = x != null && (x.getClass().isSynthetic() || x.getClass().getSimpleName().contains("$$Lambda"));
                    out.put(c.getSimpleName() + "." + f.getName(), function ? Map.of("function", true) : describeField(x, 0));
                } catch (Exception e) {
                    out.put(c.getSimpleName() + "." + f.getName(), Map.of("unreadable", true));
                }
            }
        }
        return new com.google.gson.GsonBuilder().disableHtmlEscaping().serializeNulls().create().toJson(out);
    }    private <T> void bindTags(net.minecraft.core.Registry<T> registry,
                              net.minecraft.resources.ResourceKey<? extends net.minecraft.core.Registry<T>> key, String folder) throws IOException {
        Map<net.minecraft.tags.TagKey<T>, List<net.minecraft.core.Holder<T>>> tags = new HashMap<>();
        for (Map.Entry<String, List<String>> e : tags(data, folder, registry).entrySet()) {
            List<net.minecraft.core.Holder<T>> holders = new ArrayList<>();
            for (String id : e.getValue()) {
                holders.add(registry.get(net.minecraft.resources.Identifier.parse(id)).orElseThrow());
            }
            tags.put(net.minecraft.tags.TagKey.create(key, net.minecraft.resources.Identifier.parse(e.getKey())), holders);
        }
        registry.prepareTagReload(new net.minecraft.tags.TagLoader.LoadResult<>(key, tags)).apply();
    }

    /** Resolves the tags of one registry in the vanilla data pack (nested tags flattened). */
    private static Map<String, List<String>> tags(Path data, String folder, net.minecraft.core.Registry<?> registry) throws IOException {
        Path root = data.resolve("tags/" + folder);
        Map<String, com.google.gson.JsonArray> raw = new java.util.TreeMap<>();
        try (java.util.stream.Stream<Path> files = Files.walk(root)) {
            for (Path p : files.filter(f -> f.toString().endsWith(".json")).sorted().toList()) {
                String rel = root.relativize(p).toString().replace('\\', '/');
                rel = rel.substring(0, rel.length() - 5);
                raw.put("minecraft:" + rel, com.google.gson.JsonParser.parseString(Files.readString(p)).getAsJsonObject().getAsJsonArray("values"));
            }
        }
        Map<String, List<String>> done = new HashMap<>();
        for (String t : raw.keySet()) {
            resolveTag(t, raw, done, registry);
        }
        return done;
    }

    private static List<String> resolveTag(String tag, Map<String, com.google.gson.JsonArray> raw, Map<String, List<String>> done,
                                           net.minecraft.core.Registry<?> registry) {
        List<String> have = done.get(tag);
        if (have != null) {
            return have;
        }
        java.util.LinkedHashSet<String> out = new java.util.LinkedHashSet<>();
        for (com.google.gson.JsonElement e : raw.get(tag)) {
            String id;
            boolean required = true;
            if (e.isJsonPrimitive()) {
                id = e.getAsString();
            } else {
                id = e.getAsJsonObject().get("id").getAsString();
                required = !e.getAsJsonObject().has("required") || e.getAsJsonObject().get("required").getAsBoolean();
            }
            if (id.startsWith("#")) {
                if (raw.containsKey(id.substring(1))) {
                    out.addAll(resolveTag(id.substring(1), raw, done, registry));
                } else if (required) {
                    throw new IllegalStateException("missing tag " + id);
                }
            } else if (registry.containsKey(net.minecraft.resources.Identifier.parse(id))) {
                out.add(id);
            } else if (required) {
                throw new IllegalStateException("missing entry " + id);
            }
        }
        List<String> list = new ArrayList<>(out);
        done.put(tag, list);
        return list;
    }

    /** Recipe book display entries, built by vanilla RecipeManager.unpackRecipeInfo. */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private void recipes(Path path, Path data) throws Exception {
        prepareWorldLookup();
        var ops = net.minecraft.resources.RegistryOps.create(com.mojang.serialization.JsonOps.INSTANCE, dynamicAccess);
        Path root = data.resolve("recipe");
        List<net.minecraft.world.item.crafting.RecipeHolder<?>> holders = new ArrayList<>();
        List<Path> files;
        try (java.util.stream.Stream<Path> s = Files.walk(root)) {
            files = s.filter(f -> f.toString().endsWith(".json")).toList();
        }
        List<String> ids = new ArrayList<>();
        Map<String, Path> byId = new HashMap<>();
        for (Path p : files) {
            String rel = root.relativize(p).toString().replace('\\', '/');
            String id = "minecraft:" + rel.substring(0, rel.length() - 5);
            ids.add(id);
            byId.put(id, p);
        }
        ids.sort(String::compareTo);
        for (String id : ids) {
            com.google.gson.JsonElement json = com.google.gson.JsonParser.parseString(Files.readString(byId.get(id)));
            net.minecraft.world.item.crafting.Recipe<?> recipe =
                net.minecraft.world.item.crafting.Recipe.DIRECT_CODEC.parse(ops, json).getOrThrow();
            net.minecraft.resources.ResourceKey<net.minecraft.world.item.crafting.Recipe<?>> key =
                net.minecraft.resources.ResourceKey.create(net.minecraft.core.registries.Registries.RECIPE,
                    net.minecraft.resources.Identifier.parse(id));
            holders.add(new net.minecraft.world.item.crafting.RecipeHolder(key, recipe));
        }
        java.lang.reflect.Method unpack = net.minecraft.world.item.crafting.RecipeManager.class.getDeclaredMethod(
            "unpackRecipeInfo", Iterable.class, net.minecraft.world.flag.FeatureFlagSet.class);
        unpack.setAccessible(true);
        List<?> infos = (List<?>) unpack.invoke(null, holders, net.minecraft.world.flag.FeatureFlags.DEFAULT_FLAGS);
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (Object o : infos) {
                net.minecraft.world.item.crafting.RecipeManager.ServerDisplayInfo info =
                    (net.minecraft.world.item.crafting.RecipeManager.ServerDisplayInfo) o;
                net.minecraft.network.RegistryFriendlyByteBuf buf = new net.minecraft.network.RegistryFriendlyByteBuf(
                    io.netty.buffer.Unpooled.buffer(), dynamicAccess);
                net.minecraft.world.item.crafting.display.RecipeDisplayEntry.STREAM_CODEC.encode(buf, info.display());
                byte[] bytes = new byte[buf.readableBytes()];
                buf.readBytes(bytes);
                w.beginObject();
                w.name("display").value(info.display().id().index());
                w.name("recipe").value(info.parent().id().identifier().toString());
                w.name("entry").value(java.util.HexFormat.of().formatHex(bytes));
                w.endObject();
            }
            w.endArray();
        }
    }    private static void writeSound(JsonWriter w, String name, Optional<net.minecraft.core.Holder<net.minecraft.sounds.SoundEvent>> sound)
            throws IOException {
        w.name(name);
        if (sound.isEmpty()) {
            w.nullValue();
            return;
        }
        net.minecraft.core.Holder<net.minecraft.sounds.SoundEvent> h = sound.get();
        w.beginObject();
        if (h.unwrapKey().isPresent()) {
            w.name("key").value(h.unwrapKey().get().identifier().toString());
        } else {
            net.minecraft.sounds.SoundEvent e = h.value();
            w.name("direct").value(e.location().toString());
            w.name("range");
            if (e.fixedRange().isPresent()) {
                w.value(e.fixedRange().get());
            } else {
                w.nullValue();
            }
        }
        w.endObject();
    }

    /** The block sound sets as vanilla decodes them (missing sounds are empty, defaults filled in). */
    @SuppressWarnings("unchecked")
    private void soundSets(Path path) throws Exception {
        prepareWorldLookup();
        net.minecraft.core.Registry<net.minecraft.world.level.block.sounds.BlockSoundSet> reg =
            dynamicAccess.lookupOrThrow(net.minecraft.core.registries.Registries.BLOCK_SOUND_SET);
        try (JsonWriter w = new JsonWriter(new FileWriter(path.toFile()))) {
            w.beginArray();
            for (int id = 0; id < reg.size(); id++) {
                net.minecraft.world.level.block.sounds.BlockSoundSet s = reg.byId(id);
                w.beginObject();
                w.name("name").value(reg.getKey(s).toString());
                w.name("volume").value(s.volume());
                w.name("pitch").value(s.pitch());
                writeSound(w, "break", s.breakSound());
                writeSound(w, "step", s.stepSound());
                writeSound(w, "place", s.placeSound());
                writeSound(w, "hit", s.hitSound());
                writeSound(w, "fall", s.fallSound());
                w.endObject();
            }
            w.endArray();
        }
    }}
