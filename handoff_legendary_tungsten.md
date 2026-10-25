# Handoff: legendary tungsten plate via a craft-and-recycle quality loop

## Goal (the X-Y part)
- Real goal: get **legendary tungsten plate** at the lowest cost. Tungsten plate is the scarcest ingredient.
- Method: pick a recipe that consumes tungsten plate directly, craft it, recycle the product, and repeat. Each recycle returns 25% of the ingredients with a chance of higher quality.
- Earlier task, same idea: legendary **holmium** via supercapacitors. Result in `supercapacitor_quality_loop.xlsx`.
- Candidate for tungsten: **turbo underground belt**. It crafts fast, so few machines are needed. It is not proven best.
- Possible optimisation targets (user decides): normal input per legendary output, floor space, power, number of quality modules.
- Local file `recipe.json` has all recipes. Claude Code should use it to compare candidates (see "Next steps").

## Quality rules used (wiki: Tutorial:Quality_upcycling_math)
- With quality chance `q`: stay `1-q`; +1 tier `0.9q`; +2 tiers `0.09q`; ... The top tier absorbs the remainder.
- Same table for crafting machines and recyclers. Fluids have no quality and are not returned by recyclers.
- A recycler returns 25% of the ingredients, per recycled item (divided by the recipe's base output count).
- Each tier's machines only consume ingredients of their own quality.

## Verified facts for the turbo underground belt
- Recipe (wiki and factory-calc): foundry, 2 s, 2 express underground belt + 40 tungsten plate + 40 lubricant -> **2** turbo underground belts.
- Foundry has built-in +50% productivity. Productivity modules are not allowed for this recipe.
- Foundry used: legendary (base speed 4 x 2.5 = 10), 4 legendary quality modules (+25% quality, -5% speed each -> speed 8).
  - => 4 crafts/s, 3 turbos per craft (2 x 1.5), i.e. 12 turbo/s, 160 W/s, 8 express/s, 160 lube/s. Matches the user's figures.
- Loop return per craft = 3 turbos x 0.125 sets = **37.5%** of ingredients (supercapacitor loop: 62.5%).
  - General rule: when the target is a direct ingredient, retention = 0.25 x (1 + productivity), independent of ingredient amounts.

## Open conflict: recycler speed
- User says one recycler (4 quality modules, slowdown included) does **16 turbo/s**.
- Calibration from the supercapacitor build: a 10 s recipe gives 1.6 items/s per recycler, so recycle time = recipe time / 16 at speed 1.0.
- A 2 s recipe then gives **8 turbo/s**. 16/s would need a 1 s recipe or recycler speed 2.0.
- Check `recipe.json` or the in-game recycler tooltip. It only changes the recycler count (factor 2), not foundries, yields or inputs.

## Assumptions for the turbo run (confirmed by user unless marked)
- Foundry quality 25%, recycler quality 25%.
- All turbo tiers are recycled, including legendary. No legendary foundry.
- Legendary tungsten plate is the product. Legendary express underground belts are a waste output (counted, not consumed).
- Normal-quality tungsten plate and express underground belts come from outside; lubricant is supplied freely.
- **Assumed, to confirm:** target is 100 legendary tungsten plate **per minute** (1.667/s). The user wrote only "100". The system is linear, so x60 if it was per second.

## Results (target 1.667 legendary W/s, 25%/25% quality)
| Tier | Foundries (exact) | Crafts/s | Turbos made/s |
|---|---|---|---|
| Normal | 1.295 | 5.18 | 11.65 |
| Uncommon | 0.208 | 0.83 | 5.37 |
| Rare | 0.085 | 0.34 | 1.68 |
| Epic | 0.030 | 0.12 | 0.59 |
| Legendary | none | - | 0.13 |

- Turbos recycled: 19.4/s -> **2.43 recyclers at 8/s** (1.21 at 16/s). Mixed pool, no sorting needed for the count.
- External normal input: **163.5 tungsten/s**, 8.2 express underground belts/s, 258.9 lubricant/s (all tiers).
- Legendary tungsten out: 1.667/s. Legendary express underground belts out (waste): 0.083/s.
- Cost: about **98 normal tungsten per legendary tungsten**.
- Real builds need whole machines; the exact counts are all small, so machines will be underused.
- One normal foundry alone gives 1.287 legendary W/s (77/min).

## Sensitivity: normal tungsten per legendary tungsten
| foundry q \ recycler q | 6.25% | 12.5% | 18.75% | 25% |
|---|---|---|---|---|
| 6.25% | 2345 | 990 | 536 | 332 |
| 12.5% | 990 | 491 | 295 | 197 |
| 18.75% | 536 | 295 | 190 | 134 |
| 25% | 332 | 197 | 134 | **98** |

Quality chance on both machines matters far more than machine count.

## Next steps for Claude Code
1. Read `recipe.json`. List every recipe with `tungsten-plate` as a direct ingredient, plus anything made from it that can be recycled.
2. For each candidate, collect: crafting machine and speed, craft time, product count, built-in productivity, whether productivity modules are allowed (max bonus), recycler time (= time / 16), fluid ingredients (not returned).
3. For each, run `qloop.solve()` from `qloop.py` and compute:
   - normal tungsten in per legendary tungsten out;
   - machine counts per tier (exact), power, total modules;
   - flows of the other ingredients and the waste output.
4. Rank by the user's chosen objective. Ask which one. Mention that other ingredients (e.g. express underground belts, ~8/s here) may cost more than tungsten.
5. Also sweep quality module count per machine type and productivity modules where allowed.
6. Re-check the 8 vs 16 turbo/s recycler rate against the data first.

## Solver
`qloop.py` (same folder). `solve(crafts_normal, out_per_craft, ret_per_item, q_craft, q_rec, recycle_top=True, feed_top=False)` returns crafts, items produced, items recycled and ingredient sets returned per tier. Results scale linearly with the number of normal-tier machines.
