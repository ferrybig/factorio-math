"""Supply chain for normal-quality inputs: the machines, tiles and power that turn mined
resources into an item, so a loop's cost includes the intermediates it eats (plates,
circuits...) and not only the final recipe.

Every item is made the way quality_tool.make_raw_cost prices it (same recipe pick), at 100% crafting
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


def make_supply(recipes, raw, machines=None, raw_cost=None):
    """Function plan(name) -> dict for 1 item/s of `name` (normal quality):
      stages: list of dict(kind 'recipe'|'mining', name, machine, per_s crafts or items per s,
              machines count, power_w, tiles), biggest machine count first
      size, power_w, machines: totals
      imports: {item: rate} for items that nothing here makes (recipe-less, not mined)
    """
    machines = machines or qt.build_machine_index(raw)
    resources = qt.build_resource_index(raw)
    raw_cost = raw_cost or qt.make_raw_cost(recipes, resources)
    drills = build_drill_index(raw)
    mining_time = {}
    for rname, e in raw.get("resource", {}).items():
        t = (e.get("minable") or {}).get("mining_time") or 1.0
        for item in resources[rname]["produces"]:
            mining_time.setdefault(item, (t, resources[rname]["category"], (e.get("minable") or {}).get("required_fluid")))
    memo = {}

    def mining_stage(name, rate):
        t, cat, _ = mining_time[name]
        cats = [d for d in drills if cat in d["categories"]] or [d for d in drills if "basic-solid" in d["categories"]]
        drill = min(cats, key=lambda d: d["energy"] / d["speed"])   # least power per mined item
        count = rate * t / drill["speed"]
        tiles = count * (drill["size"] + 1) ** 2   # drill footprint plus a belt lane's worth
        return dict(kind="mining", name=name, machine=drill["name"], per_s=rate, machines=count,
                    power_w=count * drill["energy"], tiles=tiles)

    def expand(name, rate, is_fluid, acc):
        r = None if name in mining_time and not is_fluid else raw_cost.source(name)
        if name in mining_time and not is_fluid:
            st = mining_stage(name, rate)
            _add(acc, st)
            return
        if r is None:
            if not is_fluid:
                acc["imports"][name] = acc["imports"].get(name, 0.0) + rate
            return
        machine = qt.pick_machine(r["categories"], machines)
        if machine is None:
            acc["imports"][name] = acc["imports"].get(name, 0.0) + rate
            return
        main = r["results"][0]
        amount = main.get("amount")
        if amount is None:
            amount = (main.get("amount_min", 1) + main.get("amount_max", 1)) / 2
        per_craft = max(amount * main.get("probability", 1.0), 1e-9) * (1 + machine["base_prod"])
        crafts = rate / per_craft
        count = crafts * (r.get("energy_required") or 0.5) / machine["speed"]
        h, v = qt.SIZE_CATEGORIES.get(machine["name"], (3, 6))
        _add(acc, dict(kind="recipe", name=r["name"], machine=machine["name"], per_s=crafts, machines=count,
                       power_w=count * machine["energy"] * (1 if machine["electric"] else qt.BURNER_SPOILAGE_FACTOR),
                       tiles=count * h * v))
        for i in r.get("ingredients", []):
            expand(i["name"], i["amount"] * crafts, i.get("type") == "fluid", acc)

    def _add(acc, st):
        key = (st["kind"], st["name"])
        cur = acc["stages"].get(key)
        if cur is None:
            acc["stages"][key] = dict(st)
        else:
            for f in ("per_s", "machines", "power_w", "tiles"):
                cur[f] += st[f]

    def plan(name, is_fluid=False):
        key = (name, is_fluid)
        if key in memo:
            return memo[key]
        acc = dict(stages={}, imports={})
        expand(name, 1.0, is_fluid, acc)
        stages = sorted(acc["stages"].values(), key=lambda s: -s["machines"])
        out = dict(stages=stages, imports=acc["imports"], machines=sum(s["machines"] for s in stages),
                   size=sum(s["tiles"] for s in stages), power_w=sum(s["power_w"] for s in stages))
        memo[key] = out
        return out

    plan.scale = lambda inputs: scale_plans(plan, inputs)
    return plan


def scale_plans(plan, inputs):
    """Sum plan(input) * input rate over a loop's normal-quality inputs (per_unit['inputs'])."""
    stages, imports = {}, {}
    for i in inputs:
        p = plan(i["name"], i["type"] == "fluid")
        for s in p["stages"]:
            key = (s["kind"], s["name"])
            cur = stages.setdefault(key, dict(s, per_s=0.0, machines=0.0, power_w=0.0, tiles=0.0))
            for f in ("per_s", "machines", "power_w", "tiles"):
                cur[f] += s[f] * i["rate"]
        for k, v in p["imports"].items():
            imports[k] = imports.get(k, 0.0) + v * i["rate"]
    out = sorted(stages.values(), key=lambda s: -s["machines"])
    return dict(stages=out, imports=imports, machines=sum(s["machines"] for s in out),
                size=sum(s["tiles"] for s in out), power_w=sum(s["power_w"] for s in out))
