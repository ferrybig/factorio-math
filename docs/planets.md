# How the planets work (reference for the supply chain)

Notes from the game's player, to keep the tool's assumptions honest. "Free" below means no
power and no effort to gather. What the tool models today is in the last section.

## Gleba

Designed around "items keep flowing": spoilable resources and nutrients instead of power, and
loops.

- **Plants.** Jellynut and yumako grow on trees at 100% common quality, then become yumako
  mash, jelly and seeds. That recipe accepts quality modules. Seeds are planted again as trees,
  which closes the cycle (agricultural towers and tree planting give infinite resources).
- **Pentapod eggs** are farmed in person, then duplicated with nutrients, bioflux and water. They
  go into science and biochambers.
- **Stone** is mined, but there is not much of it.
- **Spoilage** counts as waste, but some recipes need a lot of it. The best source is recycling
  nutrients.
- **Iron and copper ore** come from bacteria: an expensive first recipe, then a cheap multiplying
  (cultivation) recipe, a loop like the eggs. Bacteria spoil into ore.
- **Water** is basically free.
- A higher quality on a spoilable item lengthens its spoil timer. When you craft from
  spoilables, the result's timer follows the inputs, except in catalyst recipes.
- Biochambers burn nutrients instead of power; the tool counts the nutrients as power.

## Nauvis

- Mined: coal, stone, iron, copper, uranium ore (needs sulfuric acid). Crude oil is pumped from
  resource nodes. Water is free.
- Iron plates are commonly made with two foundry steps (ore plus calcite melted into liquid, then
  cast into plates), which are very power and resource efficient. An electric furnace takes quality
  modules directly, but quality miners plus quality furnaces are not expected to beat the extra
  resources the two foundry steps give.

## Fulgora

- Scrap is mined and then recycled into various resources.
- Heavy oil is basically free (no power to extract, plenty of it), like water on Gleba and Nauvis.

## Vulcanus

The planet of liquids.

- Magma (lava) is free; stone is a by-product of turning magma into iron or copper, so there is
  usually plenty of it, unless you make production science packs here.
- Coal, calcite and tungsten ore are mined. Sulfuric acid is pumped from resource nodes and, with
  calcite, makes steam. Power is meant to come from that steam.
- Coal becomes heavy oil with simple coal liquefaction, then the coal liquefaction loop runs.
- Early on the three mined resources are balanced in consumption; later people switch over.

## Aquilo

- Not all basic resources are there; it is a late-game planet.
- Buildings must touch a heat pipe or they freeze, which prevents compact builds: hence the
  larger size penalty.
- Ammoniacal solution is free. Crude oil, fluorine and lithium brine are pumped from resource
  nodes; the lithium brine nodes are not infinite.

## Space platforms

- They fly between planets; speed depends on weight, so you want them small.
- Resources come from asteroids: collectors gather chunks, crushers process them into raw
  resources, which are then made into what you want. Builds that run on collected resources are
  possible, e.g. space science is commonly made from collected ice instead of imported things.

## Science

You make as much science as you can. Quality science would add value, but mixed-quality science
is annoying to transport, so people rarely make it, since only a little quality science is
awkward to use.

## What the tool does with this today

- Per planet it knows what is mined or pumped (resources and tile fluids) and which recipes the
  surface allows; everything else is made there or brought in. Only fluids with a barrel recipe can
  be brought in.
- Gleba ore comes from the iron/copper-bacteria recipe or cultivation, spoiling into ore.
- **Not modelled:** agricultural towers and planting (jelly, yumako, seeds and eggs count as
  free local items), spoilage timers and quality, nutrients as a resource, Fulgora scrap
  recycling, asteroid collection (platforms are treated as mining nothing, their inputs come from
  a planet), heat pipes beyond the Aquilo size penalty, science packs.
