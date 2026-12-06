"""
Model layer for the web UI: loads the game dumps once, runs quality_tool.analyze() and
caches the results (in memory, plus a JSON file per item/options under .cache/ so the
cache survives restarts).

The disk cache key includes a hash of quality_tool.py , supply.py and network.py and the size/mtime of the data
dumps, so changing the math or refreshing the dumps invalidates old entries by itself.
"""
import hashlib
import json
import os
import threading
from types import SimpleNamespace

import quality_tool as qt
import supply

TIERS = ["normal", "uncommon", "rare", "epic", "legendary"]
# Module/building quality multiplier per tier (Factorio 2.0: +30% per level, legendary 2.5x).
TIER_MULTIPLIER = {"normal": 1.0, "uncommon": 1.3, "rare": 1.6, "epic": 1.9, "legendary": 2.5}
QUALITY_MODULE_3 = 0.025   # quality chance per normal quality-module-3
PROD_MODULE_3 = 0.10       # productivity per normal productivity-module-3
SPEED_MODULE_3 = 0.50      # speed bonus per normal speed-module-3 (in beacons)

DEFAULT_MODULE_TIER = "legendary"
# Productivity research settings. Only two cases matter: none (a new player) and "late
# game", where research gives every capped recipe +200% even with 0 productivity modules
# (level 20 of each infinite research: +10% per level, level L costs 1000 x 1.5^L, so the
# +300% game cap would need level 30, ~57x as expensive and out of reach in practice).
# Scrap recycling is uncapped, but it feeds only scrap loops and scales them all equally,
# so it doesn't change the ranking.
RESEARCH_LEVELS = {"late": dict(percent=200.0, label="Uses late game research boosts"),
                   "none": dict(percent=0.0, label="No productivity research")}
DEFAULT_RESEARCH = "late"
DEFAULT_OPTIONS = dict(modules=DEFAULT_MODULE_TIER, research=DEFAULT_RESEARCH, intermediates="off")
# Whether the ranking also counts the machines that make each loop's normal-quality inputs from
# mined resources (supply.py). Off by default; "on" doubles the pages.
INTERMEDIATES = {"off": "Not counted", "on": "Counted down to mined resources"}
# Items with no page: nothing a player can build or a quality loop is worth. Hidden items
# (loaders, infinity chests...) and recipes no research ever unlocks are dropped by rule, see
# AnalysisService._unobtainable; these are the tools and by-products the rules don't catch.
USELESS_ITEMS = {"blueprint", "blueprint-book", "deconstruction-planner", "upgrade-planner",
                 "depleted-uranium-fuel-cell"}


def display_name(name):
    """'tungsten-plate' -> 'Tungsten plate' (the dumps carry no English locale)."""
    return name.replace("-", " ").capitalize()


def normalize_item(text):
    """User input ('Tungsten Plate', ' tungsten_plate ') -> prototype name ('tungsten-plate')."""
    return "-".join(text.strip().lower().replace("_", " ").split())


def parse_options(query):
    """Dict with "modules", "research" and "intermediates" (e.g. from a URL) -> the web UI's option dict,
    with defaults for anything missing or invalid."""
    tier = query.get("modules", DEFAULT_MODULE_TIER)
    if tier not in TIER_MULTIPLIER:
        tier = DEFAULT_MODULE_TIER
    research = query.get("research", DEFAULT_RESEARCH)
    if research not in RESEARCH_LEVELS:
        research = DEFAULT_RESEARCH
    intermediates = query.get("intermediates", DEFAULT_OPTIONS["intermediates"])
    if intermediates not in INTERMEDIATES:
        intermediates = DEFAULT_OPTIONS["intermediates"]
    return dict(modules=tier, research=research, intermediates=intermediates)


def all_options():
    """Every option combination the UI offers, default first."""
    combos = [dict(modules=t, research=r, intermediates=i)
              for t in reversed(TIERS) for r in RESEARCH_LEVELS for i in INTERMEDIATES]
    return sorted(combos, key=lambda o: o != DEFAULT_OPTIONS)


def options_slug(options):
    """URL path segment for non-default options ('epic-none', 'epic-none-chain' with
    intermediates), '' for the defaults."""
    if options == DEFAULT_OPTIONS:
        return ""
    return f"{options['modules']}-{options['research']}" + ("-chain" if options["intermediates"] == "on" else "")


def parse_options_slug(slug):
    """options_slug() back to options, or None when it isn't one."""
    modules, _, rest = slug.partition("-")
    research, _, chain = rest.partition("-")
    if modules in TIER_MULTIPLIER and research in RESEARCH_LEVELS and chain in ("", "chain"):
        return dict(modules=modules, research=research, intermediates="on" if chain else "off")
    return None


def to_tool_args(options):
    """Web UI options -> the args namespace quality_tool.analyze() expects."""
    args = dict(qt.DEFAULT_OPTIONS)
    mult = TIER_MULTIPLIER[options["modules"]]
    args["quality_effect"] = QUALITY_MODULE_3 * mult
    args["prod_effect"] = PROD_MODULE_3 * mult
    args["speed_effect"] = SPEED_MODULE_3 * mult
    args["research"] = args["scrap_research"] = RESEARCH_LEVELS[options["research"]]["percent"]
    return SimpleNamespace(**args)


def _json_default(value):
    if isinstance(value, set):
        return sorted(value)
    if hasattr(value, "item"):   # numpy scalar
        return value.item()
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def _file_fingerprint(path):
    st = os.stat(path)
    return f"{os.path.basename(path)}:{st.st_size}:{st.st_mtime_ns}"


class AnalysisService:
    def __init__(self, cache_dir=os.path.join(qt.HERE, ".cache")):
        self.cache_dir = cache_dir
        self._load_lock = threading.Lock()
        self._loaded = None
        self._memory = {}
        self._key_locks = {}
        self._key_locks_lock = threading.Lock()
        code = hashlib.sha256()
        for path in (qt.__file__, os.path.join(qt.HERE, "supply.py"), os.path.join(qt.HERE, "network.py")):
            with open(path, "rb") as f:
                code.update(f.read())
        code_hash = code.hexdigest()[:16]
        data_files = [os.path.join(qt.HERE, n) for n in ("recipes_list.json", "data-raw-dump.json")]
        self._version = code_hash + "|" + "|".join(_file_fingerprint(p) for p in data_files)

    def _data(self):
        with self._load_lock:
            if self._loaded is None:
                recipes, raw = qt.load_data()
                machines = qt.build_machine_index(raw)
                recycler = next(m for m in machines if m["name"] == "recycler")
                raw_cost = qt.make_raw_cost(recipes, qt.build_resource_index(raw))
                self._loaded = SimpleNamespace(recipes=recipes, machines=machines, recycler=recycler,
                                               surfaces=qt.build_surface_index(raw),
                                               items=self._loopable_items(recipes), belts=self._belts(raw),
                                               beacons=self._beacons(raw),
                                               raw_cost=raw_cost)
                self._loaded.raw = raw
                self._loaded.supplies = {}   # (module tier, research) -> supply.make_supply(...): its productivity follows them
                gone = self._unobtainable(recipes, raw)
                self._loaded.items = [i for i in self._loaded.items if i not in gone]
                # no loop through a loader or infinity chest either
                self._loaded.loop_recipes = [r for r in recipes if r["name"] not in gone]
            return self._loaded

    @staticmethod
    def _unobtainable(recipes, raw):
        """Items to leave out of the site: hidden prototypes, items whose only recipe is disabled
        and never unlocked by research (sandbox-only), and USELESS_ITEMS."""
        unlocked = {e["recipe"] for t in raw.get("technology", {}).values() for e in t.get("effects") or []
                    if e.get("type") == "unlock-recipe"}
        out = set(USELESS_ITEMS)
        for r in recipes:
            if r.get("enabled", True) is False and r["name"] not in unlocked:
                out.add(r["name"])
        for kind in raw.values():
            if isinstance(kind, dict):
                out.update(n for n, e in kind.items() if isinstance(e, dict) and e.get("stack_size") is not None and e.get("hidden"))
        return out

    @staticmethod
    def _loopable_items(recipes):
        """Items that have at least one candidate loop shape (same tests as
        find_ingredient_candidates / find_self_candidate, minus the evaluation), for the
        search box suggestions."""
        by_name = {r["name"]: r for r in recipes}
        items = set()
        for r in recipes:
            rec = by_name.get(r["name"] + "-recycling")
            if not rec:
                continue
            returned = {x["name"] for x in rec.get("results", [])}
            ingredients = {i["name"] for i in r.get("ingredients", []) if i.get("type") == "item"}
            items.update(i for i in ingredients & returned if i != r["name"])
            if ingredients & returned or r["name"] in returned:
                items.add(r["name"])
        # no recipe of its own, but recycling it returns itself: a recyclers-only loop
        for name, r in by_name.items():
            item = name.removesuffix("-recycling")
            if item != name and item not in by_name and item in {x["name"] for x in r.get("results", [])}:
                items.add(item)
        return sorted(items)

    @staticmethod
    def _belts(raw):
        """Belt choices for the planner, fastest first: one per belt tier and stack size
        (unstacked, and the max stack from utility-constants). A belt's speed in the dump is
        tiles/tick; x480 gives items/s for the whole belt (2 lanes x 60 ticks x 4 items/tile)."""
        max_stack = raw.get("utility-constants", {}).get("default", {}).get("max_belt_stack_size", 1)
        belts = []
        for name, e in raw.get("transport-belt", {}).items():
            speed = e["speed"] * 480
            for stack in sorted({max_stack, 1}, reverse=True):
                belts.append(dict(name=name, stack=stack, rate=speed * stack))
        return sorted(belts, key=lambda b: -b["rate"])

    @staticmethod
    def _beacons(raw):
        """Per quality tier, what one beacon transmits (distribution_effectivity, +bonus per
        quality level) and draws (energy_usage * the quality's beacon_power_usage_multiplier)."""
        b = raw["beacon"]["beacon"]
        tiers = {}
        for t in TIERS:
            q = raw["quality"][t]
            tiers[t] = dict(effectivity=b["distribution_effectivity"]
                            + b.get("distribution_effectivity_bonus_per_quality_level", 0) * q["level"],
                            power_w=qt.parse_energy(b["energy_usage"]) * q.get("beacon_power_usage_multiplier", 1))
        return dict(slots=b["module_slots"], tiers=tiers)

    def items(self):
        return self._data().items

    def beacons(self):
        return self._data().beacons

    def belts(self):
        return self._data().belts

    def site_items(self):
        """The items the site has a page for: those with at least one loop at the default
        settings (items() is a cheaper superset, from the recipe shapes alone)."""
        with self._load_lock:
            cached = getattr(self, "_site_items", None)
        if cached is None:
            cached = [i for i in self.items() if self.analysis(i, DEFAULT_OPTIONS)["rows"]]
            self._site_items = cached
        return cached

    def _key_lock(self, key):
        with self._key_locks_lock:
            return self._key_locks.setdefault(key, threading.Lock())

    def analysis(self, item, options):
        """Cached quality_tool.analyze() result as plain JSON-able data:
        {"item", "options", "rows": [...]} -- rows is empty when there's no viable loop."""
        key_src = json.dumps(dict(item=item, options=options, version=self._version), sort_keys=True)
        key = hashlib.sha256(key_src.encode()).hexdigest()
        if key in self._memory:
            return self._memory[key]
        # one computation per key at a time; concurrent requests for it wait and reuse it
        with self._key_lock(key):
            if key in self._memory:
                return self._memory[key]
            path = os.path.join(self.cache_dir, key + ".json")
            result = None
            try:
                with open(path) as f:
                    result = json.load(f)
            except (OSError, ValueError):
                pass
            if result is None:
                result = self._compute(item, options)
                os.makedirs(self.cache_dir, exist_ok=True)
                tmp = f"{path}.{threading.get_ident()}.tmp"
                with open(tmp, "w") as f:
                    json.dump(result, f, default=_json_default)
                os.replace(tmp, path)
            self._memory[key] = result
            return result

    def _compute(self, item, options):
        d = self._data()
        chain = options["intermediates"] == "on"
        args = to_tool_args(options)
        sup = None
        if chain:
            key = (options["modules"], options["research"])
            with self._load_lock:
                if key not in d.supplies:
                    d.supplies[key] = supply.make_supply(d.recipes, d.raw, d.machines, d.raw_cost, d.surfaces, args)
                sup = d.supplies[key]
        rows = qt.analyze(item, d.loop_recipes, d.machines, d.recycler, args, d.surfaces, d.raw_cost, sup, chain, True)
        # round-trip through JSON so the in-memory copy matches what the disk cache returns
        return json.loads(json.dumps(dict(item=item, options=options, rows=rows), default=_json_default))
