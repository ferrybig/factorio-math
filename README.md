# Factorio quality upcycling math

Tools for finding the cheapest craft-and-recycle "quality upcycling" loop to turn a
normal-quality item into a legendary one in Factorio 2.1 (Space Age), and for estimating
the machine/beacon/space cost of running it at a target rate.

Everything here is built from a **live dump of your own game's data** (`recipes_list.json`,
`data-raw-dump.json`), not wiki numbers — recipe times, module slot counts, productivity
bonuses, crafting speeds, barrel recipes etc. are all read from these files, so the tools
stay correct across game version changes (e.g. the 2.1 recycling-speed rework) as long as
the dumps are refreshed.

## Files

- **`quality_tool.py`** — the main tool. Given an item name, finds the best craft+recycle
  loop(s) to get it to legendary quality, ranks candidates, and estimates machine/module/
  tile cost at a 60-items/s target rate. See `python3 quality_tool.py --help`.
- **`beacon_tool.py`** — a small standalone geometry simulator for beacon coverage
  (row layouts, one-sided layouts, fully-surrounded layouts) used to sanity-check the
  beacon assumptions `quality_tool.py` uses. Run directly: `python3 beacon_tool.py`.
- **`qloop.py`** — the original, simpler quality-upcycling matrix solver this project
  started from (single fixed recipe, hand-edited parameters). Superseded by the general
  search in `quality_tool.py`, kept for reference/history.
- **`handoff_legendary_tungsten.md`** — the original handoff note (from an earlier Claude
  web session) that started this project: the tungsten-plate turbo-underground-belt loop,
  the quality-upcycling matrix math, and the open questions that `quality_tool.py` was
  built to answer.
- **`recipes_list.json`** — a flat list of every recipe prototype from the game, as dumped
  by the game's own data export. **This is a subset of `data-raw-dump.json`** (it's the
  same information as `data-raw-dump.json["recipe"]`, just pre-flattened into a plain
  list) — kept as a separate file because that's the shape `quality_tool.py` was first
  written against; a future cleanup could regenerate it from `data-raw-dump.json` instead
  of shipping both, but today both files are actually read at runtime (`load_data()` in
  `quality_tool.py` opens both), so both are required as-is.
- **`data-raw-dump.json`** — the full raw game data dump (machines, modules, beacons,
  resources, technologies, etc). Large (~27MB).

## Refreshing the dumps

Run the game binary of the install you play (Steam: `~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Factorio`)
from its own folder, with Space Age enabled in `mod-list.json`:

```sh
./bin/x64/factorio --dump-data        # writes <write-data>/script-output/data-raw-dump.json (~/.factorio/ for Steam)
cp ~/.factorio/script-output/data-raw-dump.json data-raw-dump.json
python3 -c "import json; json.dump(list(json.load(open('data-raw-dump.json'))['recipe'].values()), open('recipes_list.json','w'), indent=2)"
```

It works while the game is running. `recipes_list.json` is just `data-raw-dump.json["recipe"]` as a
list. The web cache invalidates itself when the dumps change.

## Web UI

```sh
pip install -r requirements.txt   # numpy + jinja2, if you don't have them already
python3 -m webapp                 # http://127.0.0.1:8000/  (--host / --port to change)
```

`/` asks for an item; `/<item>/` (e.g. `/tungsten-plate/`) shows every loop ranked with bars
for input, area, power and quality modules, all per legendary item so the bars compare
loops directly. Other settings live in the path, `/<item>/<modules>-<research>/` (e.g.
`/tungsten-plate/epic-none/`): module quality is one of the five tiers, productivity
research is `late` (the default: level 20 of the productivity researches, +200% on every
capped recipe; the +300% cap would need level 30, which costs ~57x more) or `none`. Pick a loop and enter a target rate to get building counts, a flowchart, and
a belt-load table: every flow (inputs, crafters → recyclers, recycler output per ingredient
and mixed, total recycler input, outputs) split by quality, with how many belts of the
chosen type (speeds and max stack size from the dump) it needs. Crafters are counted per
quality tier; recyclers as one shared area, since they pick their recipe from what's
inserted and their mixed output is sorted afterwards. The planner state is kept in the URL's
query string, so links can be shared.

### Static site and deployment

```sh
python3 -m webapp.build           # every page as plain files in dist/ (~3100 pages, a few seconds)
```

The site is fully static: the dev server and the build render the same templates for the
same URLs, and search, "did you mean" suggestions and the settings dropdowns are
client-side (`webapp/static/search.js`). The host has to serve `<dir>/index.html` for
`<dir>/` and `404.html` for missing paths (that page offers suggestions for the mistyped
item). Pushing to `master` builds it in GitHub Actions (`.github/workflows/`), precompresses
it with brotli and rsyncs it to `factorio-math.ferrybig.nl`.

- `webapp/service.py` — model layer: loads the dumps once and caches `quality_tool.analyze()`
  results in memory and in `.cache/` (one JSON file per item + settings). The cache key
  includes a hash of `quality_tool.py` and the dumps' size/mtime, so editing the math or
  refreshing the dumps invalidates it automatically.
- `webapp/server.py` — controller: routes, page contexts, bar scaling (standard-library
  HTTP server, for development). Also serves `/api/<item>.json` with the raw cached analysis.
- `webapp/build.py` — renders every page with the same controller code into `dist/`.
- `webapp/templates/`, `webapp/static/` — views; `planner.js` scales the per-unit numbers
  to the requested rate and building quality in the browser, and redoes the crafter speed,
  power and area for the chosen beacons (mirroring `modules_for_target_rate`).
- `webapp/icons.py` — builds a sprite sheet of game icons from your local Factorio install
  (like Kirk McDonald's calculator does), into `webapp/static/icons/` (gitignored — it's
  Wube's art). The server builds it on startup if it's missing and it finds the game in a
  usual Steam folder; otherwise pass `--game-dir` or set `FACTORIO_DIR`. Rebuild after a
  game update with `python3 -m webapp.icons`. Needs Pillow; without it the UI has no icons.

Loops greyed out in the ranking are beaten by another loop on all four bars (input, area,
power, quality modules), so they're never the right choice.

## Usage

```sh
python3 quality_tool.py tungsten-plate
python3 quality_tool.py quantum-processor
python3 quality_tool.py holmium-plate --prod-effect 0.10   # model non-legendary productivity modules
python3 quality_tool.py <item> --research 200 --scrap-research 200
```

Key CLI flags (all have in-code docstrings/comments explaining the reasoning):

- `--quality-effect` / `--prod-effect` — per-module bonus, default legendary tier
  (6.25% quality, 25% productivity).
- `--research` / `--scrap-research` — late-game infinite-research productivity bonus for
  recipes that have one (processing-unit, plastic-bar, low-density-structure, rocket-fuel,
  steel-plate, rocket-part get this bonus on top of their modules, capped at +300% combined; scrap-recycling is
  not capped).
- `--w-ratio` / `--w-modules` / `--w-complexity` / `--w-space` / `--w-power` — composite
  score weights; see the printed `SCORE_HELP` block for the formula. These are
  deliberately rough placeholders to tune against your own judgement, not balanced
  constants.

## What the tool actually computes

For a target item, it looks for two different loop *shapes*, because they answer two
different questions:

- **"self" loop** — use the item's own recipe as the craft step, valid only when
  recycling the item returns its own ingredients (not itself, which would be a dead-end
  single-roll decay loop — checked automatically from the data). The item itself is the
  thing you want to keep, so once it reaches legendary it's *not* recycled further.
- **"self" loop with a detour** — some items have a second recipe that takes the item as its
  *only* ingredient, makes the same count back 1:1, and recycles into exactly what the item
  itself recycles into: hazard concrete (concrete → hazard concrete). Putting it between the
  crafter and the recycler adds one more quality roll without the recycler's 75% loss, so
  everything below legendary goes through the detour crafters (quality modules only) before
  being recycled; legendary items come straight out of the first crafter and are kept.
  Found generically by `find_detour` (concrete 15.2 → 6.2 crafts per legendary item).
- **"ingredient" loop** — find a recipe that consumes the item directly (e.g.
  turbo-underground-belt consumes tungsten-plate), and recycle *that*, even at legendary
  tier, specifically to extract the legendary ingredient back out.

Which one wins depends on whether the item's own recipe allows productivity modules and
whatever consumes it doesn't (e.g. quantum-processor's own recipe allows productivity;
everything that consumes it — railgun, fusion-reactor, etc — does not, so the self loop
wins by a wide margin there).

For every candidate it also reports:

- **raw/leg** — raw items (ores, stone, coal... fluids from the ground count as nothing)
  behind every normal-quality input the loop consumes, per legendary output. An extraction
  loop pays for the target item *and* the other ingredients its recipe needs (a steam
  engine's gears and pipes, not just its plates), and a self loop pays for its ingredient
  sets, so loops of different shapes compare on one unit. Inputs are expanded through the
  cheapest recipe that makes them (`make_raw_cost`); it is a resource count, not a
  production plan, and weighs every raw item the same. The underlying loop `ratio` (normal
  input per legendary output, independent of batch sizes and craft times) is still in each
  row.
- **`--intermediates`** — also counts the machines that make those normal-quality inputs
  from mined resources (`supply.py`: furnaces, miners, foundries... each at base speed, no
  at the best productivity setup of their recipe: every slot on productivity modules where the
  recipe takes them, plus the research bonus, under the +300% cap; no beacons), adding their tiles
  and power to the row, and replacing `raw/leg` with what the chain really mines or brings in. Without it only the loop itself (crafters, recyclers, beacons) is counted, so an
  extraction loop looks cheaper than it is: it still has to make the normal target item.
  Each row's `supply` field lists the machines per stage. The chain follows the row's surface:
  recipes the surface forbids are out, only what its planet mines or pumps (resources, tile
  fluids: water, lava, heavy oil, ammoniacal solution; what an item spoils into counts as made from it:
  Gleba's iron and copper ore come from bacteria, made by the iron-bacteria recipe or cultivated)
  is there, and the recipe with the best score wins, scored like the ranking: raw items against
  the cheapest alternative (an imported item counts as 10 raw items), area and power of its machines. So plastic is `plastic-bar` in a cryogenic plant on Nauvis, Vulcanus
  (coal liquefaction), Fulgora and Aquilo (coal brought in), and `bioplastic` in a biochamber on
  Gleba; iron plates on Vulcanus come from casting lava. Barrelable fluids can be imported,
  molten metal and ammonia cannot. A row that can be built anywhere (and the Space Platform,
  which mines and pumps nothing) gets its inputs from Nauvis when everything is there, else from
  the planet with the fewest imports.
- **Mixed routes** (`network.py`) — instead of one fixed loop shape the LP takes any set of
  recipes (`python3 network.py iron-plate pipe casting-pipe-to-ground`) and finds the cheapest
  mix in raw items for 1 legendary item/s: every recipe in every module split at every quality
  tier, recyclers for every item, normal-quality items bought at their raw cost.
  `python3 test_network.py` checks that it reproduces the tool's loops exactly (iron chest,
  concrete with and without the hazard detour...). `analyze(..., mixes=True)` (the site) adds
  **mixed route** rows: around each of the best loops it adds the recipes that make the same
  items another way (casting a pipe-to-ground instead of assembling it, concrete from molten
  iron), the target's own other recipes and one-step ingredients (a pipe from the target's
  plates), then solves twice, for the ranking score and for the fewest raw items, per host.
  A mix is shown only when it wins a bar by 3% and no other row is as good on all four bars.
  Because the LP picks the setup per quality, it can also beat a single loop on its own: quantum
  processor uses 5 productivity modules at the top tier and 1 quality + 4 productivity below it.
- **mods@60/s** / **tiles@60/s** — real machine/module/space cost at a 60-items/s target
  output rate, accounting for actual craft times (so a slow recipe like artillery-shell
  correctly needs far more machines than a fast one like turbo-transport-belt, which a
  naive per-machine module count would miss).
- **host / imports / penalty** — a planet-logistics estimate: which planet(s) the loop's
  fluid ingredients force it to be built on (or a Space Platform, if every forcing fluid
  can actually be barreled — checked against the real `fill-barrel`/`empty-barrel` recipes
  in the data, not guessed), narrowed to the surfaces the recipe's own `surface_conditions`
  allow (checked against each planet's `surface_properties` in the dump, e.g.
  electromagnetic-plant needs magnetic field ≥ 99 → Fulgora only, the turbo belts need
  pressure 4000 → Vulcanus only), which other planets' solid ingredients need importing, and a
  rough host size penalty (Aquilo ×3 for its heating mechanic, Space Platform ×1.2,
  confirmed by the user; everything else defaults to ×1 pending real numbers).

### Known simplifications (by design, not oversights)

- The size/tile estimate is a rough planning number, not a layout solver — "if we want to
  do better than an estimation, we need to actually build and test the factory, this has
  too many factors." It assumes a fixed number of legendary speed beacons *in range of*
  every crafter in an all-productivity (0 quality module) craft stage — 8 around a 3×3 or
  4×4 building, 10 around a 5×5, 3 on Aquilo (heating makes dense beacon packing
  impractical there) — and a fixed footprint+infrastructure tile
  allowance per machine type.
- Beacons aren't counted: how many a build needs depends on its layout (one crafter needs
  8, a 2×4 block 21), so the tool only says how many reach each crafter. The planner lets
  you change that number and the beacons' quality (distribution effectivity 1.5 + 0.2 per
  quality level, power × the quality's `beacon_power_usage_multiplier`, both from the dump).
- Power is a rough estimate: each machine's base usage, +80% per productivity module, the
  speed beacons' consumption penalty, and ~2 beacons per beaconed crafter
  (`BEACONS_PER_CRAFTER_FOR_POWER`). A biochamber's nutrient fuel
  counts as power at 500kW × 1.2 for spoilage (`BURNER_SPOILAGE_FACTOR`), which roughly
  offsets the idle drain that isn't counted for electric machines. `--w-power` (MW at 60/s)
  is 0 by default, so it doesn't change the ranking.
- "Recycle only" loops (recycling the item gives back the item itself, e.g. tungsten-plate)
  are modelled as one craft followed by repeated recycling of everything below legendary.
- The planet/import tagging is a one-ingredient-level-deep keyword scan, not a recursive
  supply-chain trace — intermediate items whose own recipe needs a planet-exclusive
  ingredient (like carbon-fiber needing Gleba's yumako-mash) only get caught if they're
  listed explicitly in `IMPORT_ITEM_SIGNATURES`.
- A recipe that consumes a lot of the target ingredient per craft (e.g. building a new
  electromagnetic-plant: 150 holmium-plate/craft) needs far fewer machines for the same
  real throughput than one that consumes little (e.g. supercapacitor: 2 holmium-plate/
  craft), even with a worse atom-efficiency ratio — a genuine throughput-vs-atom-
  efficiency trade-off the tool surfaces but doesn't resolve for you; which one actually
  matters depends on what you're optimizing for.
- Legendary-building speed bonuses (the ~2.5x crafting-speed multiplier a legendary-
  quality building gets) are deliberately *not* applied to the mods@60/s or size
  estimates, since they'd multiply every candidate equally and cancel out of the relative
  ranking — this keeps absolute machine counts on the low side but keeps comparisons
  between candidates correct.

## beacon_tool.py

A separate, smaller script used to sanity-check the beacon assumptions above. Places
machines and beacons on an integer tile grid using their real collision boxes and the
beacon's actual 9×9 supply area (beacon footprint 3×3 + `supply_area_distance` 3 tiles on
each side, matching the wiki's "9×9 square" description exactly), then counts real overlap
rather than guessing. Covers three layout shapes for 3×3 (assembler/biochamber), 4×4
(EM plant), and 5×5 (foundry/cryogenic plant) footprints:

- **row layout** — beacon row / gap / machine row / gap / beacon row (both sides).
- **one-sided layout** — empty row (for belts/inserters) / machines / gap / beacons (one
  side only) — the practical option when you need routing space.
- **fully-surrounded layout** — a dedicated ring of beacons around one machine, not
  shared with neighbors.

Note: this simulation's row-layout numbers don't exactly match in-game-tested results
(it found 6 beacons covering a 3×3 machine in the best row layout found, not the
remembered 8) — it doesn't model beacon-row offset/stagger, which real layouts use to
squeeze out more shared coverage. Trust in-game-confirmed numbers over this simulation for
exact beacon-sharing counts; it's better for the shape of the trade-off (diminishing
returns going from 8→12 beacons: +1768%→+2165%, i.e. 50% more beacons for 22% more speed)
than for nailing the precise optimal integer.
