# Mock session service

`mocksession.py` is a mock of the Minecraft services (discovery, session, player, profiles) for the isolated lab. With it, the vanilla 26.4.1 server and the vanilla 26.4.1 client accept online-mode logins (`online-mode=true`, `enforce-secure-profile=true`) without the Internet. Python standard library only.

## How vanilla finds the services

The server and the client use authlib 13.0.85. Authlib reads one discovery document and takes all service URLs from it:

1. If the system property `minecraft.api.env` is `prod` or `staging`, authlib uses the Mojang discovery URL.
2. If not, and the system property `minecraft.api.discovery.host` is set, authlib uses its value as the full URL of the discovery document.
3. If not, authlib uses `https://discovery.minecraftservices.com/minecraft/client`.

The old properties (`minecraft.api.session.host`, `minecraft.api.services.host` and others) have no effect in authlib 13.

Authlib gets the discovery document once at start (and again after 24 hours; after a failure, after 1 minute and more). Start the mock before the server or the client.

| Program | Setting |
|---|---|
| Vanilla server (itzg image) | `JVM_OPTS=-Dminecraft.api.discovery.host=http://mocksession:8080/minecraft/client`. In `JVM_DD_OPTS`, the image changes the first `:` to `=`, so write `minecraft.api.discovery.host:http://mocksession:8080/minecraft/client`. |
| Vanilla server (java) | `java -Dminecraft.api.discovery.host=http://HOST:PORT/minecraft/client -jar server.jar` |
| Vanilla client | JVM argument `-Dminecraft.api.discovery.host=http://HOST:PORT/minecraft/client`, and the game arguments `--username NAME --uuid <offline UUID of NAME> --accessToken NAME`. Do not use `--offlineDeveloperMode`: it turns off the services. |

The server log shows `Environment: Environment[discoveryUrl=http://mocksession:8080/minecraft/client, name=properties]` when the property is in use.

## Identities

- The access token is the player name (1 to 16 characters `A-Z a-z 0-9 _`).
- The UUID of a name is the offline UUID: UUID v3 of `"OfflinePlayer:" + name`. Online and offline runs give the same UUIDs.
- The session join accepts a token only with the UUID of that name.
- Profile lookups by name are not case-sensitive. The mock gives the name with the case that it knows: from `MOCKSESSION_PLAYERS`, `POST /mock/players`, an access token or a `hasJoined`. For an unknown name, it gives the name as it was asked (vanilla asks in lower case). **Register a name before `whitelist add` or `op` for a player who did not join yet**, because the server keeps the answer in `usercache.json`.

## Keys

- The services key is RSA 4096 (as Mojang). The mock makes it at the first start and keeps it in `--state-dir` (`~/.cache/coagulate/mocksession/services-key.json` in the lab). It is never in Git.
- `GET /publickeys` gives this key as `profilePropertyKeys` and `playerCertificateKeys`. The server and the client verify the textures property and the player certificates with it (SHA1withRSA).
- `POST /player/certificates` makes an RSA 2048 key pair for the player (kept in memory). `publicKeySignatureV2` is SHA1withRSA over the UUID (16 bytes), `expiresAt` in milliseconds (8 bytes, big-endian) and the public key (X.509 DER). The key expires after 48 hours.
- The textures property has a fixed timestamp, so with the same key it is the same in each run and on each server. The skin URL is `<base>/textures/<id>`. The mock gives a 64x64 PNG in one colour from the name.

## Endpoints

The URLs in the discovery document use the `Host` header of the discovery request, or `--public-url`.

| Discovery key | Method and path | Answer |
|---|---|---|
| (discovery) | `GET /minecraft/client` | Discovery document |
| `authentication/getPublicKeys` | `GET /publickeys` | Services key |
| `session/join` | `POST /session/minecraft/join` | 204, or 403 for a bad token |
| `session/verify` | `GET /session/minecraft/hasJoined?username=&serverId=` | 200 profile with signed textures, or 204 |
| `session/getProfileById` | `GET /session/minecraft/profile/{id}?unsigned=` | 200 profile (signed if `unsigned=false`), or 204 for an unknown UUID |
| `player/getCertificates` | `POST /player/certificates` | Player key pair |
| `player/getAttributes` | `GET /player/attributes` | Multiplayer and chat on, telemetry off |
| `player/getBlocklist` | `GET /privacy/blocklist` | Empty list |
| `player/sendReport`, `updatePresence`, `telemetry/sendEvents` | `POST` | 204 |
| `player/getFriends` | `GET /player/friends` | 404 (friends are off in the attributes) |
| `profiles/getManyByName` | `POST /profiles/minecraft` | Names and offline UUIDs |
| `profiles/getByName` | `GET /users/profiles/minecraft/{name}` | Name and offline UUID |
| `profiles/getTexture` | `GET /textures/{id}` | Skin PNG |
| `signaling/getConfiguration` | `GET /signaling/configuration` | 503 (the client tries again later) |
| (mock only) | `POST /mock/players` with `["Name", ...]` | 204: names with their case |
| (mock only) | `GET /mock/health` | 200 |

## Lab

```sh
export HOST_UID=$(id -u) HOST_GID=$(id -g)
python3 -m harness.config.render default         # vanilla default server.properties (online mode)
docker compose -p coagulate-auth -f harness/compose.yaml --profile auth up -d --wait mocksession java-ref-online proxy-java-ref-online
docker compose -p coagulate-auth -f harness/compose.yaml --profile auth run --rm -T client-online --host proxy-java-ref-online
docker compose -p coagulate-auth -f harness/compose.yaml --profile auth down -v
```

Vanilla's default `server.properties` has `white-list=true`: add each player with RCON (`whitelist add NAME`) after you register the name.

## Tests

```sh
python3 -m unittest discover -s harness/mocksession
```

`AuthCheck.java` runs the authlib and vanilla classes that the client and the server use (profile key validation, textures signature state, join and hasJoined, name lookup) against the mock. Its test skips when Java or `~/.cache/coagulate/datagen/26.4.1` is absent.
