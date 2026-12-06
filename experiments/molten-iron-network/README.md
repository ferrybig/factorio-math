# Molten iron → legendary iron plate: a quality-network study

A one-off experiment, not part of the tool or the site. It answers "starting from molten iron,
which route gives legendary iron plates for the least input: the iron chest extraction loop or the
casting pipe-to-ground loop?" and is the starting point for a general network solver once
intermediate stages (mining, smelting, casting) get into the planner.

```
python3 experiments/molten-iron-network/network.py   # molten iron per legendary plate, per route
python3 experiments/molten-iron-network/costs.py     # machines, quality modules, tiles, power per route
```

## Model

`network.py` is a linear program over the whole quality network, not a single loop: every stage is a
variable (crafts/s per quality tier), every item/tier is a balance row, and the objective is the
molten iron (MI) used per 1 legendary plate/s. This is what `quality_tool.solve*` cannot do, because
those assume one fixed loop shape, whereas here the optimum may mix recipes per tier.

Stages (all at 4 legendary quality modules = 25%, quality rolls via `quality_tool.transition`):

| stage | recipe | notes |
|---|---|---|
| `e` | casting-iron (foundry, 4 productivity modules + 50% base = +150%) | normal plates at 4 MI each |
| `f1` | casting-pipe: 10 MI → 1 pipe | |
| `f2_t` | casting-pipe-to-ground: 10 pipes (tier t) + 50 MI → 2 pipe-to-ground | no productivity |
| `h_t` | pipe-to-ground (assembler): 10 pipes + 5 plates → 2 pipe-to-ground | |
| `a_t` | pipe (assembler): plate → pipe | the lossless quality roll on plates |
| `c_t` | iron-chest (assembler): 8 plates → 1 chest | |
| `g_t`, `rc_t` | recyclers: pipe-to-ground → 1.25 pipes + 0.625 plates; chest → 2 plates | |

Fluids have no quality, so molten iron is a plain external input. Legendary plates are the output
and are not consumed. `network.solve({'ext', 'c', ...})` switches stage groups on and off.

Checks: the chest-only run gives exactly 303.7 plates × 4 MI (the tool's iron-chest row), and the
cast-only pipe-to-ground run matches an independent single-loop solve.

## Results (per 1 legendary plate/s)

| route | MI | quality modules | tiles | power |
|---|---|---|---|---|
| iron chest, plates from a foundry | 1,215 | 126 | 636 | 103 MW |
| casting pipe-to-ground only | 2,006 | 210 | 1,830 | 105 MW |
| assembler recipe at normal quality, casting for higher tiers | 1,009 | 307 | 1,470 | 83 MW |
| best mix of every stage | 976 | 296 | 1,416 | 80 MW |
| assembler pipe-to-ground recipe only | 3,258 | 1,348 | 6,269 | 371 MW |

Findings:

- The iron chest beats the casting pipe-to-ground route on every column.
- Casting a pipe (10 MI) is dominated: a productivity-cast plate costs 4 MI and becomes a pipe in an
  assembler. The optimal mixes never use `f1`.
- The optimum spends plates at the normal tier, where volume is, and molten iron at the higher tiers,
  where plates are too valuable to burn. It saves 20% MI but needs 2.4× the modules and 2.2× the area.

## Assumptions and limits

- Machine counts: foundry speed 4, assembler 3 speed 1.25, recycler from the dump, each with 4 quality
  modules (-20% speed), no legendary-building speed bonus (it cancels between routes).
- The plate foundries (all productivity) use the tool's beacon assumption (`default_beacons`); the
  quality stages get no beacons (a machine with quality modules is not beacon-eligible there).
- Tiles use `SIZE_CATEGORIES` / `recycler_size`, power uses the machines' base energy (module and
  beacon consumption on the quality stages is not counted).
- Plate productivity: casting-iron is not in `RESEARCH_RECIPES`, so no research bonus is applied.
- Per-building rounding, inserter limits and "one building per quality" are not modelled; the counts
  are exact fractions.

## For the intermediates work

The casting pipe-to-ground recipe is another recipe for the same item whose extra ingredient is a free
fluid, which `quality_tool.find_detour` (a 1:1 variant item) does not find. A real solution generalises
what `network.py` does: build the stage list from the recipes (alternative recipes per item, the
recycler returning each recipe's ingredients), let the LP pick the mix per tier, then cost the result
with the machine model. Raw-resource totals are in `quality_tool.make_raw_cost`.
