"""
Builds a sprite sheet of game icons from a local Factorio install, the same way Kirk
McDonald's calculator does: the data dump only names each icon's file
("__space-age__/graphics/icons/foundry.png"), so the PNGs are read from the game's data
folder, layered (icons/tint/scale/shift), shrunk to one cell and packed into one image.
The result lands in webapp/static/icons/ and is committed, so the site build (CI) needs no
game install. It's Wube's art, used under their terms for fan tools; they keep the copyright.

    python3 -m webapp.icons [--game-dir PATH]     (re)build the sheet

The web server builds it on startup when it's missing and a game install can be found.
Needs Pillow.
"""
import argparse
import hashlib
import json
import os
import re

import quality_tool as qt

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")
SHEET = os.path.join(OUT_DIR, "sprites.png")
INDEX = os.path.join(OUT_DIR, "index.json")
CELL = 64        # px per icon in the sheet; shown at 32 CSS px, so it stays sharp on hi-dpi
COLS = 32
UNITS = 32       # icon layer coordinates: a default layer covers 32 units (Factorio 2.0)

GAME_DIRS = [
    "~/.steam/steam/steamapps/common/Factorio",
    "~/.local/share/Steam/steamapps/common/Factorio",
    "~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Factorio",
    "~/factorio", "/opt/factorio",
    "C:/Program Files (x86)/Steam/steamapps/common/Factorio",
    "~/Library/Application Support/Steam/steamapps/common/Factorio/factorio.app/Contents",
]
# Where a name is looked up, first match wins: items and fluids before the buildings and
# recipes that share their name.
ITEM_TYPES = ["item", "fluid", "tool", "module", "capsule", "ammo", "gun", "armor", "rail-planner",
              "item-with-entity-data", "repair-tool", "space-platform-starter-pack"]
EXTRA_TYPES = ["assembling-machine", "furnace", "beacon", "recipe"]
# Always included, for the flowchart's module/beacon markers.
EXTRA_NAMES = ["recycler", "beacon", "quality-module-3", "productivity-module-3", "speed-module-3"]


def find_game_dir(explicit=None):
    """The game's data/ folder (holding base/, core/, space-age/...), or None."""
    for d in [explicit, os.environ.get("FACTORIO_DIR")] + GAME_DIRS:
        if not d:
            continue
        data = os.path.join(os.path.expanduser(d), "data")
        if os.path.isdir(os.path.join(data, "base")):
            return data
    return None


def resolve(path, data_dir):
    """'__mod__/rest' -> the file in the game's data folder. Falls back to the same path in
    any other bundled mod, since files move between game versions (Factorio 2.1 split the
    recycler out of __quality__ into its own __recycler__ mod) and the dump may be older
    than the game."""
    m = re.match(r"__([\w-]+)__/(.*)", path)
    if not m:
        return None
    first = os.path.join(data_dir, m.group(1), m.group(2))
    if os.path.isfile(first):
        return first
    for mod in sorted(os.listdir(data_dir)):
        other = os.path.join(data_dir, mod, m.group(2))
        if os.path.isfile(other):
            return other
    return first


def _tint(img, tint):
    if isinstance(tint, dict):
        tint = [tint.get("r", 0), tint.get("g", 0), tint.get("b", 0), tint.get("a", 1)]
    tint = list(tint) + [1] * (4 - len(tint))
    if max(tint) > 1:
        tint = [t / 255 for t in tint]
    bands = [b.point(lambda v, f=f: int(v * f)) for b, f in zip(img.split(), tint)]
    from PIL import Image
    return Image.merge("RGBA", bands)


def render(proto, data_dir, files):
    """One CELL x CELL RGBA image of a prototype's icon, or None if a file is missing."""
    from PIL import Image
    layers = proto.get("icons") or [{"icon": proto["icon"], "icon_size": proto.get("icon_size", 64)}]
    canvas = Image.new("RGBA", (CELL, CELL))
    k = CELL / UNITS
    for layer in layers:
        size = layer.get("icon_size", proto.get("icon_size", 64))
        scale = layer.get("scale", (UNITS / size))
        path = resolve(layer["icon"], data_dir)
        if path not in files:
            if not path or not os.path.isfile(path):
                return None
            files[path] = Image.open(path).convert("RGBA")
        img = files[path].crop((0, 0, size, size))   # the rest of the file is mipmaps
        px = max(1, round(size * scale * k))
        img = img.resize((px, px), Image.LANCZOS)
        if layer.get("tint"):
            img = _tint(img, layer["tint"])
        sx, sy = layer.get("shift", [0, 0]) if isinstance(layer.get("shift"), list) else (0, 0)
        x = round(CELL / 2 + sx * k - px / 2)
        y = round(CELL / 2 + sy * k - px / 2)
        layer_img = Image.new("RGBA", (CELL, CELL))
        layer_img.paste(img, (x, y))
        canvas = Image.alpha_composite(canvas, layer_img)
    return canvas


def wanted_names(recipes, raw):
    names = set(EXTRA_NAMES)
    for r in recipes:
        if r.get("category") == "recycling":
            continue
        names.add(r["name"])
        for key in ("ingredients", "results"):
            if isinstance(r.get(key), list):   # an empty Lua table dumps as {}
                names.update(x["name"] for x in r[key])
    names.update(raw.get("assembling-machine", {}))
    names.update(raw.get("furnace", {}))
    return names


def build(data_dir, log=print):
    from PIL import Image
    recipes, raw = qt.load_data()
    entries = []
    for name in sorted(wanted_names(recipes, raw)):
        proto = next((raw[t][name] for t in ITEM_TYPES + EXTRA_TYPES
                      if name in raw.get(t, {}) and ("icon" in raw[t][name] or "icons" in raw[t][name])), None)
        if proto:
            entries.append((name, proto))
    entries += [(f"quality-{n}", q) for n, q in raw.get("quality", {}).items() if "icon" in q or "icons" in q]

    files, icons, images = {}, {}, []
    for name, proto in entries:
        img = render(proto, data_dir, files)
        if img is None:
            continue
        i = len(images)
        icons[name] = [(i % COLS) * CELL, (i // COLS) * CELL]
        images.append(img)
    rows = (len(images) + COLS - 1) // COLS
    sheet = Image.new("RGBA", (COLS * CELL, rows * CELL))
    for i, img in enumerate(images):
        sheet.paste(img, ((i % COLS) * CELL, (i // COLS) * CELL))
    os.makedirs(OUT_DIR, exist_ok=True)
    sheet.save(SHEET, optimize=True)
    with open(INDEX, "w") as f:
        json.dump(dict(cell=CELL, width=sheet.width, height=sheet.height, icons=icons), f)
    log(f"Icon sheet: {len(icons)} icons -> {SHEET}")


def ensure(game_dir=None, log=print):
    """Build the sheet if it's missing and the game can be found. Never raises: icons are
    optional, the UI just shows names without them."""
    if os.path.isfile(INDEX):
        return
    data_dir = find_game_dir(game_dir)
    if data_dir is None:
        log("No Factorio install found, so no icons (pass --game-dir or set FACTORIO_DIR).")
        return
    try:
        build(data_dir, log)
    except ImportError:
        log("Pillow isn't installed, so no icons (pip install pillow).")
    except Exception as e:   # a broken icon sheet must not stop the server
        log(f"Building the icon sheet failed: {e}")


def load():
    """The sheet's index (cell size, sheet size, name -> [x, y]) plus a cache-busting URL,
    or None when there's no sheet."""
    try:
        with open(INDEX) as f:
            index = json.load(f)
    except (OSError, ValueError):
        return None
    with open(SHEET, "rb") as f:   # content hash, not mtime: a CI checkout has fresh mtimes
        index["url"] = f"/static/icons/sprites.png?v={hashlib.sha256(f.read()).hexdigest()[:10]}"
    return index


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Build the icon sprite sheet from a Factorio install.")
    p.add_argument("--game-dir", help="Factorio install folder (the one containing data/)")
    args = p.parse_args()
    data_dir = find_game_dir(args.game_dir)
    if data_dir is None:
        raise SystemExit("Factorio install not found; pass --game-dir.")
    build(data_dir)
