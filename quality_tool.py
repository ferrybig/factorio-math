#!/usr/bin/env python3
"""
Best-route finder for legendary-quality items via a craft -> recycle quality loop.

Usage:
    python3 quality_tool.py <item-name> [options]

Examples:
    python3 quality_tool.py tungsten-plate
    python3 quality_tool.py tungsten-plate --chain
    python3 quality_tool.py quantum-processor
    python3 quality_tool.py holmium-plate --prod-effect 0.10   (non-legendary productivity modules)

Two different loop SHAPES are checked for every item, because they answer two
different questions:

  - "self" loop: use the item's OWN recipe as the craft step. Only valid when
    recycling the item returns ITS OWN INGREDIENTS (not itself) -- otherwise
    it's a dead-end single-roll decay loop and is reported but scored poorly.
    Here the item itself is the thing you want to keep, so once it reaches
    legendary it is NOT recycled further (recycle_top=False).
  - "ingredient" loop: find a recipe that consumes the item directly (e.g.
    turbo-underground-belt consumes tungsten-plate) and recycle THAT, even at
    legendary tier, specifically to extract the legendary ingredient back out
    (recycle_top=True). This is for items (like tungsten-plate, holmium-plate)
    whose own recipe can't usefully be looped, but that are an ingredient of
    something else that can.

Which one wins depends entirely on whether the item's own recipe allows
productivity modules and whatever consumes it doesn't (classic example:
quantum-processor's own recipe allows productivity; everything that consumes
it -- railgun, fusion-reactor, etc -- does not, so the self loop wins big).

Also reports, per candidate: modules needed, a rough "complexity" score
(number of distinct quality-sorted production stages -- each one is a line in
a flowchart you have to sort five quality tiers through), and a best-guess
planet/surface tag from the ingredients involved (heuristic, not authoritative
-- machines themselves aren't planet-locked, only some raw resources are, so
cross-planet tags are a logistics heads-up, not a hard blocker).

Ranks everything with a composite score (see SCORE FORMULA below); the raw
weights are guesses to be tuned against your own judgement later, not
balanced numbers -- see --w-* flags.

Needs recipes_list.json and data-raw-dump.json in the same folder (live dumps
from your own game, not wiki numbers).
"""
import json
import math
import sys
import os
import argparse
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

SKIP = 0.1
TOP = 5

RESEARCH_RECIPES = {
    "processing-unit": "capped",
    "scrap-recycling": "uncapped",
    "steel-plate": "capped",
    "casting-steel": "capped",
    "low-density-structure": "capped",
    "casting-low-density-structure": "capped",
    "plastic-bar": "capped",
    "bioplastic": "capped",
    "rocket-fuel": "capped",
    "rocket-fuel-from-jelly": "capped",
    "ammonia-rocket-fuel": "capped",
    "rocket-part": "capped",
}
PROD_CAP = 3.0  # +300%

# Heuristic only, and split on purpose: machines themselves aren't planet-locked, so a
# SOLID ingredient sourced from another planet is just an import (ship it in, no big deal).
# A FLUID ingredient sourced from another planet is different -- fluids need to be barreled
# to ship, which is extra infrastructure but still possible EXCEPT for a few fluids that
# can't be barreled at all (molten metal, magma) -- those force a true single-planet host
# with no Space Platform fallback. HOST_FLUID_SIGNATURES: sig -> (planet, barrelable).
# Barrelable flags are authoritative, not guessed: checked recipes_list.json for every
# recipe with subgroup fill-barrel/empty-barrel. The complete list of fluids with a
# barrel recipe is exactly: water, sulfuric-acid, crude-oil, heavy-oil, light-oil,
# petroleum-gas, lubricant, fluoroketone-cold, fluoroketone-hot. Nothing else -- in
# particular ammonia, lithium-brine, fluorine and holmium-solution have NO barrel
# recipe at all, so they cannot ship cross-planet in any form.
HOST_FLUID_SIGNATURES = {
    "fluoroketone": ("Aquilo", True),   # hot and cold variants both treated as the same liquid
    "ammonia": ("Aquilo", False),
    "lithium-brine": ("Aquilo", False),
    "fluorine": ("Aquilo", False),
    "molten-iron": ("Vulcanus", False),
    "molten-copper": ("Vulcanus", False),
    "lava": ("Vulcanus", False),
    "magma": ("Vulcanus", False),
    "holmium-solution": ("Fulgora", False),
}
# Deliberately NOT host-forcing because they're available in more than one place (per the
# user): sulfuric-acid (free on Vulcanus, but craftable anywhere), water (free on Nauvis/Gleba),
# heavy-oil (free on Fulgora, also from oil processing elsewhere).
IMPORT_ITEM_SIGNATURES = {
    "tungsten": "Vulcanus", "calcite": "Vulcanus",
    "holmium": "Fulgora", "scrap": "Fulgora",
    "lithium": "Aquilo",
    "bioflux": "Gleba", "yumako": "Gleba", "jelly": "Gleba", "spoilage": "Gleba", "nutrients": "Gleba",
    "carbon-fiber": "Gleba",  # one level deeper: carbon-fiber's own recipe needs yumako-mash
    "uranium-ore": "Nauvis",
    "pentapod-egg": "Gleba", "iron-bacteria": "Gleba", "copper-bacteria": "Gleba",
    "biter-egg": "Nauvis",
}
# Deliberately NOT tagged because the user says they're multi-sourced (available via an
# alternate recipe on more than one planet, so not a real import constraint): coal
# (Nauvis+Vulcanus), iron-ore/copper-ore (Nauvis, +Gleba iron-bacteria/Vulcanus molten
# metal/Fulgora scrap as alternatives), stone (Nauvis+Gleba).
# Asteroid chunks (space-platform-only) deliberately excluded from imports too: the user's
# guidance is to treat them as platform fuel/ammo, not as bulk production inputs (except
# the promethium chunk) -- a recipe candidate consuming them is a planning red flag, not
# something to resolve by picking a "host planet."

# NOTE: this is a one-ingredient-level-deep scan, not a recursive supply-chain trace.
# Intermediate items whose OWN recipe needs a planet-exclusive ingredient (like carbon-fiber
# needing yumako-mash) only get caught if they're listed here explicitly -- there will be
# other gaps like this one for items not yet added above. Flag more if you spot them.
# Rough guesses, confirmed only for Aquilo and Space Platform (from the user) -- the rest
# default to 1.0 (no penalty) pending real numbers; correct these if you know better.
HOST_SIZE_PENALTY = {
    "Aquilo": 3.0,          # heating mechanic -> builds run 2-3x larger
    "Space Platform": 1.2,  # slightly harder to scale arbitrarily large than a planet
}


def transition(q, top=TOP, skip=SKIP):
    M = np.zeros((top, top))
    for s in range(1, top + 1):
        for t in range(s, top + 1):
            if s == top:
                M[s - 1, t - 1] = 1.0
            elif t == s:
                M[s - 1, t - 1] = 1 - q
            elif t < top:
                M[s - 1, t - 1] = q * (1 - skip) * skip ** (t - s - 1)
            else:
                M[s - 1, t - 1] = q * skip ** (top - 1 - s)
    return M


def solve(crafts_normal, out_per_craft, ret_per_item, q_craft, q_rec, top=TOP, iters=5000,
          recycle_top=True, detail=False):
    """Single external feed at tier 1 (normal).
    recycle_top=True:  target is an INGREDIENT, extracted by recycling every tier incl. legendary.
    recycle_top=False: target is the crafted ITEM itself; once legendary it is kept, not recycled.
    Returns (external_input, legendary_output) where legendary_output means:
      recycle_top=True  -> ingredient sets recovered at legendary tier (via recycling)
      recycle_top=False -> legendary ITEMS produced directly by crafting (kept)
    detail=True also returns (c, S, R, I) -- c: craft batches/s per tier, S: items crafted/s
    per tier, R: items sent to the recycler/s per tier, I: ingredient sets/s returned by the
    recyclers per tier -- for machine-count and flowchart calculations.
    """
    Pl, Rc = transition(q_craft, top), transition(q_rec, top)
    c = np.zeros(top)
    c[0] = crafts_normal
    for _ in range(iters):
        S = out_per_craft * (c @ Pl)
        R = S.copy()
        if not recycle_top:
            R[top - 1] = 0.0
        I = ret_per_item * (R @ Rc)
        new = I.copy()
        new[0] = crafts_normal
        # feed_top: when recycle_top=True the target IS the extracted ingredient, so a
        # legendary-tier ingredient-set recovered via recycling has already achieved the
        # goal -- don't re-feed it into crafting. When recycle_top=False the target is the
        # crafted ITEM itself, so any legendary-tier ingredient-set recovered via recycling
        # (the recycler's own quality roll can jump a lower-tier item straight to legendary
        # material) must be fed back for one more (guaranteed, since tier-5 craft is
        # deterministic) craft pass to actually become a kept legendary item.
        if recycle_top:
            new[top - 1] = 0.0
        if np.allclose(new, c, atol=1e-12, rtol=1e-10):
            c = new
            break
        c = new
    S = out_per_craft * (c @ Pl)
    R = S.copy()
    if not recycle_top:
        R[top - 1] = 0.0
    I = ret_per_item * (R @ Rc)
    ext_in = crafts_normal - I[0]
    if recycle_top:
        legendary = I[top - 1]
    else:
        legendary = S[top - 1]  # items crafted straight into legendary, kept
    if detail:
        return ext_in, legendary, c, S, R, I
    return ext_in, legendary


def solve_self_decay(p, q_craft, q_rec, top=TOP, iters=5000, n_out=1, detail=False, craft=True):
    """Degenerate 'self' loop where recycling the item returns the SAME item type
    (not its ingredients) -- one craft quality roll, then repeated recycle-only
    passes (no re-crafting possible). Returns (external_input=1, legendary_output) per
    normal craft/s; n_out is the recipe's batch size.
    craft=False: no craft step at all -- 1 normal item/s goes straight into the recyclers
    (items with no recipe of their own, like uranium-235); p, q_craft and n_out are ignored.
    detail=True also returns (c, S, R, I) like solve(), except that I is ITEMS (not
    ingredient sets) the recyclers hand back, which go straight back into a recycler
    (with craft=False, c is all zero and S is the normal items fed in)."""
    Pl, Rc = transition(q_craft, top), transition(q_rec, top)
    x0 = np.zeros(top)
    x0[0] = 1.0
    S = n_out * (1.0 + p) * (x0 @ Pl) if craft else x0.copy()
    legendary = S[top - 1]
    f = S.copy()
    f[top - 1] = 0.0
    R = np.zeros(top)
    I = np.zeros(top)
    for _ in range(iters):
        if f.sum() < 1e-18:
            break
        R += f
        new = 0.25 * (f @ Rc)
        I += new
        legendary += new[top - 1]
        f = new.copy()
        f[top - 1] = 0.0
    if detail:
        return 1.0, legendary, (x0 if craft else np.zeros(top)), S, R, I
    return 1.0, legendary


def solve_detour(out_per_craft, ret_per_item, p_det, q_craft, q_det, q_rec, top=TOP, iters=5000):
    """Self loop with a lossless detour stage between crafter and recycler: everything the
    crafter makes below legendary goes through a second recipe that takes the item as its
    only ingredient (concrete -> hazard concrete, 1:1) and whose recycling returns the base
    recipe's own ingredients. The detour is one more quality roll without the recycler's 75%
    loss. Legendary items come straight out of the crafter and are kept; everything the
    detour makes (any tier) is recycled. Single external feed at tier 1, per 1 craft/s.
    Returns (external_input, legendary_output, c, S, D, H, I): crafts/s per tier, items
    crafted, items sent into the detour crafter, detour items made, sets returned."""
    Pl, Pd, Rc = transition(q_craft, top), transition(q_det, top), transition(q_rec, top)
    c = np.zeros(top)
    c[0] = 1.0

    def step(c):
        S = out_per_craft * (c @ Pl)
        D = S.copy()
        D[top - 1] = 0.0
        H = (1 + p_det) * (D @ Pd)
        I = ret_per_item * (H @ Rc)
        return S, D, H, I

    for _ in range(iters):
        I = step(c)[3]
        new = I.copy()
        new[0] = 1.0
        if np.allclose(new, c, atol=1e-12, rtol=1e-10):
            c = new
            break
        c = new
    S, D, H, I = step(c)
    return 1.0 - I[0], S[top - 1], c, S, D, H, I


def solve_multifeed(feed_batches, out_per_craft, ret_sets_per_item, q_craft, q_rec, top=TOP, iters=5000):
    Pl, Rc = transition(q_craft, top), transition(q_rec, top)
    feed_batches = np.array(feed_batches, dtype=float)
    base = feed_batches.copy()
    base[top - 1] = 0.0
    c = base.copy()
    for _ in range(iters):
        S = out_per_craft * (c @ Pl)
        I = ret_sets_per_item * (S @ Rc)
        new = base + I
        new[top - 1] = 0.0
        if np.allclose(new, c, atol=1e-12, rtol=1e-10):
            c = new
            break
        c = new
    S = out_per_craft * (c @ Pl)
    I = ret_sets_per_item * (S @ Rc)
    return I[top - 1]


def load_data():
    with open(os.path.join(HERE, "recipes_list.json")) as f:
        recipes = json.load(f)
    with open(os.path.join(HERE, "data-raw-dump.json")) as f:
        raw = json.load(f)
    for r in recipes:   # 2.1 lists crafting_categories as `categories`; no list means plain crafting
        cats = r.get("categories") or [r.get("category") or "crafting"]
        r["categories"] = cats
        r["category"] = cats[0]
    return recipes, raw


ENERGY_UNITS = {"W": 1.0, "kW": 1e3, "MW": 1e6, "GW": 1e9}


def parse_energy(text):
    """'2500kW' -> 2500000.0 (watts). Unknown/missing -> 0.0."""
    if not text:
        return 0.0
    for unit in ("GW", "MW", "kW", "W"):
        if text.endswith(unit):
            return float(text[:-len(unit)]) * ENERGY_UNITS[unit]
    return 0.0


def build_machine_index(raw):
    machines = []
    for kind in ("assembling-machine", "furnace"):
        for name, e in raw.get(kind, {}).items():
            slots = e.get("module_slots")
            if not slots:
                continue
            cats = e.get("crafting_categories", [])
            base_prod = (e.get("effect_receiver") or {}).get("base_effect", {}).get("productivity", 0.0) or 0.0
            allows_prod = "productivity" in (e.get("allowed_effects") or [])
            energy = parse_energy(e.get("energy_usage") or e.get("max_energy_usage"))
            electric = (e.get("energy_source") or {}).get("type") == "electric"
            speed = e.get("crafting_speed") or 1.0
            (x0, y0), (x1, y1) = e.get("collision_box") or [[-1.2, -1.2], [1.2, 1.2]]
            size = math.ceil(max(x1 - x0, y1 - y0))   # tiles; collision boxes sit just inside them
            machines.append(dict(name=name, slots=slots, categories=set(cats),
                                  base_prod=base_prod, allows_prod_modules=allows_prod, energy=energy,
                                  electric=electric, speed=speed, size=size))
    return machines


def build_mining_index(raw):
    drills = []
    for name, e in raw.get("mining-drill", {}).items():
        slots = e.get("module_slots")
        if not slots:
            continue
        drills.append(dict(name=name, slots=slots, resource_categories=set(e.get("resource_categories", []))))
    return drills


def build_resource_index(raw):
    res = {}
    for name, e in raw.get("resource", {}).items():
        minable = e.get("minable") or {}
        results = minable.get("results")
        if results:
            names = {r["name"] for r in results}
        elif minable.get("result"):
            names = {minable["result"]}
        else:
            names = set()
        cat = e.get("category", "basic-solid")
        res[name] = dict(produces=names, category=cat)
    return res


def producer_recipes(recipes):
    """item or fluid name -> the recipes that make it as their main result. Recycling, barrels,
    asteroid crushing, parameters and recipes without results are left out."""
    makers = {}
    for r in recipes:
        if (r["name"].endswith("-recycling") or r.get("category") in ("recycling", "crushing", "recycling-or-hand-crafting")
                or "barrel" in r["name"] or r["name"].startswith(("parameter", "recipe-unknown")) or not r.get("results")):
            continue
        main = r["results"][0]   # side products (stone from molten-iron-from-lava) don't make a recipe "the" source
        makers.setdefault(main["name"], []).append(r)
    return makers


def make_raw_cost(recipes, resources=None):
    """Function (name, is_fluid=False) -> how many raw items one `name` costs. Raw items are
    what's mined (build_resource_index) or has no recipe at all, and count 1 each; fluids
    without a recipe (water, crude oil, lava) and mined fluids count 0, since they're piped,
    not belted. Anything else costs what its recipe's ingredients cost, per item made.
    This is one resource-agnostic number so loops that eat different extra ingredients (a steam
    engine's gears and pipes against an iron chest's plates) can be compared; it is not a
    production plan. An item's own recipe (same name) is its source; if it has none, the cheapest
    recipe in raw items that makes it. Recycling, barrels, asteroid crushing and side products
    don't count. Productivity,
    spoilage and quality aren't modelled."""
    mined = set()
    for r in (resources or {}).values():
        mined |= r["produces"]
    makers = producer_recipes(recipes)
    memo, visiting, source = {}, set(), {}

    def yield_of(recipe, name):
        x = recipe["results"][0]
        amount = x.get("amount")
        if amount is None:
            amount = (x.get("amount_min", 1) + x.get("amount_max", 1)) / 2
        return max(amount * x.get("probability", 1.0), 1e-9)

    def cost(name, is_fluid=False):
        if name in memo:
            return memo[name]
        if name in mined:
            return 0.0 if is_fluid else 1.0
        if name not in makers:
            return 0.0 if is_fluid else 1.0
        if name in visiting:
            return None   # a cycle (kovarex...): this branch isn't a source
        visiting.add(name)
        best, best_recipe = None, None
        # the item's own recipe is the canonical source (iron plate = 1 ore, not lava via a
        # foundry); items without one (molten iron, plastic...) take the cheapest alternative
        options = [r for r in makers[name] if r["name"] == name] or makers[name]
        for r in options:
            total, ok = 0.0, True
            for i in r.get("ingredients", []):
                c = cost(i["name"], i.get("type") == "fluid")
                if c is None:
                    ok = False
                    break
                total += i["amount"] * c
            if ok and (best is None or total / yield_of(r, name) < best):
                best = total / yield_of(r, name)
                best_recipe = r
        visiting.discard(name)
        if best is None:
            return None
        memo[name] = best
        source[name] = best_recipe
        return best

    def raw_cost(name, is_fluid=False):
        return cost(name, is_fluid) or 0.0

    def source_recipe(name):
        """The recipe raw_cost treats as making `name` (None for mined or recipe-less items)."""
        cost(name)
        return source.get(name)

    raw_cost.source = source_recipe
    return raw_cost


def pick_machine(categories, machines, exclude_recycling=True):
    """Best machine for a recipe: `categories` is its category list (a lone string works too);
    any machine that handles one of them can craft it."""
    cats = {categories} if isinstance(categories, str) else set(categories or ["crafting"])
    candidates = [m for m in machines if cats & m["categories"] and (not exclude_recycling or "recycling" not in m["name"])]
    if not candidates:
        return None
    candidates.sort(key=lambda m: (m["base_prod"], m["slots"]), reverse=True)
    return candidates[0]


def best_split(machine, recipe_allows_prod, q_eff, p_eff):
    slots = machine["slots"]
    prod_options = range(slots + 1) if (machine["allows_prod_modules"] and recipe_allows_prod) else [0]
    for n_prod in prod_options:
        n_qual = slots - n_prod
        p = machine["base_prod"] + n_prod * p_eff
        q = n_qual * q_eff
        yield n_qual, n_prod, p, q


def research_bonus(recipe_name, args):
    label = RESEARCH_RECIPES.get(recipe_name)
    if label is None:
        return 0.0, False
    if label == "uncapped":
        return args.scrap_research / 100.0, True
    return args.research / 100.0, False


def apply_cap(p, extra, uncapped):
    total = p + extra
    if uncapped:
        return total
    return min(total, PROD_CAP)


SURFACE_NAMES = {"space-platform": "Space Platform"}   # anything else: capitalized prototype name


def build_surface_index(raw):
    """Display name -> surface properties (pressure, magnetic-field, gravity...) for every
    planet and the space platform, with the game's defaults filled in for properties a
    surface doesn't set (Nauvis sets almost none: it IS the defaults)."""
    defaults = {n: p.get("default_value", 0) for n, p in raw.get("surface-property", {}).items()}
    out = {}
    for kind in ("planet", "surface"):
        for name, e in raw.get(kind, {}).items():
            props = dict(defaults)
            props.update(e.get("surface_properties") or {})
            out[SURFACE_NAMES.get(name, name.capitalize())] = props
    return out


def allowed_surfaces(recipe, surfaces):
    """Surfaces whose properties satisfy the recipe's surface_conditions -- authoritative,
    from the dump: e.g. electromagnetic-plant needs magnetic-field >= 99 (Fulgora only),
    the turbo belts need pressure == 4000 (Vulcanus only). None = no surface data, so
    unrestricted."""
    if surfaces is None:
        return None
    conditions = recipe.get("surface_conditions") or []
    return [name for name, props in surfaces.items()
            if all(c.get("min", -float("inf")) <= props.get(c["property"], 0) <= c.get("max", float("inf"))
                   for c in conditions)]


def guess_hosts_and_imports(ing_items, allowed=None):
    """ing_items: the raw ingredient list (with 'type' and 'name') of ONE recipe.
    allowed: surfaces the recipe's surface_conditions permit (allowed_surfaces()), or None.
    Returns (host_options, import_planets):
      host_options   -- list of (location, size_penalty) this loop could be physically built at.
                         Forced by any planet-exclusive FLUID ingredient. A 'Space Platform'
                         alternative is offered only if every forcing fluid can be barreled
                         (molten metal/magma can't be barreled at all, so those force a true
                         single-planet host with no platform fallback). Then narrowed to the
                         surfaces the recipe itself is allowed on.
      import_planets -- set of planets whose SOLID ingredients need to be shipped in
                         (excluded if that planet is also the chosen host, since it's local then).
    """
    options, import_planets = _fluid_hosts_and_imports(ing_items)
    if allowed is None:
        return options, import_planets
    if options[0][0] == ANY_PLANET:
        planets = [s for s in allowed if s != "Space Platform"]
        if len(planets) == len(_ALL_PLANETS):
            return options, import_planets
        hosts = planets or ["Space Platform"]   # e.g. gravity 0: platform-only recipes
        return [(s, HOST_SIZE_PENALTY.get(s, 1.0)) for s in hosts], import_planets
    narrowed = [o for o in options if o[0] in allowed]
    if not narrowed:
        # fluid lock and surface conditions disagree -- flag it, like conflicting fluid locks
        needs = ", ".join(allowed) or "nowhere"
        narrowed = [(f"{options[0][0]} fluid, but recipe needs {needs}!", 1.0)]
    return narrowed, import_planets


ANY_PLANET = "any planet (no fluid lock)"
_ALL_PLANETS = ("Nauvis", "Vulcanus", "Gleba", "Fulgora", "Aquilo")


def _fluid_hosts_and_imports(ing_items):
    fluid_hosts = set()
    all_barrelable = True
    for i in ing_items:
        if i.get("type") != "fluid":
            continue
        for sig, (planet, barrelable) in HOST_FLUID_SIGNATURES.items():
            if sig in i["name"]:
                fluid_hosts.add(planet)
                all_barrelable = all_barrelable and barrelable

    import_planets = set()
    for i in ing_items:
        if i.get("type") != "item":
            continue
        for sig, planet in IMPORT_ITEM_SIGNATURES.items():
            if sig in i["name"]:
                import_planets.add(planet)

    if not fluid_hosts:
        return [(ANY_PLANET, 1.0)], import_planets
    if len(fluid_hosts) > 1:
        # conflicting fluids from different planets in one recipe -- flag, don't guess further
        return [(" + ".join(sorted(fluid_hosts)) + " (multiple fluid locks!)", 1.0)], import_planets
    host_planet = next(iter(fluid_hosts))
    options = [(host_planet, HOST_SIZE_PENALTY.get(host_planet, 1.0))]
    if all_barrelable:
        options.append(("Space Platform", HOST_SIZE_PENALTY.get("Space Platform", 1.0)))
    return options, import_planets


def find_ingredient_candidates(item, recipes, surfaces=None):
    by_name = {r["name"]: r for r in recipes}
    out = []
    for r in recipes:
        ing_items = r.get("ingredients", [])
        ing_names = {i["name"] for i in ing_items if i.get("type") == "item"}
        if item not in ing_names:
            continue
        rec_name = r["name"] + "-recycling"
        rec = by_name.get(rec_name)
        if not rec:
            continue
        res_names = {x["name"] for x in rec.get("results", [])}
        if item not in res_names:
            continue
        if r["name"] == item:
            continue
        w_in = sum(i["amount"] for i in ing_items if i["name"] == item)
        n_out = sum(x["amount"] for x in r["results"] if x["name"] == r["name"])
        allow_prod = bool(r.get("allow_productivity"))
        host_options, imports = guess_hosts_and_imports(ing_items, allowed_surfaces(r, surfaces))
        craft_time = r.get("energy_required") or 0.5
        recycle_time = rec.get("energy_required") or 0.5
        out.append(dict(mode="ingredient", name=r["name"], category=r["categories"], w_in=w_in,
                         n_out=n_out, allow_prod=allow_prod, host_options=host_options, imports=imports,
                         craft_time=craft_time, recycle_time=recycle_time, ingredients=ing_items))
    return out


def find_self_candidate(item, recipes, surfaces=None):
    by_name = {r["name"]: r for r in recipes}
    r = by_name.get(item)
    rec = by_name.get(item + "-recycling")
    if rec is None:
        return None
    if r is None:
        return find_recycle_only_candidate(item, rec, surfaces)
    ing_items = r.get("ingredients", [])
    ing_names = {i["name"] for i in ing_items if i.get("type") == "item"}
    res_names = {x["name"] for x in rec.get("results", [])}
    returns_ingredients = bool(res_names & ing_names) and item not in res_names
    returns_self = item in res_names
    n_out = sum(x["amount"] for x in r["results"] if x["name"] == item)
    allow_prod = bool(r.get("allow_productivity"))
    host_options, imports = guess_hosts_and_imports(ing_items, allowed_surfaces(r, surfaces))
    craft_time = r.get("energy_required") or 0.5
    recycle_time = rec.get("energy_required") or 0.5
    return dict(mode="self", name=r["name"], category=r["categories"], n_out=n_out,
                allow_prod=allow_prod, host_options=host_options, imports=imports,
                returns_ingredients=returns_ingredients, returns_self=returns_self,
                craft_time=craft_time, recycle_time=recycle_time, ingredients=ing_items)


def find_detour(item, r, rec, recipes_by_name):
    """A recipe that turns `item` 1:1 into another item (its ONLY ingredient, same count out)
    whose recycling gives back exactly what recycling `item` gives (hazard concrete). Chaining
    it after the base recipe adds a quality roll without any loss. Returns the recipe or None;
    the first match, if several."""
    want = {(x["name"], x["amount"]) for x in rec.get("results", [])}
    for v in recipes_by_name.values():
        ing = v.get("ingredients", [])
        if v["name"] == item or len(ing) != 1 or ing[0].get("name") != item or ing[0].get("type") != "item":
            continue
        res = v.get("results", [])
        if len(res) != 1 or res[0]["name"] != v["name"] or res[0]["amount"] != ing[0]["amount"]:
            continue
        vrec = recipes_by_name.get(v["name"] + "-recycling")
        if vrec and {(x["name"], x["amount"]) for x in vrec.get("results", [])} == want:
            return v
    return None


def find_detour_candidate(item, recipes, surfaces=None):
    """The self candidate plus its detour stage (see find_detour), or None."""
    by_name = {r["name"]: r for r in recipes}
    r, rec = by_name.get(item), by_name.get(item + "-recycling")
    if r is None or rec is None:
        return None
    c = find_self_candidate(item, recipes, surfaces)
    if c is None or c["returns_self"] or not c["returns_ingredients"]:
        return None
    v = find_detour(item, r, rec, by_name)
    if v is None:
        return None
    vrec = by_name[v["name"] + "-recycling"]
    c.update(detour=v["name"], detour_category=v["categories"], detour_allow_prod=bool(v.get("allow_productivity")),
             detour_n=v["results"][0]["amount"], detour_time=v.get("energy_required") or 0.5,
             recycle_time=vrec.get("energy_required") or 0.5)
    return c


def find_recycle_only_candidate(item, rec, surfaces=None):
    """Item with no recipe of its own name (uranium-235 comes from uranium-processing and
    kovarex) whose recycling returns the item itself: the only self loop is recyclers alone --
    normal items in, everything below legendary recycled again. None if recycling it gives
    something else."""
    if item not in {x["name"] for x in rec.get("results", [])}:
        return None
    ing_items = [dict(type="item", name=item, amount=1)]
    host_options, imports = guess_hosts_and_imports(ing_items, allowed_surfaces(rec, surfaces))
    return dict(mode="self", name=item, category=None, n_out=1, allow_prod=False,
                host_options=host_options, imports=imports,
                returns_ingredients=False, returns_self=True, recycle_only=True,
                craft_time=rec.get("energy_required") or 0.5,
                recycle_time=rec.get("energy_required") or 0.5, ingredients=ing_items)


def find_base_recipe(item, recipes):
    for r in recipes:
        if r["name"] == item:
            return r
    return None


# Beacon assumptions (per user). How many beacons reach a crafter is a layout puzzle, so the
# tool doesn't count beacons: it assumes a number IN RANGE of every crafter, which the
# planner lets you change -- 8 around a 3x3 or 4x4 building, 10 around a 5x5, and 3 on
# Aquilo, where heating makes dense beacon packing impractical. Only applied to machines
# with 0 quality modules (an all-productivity craft stage), since speed modules in beacons
# would cut into any quality chance otherwise.
BEACONS_IN_RANGE = 8
BEACONS_IN_RANGE_5X5 = 10
BEACONS_IN_RANGE_AQUILO = 3
BEACON_SLOTS = 2
# The ranking assumes legendary beacons: distribution_effectivity 1.5 + 0.2 per quality
# level (legendary is level 5), and 480kW * beacon_power_usage_multiplier (1/6).
BEACON_DIST_EFFECTIVITY = 2.5
BEACON_POWER_W = 480e3 / 6


def default_beacons(machine, host):
    """Beacons assumed in range of each crafter, see BEACONS_IN_RANGE."""
    if host == "Aquilo":
        return BEACONS_IN_RANGE_AQUILO
    return BEACONS_IN_RANGE_5X5 if machine["size"] >= 5 else BEACONS_IN_RANGE


def beacon_eligible(n_qual, n_prod):
    return n_qual == 0 and n_prod > 0


# Size estimate (per user, deliberately NOT a real layout solver -- "if we want to do
# better than an estimation, we need to actually build and test the factory"):
# category -> (h, v_base). v_base already includes a +3 tile allowance for input/output
# infrastructure around the building footprint.
SIZE_CATEGORIES = {
    "electromagnetic-plant": (4, 4 + 3),
    "foundry": (5, 5 + 3), "cryogenic-plant": (5, 5 + 3), "oil-refinery": (5, 5 + 3),
    "assembling-machine-3": (3, 3 + 3), "biochamber": (3, 3 + 3), "chemical-plant": (3, 3 + 3),
}
RECYCLER_H, RECYCLER_V = 2, 4 + 3


def beacon_v_addition(h, beacons):
    if beacons == 0:
        return 0.0
    if beacons == 1 and h != 5:   # a single beacon is usually "free" next to a 5-wide building
        return 1.0
    if beacons <= 4:
        return 1.0 + 0.75
    return 1.0 + 1.5   # a full ring, 8 around a 3x3 or 10 around a 5x5


def estimate_size(machine_name, count, beacons):
    h, v = SIZE_CATEGORIES.get(machine_name, (3, 3 + 3))  # unknown machine -> assume 3-wide
    v += beacon_v_addition(h, beacons)
    return count * v * h


def recycler_size(count):
    return count * RECYCLER_V * RECYCLER_H


# Power estimate. Module consumption effects don't scale with module quality (from
# data-raw-dump: productivity-module-3 +80%, speed-module-3 +70%, quality-module-3 none),
# and a machine's total consumption can't drop below 20% of its base usage.
PROD_MODULE_CONSUMPTION = 0.8
SPEED_MODULE_CONSUMPTION = 0.7
MIN_CONSUMPTION = 0.2
MIN_SPEED = 0.2   # same -80% floor applies to the speed bonus (e.g. 8 productivity modules)
# Burner crafters (the biochamber, 500kW of nutrients) are counted as power too. Nutrients
# spoil in the inserters/belts, so ~20% extra -- the user's estimate, which roughly offsets
# the electric machines' idle drain that isn't counted either.
BURNER_SPOILAGE_FACTOR = 1.2
# Beacons are shared between neighbouring crafters, so their real count depends on the
# layout (one crafter needs 8, a 2x4 block of crafters 21). Power only needs a rough number:
# ~2 beacons per crafter (never more than reach each one).
BEACONS_PER_CRAFTER_FOR_POWER = 2


def beacon_reach(beacons):
    """Module-equivalents n beacons transmit to one machine: each beacon's modules count
    distribution_effectivity / sqrt(n) times, so n of them add up to effectivity * sqrt(n)."""
    return BEACON_DIST_EFFECTIVITY * beacons ** 0.5 * BEACON_SLOTS if beacons > 0 else 0.0


def modules_for_target_rate(c_arr, S_arr, R_arr, w_in, machine, craft_time,
                             n_qual, n_prod, recycler, recycle_time,
                             legendary_real_rate, target_rate=60.0, beacons=BEACONS_IN_RANGE,
                             speed_effect=1.25):
    """Machine/module counts, power and a rough size estimate, scaled to a TARGET LEGENDARY
    OUTPUT RATE (items/s), not raw slot counts per machine. Speed effects add up (modules:
    -5%/quality, -15%/productivity; beacons: see beacon_reach) and are floored at the game's
    -80% minimum, like MIN_CONSUMPTION -- no legendary-building speed bonus, since that
    multiplies every candidate equally and cancels out of the RELATIVE ranking. `beacons`
    (in range of each crafter, see default_beacons) only applies to an all-productivity
    craft stage; speed_effect is one speed module's bonus at the chosen module quality.
    Returns a dict; craft_machines/recycle_machines are per-tier lists (exact, fractional).
    It also carries the per-machine inputs the web planner needs to redo the crafter, power
    and area numbers for another beacon count or beacon quality (planner.js mirrors this).
    power_w counts a burner crafter's fuel as power, see BURNER_SPOILAGE_FACTOR."""
    if legendary_real_rate <= 0:
        return None
    scale = target_rate / legendary_real_rate
    eligible = beacon_eligible(n_qual, n_prod)
    beacons = beacons if eligible else 0
    module_speed = -n_qual * 0.05 - n_prod * 0.15
    craft_speed = machine["speed"] * max(MIN_SPEED, 1 + module_speed + beacon_reach(beacons) * speed_effect)
    max_crafts_per_sec = craft_speed / craft_time
    craft_by_tier = c_arr * scale / max_crafts_per_sec
    craft_machines = craft_by_tier.sum()
    recycle_speed = recycler["speed"] * max(MIN_SPEED, 1 - recycler["slots"] * 0.05)
    max_recycled_per_sec = recycle_speed / recycle_time
    recycle_by_tier = R_arr * scale / max_recycled_per_sec
    recycle_machines = recycle_by_tier.sum()
    quality_modules = craft_machines * n_qual + recycle_machines * recycler["slots"]
    prod_modules = craft_machines * n_prod
    beacon_count = craft_machines * min(BEACONS_PER_CRAFTER_FOR_POWER, beacons)
    size = estimate_size(machine["name"], craft_machines, beacons) + recycler_size(recycle_machines)
    module_consumption = n_prod * PROD_MODULE_CONSUMPTION
    consumption = 1 + module_consumption + beacon_reach(beacons) * SPEED_MODULE_CONSUMPTION
    crafter_base_w = machine["energy"] * (1 if machine["electric"] else BURNER_SPOILAGE_FACTOR)
    crafter_w = crafter_base_w * max(MIN_CONSUMPTION, consumption)
    power_w = craft_machines * crafter_w + recycle_machines * recycler["energy"] + beacon_count * BEACON_POWER_W
    h, v = SIZE_CATEGORIES.get(machine["name"], (3, 3 + 3))
    return dict(modules_needed=quality_modules + prod_modules, quality_modules=quality_modules,
                prod_modules=prod_modules, beacons_in_range=beacons, beacon_eligible=eligible,
                size=size, power_w=power_w, craft_speed=craft_speed, recycle_speed=recycle_speed,
                craft_machines=craft_by_tier.tolist(), recycle_machines=recycle_by_tier.tolist(),
                # crafters per tier at 100% speed, before any module or beacon effect
                craft_machines_base=(c_arr * scale * craft_time / machine["speed"]).tolist(),
                module_speed=module_speed, module_consumption=module_consumption,
                crafter_base_w=crafter_base_w, recycler_w=recycler["energy"],
                craft_h=h, craft_v=v, recycler_tiles=RECYCLER_H * RECYCLER_V)


def loop_flows(c, item, ext_in, c_arr, S_arr, R_arr, I_arr, legendary_real_rate,
               out_per_craft, ret_per_item, q_craft, q_rec):
    """Per-tier flows and the loop's external inputs/outputs, per 1 legendary item/s.
    Item ingredients enter as whole normal-quality sets (the recycler hands the rest back);
    fluids have no quality and aren't returned, so every craft at every tier consumes them.
    In an ingredient loop the recycled legendary sets also yield the recipe's OTHER item
    ingredients at legendary quality -- a by-product, reported with target=False.
    craft_edges[s][t] / recycle_edges[s][t]: what tier-s crafters / recyclers produce at
    tier t (items / ingredient sets, or items for a decay loop), for the flowchart."""
    scale = 1.0 / legendary_real_rate
    craft_edges = c_arr[:, None] * out_per_craft * transition(q_craft) * scale
    recycle_edges = R_arr[:, None] * ret_per_item * transition(q_rec) * scale
    sets_in = ext_in * scale
    crafts = c_arr.sum() * scale
    inputs = []
    for i in c["ingredients"]:
        if i.get("type") == "fluid":
            inputs.append(dict(name=i["name"], type="fluid", amount=i["amount"], rate=i["amount"] * crafts))
        else:
            inputs.append(dict(name=i["name"], type="item", amount=i["amount"], rate=i["amount"] * sets_in))
    outputs = []
    if c["mode"] == "ingredient":
        legendary_sets = I_arr[-1] * scale
        for i in c["ingredients"]:
            if i.get("type") == "item":
                outputs.append(dict(name=i["name"], rate=i["amount"] * legendary_sets, target=i["name"] == item))
    else:
        outputs.append(dict(name=item, rate=1.0, target=True))
    kind = "extract" if c["mode"] == "ingredient" else ("decay" if c.get("returns_self") else "self")
    return dict(kind=kind, recycle_only=c.get("recycle_only", False), crafts=(c_arr * scale).tolist(), items=(S_arr * scale).tolist(),
                recycled=(R_arr * scale).tolist(), returned=(I_arr * scale).tolist(),
                craft_edges=craft_edges.tolist(), recycle_edges=recycle_edges.tolist(),
                inputs=inputs, outputs=outputs)


def detour_flows(c, det, D_arr, H_arr, legendary_real_rate, recycler, args):
    """The detour stage of a detour loop, per 1 legendary item/s: items into the detour
    crafter per tier (D), what it makes (H), its crafters per tier at 100% speed and at its
    module speed, and the quality edges (tier in -> tier out)."""
    scale = 1.0 / legendary_real_rate
    machine = det["machine"]
    speed = machine["speed"] * max(MIN_SPEED, 1 - det["n_qual"] * 0.05 - det["n_prod"] * 0.15)
    crafts = D_arr / c["detour_n"] * scale
    edges = D_arr[:, None] * (1 + det["p"]) * transition(det["q"]) * scale
    return dict(detour=c["detour"], detour_machine=machine["name"], detour_n_qual=det["n_qual"],
                detour_n_prod=det["n_prod"], detour_p=det["p"], detour_q=det["q"],
                detour_crafts=crafts.tolist(), detour_items_in=(D_arr * scale).tolist(),
                detour_items=(H_arr * scale).tolist(), detour_edges=edges.tolist(),
                detour_machines=(crafts * c["detour_time"] / speed).tolist(),
                detour_machines_base=(crafts * c["detour_time"] / machine["speed"]).tolist(),
                detour_craft_speed=speed, detour_crafter_w=machine["energy"] * (1 if machine["electric"] else BURNER_SPOILAGE_FACTOR),
                detour_electric=machine["electric"],
                detour_h=SIZE_CATEGORIES.get(machine["name"], (3, 3 + 3))[0],
                detour_v=SIZE_CATEGORIES.get(machine["name"], (3, 3 + 3))[1],
                detour_recycle_time=c["recycle_time"])


def add_detour_cost(per_unit, flows):
    """Fold the detour crafters into the loop's module, size and power totals (all per 1
    legendary item/s, like the rest of per_unit)."""
    n = sum(flows["detour_machines"])
    per_unit["detour_machine_count"] = n
    per_unit["modules_needed"] += n * (flows["detour_n_qual"] + flows["detour_n_prod"])
    per_unit["quality_modules"] += n * flows["detour_n_qual"]
    per_unit["prod_modules"] += n * flows["detour_n_prod"]
    per_unit["size"] += estimate_size(flows["detour_machine"], n, 0)
    consumption = 1 + flows["detour_n_prod"] * PROD_MODULE_CONSUMPTION
    per_unit["power_w"] += n * flows["detour_crafter_w"] * max(MIN_CONSUMPTION, consumption)


def evaluate_candidate(c, item, machines, recycler, q_rec, args):
    recycle_only = c.get("recycle_only", False)
    # a recycle-only loop has no crafter; the recycler stands in so the machine maths is
    # just zero crafters (see modules_for_target_rate)
    machine = recycler if recycle_only else pick_machine(c["category"], machines)
    if machine is None:
        return None
    research_extra, uncapped = research_bonus(c["name"], args)

    det = None
    det_arrays = None
    if c.get("detour"):
        det_machine = pick_machine(c["detour_category"], machines)
        if det_machine is None:
            return None
        det_extra, det_uncapped = research_bonus(c["detour"], args)
        # no productivity modules unless the detour recipe takes them; all slots on quality
        n_q_d, n_p_d, p_d, q_d = max(best_split(det_machine, c["detour_allow_prod"], args.quality_effect,
                                                 args.prod_effect), key=lambda x: x[3] * 1000 + x[2])
        p_d = apply_cap(p_d, det_extra, det_uncapped) if det_extra else p_d
        det = dict(machine=det_machine, n_qual=n_q_d, n_prod=n_p_d, p=p_d, q=q_d)

    splits = [(0, 0, 0.0, 0.0)] if recycle_only else best_split(
        machine, c["allow_prod"], args.quality_effect, args.prod_effect)
    best = None
    for n_qual, n_prod, p_raw, q_craft in splits:
        p_total = apply_cap(p_raw, research_extra, uncapped) if research_extra else p_raw
        n_out = c["n_out"]
        w_in = c.get("w_in", 1.0)

        out_per_craft = n_out * (1 + p_total)
        if c["mode"] == "ingredient":
            ret_per_item = 0.25 / n_out
            ext_in, leg, c_arr, S_arr, R_arr, I_arr = solve(1.0, out_per_craft, ret_per_item, q_craft, q_rec,
                                                             recycle_top=True, detail=True)
            legendary_real_rate = leg * w_in
        elif c["returns_self"]:
            ret_per_item = 0.25   # items back per item recycled
            ext_in, leg, c_arr, S_arr, R_arr, I_arr = solve_self_decay(p_total, q_craft, q_rec,
                                                                        n_out=n_out, detail=True,
                                                                        craft=not recycle_only)
            legendary_real_rate = leg
        elif det:
            ret_per_item = 0.25 / n_out
            ext_in, leg, c_arr, S_arr, D_arr, R_arr, I_arr = solve_detour(
                out_per_craft, ret_per_item, det["p"], q_craft, det["q"], q_rec)
            legendary_real_rate = leg
            det_arrays = D_arr
        else:
            ret_per_item = 0.25 / n_out
            ext_in, leg, c_arr, S_arr, R_arr, I_arr = solve(1.0, out_per_craft, ret_per_item, q_craft, q_rec,
                                                             recycle_top=False, detail=True)
            legendary_real_rate = leg

        if leg <= 0:
            continue
        ratio = ext_in / leg
        if best is None or ratio < best[0]:
            best = (ratio, machine["name"], n_qual, n_prod, p_total, q_craft,
                     c_arr, S_arr, R_arr, I_arr, ext_in, w_in, legendary_real_rate,
                     out_per_craft, ret_per_item, det_arrays)

    if best is None:
        return None
    (ratio, mach, nq, npth, p_, q_, c_arr, S_arr, R_arr, I_arr, ext_in, w_in, legendary_real_rate,
     out_per_craft, ret_per_item, det_arrays) = best
    flows = loop_flows(c, item, ext_in, c_arr, S_arr, R_arr, I_arr, legendary_real_rate,
                       out_per_craft, ret_per_item, q_, q_rec)
    if det:
        flows.update(detour_flows(c, det, det_arrays, R_arr, legendary_real_rate, recycler, args))
    rows = []
    for host, size_penalty in c["host_options"]:
        imports = set(c["imports"])
        if host in imports:
            imports.discard(host)  # local, not an import, if that's where you're building

        # measured per 1 legendary item/s: everything is linear, so callers just scale it
        per_unit = modules_for_target_rate(
            c_arr, S_arr, R_arr, w_in, machine, c["craft_time"],
            nq, npth, recycler, c["recycle_time"],
            legendary_real_rate, target_rate=1.0, beacons=default_beacons(machine, host),
            speed_effect=args.speed_effect)
        if per_unit is None:
            continue
        per_unit.update(flows)
        if det:
            add_detour_cost(per_unit, flows)
        modules_needed = per_unit["modules_needed"] * SCORE_RATE
        size = per_unit["size"] * SCORE_RATE
        power_w = per_unit["power_w"] * SCORE_RATE

        rows.append(dict(ratio=ratio, machine=mach, n_qual=nq, n_prod=npth, p=p_, q=q_,
                          modules_needed=modules_needed, size=size, power_w=power_w,
                          host=host, size_penalty=size_penalty,
                          imports=imports, mode=c["mode"], name=c["name"], complexity=2 if det else 1, detour=c.get("detour"),
                          craft_time=c["craft_time"], recycle_time=c["recycle_time"],
                          machine_electric=machine["electric"], recycler_slots=recycler["slots"],
                          q_rec=q_rec, per_unit=per_unit))
    return rows


# Target legendary output rate (items/s) the module/size/power terms of the score and the
# CLI table are measured at.
SCORE_RATE = 60.0

SCORE_HELP = """
Composite score (lower is better), weights are placeholders for you to tune:

    effective_size = size * host_size_penalty    (Aquilo 3x, Space Platform 1.2x, else 1x)

    score = w_ratio       * (raw_input / best_raw_input)
          + w_modules     * modules_needed
          + w_complexity  * complexity ** complexity_exponent
          + w_space       * effective_size
          + w_power       * power_MW

raw_input (raw items behind all normal-quality inputs per legendary item, see make_raw_cost)
and modules_needed/size/power are computed per candidate+host at a 60-items/s target rate
(see modules_for_target_rate / estimate_size). size is a planning estimate, not a real
layout solver -- it assumes a fixed number of legendary beacons in range of every crafter
in an all-productivity (0 quality module) craft stage (8, 10 around 5x5 buildings, 3 on
Aquilo), and a fixed footprint+infrastructure
tile allowance per machine type ("if we want to do better than an estimation, we need to
actually build and test the factory -- too many factors"). power is electric only, from
the machines' base usage plus module/beacon consumption effects (see PROD_MODULE_CONSUMPTION
and friends); it's off (w_power=0) by default. Tune the --w-* flags against your own
judgement call on which solution "feels" right; a later version could do this by letting
you vote on proposed solutions and fitting the weights to match.
"""

# Shared by the CLI flags and the web UI, so both rank things the same way by default.
DEFAULT_OPTIONS = dict(
    quality_effect=0.0625, prod_effect=0.25, speed_effect=1.25, research=200.0, scrap_research=200.0,
    w_ratio=1.0, w_modules=0.0005, w_complexity=0.1, complexity_exponent=2.0,
    w_power=0.0, w_space=0.0002,
)


# The four bars of the ranking (lower is better): resources, area, power, quality modules.
BARS = dict(input=lambda r: r["raw_input"],
            area=lambda r: (r["per_unit"]["size"] + (r.get("supply") or {"size": 0.0})["size"]) * r["size_penalty"],
            power=lambda r: r["per_unit"]["power_w"] + (r.get("supply") or {"power_w": 0.0})["power_w"],
            quality_modules=lambda r: r["per_unit"]["quality_modules"])


def analyze(item, recipes, machines, recycler, args, surfaces=None, raw_cost=None, supply=None,
            include_supply=False, mixes=False):
    """Every viable loop for `item`, best score first (an empty list if there's none).
    args needs the DEFAULT_OPTIONS fields. Each row is a plain dict; row["per_unit"] holds
    machine/module/power/flow numbers per 1 legendary item/s. surfaces (build_surface_index)
    restricts hosts to where each recipe's surface_conditions allow it; None = unrestricted.
    raw_cost (make_raw_cost) prices every normal-quality input in raw items, so loops that
    need different extra ingredients rank on what they really consume (row["raw_input"], per
    legendary item); without it only recipes with no mined-resource info are used.
    supply (supply.make_supply) adds row["supply"], the machines that produce the normal-quality
    inputs from mined resources; with include_supply their area and power also count in the
    row's size and power_w (so in the score), making loops that eat different intermediates
    comparable on the whole chain. mixes adds the best mixed route(s) of network.network_rows."""
    raw_cost = raw_cost or make_raw_cost(recipes)
    q_rec = recycler["slots"] * args.quality_effect

    raw_candidates = find_ingredient_candidates(item, recipes, surfaces)
    self_c = find_self_candidate(item, recipes, surfaces)
    if self_c is not None:
        raw_candidates.append(self_c)
    detour_c = find_detour_candidate(item, recipes, surfaces)
    if detour_c is not None:
        raw_candidates.append(detour_c)

    results = []
    for c in raw_candidates:
        if c["mode"] == "self" and not c["returns_ingredients"] and not c["returns_self"]:
            continue  # no recycling path at all, skip
        rows = evaluate_candidate(c, item, machines, recycler, q_rec, args)
        if rows is None:
            continue
        results.extend(rows)

    if not results:
        return []

    def annotate(r):
        if "raw_input" not in r:
            for i in r["per_unit"]["inputs"]:
                i["raw"] = i["rate"] * raw_cost(i["name"], i["type"] == "fluid")   # raw items this input stands for
            r["raw_input"] = sum(i["raw"] for i in r["per_unit"]["inputs"])
        if supply is not None:
            r["supply"] = supply.scale(r["per_unit"]["inputs"], r["host"])
            # the row's size is multiplied by its own host penalty later; the inputs' host may differ
            r["supply"]["size"] *= r["supply"]["penalty"] / r["size_penalty"]
            if include_supply:
                r["size"] += r["supply"]["size"] * SCORE_RATE
                r["power_w"] += r["supply"]["power_w"] * SCORE_RATE
                # with the chain counted, resources are what it really mines or imports, productivity
                # and the surface's recipes included, not the plain recipe expansion
                r["raw_input_plain"] = r["raw_input"]
                r["raw_input"] = r["supply"]["mined"]

    def rank(results):
        best_ratio = min(r["raw_input"] for r in results if r["raw_input"] > 0) if any(r["raw_input"] > 0 for r in results) else 1.0
        for r in results:
            r["effective_size"] = r["size"] * r["size_penalty"]
            r["score"] = (args.w_ratio * (r["raw_input"] / best_ratio)
                          + args.w_modules * r["modules_needed"]
                          + args.w_complexity * (r["complexity"] ** args.complexity_exponent)
                          + args.w_space * r["effective_size"]
                          + args.w_power * r["power_w"] / 1e6)
        results.sort(key=lambda r: r["score"])
        min_modules = min(r["modules_needed"] for r in results)
        min_size = min(r["effective_size"] for r in results)
        for r in results:
            tags = []
            if r is results[0]:
                tags.append("BEST SCORE")
            if r["raw_input"] == best_ratio:
                tags.append("BEST RESOURCE")
            if r["modules_needed"] == min_modules:
                tags.append("FEWEST MODULES")
            if r["effective_size"] == min_size:
                tags.append("SMALLEST")
            r["tags"] = tags
            r["vs_best"] = r["raw_input"] / best_ratio

    for r in results:
        annotate(r)
    rank(results)
    if mixes:
        import network   # lazy: network imports this module
        extra = network.network_rows(item, results, recipes, machines, recycler, args, raw_cost, surfaces,
                                     supply, include_supply)
        for r in extra:
            annotate(r)
        # keep a mixed route only if it wins a bar by a margin (the other rows already cover the
        # rest) and no other row is at least as good on all four bars
        floor = {k: min(f(r) for r in results) for k, f in BARS.items()}
        pool = results + [r for r in extra if any(f(r) < 0.97 * floor[k] for k, f in BARS.items())]
        vals = {id(r): [f(r) for f in BARS.values()] for r in pool}

        def beaten(r):
            a = vals[id(r)]
            return any(o is not r and all(y <= x * (1 + 1e-9) for x, y in zip(a, vals[id(o)]))
                       and any(y < x * (1 - 1e-9) for x, y in zip(a, vals[id(o)])) for o in pool)
        results.extend(r for r in pool[len(results):] if not beaten(r))
        rank(results)
    return results


def main():
    p = argparse.ArgumentParser(description="Find the best legendary-quality upcycling loop for an item.",
                                 epilog=SCORE_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("item")
    p.add_argument("--chain", action="store_true")
    p.add_argument("--intermediates", action="store_true",
                   help="count the machines that make the normal-quality inputs from mined resources")
    for opt, default in DEFAULT_OPTIONS.items():
        p.add_argument("--" + opt.replace("_", "-"), type=float, default=default)
    args = p.parse_args()

    recipes, raw = load_data()
    machines = build_machine_index(raw)
    recycler = next(m for m in machines if m["name"] == "recycler")
    q_rec = recycler["slots"] * args.quality_effect

    import supply as supply_mod
    raw_cost = make_raw_cost(recipes, build_resource_index(raw))
    results = analyze(args.item, recipes, machines, recycler, args, build_surface_index(raw), raw_cost,
                      supply_mod.make_supply(recipes, raw, machines, raw_cost, build_surface_index(raw)), args.intermediates)
    if not results:
        print(f"No viable craft+recycle loop found for '{args.item}'.")
        sys.exit(0)

    print(f"Best routes to legendary '{args.item}' (recycler: {recycler['slots']} quality modules, q_rec={q_rec:.4f}):\n")
    print(f"{'recipe':<22} {'mode':<10} {'machine':<18} {'Q/P':<8} {'raw/leg':>9} {'vs best':>8} "
          f"{'mods@60/s':>9} {'tiles@60/s':>10} {'MW@60/s':>8} {'host':<16} {'pen':>4} {'imports':<18} {'score':>8}")
    for r in results:
        vs_best = f"{r['vs_best']*100:.0f}%"
        imports = ",".join(sorted(r["imports"])) if r["imports"] else "-"
        name_mode = f"{r['name']}" + (f" +{r['detour']}" if r.get("detour") else "")
        qp_str = f"{r['n_qual']}Q{r['n_prod']}P"
        print(f"{name_mode:<22} {r['mode']:<10} {r['machine']:<18} {qp_str:<8} "
              f"{r['raw_input']:>9.1f} {vs_best:>8} {r['modules_needed']:>9.1f} {r['effective_size']:>10.0f} "
              f"{r['power_w']/1e6:>8.1f} {r['host']:<16} {r['size_penalty']:>4.1f} {imports:<18} {r['score']:>8.3f}"
              + (f"   [{', '.join(r['tags'])}]" if r["tags"] else ""))

    print(SCORE_HELP)


if __name__ == "__main__":
    main()
