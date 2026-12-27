import com.mojang.authlib.minecraft.MinecraftProfileTextures;
import com.mojang.authlib.minecraft.UserApiService;
import com.mojang.authlib.services.MinecraftServicesDiscoveryService;
import com.mojang.authlib.services.ServicesKeyType;
import java.net.Proxy;
import java.nio.charset.StandardCharsets;
import java.security.Signature;
import java.time.Instant;
import java.util.UUID;
import net.minecraft.util.SignatureValidator;
import net.minecraft.util.crypto.SigningCryptoUtils;
import net.minecraft.world.entity.player.ProfilePublicKey;

public class AuthCheck {
    public static void main(String[] args) throws Exception {
        System.setProperty("minecraft.api.discovery.host", args[0]);
        String name = args[1];
        UUID id = UUID.nameUUIDFromBytes(("OfflinePlayer:" + name).getBytes(StandardCharsets.UTF_8));
        var discovery = MinecraftServicesDiscoveryService.create(Proxy.NO_PROXY, "26.4.1");
        var api = discovery.createUserApiService(name);
        var props = api.fetchProperties();
        System.out.println("flags " + props.flags() + " servers_allowed=" + props.flag(UserApiService.UserFlag.SERVERS_ALLOWED));
        System.out.println("blocked(zero) " + api.isBlockedPlayer(UUID.randomUUID()));
        var kp = api.getKeyPair();
        var priv = SigningCryptoUtils.stringToPemRsaPrivateKey(kp.keyPair().privateKey());
        var pub = SigningCryptoUtils.stringToRsaPublicKey(kp.keyPair().publicKey());
        Instant.parse(kp.refreshedAfter());
        var data = new ProfilePublicKey.Data(Instant.parse(kp.expiresAt()), pub, kp.publicKeySignature().array());
        var validator = SignatureValidator.from(discovery.getServicesKeySet(), ServicesKeyType.PROFILE_KEY);
        ProfilePublicKey.createValidated(validator, id, data);
        System.out.println("profile key valid, expires " + data.expiresAt());
        Signature s = Signature.getInstance("SHA256withRSA");
        s.initSign(priv);
        s.update("chat".getBytes());
        byte[] sig = s.sign();
        System.out.println("chat signature " + sig.length + " bytes, verifies " + new ProfilePublicKey(data).createSignatureValidator().validate("chat".getBytes(), sig));
        try {
            ProfilePublicKey.createValidated(validator, UUID.randomUUID(), data);
            System.out.println("FAIL: key accepted for another player");
        } catch (ProfilePublicKey.ValidationException e) {
            System.out.println("key for another player rejected");
        }
        var session = discovery.createMinecraftSessionService();
        session.joinServer(id, name, "0TE8IQADBPBPAVDLKLA1GAB3RV2I4SMO70PVR0KT");
        var joined = session.hasJoinedServer(name, "0TE8IQADBPBPAVDLKLA1GAB3RV2I4SMO70PVR0KT", null);
        System.out.println("hasJoined " + (joined == null ? null : joined.profile()));
        System.out.println("hasJoined wrong id " + session.hasJoinedServer(name, "WRONG", null));
        MinecraftProfileTextures textures = session.unpackTextures(session.getPackedTextures(joined.profile()));
        System.out.println("hasJoined textures " + textures.signatureState() + " skin " + textures.skin());
        var fetched = session.fetchProfile(id, true);
        MinecraftProfileTextures t2 = session.unpackTextures(session.getPackedTextures(fetched.profile()));
        System.out.println("fetchProfile secure textures " + t2.signatureState() + " " + session.getSecurePropertyValue(session.getPackedTextures(fetched.profile())).length());
        System.out.println("findProfileByName " + discovery.createProfileRepository().findProfileByName(name.toLowerCase()));
    }
}
