"""Build concrete recipe inputs from the generated item tags and vanilla recipe definitions."""

import re

from . import data_map, matrix

STATIONS = {"smelting": "furnace", "blasting": "blast_furnace", "smoking": "smoker",
            "campfire_cooking": "campfire", "stonecutting": "stonecutter", "brewing": "brewing_stand",
            "smithing_trim": "smithing_table", "smithing_transform": "smithing_table"}
VARIANTS = ("crafting_table", *sorted(set(STATIONS.values())))


def ingredients(registries):
    ids, starts, names, offsets, values = matrix.generated_tables(
        "config_data.blood", "TAG_REGISTRY", "TAG_START", "TAG_NAME", "TAG_ENTRY_START", "TAG_ENTRY")
    items = ["minecraft:" + name for name in registries["item"]]
    index = ids.index(list(registries).index("item"))
    tags = {"#" + names[i]: [items[n] for n in values[offsets[i]:offsets[i + 1]]]
            for i in range(starts[index], starts[index + 1])}
    return set(items), tags


def inputs(recipe, items, tags):
    kind = recipe["type"].removeprefix("minecraft:")

    def stack(ingredient, *, avoid=None, **components):
        if ingredient is None:
            return None
        options = ingredient if isinstance(ingredient, list) else [ingredient]
        choices = [value for option in options for value in tags.get(option, [option])]
        if not choices or any(value not in items for value in choices):
            raise ValueError(f"Unknown ingredient: {ingredient}")
        item = next((value for value in choices if value != avoid), None)
        if not item:
            raise ValueError(f"No alternative ingredient for {avoid}")
        result = {"id": item}
        if components:
            result["components"] = {"minecraft:" + key: value for key, value in components.items()}
        if item == "minecraft:filled_map":
            result["prepare"] = "create_map"
        return result

    if kind == "crafting_shaped":
        return [[stack(recipe["key"][char]) if char != " " else None for char in row] for row in recipe["pattern"]]
    if kind == "crafting_shapeless":
        stacks = [stack(ingredient) for ingredient in recipe["ingredients"]]
        return [stacks[start:start + 3] for start in range(0, len(stacks), 3)]
    if kind == "brewing":
        source = recipe["input"]
        return [[stack(source["item"], potion_contents={"potion": source["potion_contents"]["potions"]}),
                 stack(recipe["reagent"]["item"])]]
    if kind in ("smithing_trim", "smithing_transform"):
        return [[stack(recipe[key]) for key in ("template", "base", "addition")]]
    if kind in STATIONS:
        return [[stack(recipe["ingredient"])]]
    if kind == "crafting_transmute":
        return [[stack(recipe["input"], avoid=recipe["result"].get("id")), stack(recipe["material"])]]
    if kind == "crafting_decorated_pot":
        return [[None, stack(recipe["back"], avoid="minecraft:brick"), None],
                [stack(recipe["left"]), None, stack(recipe["right"])],
                [None, stack(recipe["front"]), None]]
    if kind in ("crafting_imbue", "crafting_special_mapextending"):
        center = stack(recipe["map"]) if "map" in recipe else stack(
            recipe["source"], potion_contents={"potion": "minecraft:healing"})
        return [[center if x == y == 1 else stack(recipe["material"]) for x in range(3)] for y in range(3)]
    if kind == "crafting_special_repairitem":
        return [[stack("minecraft:iron_pickaxe", damage=150), stack("minecraft:iron_pickaxe", damage=160)]]
    if kind == "crafting_special_bookcloning":
        content = {"title": "Probe", "author": "Probe", "pages": []}
        return [[stack(recipe["source"], written_book_content=content), stack(recipe["material"])]]
    if kind == "crafting_special_bannerduplicate":
        pattern = [{"pattern": "minecraft:stripe_top", "color": "red"}]
        return [[stack(recipe["banner"], banner_patterns=pattern), stack(recipe["banner"])]]
    if kind == "crafting_special_firework_star_fade":
        return [[stack(recipe["target"], firework_explosion={"shape": "small_ball", "colors": [255]}),
                 stack(recipe["dye"])]]
    fields = {"crafting_dye": ("target", "dye"), "crafting_special_firework_rocket": ("shell", "fuel"),
              "crafting_special_firework_star": ("fuel", "dye"),
              "crafting_special_shielddecoration": ("target", "banner")}
    if kind not in fields:
        raise ValueError(f"Unsupported recipe serializer: {kind}")
    return [[stack(recipe[key]) for key in fields[kind]]]


def recipe_displays():
    names, starts, displays, owners = matrix.generated_tables(
        "recipe_data.blood", "RECIPE_NAME", "RECIPE_DISPLAY_START", "RECIPE_DISPLAY", "DISPLAY_RECIPE")
    if (not names or len(set(names)) != len(names) or len(starts) != len(names) + 1
            or starts[0] != 0 or starts[-1] != len(displays) or starts != sorted(starts)
            or sorted(displays) != list(range(len(owners)))):
        raise ValueError("Invalid recipe display roster")
    for i, name in enumerate(names):
        ids = displays[starts[i]:starts[i + 1]]
        if any(owners[index] != i for index in ids):
            raise ValueError(f"Incorrect recipe display owner for {name}")
        yield name, ids


def recipes(registries):
    source = (data_map.SOURCE / "world/item/crafting/RecipeSerializers.java").read_text()
    owners = dict(re.findall(r'Registry.register\(registry, "(\w+)", (\w+)\.SERIALIZER\)', source))
    if list(owners) != registries["recipe_serializer"]:
        raise ValueError("Recipe serializers differ from the registry")
    items, tags = ingredients(registries)
    displays = dict(recipe_displays())
    definitions = dict(data_map.definitions("recipe"))
    if displays.keys() != definitions.keys():
        raise ValueError("Recipe registry differs from the data pack")
    for entry, ids in displays.items():
        recipe = definitions[entry]
        kind = recipe["type"].removeprefix("minecraft:")
        station = STATIONS.get(kind, "crafting_table")
        if station not in registries["block"] or kind not in owners:
            raise ValueError(f"Missing station or serializer for {entry}")
        grid = inputs(recipe, items, tags)
        if not 1 <= len(grid) <= 3 or not all(1 <= len(row) <= 3 for row in grid) or not any(map(any, grid)):
            raise ValueError(f"Invalid input grid for {entry}")
        yield entry, owners[kind], station, recipe, grid, ids
