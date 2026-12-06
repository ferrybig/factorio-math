"""Supply chain for normal-quality inputs: the machines, tiles and power that turn mined
resources into an item, so a loop's cost includes the intermediates it eats (plates,
circuits...) and not only the final recipe.

Without a host every item is made the way quality_tool.make_raw_cost prices it (same recipe
pick). With a host (a surface name) the pick follows what that surface offers, see host_sources.
Machines run at 100% crafting
speed of the best machine for the recipe, no modules and no beacons: the point is a comparable
estimate of how much factory an input needs, not a tuned build. Mined items come from drills
(big mining drill if the resource needs it, else electric), fluids without a recipe are free
(pumped), anything else with no recipe is an import with no machines. Side products and
byproducts are ignored, like in make_raw_cost; a machine's own base productivity (foundry
+50%) is counted. Everything is linear, so plan(name) is per 1 item/s and callers scale it.
"""
import quality_tool as qt


def build_drill_index(raw):
    drills = []
    for name, e in raw.get("mining-drill", {}).items():
        if not e.get("module_slots") or (e.get("energy_source") or {}).get("type") != "electric":
            continue
        (x0, y0), (x1, y1) = e.get("collision_box") or [[-1.2, -1.2], [1.2, 1.2]]
        drills.append(dict(name=name, speed=e.get("mining_speed") or 0.5, categories=set(e.get("resource_categories", [])),
                            energy=qt.parse_energy(e.get("energy_usage")), size=int(-(-max(x1 - x0, y1 - y0) // 1))))
    return drills


PLANETS = ("Nauvis", "Vulcanus", "Gleba", "Fulgora", "Aquilo")
# fluids with a barrel recipe (see quality_tool.HOST_FLUID_SIGNATURES): the only ones that can be shipped
BARRELABLE = {"water", "sulfuric-acid", "crude-oil", "heavy-oil", "light-oil", "petroleum-gas", "lubricant",
              "fluoroketone-cold", "fluoroketone-hot"}
BARREL = 50.0             # fluid units in a barrel: how much counts as one imported item
IMPORT_PENALTY = 1000.0   # raw items an import "costs" when choosing a recipe: only to rank sources


def host_availability(raw, resources):
    """Surface name -> names (items and fluids) that are simply there: what its planet's resource
    entities mine or pump, and the fluid its tiles hold (water, lava, heavy oil, ammoniacal
    solution). The Space Platform has none (asteroids are not modelled)."""
    tile_fluid = {n: e.get("fluid") for n, e in raw.get("tile", {}).items() if e.get("fluid")}
    out = {}
    for pname, p in raw.get("planet", {}).items():
        auto = (p.get("map_gen_settings") or {}).get("autoplace_settings") or {}
        have = set()
        for ent in (auto.get("entity", {}).get("settings") or {}):
            if ent in resources:
                have |= resources[ent]["produces"]
            # rocks, ruins and stromatolites hold a finite pile, so they are not a supply
        for t in (auto.get("tile", {}).get("settings") or {}):
            if t in tile_fluid:
                have.add(tile_fluid[t])
        out[qt.SURFACE_NAMES.get(pname, pname.capitalize())] = have
    out["Space Platform"] = set()
    return out


def _planet_entities(raw):
    """Surface name -> names of the resource entities that spawn on that planet."""
    out = {}
    for pname, p in raw.get("planet", {}).items():
        auto = (p.get("map_gen_settings") or {}).get("autoplace_settings") or {}
        out[qt.SURFACE_NAMES.get(pname, pname.capitalize())] = set(auto.get("entity", {}).get("settings") or {})
    return out


def spoil_recipes(raw):
    """One pseudo-recipe per item that spoils into another (Gleba's iron and copper bacteria spoil
    into ore): 1 in, 1 out, no machine, only time."""
    out = []
    for name, e in raw.get("item", {}).items():
        if e.get("spoil_result"):
            out.append(dict(name=f"{name}-spoiling", categories=["spoiling"], synthetic=True, energy_required=0,
                            ingredients=[dict(type="item", name=name, amount=1)],
                            results=[dict(type="item", name=e["spoil_result"], amount=1)]))
    return out


def net_recipe(r, name):
    """(items made per craft, ingredients) of recipe r for its main result, counting what the recipe
    gives back of its own ingredients: cultivating bacteria takes 1 and makes 4 (3 net), coal
    liquefaction gives back its heavy oil. None when it makes no more than it takes."""
    main = r["results"][0]
    amount = main.get("amount")
    if amount is None:
        amount = (main.get("amount_min", 1) + main.get("amount_max", 1)) / 2
    made = amount * main.get("probability", 1.0)
    ing = []
    for i in r.get("ingredients", []):
        if i["name"] == main["name"]:
            made -= i["amount"]
        else:
            ing.append(i)
    return (made, ing) if made > 1e-9 else None


def make_host_sources(recipes, raw, resources, surfaces):
    """Function source(host, name, is_fluid) -> ('avail', None) | ('recipe', recipe) | ('import', None):
    where `name` comes from on that surface. Items and fluids the surface mines or pumps are
    'avail'; otherwise the recipe that makes it with the fewest imports, then the item's own
    recipe, then the fewest raw items (so plastic is plastic-bar in a cryogenic plant where there
    is oil, and bioplastic in a biochamber on Gleba, where there is none); recipes the surface's
    conditions forbid are out. Nothing makes it here: an item mined on another planet, or a
    fluid pumped on another planet, is an import (barrels, trains, platforms), while items and
    fluids nothing in the game provides (steam, a seed) are free."""
    avail = host_availability(raw, resources)
    anywhere = set().union(*avail.values())
    makers = qt.producer_recipes(list(recipes) + spoil_recipes(raw))
    allowed = {}   # recipe name -> surfaces

    def ok(r, host):
        if r["name"] not in allowed:
            allowed[r["name"]] = None if surfaces is None else set(qt.allowed_surfaces(r, surfaces))
        return allowed[r["name"]] is None or host in allowed[r["name"]]

    # by-products are there too: melting lava into iron or copper leaves stone, so Vulcanus has
    # plenty of it (until something else eats it). A recipe counts when everything it takes is there.
    all_recipes = [r for rs in makers.values() for r in rs]
    for host in avail:
        grew = True
        while grew:
            grew = False
            for r in all_recipes:
                if len(r["results"]) > 1 and ok(r, host) and all(i["name"] in avail[host] for i in r.get("ingredients", [])):
                    for x in r["results"][1:]:
                        # raw materials only: items nothing else makes (stone), not oil fractions
                        if x["name"] not in avail[host] and x.get("type") == "item" and x["name"] not in makers:
                            avail[host].add(x["name"])
                            grew = True

    local_to = {}
    for sig, planet in qt.IMPORT_ITEM_SIGNATURES.items():
        local_to[sig] = planet
    memo = {}

    def pick(host, name, is_fluid, visiting=()):
        key = (host, name, is_fluid)
        if key in memo:
            return memo[key]
        if name in avail.get(host, ()):
            res = (0, 0.0 if is_fluid else 1.0, "avail", None)
        else:
            options = [r for r in makers.get(name, []) if ok(r, host)] if name not in visiting else []
            scored = []
            for r in options:
                net = net_recipe(r, name)
                if net is None:
                    continue
                made, ingredients = net
                imports, raw_cost, feasible = 0, 0.0, True
                for i in ingredients:
                    sub = pick(host, i["name"], i.get("type") == "fluid", visiting + (name,))
                    if sub is None:
                        feasible = False
                        break
                    # imported amounts, fluids in barrels of 50: two imports are worse than one
                    imports += sub[0] * i["amount"] / (BARREL if i.get("type") == "fluid" else 1.0)
                    raw_cost += i["amount"] * sub[1]
                if feasible:
                    scored.append((imports / made, r["name"] != name, raw_cost / made, r))
            can_import = name in BARRELABLE if is_fluid else True
            if name in anywhere and can_import:   # mined or pumped on another planet: bringing it in is an option too
                scored.append((1.0, True, IMPORT_PENALTY, None))
            if scored:
                best = min(scored, key=lambda t: t[:3])
                res = (best[0], best[2], "recipe" if best[3] else "import", best[3])
            elif name in visiting:
                res = None   # a cycle: this branch is not a source
            elif is_fluid and not can_import and (name in anywhere or name in makers):
                res = None   # molten metal, lava, ammonia...: cannot be shipped, has to be made here
            elif name in anywhere or name in makers:
                res = (1, IMPORT_PENALTY, "import", None)   # made or mined elsewhere, cannot be made here
            else:
                planet = next((p for sig, p in local_to.items() if sig in name), None)
                if planet and planet != host and not is_fluid:
                    res = (1, IMPORT_PENALTY, "import", None)   # a Gleba plant, Fulgora scrap... brought in
                else:
                    res = (0, 0.0 if is_fluid else 1.0, "avail", None)   # nothing provides it: free / raw item
        if name not in visiting:
            memo[key] = res
        return res

    def source(host, name, is_fluid=False):
        res = pick(host, name, is_fluid)
        return ("import", None) if res is None else (res[2], res[3])

    source.availability = avail
    return source


def make_supply(recipes, raw, machines=None, raw_cost=None, surfaces=None):
    """Function plan(name, is_fluid=False, host=None) -> dict for 1 item/s of `name` (normal quality):
      stages: list of dict(kind 'recipe'|'mining', name, machine, per_s crafts or items per s,
              machines count, power_w, tiles), biggest machine count first
      size, power_w, machines: totals
      imports: {item: rate} for items that nothing here makes (recipe-less, not mined)
    With host (a surface name) recipes and mining follow what that surface offers
    (make_host_sources); anything it lacks is listed under imports. plan.scale(inputs, host)
    sums it over a loop's normal-quality inputs; for a host of "any planet" it picks the planet
    where the chain is smallest."""
    machines = machines or qt.build_machine_index(raw)
    resources = qt.build_resource_index(raw)
    raw_cost = raw_cost or qt.make_raw_cost(recipes, resources)
    drills = build_drill_index(raw)
    mining_time = {}
    for rname, e in raw.get("resource", {}).items():
        t = (e.get("minable") or {}).get("mining_time") or 1.0
        for item in resources[rname]["produces"]:
            mining_time.setdefault(item, (t, resources[rname]["category"], (e.get("minable") or {}).get("required_fluid")))
    host_source = make_host_sources(recipes, raw, resources, surfaces)
    host_mined = {h: set().union(*(r["produces"] for n, r in resources.items() if n in names))
                  for h, names in _planet_entities(raw).items()}
    memo = {}

    def mining_stage(name, rate):
        t, cat, _ = mining_time[name]
        cats = [d for d in drills if cat in d["categories"]] or [d for d in drills if "basic-solid" in d["categories"]]
        drill = min(cats, key=lambda d: d["energy"] / d["speed"])   # least power per mined item
        count = rate * t / drill["speed"]
        tiles = count * (drill["size"] + 1) ** 2   # drill footprint plus a belt lane's worth
        return dict(kind="mining", name=name, machine=drill["name"], per_s=rate, machines=count,
                    power_w=count * drill["energy"], tiles=tiles)

    def expand(name, rate, is_fluid, acc, host):
        if host is None:   # no surface: the recipe make_raw_cost prices, anything mined is mined
            mined = name in mining_time and not is_fluid
            r = None if mined else raw_cost.source(name)
        else:
            kind, r = host_source(host, name, is_fluid)
            mined = kind == "avail" and name in mining_time and not is_fluid and name in host_mined.get(host, ())
            if kind == "import":
                acc["imports"][name] = acc["imports"].get(name, 0.0) + rate
                return
        if mined:
            _add(acc, mining_stage(name, rate))
            return
        if r is None:
            if not is_fluid and host is None:
                acc["imports"][name] = acc["imports"].get(name, 0.0) + rate
            return
        net = net_recipe(r, name)
        if net is None:
            return
        made, ingredients = net
        if r.get("synthetic"):   # spoiling: no machine, the ingredient just waits
            for i in ingredients:
                expand(i["name"], i["amount"] * rate / made, i.get("type") == "fluid", acc, host)
            return
        machine = qt.pick_machine(r["categories"], machines)
        if machine is None:
            acc["imports"][name] = acc["imports"].get(name, 0.0) + rate
            return
        crafts = rate / (made * (1 + machine["base_prod"]))
        count = crafts * (r.get("energy_required") or 0.5) / machine["speed"]
        h, v = qt.SIZE_CATEGORIES.get(machine["name"], (3, 6))
        _add(acc, dict(kind="recipe", name=r["name"], machine=machine["name"], per_s=crafts, machines=count,
                       power_w=count * machine["energy"] * (1 if machine["electric"] else qt.BURNER_SPOILAGE_FACTOR),
                       tiles=count * h * v))
        for i in ingredients:
            expand(i["name"], i["amount"] * crafts, i.get("type") == "fluid", acc, host)

    def _add(acc, st):
        key = (st["kind"], st["name"])
        cur = acc["stages"].get(key)
        if cur is None:
            acc["stages"][key] = dict(st)
        else:
            for f in ("per_s", "machines", "power_w", "tiles"):
                cur[f] += st[f]

    def plan(name, is_fluid=False, host=None):
        key = (name, is_fluid, host)
        if key in memo:
            return memo[key]
        acc = dict(stages={}, imports={})
        expand(name, 1.0, is_fluid, acc, host)
        stages = sorted(acc["stages"].values(), key=lambda s: -s["machines"])
        out = dict(stages=stages, imports=acc["imports"], machines=sum(s["machines"] for s in stages),
                   size=sum(s["tiles"] for s in stages), power_w=sum(s["power_w"] for s in stages))
        memo[key] = out
        return out

    plan.scale = lambda inputs, host=None: scale_plans(plan, inputs, host)
    return plan


def scale_plans(plan, inputs, host=None):
    """Sum plan(input) * input rate over a loop's normal-quality inputs (per_unit['inputs']) on `host`.
    host: a surface name. "any planet (no fluid lock)" and the Space Platform (which mines and
    pumps nothing, so its inputs are made planetside) use Nauvis when everything is there, else
    whichever planet needs the least area with its size penalty. Anything else unknown (a
    conflicting fluid lock) leaves the chain surface-less. The result carries host and its size penalty."""
    if host in PLANETS:
        return _scale(plan, inputs, host)
    if host == "Space Platform" or (host and host.startswith("any planet")):
        best = None
        for p in PLANETS:
            cand = _scale(plan, inputs, p)
            # fewest imports first (a planet with everything in reach), Nauvis on a tie, then least area
            key = (round(sum(cand["imports"].values()), 6), p != "Nauvis", cand["size"] * cand["penalty"])
            if best is None or key < best[0]:
                best = (key, cand)
        return best[1]
    return _scale(plan, inputs, None)


def _scale(plan, inputs, host):
    stages, imports = {}, {}
    for i in inputs:
        p = plan(i["name"], i["type"] == "fluid", host)
        for s in p["stages"]:
            key = (s["kind"], s["name"])
            cur = stages.setdefault(key, dict(s, per_s=0.0, machines=0.0, power_w=0.0, tiles=0.0))
            for f in ("per_s", "machines", "power_w", "tiles"):
                cur[f] += s[f] * i["rate"]
        for k, v in p["imports"].items():
            imports[k] = imports.get(k, 0.0) + v * i["rate"]
    out = sorted(stages.values(), key=lambda s: -s["machines"])
    return dict(stages=out, imports=imports, machines=sum(s["machines"] for s in out), host=host,
                penalty=qt.HOST_SIZE_PENALTY.get(host, 1.0),
                size=sum(s["tiles"] for s in out), power_w=sum(s["power_w"] for s in out))
