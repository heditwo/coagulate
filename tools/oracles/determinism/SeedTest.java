import java.util.List;
import java.util.concurrent.atomic.AtomicLong;
import net.minecraft.util.RandomSource;
import net.minecraft.world.entity.monster.warden.AngerManagement;
import net.minecraft.world.level.levelgen.RandomSupport;

class SeedTest {
    public static void main(String[] args) throws Exception {
        for (String name : List.of("net.minecraft.server.commands.SpreadPlayersCommand",
                "net.minecraft.server.level.PlayerSpawnFinder", "net.minecraft.world.level.Level")) {
            Class.forName(name, false, SeedTest.class.getClassLoader()).getDeclaredMethods();
        }
        if (RandomSupport.generateUniqueSeed() != 0x2fd89ddcd351e3dcL
                || RandomSource.create().nextLong() != RandomSource.create(0xd72bcc3aedda868cL).nextLong()
                || RandomSource.createThreadSafe().nextLong() != RandomSource.create(0x7e5bfab66f0d7cfcL).nextLong()) {
            throw new AssertionError("Main sequence");
        }
        var counter = (AtomicLong) RandomSupport.class.getField("coagulateGameplaySeeds").get(null);
        RandomSource.createThreadLocalInstance();
        RandomSource.createThreadLocalInstance(123);
        if (counter.get() != 0) throw new AssertionError("Shared factory changed");
        new AngerManagement(entity -> false, List.of());
        if (counter.get() != 0x9e3779b97f4a7c15L) throw new AssertionError("Gameplay sequence");
        System.out.println("Seed tests passed");
    }
}
