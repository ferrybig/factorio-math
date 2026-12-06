"""Quality network LP: the cheapest way to make 1 legendary item/s out of ANY mix of recipes.

quality_tool.solve* each assume one loop shape (a craft stage plus a recycle stage, maybe a
detour). Here every recipe you allow is a stage, in every module setup its machine offers
(quality modules, productivity modules, any split), at every input quality tier; every item
and tier is a balance row. The LP picks the mix per tier, so a route that crafts the
low tiers with one recipe and the high tiers with another falls out by itself.

    solve_network("iron-plate", ["iron-chest"], ...)        == the iron chest extraction loop
    solve_network("iron-plate", ["iron-chest", "pipe", "pipe-to-ground", "casting-pipe-to-ground"], ...)

Model, per stage x (crafts/s of a recipe at input tier s, one module setup):
  - consumes every item ingredient at tier s, makes each item result (amount x probability x
    (1 + productivity)) at tier t with probability transition(q)[s, t];
  - fluid ingredients are bought, at make_raw_cost's price; fluid results have no quality
    and are ignored.
A recycler stage per item (when its recycling recipe returns something in the network)
consumes one item at tier s and returns each result (amount + extra_count_fraction) at
tier t with transition(q_rec)[s, t]. Any item can also be bought at normal quality for its
raw cost (an item nothing in the network makes is bought this way). Balance per item/tier:
made + returned + bought >= consumed; the target at legendary quality must reach 1/s.
Objective: raw items (make_raw_cost), tie-broken towards fewer crafts; or, with weights, a
weighted sum with machines' modules, tiles and power (see solve_network).

network_rows() turns this into ranking rows for quality_tool.analyze.
"""
import numpy as np
from scipy.optimize import linprog

import quality_tool as qt

TIERS = qt.TOP
TIE_BREAK = 1e-7   # raw items per craft/s: only decides between equal-cost setups
METRIC_KEYS = ("raw", "crafts", "machines", "qmod", "pmod", "tiles", "power_w")


def _expected(x):
    """Expected items of one recipe result: amount x probability, plus extra_count_fraction."""
    amount = x.get("amount")
    if amount is None:
        amount = (x.get("amount_min", 1) + x.get("amount_max", 1)) / 2
    p = x.get("independent_probability", x.get("probability", 1.0))   # 2.1 recycler results use the former
    return amount * p + x.get("extra_count_fraction", 0.0)


def _craft_metrics(machine, n_qual, n_prod, time, host, args):
    """Per 1 craft/s of one recipe in one module setup: machines, modules, tiles, power
    (the same maths as quality_tool.modules_for_target_rate, beacons only where they apply)."""
    beacons = qt.default_beacons(machine, host) if host and qt.beacon_eligible(n_qual, n_prod) else 0
    speed = machine["speed"] * max(qt.MIN_SPEED, 1 - 0.05 * n_qual - 0.15 * n_prod
                                   + qt.beacon_reach(beacons) * args.speed_effect)
    m = time / speed
    consumption = 1 + n_prod * qt.PROD_MODULE_CONSUMPTION + qt.beacon_reach(beacons) * qt.SPEED_MODULE_CONSUMPTION
    base_w = machine["energy"] * (1 if machine["electric"] else qt.BURNER_SPOILAGE_FACTOR)
    power = m * base_w * max(qt.MIN_CONSUMPTION, consumption) + m * min(qt.BEACONS_PER_CRAFTER_FOR_POWER, beacons) * qt.BEACON_POWER_W
    return dict(machines=m, qmod=m * n_qual, pmod=m * n_prod, tiles=qt.estimate_size(machine["name"], m, beacons),
                power_w=power, per_machine=1.0 / time * speed, beacons=beacons)


def solve_network(item, recipe_names, recipes, machines, recycler, args, raw_cost, host=None, weights=None, supply=None):
    """Cheapest mix for 1 legendary `item`/s using only `recipe_names` (and recycling).
    Returns None if infeasible, else dict(raw_input, stages, recycled, bought, totals, ...):
    stages is a list of dict(recipe, kind, machine, n_qual, n_prod, tier, crafts, machines,
    tiles, power_w, ...) per 1 legendary/s. By default only raw items count; with `host` the
    machine maths include the beacons the tool assumes there (default_beacons), and `weights`
    (dict raw, modules, tiles, power_w -> cost per unit of each) switch the objective to a
    weighted sum like quality_tool's score. `supply` (supply.make_supply) adds the machines
    that make the bought items to the tiles and power."""
    by_name = {r["name"]: r for r in recipes}
    q_rec = recycler["slots"] * args.quality_effect
    Prec = qt.transition(q_rec)

    stage_recipes = [by_name[n] for n in recipe_names]
    items = {item}
    for r in stage_recipes:
        items.update(i["name"] for i in r["ingredients"] if i.get("type") == "item")
        items.update(x["name"] for x in r["results"] if x.get("type", "item") == "item")
    items = sorted(items)
    row = {(i, t): n for n, (i, t) in enumerate((i, t) for i in items for t in range(TIERS))}

    cols = []   # (label, coefficients {row: value}, metrics {key: value})

    def column(label, co, **metrics):
        cols.append((label, co, {k: metrics.get(k, 0.0) for k in METRIC_KEYS}))

    for r in stage_recipes:
        machine = qt.pick_machine(r["categories"], machines)
        if machine is None:
            continue
        extra, uncapped = qt.research_bonus(r["name"], args)
        ing = [i for i in r["ingredients"] if i.get("type") == "item"]
        fluids = [i for i in r["ingredients"] if i.get("type") == "fluid"]
        fluid_cost = sum(i["amount"] * raw_cost(i["name"], True) for i in fluids)
        results = [x for x in r["results"] if x.get("type", "item") == "item"]
        time = r.get("energy_required") or 0.5
        for n_qual, n_prod, p_raw, q in qt.best_split(machine, bool(r.get("allow_productivity")),
                                                       args.quality_effect, args.prod_effect):
            p = qt.apply_cap(p_raw, extra, uncapped) if extra else p_raw
            P = qt.transition(q)
            cm = _craft_metrics(machine, n_qual, n_prod, time, host, args)
            for s in range(TIERS if ing else 1):
                co = {}
                for i in ing:
                    co[row[i["name"], s]] = co.get(row[i["name"], s], 0.0) - i["amount"]
                for x in results:
                    for t in range(TIERS):
                        if P[s, t] > 0:
                            k = row[x["name"], t]
                            co[k] = co.get(k, 0.0) + _expected(x) * (1 + p) * P[s, t]
                column(dict(kind="craft", recipe=r["name"], machine=machine["name"], n_qual=n_qual, n_prod=n_prod,
                            tier=s, per_machine=cm["per_machine"], beacons=cm["beacons"], p=p, q=q,
                            fluids=[(i["name"], i["amount"]) for i in fluids], time=time), co,
                       raw=fluid_cost, crafts=1.0, **{k: cm[k] for k in ("machines", "qmod", "pmod", "tiles", "power_w")})
    rspeed = recycler["speed"] * max(qt.MIN_SPEED, 1 - recycler["slots"] * 0.05)
    for i in items:   # recyclers: any item whose recycling returns something in the network
        rec = by_name.get(i + "-recycling")
        if rec is None:
            continue
        back = [(x["name"], _expected(x)) for x in rec["results"] if x["name"] in items and _expected(x) > 0]
        if not back:
            continue
        time = rec.get("energy_required") or 0.5
        m = time / rspeed
        for s in range(TIERS):
            co = {row[i, s]: -1.0}
            for name, amount in back:
                for t in range(TIERS):
                    if Prec[s, t] > 0:
                        co[row[name, t]] = co.get(row[name, t], 0.0) + amount * Prec[s, t]
            column(dict(kind="recycle", recipe=i, machine="recycler", n_qual=recycler["slots"], n_prod=0, tier=s,
                        per_machine=1.0 / m, beacons=0, time=time, fluids=[]), co,
                   crafts=1.0, machines=m, qmod=m * recycler["slots"], tiles=qt.recycler_size(m), power_w=m * recycler["energy"])
    for i in items:   # buying normal-quality items
        sp = supply(i) if supply else None
        column(dict(kind="buy", recipe=i, tier=0), {row[i, 0]: 1.0},
               raw=raw_cost(i), tiles=sp["size"] if sp else 0.0, power_w=sp["power_w"] if sp else 0.0)

    n, m = len(cols), len(row)
    A = np.zeros((m, n))
    for j, (_, co, _) in enumerate(cols):
        for k, v in co.items():
            A[k, j] += v
    mets = {k: np.array([c[2][k] for c in cols]) for k in METRIC_KEYS}
    if weights is None:
        cost = mets["raw"] + TIE_BREAK * mets["crafts"]
    else:
        cost = (weights["raw"] * mets["raw"] + weights["modules"] * (mets["qmod"] + mets["pmod"])
                + weights["tiles"] * mets["tiles"] + weights["power_w"] * mets["power_w"] + TIE_BREAK * mets["crafts"])
    b = np.zeros(m)
    b[row[item, TIERS - 1]] = 1.0     # net legendary target >= 1
    res = linprog(cost, A_ub=-A, b_ub=-b, bounds=(0, None), method="highs")
    if res.status:
        return None
    x = np.maximum(res.x, 0.0)
    stages, recycled, bought = [], {}, {}
    for xv, (label, co, met) in zip(x, cols):
        if xv < 1e-9:
            continue
        if label["kind"] == "buy":
            bought[label["recipe"]] = float(xv)
            continue
        st = dict(label, crafts=float(xv), machines=float(xv * met["machines"]), tiles=float(xv * met["tiles"]),
                  power_w=float(xv * met["power_w"]), qmod=float(xv * met["qmod"]), pmod=float(xv * met["pmod"]))
        stages.append(st)
        if label["kind"] == "recycle":
            recycled.setdefault(label["recipe"], [0.0] * TIERS)[label["tier"]] = float(xv)
    totals = {k: float(mets[k] @ x) for k in METRIC_KEYS}
    is_loop = np.array([c[0]["kind"] != "buy" for c in cols])
    loop = {k: float((mets[k] * is_loop) @ x) for k in METRIC_KEYS}   # without the machines that make bought items
    return dict(raw_input=totals["raw"], stages=sorted(stages, key=lambda s: -s["machines"]), recycled=recycled,
                bought=bought, totals=totals, loop=loop, objective=float(res.fun), items=items, row=row, cols=cols, x=x)


def _flows(sol):
    """Per item and stage group, what is made and used at each tier, per 1 legendary/s, plus the
    edges between stage groups (producer -> consumer, split in proportion at every tier) for a
    flowchart. Returns (made, used, edges) with made/used {item: {group: [per tier]}} and edges
    [dict(source, target, item, rate, tiers)], biggest first."""
    at = {k: key for key, k in sol["row"].items()}
    made, used = {}, {}
    for xv, (label, co, _) in zip(sol["x"], sol["cols"]):
        if xv < 1e-9:
            continue
        group = "buy" if label["kind"] == "buy" else (label["recipe"] + "-recycling" if label["kind"] == "recycle" else label["recipe"])
        for k, c in co.items():
            if abs(c) < 1e-12:
                continue
            item, t = at[k]
            side = made if c > 0 else used
            side.setdefault(item, {}).setdefault(group, [0.0] * TIERS)[t] += abs(c) * float(xv)
    merged = {}
    for item in made:
        for t in range(TIERS):
            supply_t = {g: v[t] for g, v in made[item].items() if v[t] > 1e-12}
            demand_t = {g: v[t] for g, v in used.get(item, {}).items() if v[t] > 1e-12}
            tot_d, tot_s = sum(demand_t.values()), sum(supply_t.values())
            if not tot_d or not tot_s:
                continue
            flow = min(tot_d, tot_s)
            for g, sv in supply_t.items():
                for h, dv in demand_t.items():
                    cur = merged.setdefault((g, h, item), dict(source=g, target=h, item=item, rate=0.0, tiers=[0.0] * TIERS))
                    cur["rate"] += flow * sv / tot_s * dv / tot_d
                    cur["tiers"][t] += flow * sv / tot_s * dv / tot_d
    return made, used, sorted(merged.values(), key=lambda e: -e["rate"])


# ---------------------------------------------------------------------------------------
# ranking rows


def _alternatives(name, by_name, usable):
    """Other recipes that make the same item as recipe `name`'s main result."""
    main = by_name[name]["results"][0]["name"]
    return [r["name"] for r in usable if r["name"] != name and r["results"] and r["results"][0]["name"] == main]


def candidate_recipes(item, seeds, recipes, machines, limit=14):
    """The recipe set a mixed route may use: the recipes of the best single loops (`seeds`),
    other recipes that make the same items (casting a pipe-to-ground instead of assembling it),
    other recipes that make the target, and the one-step recipes that make an ingredient out
    of things already in the set (a pipe from the target's plates)."""
    by_name = {r["name"]: r for r in recipes}
    usable = [r for r in recipes if not r["name"].endswith("-recycling") and r.get("results")
              and not r.get("hidden") and "barrel" not in r["name"]
              and r["categories"][0] not in ("recycling", "crushing", "parameters")
              and qt.pick_machine(r["categories"], machines) is not None]
    usable_names = {r["name"] for r in usable}
    chosen = [n for n in seeds if n in usable_names]
    for n in list(chosen):
        chosen += [a for a in _alternatives(n, by_name, usable) if a not in chosen]
    chosen += [r["name"] for r in usable if r["results"][0]["name"] == item and r["name"] not in chosen]

    def item_set(names):
        out = {item}
        for n in names:
            r = by_name[n]
            out.update(i["name"] for i in r["ingredients"] if i.get("type") == "item")
            out.update(x["name"] for x in r["results"] if x.get("type", "item") == "item")
        return out
    have = item_set(chosen)
    for r in usable:   # derived: an ingredient made from things the set already has
        if r["name"] in chosen or r["results"][0]["name"] not in have or r["results"][0]["name"] == item:
            continue
        ing = [i["name"] for i in r["ingredients"] if i.get("type") == "item"]
        if ing and all(i in have for i in ing) and r["name"] == r["results"][0]["name"]:
            chosen.append(r["name"])
    return chosen[:limit]


def network_rows(item, rows, recipes, machines, recycler, args, raw_cost, surfaces=None, supply=None,
                 include_supply=False, top=4):
    """Ranking rows (same shape as quality_tool.evaluate_candidate's, with kind "network") for
    the best mix of the recipes behind the `top` best single loops in `rows`. One row per host
    option; empty when the mix is the single loop (or no better than it)."""
    if not rows:
        return []
    by_name = {r["name"]: r for r in recipes}
    # one mixed route around each of the winners on a bar, and the best few by score
    picks = [min(rows, key=lambda r: r[k]) for k in ("score", "raw_input", "modules_needed", "effective_size")]
    picks += sorted(rows, key=lambda r: r["score"])[:top * 3]
    groups, seen_groups = [], set()
    for r in picks:
        seeds = tuple(n for n in (r["name"], r.get("detour")) if n)
        if seeds not in seen_groups:
            seen_groups.add(seeds)
            groups.append(seeds)
    best_raw = min((r["raw_input"] for r in rows if r["raw_input"] > 0), default=1.0)
    out, seen = [], set()
    for seeds in groups:
        names = candidate_recipes(item, list(seeds), recipes, machines)
        allowed = None
        if surfaces is not None:
            sets = [set(qt.allowed_surfaces(by_name[n], surfaces)) for n in names]
            allowed = [s for s in surfaces if all(s in x for x in sets)]
        ing = [i for n in names for i in by_name[n]["ingredients"]]
        hosts, imports = qt.guess_hosts_and_imports(ing, allowed)
        for host, penalty in hosts:
            if "!" in host:
                continue
            goals = dict(
                score=dict(raw=args.w_ratio / best_raw, modules=args.w_modules * qt.SCORE_RATE,
                           tiles=args.w_space * qt.SCORE_RATE * penalty, power_w=args.w_power * qt.SCORE_RATE / 1e6),
                resource=dict(raw=1.0, modules=0.0, tiles=0.0, power_w=0.0))
            for goal, weights in goals.items():
                sol = solve_network(item, names, recipes, machines, recycler, args, raw_cost, host=host, weights=weights,
                                    supply=supply if include_supply else None)
                if sol is None:
                    continue
                crafts = [s for s in sol["stages"] if s["kind"] == "craft"]
                if len({(s["recipe"], s["n_qual"], s["n_prod"]) for s in crafts}) < 2:
                    continue   # one recipe in one setup: that is a single loop already
                sig = (host, tuple(sorted((s["recipe"], s["n_qual"], s["n_prod"], s["tier"]) for s in crafts)))
                if sig in seen:
                    continue
                seen.add(sig)
                used = sorted({s["recipe"] for s in crafts})
                out.append(_row(item, sol, used, goal, host, penalty, set(imports), recycler, args, raw_cost))
    return out


def _row(item, sol, used, goal, host, penalty, imports, recycler, args, raw_cost):
    made, usedflow, edges = _flows(sol)
    tot = sol["loop"]
    crafts = [s for s in sol["stages"] if s["kind"] == "craft"]
    main = max(crafts, key=lambda s: s["machines"])
    bought = sol["bought"]
    inputs = [dict(name=n, type="item", amount=1, rate=v, raw=v * raw_cost(n)) for n, v in sorted(bought.items(), key=lambda kv: -kv[1])]
    fluid = {}
    for s in crafts:
        for name, amount in s["fluids"]:
            fluid[name] = fluid.get(name, 0.0) + amount * s["crafts"]
    inputs += [dict(name=n, type="fluid", amount=1, rate=v, raw=v * raw_cost(n, True)) for n, v in fluid.items()]
    pu = dict(kind="network", recycle_only=False, stages=sol["stages"], edges=edges,
              items={i: dict(made={g: v for g, v in made.get(i, {}).items()}, used={g: v for g, v in usedflow.get(i, {}).items()})
                     for i in sorted(set(made) | set(usedflow))},
              inputs=inputs, outputs=[dict(name=item, rate=1.0, target=True)], recipes=used,
              beacon_eligible=False, beacons_in_range=0,
              size=tot["tiles"], power_w=tot["power_w"], quality_modules=tot["qmod"], prod_modules=tot["pmod"],
              modules_needed=tot["qmod"] + tot["pmod"])
    return dict(ratio=0.0, machine=main["machine"], n_qual=main["n_qual"], n_prod=main["n_prod"], p=main["p"], q=main["q"],
                modules_needed=pu["modules_needed"] * qt.SCORE_RATE, size=pu["size"] * qt.SCORE_RATE,
                power_w=pu["power_w"] * qt.SCORE_RATE, host=host, size_penalty=penalty, imports=imports, mode="network",
                name=used[0] if len(used) == 1 else "mix", complexity=max(1, len(used)), detour=None,
                craft_time=main["time"], recycle_time=0.0, machine_electric=True, recycler_slots=recycler["slots"],
                q_rec=recycler["slots"] * args.quality_effect, per_unit=pu, raw_input=sum(i["raw"] for i in inputs),
                recipes=used, goal=goal)


def main():
    import argparse
    from webapp import service as svc
    p = argparse.ArgumentParser(description="Cheapest mix of the given recipes for 1 legendary item/s (raw items).")
    p.add_argument("item")
    p.add_argument("recipes", nargs="+", help="recipe names the network may use, e.g. iron-chest pipe casting-pipe-to-ground")
    a = p.parse_args()
    args = svc.to_tool_args(svc.DEFAULT_OPTIONS)
    recipes, raw = qt.load_data()
    machines = qt.build_machine_index(raw)
    recycler = next(m for m in machines if m["name"] == "recycler")
    cost = qt.make_raw_cost(recipes, qt.build_resource_index(raw))
    out = solve_network(a.item, a.recipes, recipes, machines, recycler, args, cost)
    if out is None:
        print("infeasible")
        return
    print(f"{out['raw_input']:.3f} raw items per legendary {a.item}/s; bought at normal quality:")
    for name, rate in sorted(out["bought"].items(), key=lambda kv: -kv[1]):
        print(f"  {rate:10.3f}/s {name}")
    print("stages (recipe, tier, modules, crafts/s, machines at 100% speed):")
    for s in out["stages"]:
        print(f"  {s['recipe']:<34} tier {s['tier']}  {s['n_qual']}Q{s['n_prod']}P {s['crafts']:10.3f} {s['machines']:10.1f}")


if __name__ == "__main__":
    main()
