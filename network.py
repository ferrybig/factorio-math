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
Objective: raw items (make_raw_cost), tie-broken towards fewer crafts.

Machine counts come from the same crafting speed / module maths as modules_for_target_rate
but without beacons, so they are an upper bound for all-productivity setups.
"""
import numpy as np
from scipy.optimize import linprog

import quality_tool as qt

TIERS = qt.TOP
TIE_BREAK = 1e-7   # raw items per craft/s: only decides between equal-cost setups


def _expected(x):
    """Expected items of one recipe result: amount x probability, plus extra_count_fraction."""
    amount = x.get("amount")
    if amount is None:
        amount = (x.get("amount_min", 1) + x.get("amount_max", 1)) / 2
    p = x.get("independent_probability", x.get("probability", 1.0))   # 2.1 recycler results use the former
    return amount * p + x.get("extra_count_fraction", 0.0)


def solve_network(item, recipe_names, recipes, machines, recycler, args, raw_cost):
    """Cheapest mix for 1 legendary `item`/s using only `recipe_names` (and recycling).
    Returns None if infeasible, else dict(raw_input, stages, recycled, bought, fluids,
    machines): stages is a list of dict(recipe, machine, n_qual, n_prod, tier, crafts, machines)."""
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

    cols, names = [], []          # LP columns: (coefficients {row: value}, cost, label)

    def column(label, cost, coeffs):
        cols.append((coeffs, cost))
        names.append(label)

    # balance: sum(coeff * var) >= 0  ->  we store production as +, consumption as -
    for r in stage_recipes:
        machine = qt.pick_machine(r["categories"], machines)
        if machine is None:
            continue
        extra, uncapped = qt.research_bonus(r["name"], args)
        ing = [i for i in r["ingredients"] if i.get("type") == "item"]
        fluid_cost = sum(i["amount"] * raw_cost(i["name"], True) for i in r["ingredients"] if i.get("type") == "fluid")
        results = [x for x in r["results"] if x.get("type", "item") == "item"]
        time = r.get("energy_required") or 0.5
        for n_qual, n_prod, p_raw, q in qt.best_split(machine, bool(r.get("allow_productivity")),
                                                       args.quality_effect, args.prod_effect):
            p = qt.apply_cap(p_raw, extra, uncapped) if extra else p_raw
            P = qt.transition(q)
            speed = machine["speed"] * max(qt.MIN_SPEED, 1 - 0.05 * n_qual - 0.15 * n_prod)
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
                            tier=s, per_machine=speed / time), fluid_cost + TIE_BREAK, co)
    for i in items:   # recyclers: any item whose recycling returns something in the network
        rec = by_name.get(i + "-recycling")
        if rec is None:
            continue
        back = [(x["name"], _expected(x)) for x in rec["results"] if x["name"] in items and _expected(x) > 0]
        if not back:
            continue
        rspeed = recycler["speed"] * max(qt.MIN_SPEED, 1 - recycler["slots"] * 0.05)
        for s in range(TIERS):
            co = {row[i, s]: -1.0}
            for name, amount in back:
                for t in range(TIERS):
                    if Prec[s, t] > 0:
                        co[row[name, t]] = co.get(row[name, t], 0.0) + amount * Prec[s, t]
            column(dict(kind="recycle", recipe=i, machine="recycler", tier=s, per_machine=rspeed / (rec.get("energy_required") or 0.5)),
                   TIE_BREAK, co)
    for i in items:   # buying normal-quality items
        c = raw_cost(i)
        column(dict(kind="buy", recipe=i, tier=0), c, {row[i, 0]: 1.0})

    n, m = len(cols), len(row)
    A = np.zeros((m, n))
    for j, (co, _) in enumerate(cols):
        for k, v in co.items():
            A[k, j] += v
    cost = np.array([c for _, c in cols])
    b = np.zeros(m)
    b[row[item, TIERS - 1]] = 1.0     # net legendary target >= 1
    res = linprog(cost, A_ub=-A, b_ub=-b, bounds=(0, None), method="highs")
    if res.status:
        return None
    stages, recycled, bought = [], {}, {}
    for x, label in zip(res.x, names):
        if x < 1e-9:
            continue
        if label["kind"] == "craft":
            stages.append(dict(recipe=label["recipe"], machine=label["machine"], n_qual=label["n_qual"],
                               n_prod=label["n_prod"], tier=label["tier"], crafts=x,
                               machines=x / label["per_machine"]))
        elif label["kind"] == "recycle":
            recycled.setdefault(label["recipe"], [0.0] * TIERS)[label["tier"]] = x
            stages.append(dict(recipe=label["recipe"] + "-recycling", machine="recycler", n_qual=recycler["slots"], n_prod=0,
                               tier=label["tier"], crafts=x, machines=x / label["per_machine"]))
        else:
            bought[label["recipe"]] = x
    raw_input = sum(v * raw_cost(i) for i, v in bought.items())
    for st in stages:
        r = by_name.get(st["recipe"])
        if r and not st["recipe"].endswith("-recycling"):
            raw_input += st["crafts"] * sum(i["amount"] * raw_cost(i["name"], True) for i in r["ingredients"] if i.get("type") == "fluid")
    return dict(raw_input=raw_input, stages=sorted(stages, key=lambda s: -s["machines"]), recycled=recycled, bought=bought,
                objective=res.fun)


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
