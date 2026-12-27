# 07 — Server JAR Acquisition, Mappings, Decompilation, and Legal Constraints

**Prepared:** 2026-12-26
**Scope:** Research only. This report is not legal advice. All live endpoints and files were checked on 2026-12-26 unless noted.

## Summary

- Mojang publishes all Java Edition versions through `https://piston-meta.mojang.com/mc/game/version_manifest_v2.json`. Each entry gives a version JSON URL and its SHA-1. The version JSON gives the server JAR URL, size, and SHA-1. The server JAR URL is content-addressed by SHA-1 under `piston-data.mojang.com`.
- Checked on 2026-12-26: latest release is **26.4.1**. The manifest has 936 versions. The version JSON SHA-1 and the 64,187,408-byte `server.jar` SHA-1 both matched the published values.
- The 26.4.1 server JAR is a **bundler JAR**. The real server is nested at `META-INF/versions/26.4.1/server-26.4.1.jar`. `META-INF/versions.list` gives a SHA-256 hash for the inner JAR. That hash also matched.
- **Obfuscation is gone from 26.1 onward.** The 26.4.1 inner JAR has 19,142 entries, including 8,255 readable `net/minecraft/*` classes and 10,852 `data/*` entries. It has no obfuscated names. It also has `META-INF/LICENSE`, which links to the Minecraft EULA and the Microsoft Services Agreement.
- **Unobfuscated is not open source.** Mojang states that the EULA and Usage Guidelines did not change. The code stays proprietary. The jar LICENSE tells users that the archive contents are subject to the EULA.
- **Official mappings are removed for 26.1+.** Versions 1.14.4 through 1.21.11 ship `server_mappings` and `client_mappings` (ProGuard format) in the version JSON. Version 26.1-snapshot-1 (2025-12-16) is the first entry with no mappings. Version 26.1 (2026-03-24) is the first release with no mappings. The mapping file header limits use to development and forbids redistribution of the complete unmodified mappings.
- **Vineflower** (Apache-2.0, v1.12.0, 2026-04-29) is the main modern Java decompiler. CFR (MIT) and Fernflower are alternatives. Decompiler output is a derivative work of the JAR. Do not commit it, paste it, or use it as a source of code.
- **The current EULA does not mention reverse engineering or decompilation.** It does forbid distribution of the game or of modified game versions, and it defines a "Mod" as original work without a substantial part of Mojang's copyrightable code or content. The Usage Guidelines require servers to admit only users with a paid copy of Minecraft, and they require a clear "not official" disclaimer for fan projects.
- **Enforcement is active in 2026.** The GitHub DMCA repository lists 20 Mojang notices in October 2026. One notice (2026-10-14) targets a repository that called itself a "clean-room" C++ implementation, and alleges more than 2,000 copied game files and verbatim code and strings. These are sworn allegations, not court rulings. They show that a "clean-room" label does not protect a project that ships copied assets or code.
- **Main recommendation:** Coagulate should download and verify the jar at build/run time from official Mojang endpoints into a cache outside git. It must never commit jars, mappings, decompiled code, vanilla assets, or vanilla data files. Keep a written clean-room policy with provenance rules, use its own identifiers and original content, and add the required disclaimer to all public material.

## Key findings

### 1. Reproducible server JAR acquisition (verified)

**Primary endpoint:** `https://piston-meta.mojang.com/mc/game/version_manifest_v2.json` (200 OK, 283,077 bytes on 2026-12-26).

```json
{
  "latest": { "release": "26.4.1", "snapshot": "26.4.1" },
  "versions": [
    {
      "id": "26.4.1",
      "type": "release",
      "url": "https://piston-meta.mojang.com/v1/packages/2e78ccd27d8b41f8450ba452a9d47689ee544578/26.4.1.json",
      "time": "2026-12-17T14:42:22+00:00",
      "releaseTime": "2026-12-17T14:36:40+00:00",
      "sha1": "2e78ccd27d8b41f8450ba452a9d47689ee544578",
      "complianceLevel": 1
    }
  ]
}
```

**Version JSON (26.4.1) downloads block:**

```json
"downloads": {
  "client": {
    "sha1": "c51ee711a01fe08367403248f57ab6be85b372ac",
    "size": 42629497,
    "url": "https://piston-data.mojang.com/v1/objects/c51ee711a01fe08367403248f57ab6be85b372ac/client.jar"
  },
  "server": {
    "sha1": "20079a472e74225dc17f924ae69eb7710b372f58",
    "size": 64187408,
    "url": "https://piston-data.mojang.com/v1/objects/20079a472e74225dc17f924ae69eb7710b372f58/server.jar"
  }
}
```

The 26.4.1 version JSON also gives: `javaVersion: { "component": "java-runtime-epsilon", "majorVersion": 25 }`, `assetIndex`, `libraries`, `arguments`, `mainClass`, `complianceLevel`, and `releaseTime`. It has no `server_mappings` or `client_mappings`.

**Checks that passed:**

| Item | Expected | Measured |
|---|---|---|
| Version JSON size and SHA-1 | `2e78cc...4578`, 47,944 bytes | Match |
| `server.jar` size | 64,187,408 bytes | Match |
| `server.jar` SHA-1 | `20079a47...2f58` | Match |
| Inner server JAR SHA-256 (from `META-INF/versions.list`) | `806f5838...a5f` | Match |
| Inner server JAR size | 27,255,092 bytes | Match |

**The JAR is a bundler.** Outer JAR: 172 entries. `META-INF/MANIFEST.MF` gives `Main-Class: net.minecraft.bundler.Main` and `Bundler-Format: 1.0`. `META-INF/versions.list` is tab-separated: SHA-256, version ID, relative path. `META-INF/libraries.list` lists bundled libraries. The real server JAR is at `META-INF/versions/26.4.1/server-26.4.1.jar`. The server main class is `net.minecraft.server.Main`.

**Evidence that the 26.4.1 server is unobfuscated:** inner JAR entries include `net/minecraft/server/MinecraftServer.class`, `net/minecraft/server/Bootstrap.class`, `net/minecraft/world/...`, and readable fields. There are no single-letter obfuscated class packages. The inner JAR also contains `META-INF/LICENSE` (text below) and no top-level `LICENSE` file.

```text
Use of the contents of this archive is subject to the Minecraft End-User License Agreement (EULA) and the Microsoft Services Agreement.

Minecraft EULA: https://aka.ms/MinecraftEULA
Microsoft Services Agreement: https://www.microsoft.com/msa
```

**Version manifest facts:**

- `version_manifest_v2.json` entries have `id, type, url, time, releaseTime, sha1, complianceLevel`.
- The older `launchermeta.mojang.com/mc/game/version_manifest.json` (v1) still returns 200. Its entries omit `sha1` and `complianceLevel`. Use v2 and pin it.
- `launchermeta.mojang.com/mc/game/version_manifest_v2.json` also returns 200 with the same content. Prefer `piston-meta.mojang.com` as the primary host.
- All 936 entries, including old alpha versions such as `rd-132211` and 1.12.2, point at `piston-meta.mojang.com` and `piston-data.mojang.com`.
- Mappings first appear in the version JSON at **1.14.4**. Version 1.14.3 has only `client` and `server`.

```mermaid
flowchart TD
  A["Pin version id and expected hashes in repo"] --> B["GET version_manifest_v2.json"]
  B --> C["Find exact entry by id, not by latest"]
  C --> D["GET version JSON"]
  D --> E{"SHA-1 matches manifest entry?"}
  E -- "No" --> X["Stop. Report error. Do not use file."]
  E -- "Yes" --> F["Read downloads.server: url, size, sha1"]
  F --> G["GET server.jar from piston-data"]
  G --> H{"Size and SHA-1 match?"}
  H -- "No" --> X
  H -- "Yes" --> I["Open outer bundler JAR"]
  I --> J["Read META-INF/versions.list"]
  J --> K["Extract nested inner server JAR to local cache"]
  K --> L{"Inner SHA-256 matches versions.list?"}
  L -- "No" --> X
  L -- "Yes" --> M["Use inner JAR locally only. Never commit it."]
```

**Pinning data for a reproducible build (26.4.1):**

- Version ID: `26.4.1`
- Version JSON SHA-1: `2e78ccd27d8b41f8450ba452a9d47689ee544578`
- Server JAR SHA-1: `20079a472e74225dc17f924ae69eb7710b372f58`
- Server JAR size: `64187408`
- Inner server JAR SHA-256: `806f583879ef42ce53b9f2bc27d4af5334168e1d1a6ce39112cfa5c9421aca5f`
- Required Java major version: `25`

The manifest uses SHA-1 only. SHA-1 is weak against collisions, but it is the official integrity value. Protect against manifest changes by pinning both SHA-1 values in the repository. Optionally store the computed SHA-256 values too.

### 2. Obfuscation and mappings timeline

| Period | Versions | Obfuscated runtime names? | Official mappings in version JSON? | Notes |
|---|---|---|---|---|
| Before 1.14.4 | Up to 1.14.3 | Yes | No | Community mappings only (e.g. MCP, later Yarn). |
| 1.14.4 to 1.21.11 | 1.14.4 (2019) to 1.21.11 (2025-12-09) | Yes | Yes: `client_mappings`, `server_mappings` | ProGuard map files on `piston-data`. |
| Transition | 1.21.11 (2025-12-09) | Yes | Yes | Mojang also offered experimental unobfuscated builds via a Launcher version zip and an unobfuscated server JAR link. |
| 26.1 snapshot 1 onward | 26.1-snapshot-1 (2025-12-16) and later | No | No | First version without mappings. |
| 26.1 release onward | 26.1 (2026-03-24) to 26.4.1 (2026-12-17) | No | No | Current release line. Java 25. |

**Mojang announcement ("Removing obfuscation in Java Edition", published 2025-10-29):**

- "Starting with the first snapshot following the complete Mounts of Mayhem launch, we will no longer obfuscate Minecraft: Java Edition."
- The new builds include official names "now with variable names and other names".
- "No changes to EULA" and "these changes don't affect our Minecraft End User License Agreement and Minecraft Usage Guidelines".
- "No more obfuscation maps in version .jsons – as they're no longer needed"
- "The client and server .jar files won't be obfuscated"
- "Each .jar now includes a new LICENSE file" (found at `META-INF/LICENSE` in the 26.4.1 inner JAR).

**Fabric's response (2025-10-31):** names in the code now match the official Mojang names. Method parameter and local variable names are now visible. Fabric retired Yarn for new versions and moved to official names. Yarn mappings are licensed CC0-1.0 (verified from the repository LICENSE).

**Mapping file terms (1.21.11 `server_mappings`, verified header):**

```text
# (c) 2020 Microsoft Corporation. These mappings are provided "as-is" and you bear the risk of using them. You may copy and use the mappings for development purposes, but you may not redistribute the mappings complete and unmodified. Microsoft makes no warranties, express or implied, with respect to the mappings provided here. Use and modification of this document or the source code (in any form) of Minecraft: Java Edition is governed by the Minecraft End User License Agreement available at https://account.mojang.com/documents/minecraft_eula.
```

Practical rule: use mapping files locally for research on versions 1.14.4 to 1.21.11 only. Do not commit them to the Coagulate repository. For 26.1+, the mappings are unnecessary.

### 3. Decompilers

| Tool | License | Notes |
|---|---|---|
| Vineflower v1.12.0 | Apache-2.0 | Fork of Fernflower. Aims for accurate and readable Java. Supports modern Java (J21+), multithreading, auto reformat. Runs on Java 17+ JVM. CLI: `java -jar vineflower.jar [args] input output`. Published to Maven Central. Latest release 2026-04-29. |
| CFR | MIT | Older, widely used Java decompiler. |
| Fernflower | Apache-2.0 (part of IntelliJ) | Original project that Vineflower forks. |
| IntelliJ decompiler / Fernflower plugin | Part of IntelliJ | Practical for browsing one class at a time. |

Use decompilers only on a local copy of the JAR in a workspace outside git. Decompiled output is a derivative work of the copyrighted bytecode. It can inform a written specification, but it must not become source code. Vineflower's docs show a `--banner` option; projects often insert a banner into output to mark it as reference-only. That banner does not change copyright status.

### 4. EULA and Usage Guidelines (current text, accessed 2026-12-26)

The EULA and the Minecraft Usage Guidelines are undated pages. Mojang's article "Minecraft EULA and Commercial Usage Guidelines Updates" (published 2023-08-02) describes the last major rewrite. The Usage Guidelines say that changes apply the next time the user uses the game, and that Mojang can withdraw permissions at any time.

| Document | Clause (paraphrase) | Meaning for Coagulate |
|---|---|---|
| EULA | You may install the Java server and host online play. | Running a server is allowed for a licensed user. |
| EULA | "You must not distribute anything we've made"; this includes copies, modified versions, and parts. | Do not redistribute `server.jar`, `client.jar`, extracted data, or modified Mojang JARs. |
| EULA | "Mods" are original work that "doesn't contain a substantial part of our copyrightable code or content". "Modded Versions" cannot be distributed. | Coagulate must be an independent work. Do not call it a "modded version" of Minecraft. |
| EULA | Mods from scratch belong to the author, but authors must not sell them or make money from them. | Do not sell Coagulate or copied content. |
| EULA | "You may develop tools, plug-ins and services as long as they do not seem official or approved by us, such as by using our logos." | Tools are allowed if clearly independent. |
| EULA | "All game downloads and updates [must] come from a source that we authorize." | Always download the JAR from Mojang endpoints. Never ship or mirror it. |
| EULA | No clause mentions reverse engineering or decompilation. | The EULA grants no decompilation right. Rely on case law and counsel, not the EULA. |
| Usage Guidelines | Do not imply official status or endorsement. Use the disclaimer: "NOT AN OFFICIAL MINECRAFT [PRODUCT/SERVICE/EVENT/etc.]. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT". | Put the disclaimer on README, website, release pages, and listings. |
| Usage Guidelines | "Minecraft" may not be the primary or dominant name. "Minecraft" may appear as a secondary descriptor. | Keep "Coagulate" as the main name. Avoid a Minecraft-like logo or typeface. |
| Usage Guidelines | Server access "must only be granted to users who have a genuine paid-for version of Minecraft." | Do not market or operate Coagulate as a free way to play without a paid account. Default to online-mode authentication. |
| Usage Guidelines | Server monetization has limits (same price for all, no competitive advantage, no cape cosmetics, etc.). | Relevant only if Coagulate itself hosts or sells services. |
| Usage Guidelines | "Do not redistribute our games or any alterations of our games or game files." | No vanilla textures, sounds, language files, NBT structures, recipes, loot tables, or worldgen JSON in git or releases. |
| Usage Guidelines | All rights in Mojang's name, brand, assets, and derivatives stay with Mojang and Microsoft. Permissions can be revoked. | Do not build a brand on Mojang assets. |

### 5. What a clean-room reimplementation may and may not copy

This table is a practical risk view, not a legal opinion.

| Item | Safe default for Coagulate | Risk / notes |
|---|---|---|
| Java bytecode, decompiled Java source, JAR files | Never copy, commit, vendor, or ship. Read only in a separate reference workspace. | Copyright. DMCA exposure. Pastes can contaminate the whole project. |
| Official mappings files | Do not commit or redistribute. Use locally for older versions. | Header forbids redistribution of complete unmodified mappings. |
| Class, method, and package names from the jar | Write new Coagulate package and type names. Do not mirror `net.minecraft.*`. | Names and structure can be expressive. `Google v. Oracle` is narrow and did not decide copyrightability. |
| Protocol constants and registry identifiers needed to talk to a client (`minecraft:stone`, packet IDs, etc.) | Use the minimum required for interoperability. Document each one as a compatibility fact. | Functional identifiers. Risk is low but not zero. Keep the list small and justified. |
| Game rules and mechanics (e.g. how a block breaks, damage formula) | Implement from observed behavior and independent specs. | Abstract rules are weak copyright subject matter, but `Tetris v. Xio` shows that copied expression (look and feel) can infringe. Write your own code and data. |
| Vanilla data files (`data/minecraft/*`: recipes, loot tables, advancements, worldgen, structures/NBT) | Do not commit. Prefer original data, or load from the user's own official files at runtime with consent. | Copyrighted Mojang content. A 2026 issue on Pumpkin flagged direct copies of NBT and loot tables as a risk. |
| Textures, sounds, language files, models, fonts, title assets | Do not copy. Use original or user-supplied resources. | High risk. The 2026 Mojang DMCA notices cite byte-identical assets. |
| Wiki/community docs text (protocol docs, wiki pages) | Write your own notes. Check the source license before copying text. | License may require attribution or share-alike. Text can also be based on decompiled code. |
| Your own tests, specs, and behavior notes | Keep. Record how each fact was obtained. | Good provenance is the best defense. |

```mermaid
flowchart LR
  S["Artifact you want to add"] --> Q1{"Is it Mojang code, jar, mapping, asset, or data file?"}
  Q1 -- "Yes" --> NO["Do not copy or commit. Use only locally or load from user at runtime."]
  Q1 -- "No" --> Q2{"Is it a functional identifier or fact needed for interoperability?"}
  Q2 -- "Yes" --> DOC["Document independently. Use the smallest constant needed."]
  Q2 -- "No" --> OWN["Write original Coagulate code and content"]
```

### 6. Enforcement and legal precedents

| Source | What it says / holds | Relevance |
|---|---|---|
| `Sega v. Accolade` (9th Cir. 1992) | Intermediate copying and disassembly for interoperability was fair use. Functional elements received thin protection. | Supports reverse engineering for compatibility in the US Ninth Circuit. It does not permit copying expression. |
| `Sony v. Connectix` (9th Cir. 2000) | Copying a BIOS during emulator development was fair use. | Same line of cases. |
| `Google v. Oracle` (US Supreme Court 2021) | Assuming API declarations are copyrightable, Google's reimplementation of Java API declarations was fair use (6-2). The Court did not decide copyrightability. | Helpful for reimplementing interfaces, but narrow. Commercial use, copied code, or copied assets weaken the defense. |
| `Blizzard v. bnetd` (8th Cir. 2005) | A third-party game server violated the DMCA anti-circumvention rules and the EULA's reverse-engineering ban. EFF criticism notes the conflict with Sega/Connectix. | Real risk for server emulation in the US Eighth Circuit. Also shows EULA terms can matter. |
| `Tetris Holding v. Xio` (D.N.J. 2012) | A clone copied protected visual expression and lost on fair use. | Game mechanics alone are not the issue. Copying a distinctive look and feel is risky. |
| CraftBukkit DMCA (2014-09-05) | A contributor filed a DMCA notice because CraftBukkit included decompiled Mojang server code under GPL. Mojang's COO stated that Mojang never authorized its server software to be placed under an open source license. Repositories were disabled. | Direct precedent in this community. Decompiled server code plus a permissive or GPL license creates contamination. |
| GitHub DMCA 2026-10-14 (`2026-10-14-minecraft-5.md`) | Mojang alleges that a repository described as a "heavily modified, clean-room C++ implementation" contains over 2,000 core game files, byte-identical assets, and verbatim code and strings. It lists 26 forks. | Sworn allegation, not a court ruling. It shows that a "clean-room" claim does not stop a takedown if copies exist. |
| GitHub `github/dmca` October 2026 folder | 20 Mojang notices in one month, including Eaglercraft-related repositories and forks. | Active enforcement. Forks can be taken down too. |
| Pumpkin issue #2472 (2026-07-23) | Reported direct copies of Mojang NBT, loot tables, and other files in the repository. Proposed: remove them, purge git history, fetch assets from the user's own `client.jar` at first start after EULA consent. | Good model for asset handling. The issue is closed; do not assume every item was fixed without checking. |
| Glowstone legal FAQ | Says users of the server still must follow the Minecraft EULA. Cites `Blizzard v. bnetd`. | Community practice: an independent server does not escape the EULA for its operators and players. |
| Cuberite forum (2014) | Developer says the code was written from scratch with no Mojang code. "I am not a lawyer." | Common clean-room position. |
| Clean-room design (Wikipedia) | Two groups: one studies the original and writes a specification; another builds from the specification without contact with the original. | The standard process that supports independent creation. |

## Resources

**Acquisition and metadata**
- https://piston-meta.mojang.com/mc/game/version_manifest_v2.json — Official version manifest (latest release 26.4.1; 936 entries; SHA-1 per version JSON).
- https://piston-meta.mojang.com/v1/packages/2e78ccd27d8b41f8450ba452a9d47689ee544578/26.4.1.json — Example version JSON for 26.4.1 (server URL, size, SHA-1, Java 25).
- https://piston-data.mojang.com/v1/objects/20079a472e74225dc17f924ae69eb7710b372f58/server.jar — Example content-addressed server bundler JAR for 26.4.1.
- https://launchermeta.mojang.com/mc/game/version_manifest.json — Legacy v1 manifest (no SHA-1). Do not use.
- https://wikivg.booky.dev/Game_Files — Community notes on version manifest, libraries, and assets (wiki.vg mirror).
- https://github.com/NixOS/nixpkgs/blob/master/pkgs/by-name/mi/minecraft-server/versions.json — Example pinned version list with SHA-1, URL, and Java version.

**Obfuscation, mappings, decompilation**
- https://www.minecraft.net/en-us/article/removing-obfuscation-in-java-edition — Mojang announcement, 2025-10-29 (unobfuscated jars, no mappings in JSON, no EULA change).
- https://www.minecraft.net/en-us/article/minecraft-java-edition-1-21-11 — 1.21.11 release notes with experimental unobfuscated build links.
- https://piston-data.mojang.com/v1/objects/c5440743411a6fd7490fa18a4b6c5d8edf36d88b/server.txt — 1.21.11 official server mappings, with license header (example of a mapping file).
- https://fabricmc.net/2025/10/31/obfuscation.html — Fabric overview of the change (Mojang names, parameter names, Yarn retirement).
- https://fabricmc.net/2025/12/05/12111.html — Fabric 1.21.11 update.
- https://raw.githubusercontent.com/FabricMC/yarn/master/LICENSE — Yarn mapping license (CC0-1.0).
- https://vineflower.org/ — Vineflower decompiler home (v1.12.0, Java 17+ JVM).
- https://vineflower.org/usage — Vineflower command-line usage.
- https://github.com/Vineflower/vineflower — Vineflower repository (Apache-2.0).
- https://github.com/Vineflower/vineflower/releases — Vineflower releases (latest 1.12.0, 2026-04-29).
- https://github.com/leibnitz27/cfr — CFR Java decompiler (MIT).

**EULA and policy**
- https://www.minecraft.net/en-us/eula — Current Minecraft EULA.
- https://www.minecraft.net/en-us/usage-guidelines — Current Minecraft Usage Guidelines (branding, servers, mods, disclaimer).
- https://www.minecraft.net/en-us/article/minecraft-eula-and-commercial-usage-guidelines-updates — Mojang article on the 2023-08-02 EULA and guidelines rewrite.
- https://help.minecraft.net/hc/en-us/articles/4408934440589 — Minecraft Help: Content Creation and Broadcasting Terms of Use.

**Legal background and community practice**
- https://en.wikipedia.org/wiki/Clean-room_design — Clean-room design process.
- https://en.wikipedia.org/wiki/Sega_v._Accolade — Sega v. Accolade (9th Cir. 1992).
- https://en.wikipedia.org/wiki/Sony_Computer_Entertainment,_Inc._v._Connectix_Corp. — Sony v. Connectix (9th Cir. 2000).
- https://en.wikipedia.org/wiki/Google_LLC_v._Oracle_America,_Inc. — Google v. Oracle (2021).
- https://www.eff.org/cases/blizzard-v-bnetd — EFF case page for Blizzard v. bnetd (8th Cir. 2005).
- https://www.courtlistener.com/opinion/8715588/tetris-holding-llc-v-xio-interactive-inc/ — Tetris Holding v. Xio Interactive (D.N.J. 2012).
- https://www.spigotmc.org/wiki/unofficial-explanation-about-the-dmca/ — Community summary of the 2014 CraftBukkit DMCA.
- https://github.com/github/dmca/blob/master/2014/2014-09-05-CraftBukkit.md — 2014 CraftBukkit DMCA notice.
- https://web.archive.org/web/2015/http://bukkit.org/threads/mojang-and-the-bukkit-project.309715/ — Mojang COO statement on Bukkit and Mojang server code (2014-09-05).
- https://github.com/github/dmca/blob/master/2026/10/2026-10-14-minecraft-5.md — 2026 Mojang DMCA notice against a claimed clean-room implementation.
- https://github.com/github/dmca/tree/master/2026/10 — October 2026 DMCA notices (20 Mojang notices).
- https://github.com/Pumpkin-MC/Pumpkin/issues/2472 — Pumpkin issue on bundled Mojang assets and runtime asset fetching.
- https://docs.glowstone.net/en/stable/FAQ/legal.html — Glowstone legal FAQ.
- https://forum.cuberite.org/thread-1584.html — Cuberite forum answer on legality (written from scratch).
- https://softwareengineering.stackexchange.com/questions/255339/is-a-complete-rewrite-against-the-license-eula-of-this-software — Community discussion on rewriting the server in another language.

## Open questions

1. Does the current EULA or Microsoft Services Agreement permit decompilation for interoperability in Sweden, the EU, the UK, and the US? The EULA is silent. Case law conflicts (`Sega` / `Connectix` vs `bnetd`). Counsel must review before Coagulate ships any feature that depends on decompiled knowledge.
2. What is the license of wiki.vg and minecraft.wiki protocol pages? wiki.vg's main page did not load in this session. Check before copying protocol text into Coagulate docs.
3. Can Coagulate load vanilla `data/` files (recipes, loot tables, worldgen, structures) at runtime from a user-supplied official JAR or datapack without redistributing them? This is the pattern proposed in Pumpkin issue #2472. It is untested in court. Verify which data lives in `client.jar` vs `server.jar`, and get counsel.
4. Are registry identifiers and protocol constants safe to reuse? They are functional and needed for compatibility, but no court has addressed Minecraft specifically. Keep a documented, minimal list.
5. Will Mojang keep the `piston-meta` and `piston-data` endpoints stable, and will it keep old jars available? Pinning hashes protects the content, but not the URL if it disappears. The EULA forbids unauthorized mirrors, so no mirror is a safe fallback.
6. What exactly is a "substantial part" of Mojang's copyrightable code or content under the EULA? The EULA gives Mojang the final say. Avoid close cases.
7. Does the "clean-room" label itself create risk if the process is informal? The 2026 DMCA notice and the horizon-rust issue #1555 both show that claims of clean-room status are challenged. Document the process, not just the label.
8. What was the outcome of the October 2026 DMCA notices (counter-notices, restorations, or permanent removals)? Not checked here.
9. Are the EULA and Usage Guidelines archived by date so Coagulate can record which version it reviewed? The pages show no date. Save dated copies of the text in the legal notes.

## Recommendations for Coagulate

### Must do

1. **Never store Mojang files in git.** Add ignore rules for `*.jar`, mappings (`*.txt` under a cache folder), decompiled folders, asset dumps, and `data/` dumps. Keep jar files in a user cache outside the repository (for example `~/.cache/coagulate/`).
2. **Pin the target version in a lock file.** Store at least: version ID, version JSON SHA-1, server JAR SHA-1, server JAR size, inner JAR SHA-256, and Java major version. For 26.4.1, use the values in Section 1.
3. **Build a fail-closed acquisition step.** Fetch manifest v2, select by exact ID, verify the version JSON SHA-1, read `downloads.server`, verify size and SHA-1, open the bundler JAR, verify the inner JAR SHA-256 from `META-INF/versions.list`, then use the inner JAR. On any mismatch, stop and show the error. Never fall back to third-party mirrors or unofficial "server jar" sites.
4. **Do not commit or redistribute the official mappings.** For versions up to 1.21.11, keep them only in the local cache for research. For 26.1+, skip the mapping step completely.
5. **Write a clean-room and provenance policy** in `CONTRIBUTING.md` or `CLEANROOM.md`:
   - Contributors must not copy code, comments, assets, data files, or mappings from Mojang files or from decompiled output.
   - Contributors must state if they have read decompiled code of Minecraft. Treat that as a possible source of taint. Require a second reviewer for those changes.
   - Prefer a two-step flow: one person writes a behavior spec from observation; a different person implements it. Review every spec for copied expression before implementation.
   - Require a sign-off line on commits or pull requests that confirms these rules.
   - Do not use agents or tools to mass-port decompiled code into Coagulate.
6. **Use original names and content.** Do not use `net.minecraft` packages, Mojang class names, or Mojang assets. Use a Coagulate namespace. Keep only the interoperability constants you can justify.
7. **Do not vendor vanilla data or assets.** This includes recipes, loot tables, advancements, worldgen JSON, structures/NBT, language files, textures, sounds, and models. If compatibility needs them, load them at runtime from the user's own official files after an explicit prompt that shows the EULA link and requires acceptance. Store no copy in the repo. Treat this as a design item that needs legal review before release.
8. **Add the official disclaimer and keep the name safe.**
   - Keep "Coagulate" as the primary name. Use "Minecraft" only as a secondary description (for example, "a server implementation compatible with Minecraft: Java Edition"). Do not use "Minecraft" as the dominant title.
   - Add to README, website, and release pages: "NOT AN OFFICIAL MINECRAFT PRODUCT. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT." (Adapt the bracketed template in the Usage Guidelines.)
   - Do not use Mojang logos, the Creeper face, Minecraft-style lettering, or official artwork.
9. **Respect server operation limits.** Default to online-mode authentication. Do not add authentication bypass, license checks, or anything that lets players play without a genuine paid copy. Do not hide or alter EULA prompts or messages from the client. Keep the server free of play-to-earn or out-of-game-content unlock mechanics.

### Should do

10. **Keep a legal notes folder** with dated copies of the EULA, Usage Guidelines, the removal article, and mapping headers that Coagulate relies on. Record the URL and access date for each.
11. **Make the acquisition tool show the source and the license.** Display the Mojang URL, version, and hash before download. Point users to the EULA. Do not bundle the EULA text into the binary unless counsel approves; a link plus explicit acceptance is cleaner.
12. **Keep decompiled output out of the normal workflow.** Use a throwaway directory outside the repo. Add a banner (Vineflower `--banner`) that marks files as reference only. Delete the directory when research ends.
13. **Choose an original project license** for Coagulate (for example MIT or Apache-2.0). Check the licenses of all dependencies. Do not copy GPL code from plugins or servers into a differently licensed codebase, and do not copy decompiled code under any license.
14. **Do not reuse the "clean-room" label as a marketing claim** unless the process in item 5 is real and documented. Say "independent implementation" and point to the provenance policy.
15. **Prepare a takedown response.** Name one maintainer as the DMCA contact. If a notice arrives, remove the content quickly, do not re-upload it, and record what happened.

### Before public release or any commercial activity

16. **Get review from a lawyer who knows software copyright in the project's jurisdiction.** Ask about: decompilation for interoperability, reuse of protocol identifiers, runtime loading of vanilla data, the disclaimer, and commercial use. The 2026 DMCA wave shows that Mojang enforces its rights actively.
17. **Re-check the live endpoints and texts.** Re-verify the pinned hashes, the EULA, and the Usage Guidelines before each major release. Record the date and the hash of each reviewed document.
18. **If you plan to host servers or take money,** read the Usage Guidelines "Servers and hosting" section again with counsel. The rules cover pricing, donations, cosmetics, advertising, virtual currencies, and player privacy.
