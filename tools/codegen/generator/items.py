"""Item facts and the language file."""

import json

from .common import blood_str, check, fit_type, header, int_array, sort_key, str_array


def emit_items(m, src):
    out = [header(src), "namespace vanilla.item\n\n"]
    out.append(int_array("MAX_STACK", "u8", [x["max_stack"] for x in m.items], 40))
    out.append(int_array("MAX_DAMAGE", fit_type([x["max_damage"] for x in m.items]), [x["max_damage"] for x in m.items]))
    starts, comps = [0], []
    for x in m.items:
        comps.extend(x["components"])
        starts.append(len(comps))
    out.append(int_array("COMPONENT_START", "u32", starts, 16))
    out.append(int_array("COMPONENT", fit_type(comps), comps))
    return "".join(out)


def emit_lang(lang, src):
    keys = sorted(lang, key=sort_key)
    out = [header(src), "namespace vanilla.lang\n\n"]
    out.append("pub const KEY_COUNT: u32 = %d\n" % len(keys))
    out.append(str_array("KEY", keys, 4))
    out.append("const TEXT: [str; %d] = [\n%s\n]\n" % (len(keys), "\n".join("    " + blood_str(lang[k]) + "," for k in keys)))
    return "".join(out)


def load_lang(jar):
    import io
    import zipfile
    with zipfile.ZipFile(jar) as z:
        inner = [n for n in z.namelist() if n.startswith("META-INF/versions/") and n.endswith(".jar")]
        check(len(inner) == 1, "cannot find the inner server jar")
        with zipfile.ZipFile(io.BytesIO(z.read(inner[0]))) as zi:
            lang = json.loads(zi.read("assets/minecraft/lang/en_us.json"))
            deprecated = json.loads(zi.read("assets/minecraft/lang/deprecated.json"))
    # Language.loadDefault applies DeprecatedTranslationsInfo.applyToMap: removals first, then the
    # renames in file order (an ImmutableMap from the JSON object).
    for key in deprecated["removed"]:
        lang.pop(key, None)
    for old, new in deprecated["renamed"].items():
        value = lang.pop(old, None)
        if value is None:
            lang.pop(new, None)
        else:
            lang[new] = value
    return lang
