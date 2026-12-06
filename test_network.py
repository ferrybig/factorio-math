"""Checks network.solve_network against quality_tool.analyze: for every loop shape the tool
knows (extraction, self, detour) the LP over only that loop's recipes must give the same raw
items per legendary item. Run: python3 test_network.py"""
import quality_tool as qt
import network
from webapp import service as svc

args = svc.to_tool_args(svc.DEFAULT_OPTIONS)
recipes, raw = qt.load_data()
machines = qt.build_machine_index(raw)
recycler = next(m for m in machines if m["name"] == "recycler")
raw_cost = qt.make_raw_cost(recipes, qt.build_resource_index(raw))
surfaces = qt.build_surface_index(raw)

# (item, recipes the LP may use, the analyze() row it must match: name and detour)
CASES = [
    ("iron-plate", ["iron-chest"], "iron-chest", None),                                    # extraction
    ("tungsten-carbide", ["tungsten-carbide"], "tungsten-carbide", None),                  # self
    ("copper-plate", ["low-density-structure"], "low-density-structure", None),            # extraction
    ("concrete", ["concrete"], "concrete", None),                                          # self
    ("concrete", ["concrete", "hazard-concrete"], "concrete", "hazard-concrete"),          # detour
]


def main():
    bad = 0
    for item, names, row_name, detour in CASES:
        rows = qt.analyze(item, recipes, machines, recycler, args, surfaces, raw_cost)
        want = next(r["raw_input"] for r in rows if r["name"] == row_name and r.get("detour") == detour)
        got = network.solve_network(item, names, recipes, machines, recycler, args, raw_cost)["raw_input"]
        ok = abs(got - want) < 1e-6 * want
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {item:18} {'+'.join(names):40} tool {want:10.3f}  LP {got:10.3f}")
    # the LP may beat the tool where it picks a different module split per tier, never be worse
    rows = qt.analyze("quantum-processor", recipes, machines, recycler, args, surfaces, raw_cost)
    tool = next(r["raw_input"] for r in rows if r["name"] == "quantum-processor")
    lp = network.solve_network("quantum-processor", ["quantum-processor"], recipes, machines, recycler, args, raw_cost)["raw_input"]
    ok = lp <= tool * (1 + 1e-9)
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} quantum-processor   per-tier module split         tool {tool:10.3f}  LP {lp:10.3f}")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
