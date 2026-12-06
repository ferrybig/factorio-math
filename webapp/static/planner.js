// Build planner for the item page. The server sends every loop's numbers per 1 legendary
// item/s (row.per_unit); everything here is linear, so the planner only scales them by the
// requested rate and the building-quality speed multiplier, and redoes the crafter speed
// for the chosen beacons (see machineModel) -- no server round-trip.
(() => {
  const data = JSON.parse(document.getElementById("loop-data").textContent);
  const TIER_COLORS = {
    normal: "#c2c2c2", uncommon: "#4ccf63", rare: "#4a9cf0", epic: "#bd5cf0", legendary: "#ffa53a",
  };
  const BEACON_COLOR = "#7fc4ff";
  const SVG_NS = "http://www.w3.org/2000/svg";

  const planner = document.getElementById("planner");
  const rateEl = document.getElementById("plan-rate");
  const perEl = document.getElementById("plan-per");
  const bqEl = document.getElementById("plan-bq");
  const beltEl = document.getElementById("plan-belt");
  const beaconsEl = document.getElementById("plan-beacons");
  const beqEl = document.getElementById("plan-beq");
  const beaconControls = document.getElementById("plan-beacon-controls");
  const rankRateEl = document.getElementById("rank-rate");
  const rankPerEl = document.getElementById("rank-per");
  const rowEls = [...document.querySelectorAll(".rank-row")];
  let pick = null;

  const display = (name) => name.replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase());
  const whole = (x) => (x < 1e-9 ? 0 : Math.ceil(x - 1e-9));
  const sum = (xs) => xs.reduce((a, b) => a + b, 0);
  const clip = (text, n) => (text.length > n ? `${text.slice(0, n - 1)}…` : text);

  function fmt(x) {
    if (!isFinite(x)) return "–";
    if (Number.isInteger(x)) return x.toLocaleString("en-US");
    if (x >= 1000) return Math.round(x).toLocaleString("en-US");
    if (x >= 100) return x.toFixed(0);
    if (x >= 10) return x.toFixed(1);
    if (x >= 0.01) return x.toFixed(2);
    return x > 0 ? "0.01" : x.toFixed(2);   // tiny but non-zero: round up, never show 0
  }

  function fmtPower(watts) {
    if (watts >= 1e9) return [(watts / 1e9).toFixed(2), "GW"];
    if (watts >= 1e6) return [fmt(watts / 1e6), "MW"];
    return [fmt(watts / 1e3), "kW"];
  }

  // ---------- icons (sprite sheet built from the local game install, may be absent) ----------
  const sheet = data.icons;

  const hasQuality = (quality) => quality && quality !== "normal";
  const badgeSize = (size) => Math.max(6, Math.round(size * 0.45));

  // quality: a non-normal tier gets its badge in the bottom-left corner, like in the game
  function iconHtml(name, size, quality, cls = "icon") {
    const pos = sheet && sheet.icons[name];
    if (!pos) return "";
    const k = size / sheet.cell;
    const badge = hasQuality(quality) ? iconHtml(`quality-${quality}`, badgeSize(size), null, "icon icon-quality") : "";
    return `<span class="${cls}${badge ? " has-quality" : ""}" title="${display(name)}${badge ? ` (${quality})` : ""}" ` +
      `style="width:${size}px;height:${size}px;` +
      `background-position:-${pos[0] * k}px -${pos[1] * k}px;background-size:${sheet.width * k}px ${sheet.height * k}px">${badge}</span>`;
  }

  // ---------- state <-> URL ----------
  const params = new URLSearchParams(location.search);
  if (params.has("rate")) rateEl.value = params.get("rate");
  if (params.get("per") === "min") perEl.value = "min";
  rankRateEl.value = rateEl.value;
  rankPerEl.value = perEl.value;
  if (data.tierMultiplier[params.get("bq")]) bqEl.value = params.get("bq");
  if ([...beltEl.options].some((o) => o.value === params.get("belt"))) beltEl.value = params.get("belt");
  if (data.tierMultiplier[params.get("beq")]) beqEl.value = params.get("beq");

  function saveState() {
    const p = new URLSearchParams(location.search);
    if (pick !== null) p.set("pick", pick);
    p.set("rate", rateEl.value);
    p.set("per", perEl.value);
    p.set("bq", bqEl.value);
    p.set("belt", beltEl.value);
    p.set("beacons", beaconsEl.value);
    p.set("beq", beqEl.value);
    history.replaceState(null, "", `${location.pathname}?${p}`);
  }

  // picking another loop resets the beacon count to that loop's default
  function select(i, scroll, save = true, beacons = null) {
    if (!data.rows[i]) return;
    if (i !== pick || beacons !== null) beaconsEl.value = beacons ?? data.rows[i].per_unit.beacons_in_range;
    pick = i;
    rowEls.forEach((el, j) => {
      el.classList.toggle("selected", j === i);
      const btn = el.querySelector("[data-plan]");
      if (btn) btn.setAttribute("aria-pressed", j === i ? "true" : "false");
    });
    planner.hidden = false;
    render();
    if (save) saveState();
    if (scroll) planner.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // Enter in a field must not submit (no inline onsubmit: the site's CSP blocks inline handlers)
  document.getElementById("plan-controls").addEventListener("submit", (event) => event.preventDefault());
  rowEls.forEach((el, i) => el.addEventListener("click", () => select(i, true)));
  [rateEl, perEl, bqEl, beltEl, beaconsEl, beqEl].forEach((el) => el.addEventListener("input", () => {
    rankRateEl.value = rateEl.value;
    rankPerEl.value = perEl.value;
    updateRanking();
    render();
    saveState();
  }));
  // the rate above the ranking is the planner's rate, kept in sync both ways
  document.getElementById("rank-controls").addEventListener("submit", (event) => event.preventDefault());
  [rankRateEl, rankPerEl].forEach((el) => el.addEventListener("input", () => {
    rateEl.value = rankRateEl.value;
    perEl.value = rankPerEl.value;
    updateRanking();
    render();
    saveState();
  }));

  // The numbers under the ranking bars: each metric is per 1 legendary/s, so scale by the rate.
  const ABS = {
    input: (v) => `${fmt(v)} raw/s`,
    area: (v) => `~${fmt(v)} tiles`,
    power: (v) => fmtPower(v * 1e6).join(" "),
    quality_modules: (v) => `${fmt(v)} modules`,
  };
  function updateRanking() {
    const perSec = Math.max(0, parseFloat(rankRateEl.value) || 0) / (rankPerEl.value === "min" ? 60 : 1);
    document.querySelectorAll(".metric[data-metric]").forEach((m) => {
      const out = m.querySelector(".bar-abs");
      if (out) out.textContent = ABS[m.dataset.metric](parseFloat(m.dataset.perUnit) * perSec);
    });
  }

  // ---------- rendering ----------
  function card(label, value, sub, icon = "") {
    return `<div class="card"><div class="card-label">${label}</div>` +
      `<div class="card-value">${icon}${value}</div>${sub ? `<div class="card-sub">${sub}</div>` : ""}</div>`;
  }

  // area a beacon ring adds per crafter, in rows of tiles (quality_tool.beacon_v_addition)
  function beaconRows(h, n) {
    if (n <= 0) return 0;
    if (n === 1 && h !== 5) return 1;
    return n <= 4 ? 1.75 : 2.5;
  }

  // Mirrors quality_tool.modules_for_target_rate for n beacons of quality beq in range of
  // each crafter. Per 1 legendary item/s with normal-quality buildings. Beacons themselves
  // aren't counted (that depends on the layout); power assumes ~2 per crafter.
  function machineModel(row, n, beq) {
    const pu = row.per_unit, m = data.model, beacon = m.beacons.tiers[beq];
    n = pu.beacon_eligible ? n : 0;
    const reach = n > 0 ? beacon.effectivity * Math.sqrt(n) * m.beacons.slots : 0;
    const speed = Math.max(m.min_speed, 1 + pu.module_speed + reach * m.speed_module);
    const consumption = Math.max(m.min_consumption, 1 + pu.module_consumption + reach * m.speed_module_consumption);
    const crafters = pu.craft_machines_base.map((x) => x / speed);
    const nCrafters = sum(crafters), nRecyclers = sum(pu.recycle_machines);
    const beaconsForPower = nCrafters * Math.min(m.beacons_for_power, n);
    // detour crafters (quality modules only, no beacons) are a separate machine type
    const nDetour = pu.detour ? sum(pu.detour_machines) : 0;
    return {
      n, crafters,
      power: nCrafters * pu.crafter_base_w * consumption + nRecyclers * pu.recycler_w + beaconsForPower * beacon.power_w +
        nDetour * (pu.detour_crafter_w || 0),
      area: nCrafters * pu.craft_h * (pu.craft_v + beaconRows(pu.craft_h, n)) + nRecyclers * pu.recycler_tiles +
        nDetour * (pu.detour_h || 0) * (pu.detour_v || 0),
    };
  }

  function render() {
    const row = data.rows[pick];
    const pu = row.per_unit;
    if (pu.kind === "network") return renderNetwork(row, pu);
    const perMin = perEl.value === "min";
    const unit = perMin ? "/min" : "/s";
    const perSec = Math.max(0, parseFloat(rateEl.value) || 0) / (perMin ? 60 : 1);
    const flow = perSec * (perMin ? 60 : 1);    // per-unit flows -> chosen display unit
    const bq = bqEl.value, mq = data.moduleTier, beq = beqEl.value;
    const k = perSec / data.tierMultiplier[bq];   // machine counts shrink with building speed

    beaconControls.style.display = pu.beacon_eligible ? "" : "none";
    const nIn = Math.min(20, Math.max(0, Math.round(parseFloat(beaconsEl.value))));
    const model = machineModel(row, isFinite(nIn) ? nIn : pu.beacons_in_range, beq);
    const crafters = model.crafters.map((x) => x * k);
    const recyclers = pu.recycle_machines.map((x) => x * k);
    const detour = pu.detour ? pu.detour_machines.map((x) => x * k) : null;   // detour crafters per tier
    const nDetour = detour ? sum(detour.map(whole)) : 0;
    const totalCrafters = sum(crafters);
    const nCrafters = sum(crafters.map(whole));
    // recyclers pick their recipe from whatever is inserted, so they're one shared area:
    // round up once over all qualities, not per quality like the crafters
    const nRecyclers = whole(sum(recyclers));
    const qualityModules = nCrafters * row.n_qual + nRecyclers * row.recycler_slots +
      (detour ? nDetour * pu.detour_n_qual : 0);
    const supW = (row.supply ? row.supply.power_w : 0) * k;   // the input machines, when the page counts them
    const [power, powerUnit] = fmtPower(model.power * k + supW);
    const kindName = { extract: "extraction loop", self: "self loop", decay: "recycle-only loop" }[pu.kind];
    const slots = data.model.beacons.slots;

    document.getElementById("plan-title").innerHTML =
      `Build plan: <span class="q-legendary">${display(row.name)}</span> ${kindName}` +
      (detour ? ` with a <span class="q-legendary">${display(pu.detour)}</span> detour` : "");

    const noCraft = pu.recycle_only;   // recyclers only, no crafter stage
    let cards = noCraft ? "" :
      card("Crafting machines", fmt(nCrafters), `${display(row.machine)} · exact ${fmt(totalCrafters)}`, iconHtml(row.machine, 24, bq));
    if (detour) {
      cards += card(`${display(pu.detour)} crafters`, fmt(nDetour),
        `${display(pu.detour_machine)} · exact ${fmt(sum(detour))} · ${pu.detour_n_qual} per crafter`, iconHtml(pu.detour_machine, 24, bq));
    }
    cards += card("Recyclers", fmt(nRecyclers), `one shared area · exact ${fmt(sum(recyclers))}`, iconHtml("recycler", 24, bq));
    cards += card("Quality modules", fmt(qualityModules),
      noCraft ? `${row.recycler_slots} per recycler` : `${row.n_qual} per crafter, ${row.recycler_slots} per recycler`,
      iconHtml("quality-module-3", 24, mq));
    if (row.n_prod) {
      cards += card("Productivity modules", fmt(nCrafters * row.n_prod), `${row.n_prod} per crafter`, iconHtml("productivity-module-3", 24, mq));
    }
    if (model.n) {
      cards += card("Beacons in range", `${model.n} <small>per crafter</small>`,
        `${slots} ${iconHtml("speed-module-3", 16, mq)} each · the total depends on your layout`, iconHtml("beacon", 24, beq));
    }
    const sup = row.supply;   // machines making the normal inputs, when the page counts intermediates
    const [supPower, supPowerUnit] = sup ? fmtPower(sup.power_w * k) : ["", ""];
    if (sup) {
      cards += card("Input machines", fmt(sum(sup.stages.map((s) => whole(s.machines * k)))),
        `${sup.stages.length} stages from mined resources · ${supPower} ${supPowerUnit}` + supplyModules(sup, k));
    }
    cards += card("Power", `${power} ${powerUnit}`,
      (noCraft || row.machine_electric ? "at full load" : `incl. ${display(row.machine)} fuel (+20% for spoilage)`) +
      (supW ? ` · incl. ${supPower} ${supPowerUnit} for the inputs` : "") +
      (model.n ? ` · beacons ≈ ${Math.min(data.model.beacons_for_power, model.n)} per crafter` : ""));
    cards += card("Area", `~${fmt((model.area + (sup ? sup.size : 0)) * row.size_penalty * k)}`,
      `tiles · ${row.host}${sup ? ` · incl. ~${fmt(sup.size * row.size_penalty * k)} for the inputs` : ""}`);
    document.getElementById("plan-summary").innerHTML = cards;

    renderSupply(row, k, bq);
    renderBelts(row, pu, perSec, flow, unit);
    renderTable(row, pu, crafters, recyclers, detour, flow, unit);
    if (pu.kind === "decay") renderDecayFlow(row, pu, crafters, recyclers, flow, unit);
    else renderFlow(row, pu, crafters, recyclers, detour, model.n, flow, unit);

    document.getElementById("plan-note").textContent = noCraft ?
      `Recyclers only: ${display(row.name)} has no recipe of its own, so normal ${display(row.name)} goes ` +
      `straight into recyclers with ${row.recycler_slots} ${mq} quality modules, and everything below ` +
      `legendary is recycled again. Recyclers round up once, as one shared area. ` +
      `${bq} buildings run ${data.tierMultiplier[bq]}× faster than normal ones. ` +
      `Power and area are estimates; input and output rates are exact for this model.` :
      (detour ? `Detour: everything ${display(row.name)} crafted below legendary goes through ${display(pu.detour)} ` +
        `(1:1, ${pu.detour_n_qual} quality modules, one more quality roll without any loss) before it is recycled, ` +
        `and recycling it returns the same ingredients as recycling ${display(row.name)}. ` : "") +
      `Crafter counts round up per quality tier (each tier is its own production line); recyclers ` +
      `round up once, as one shared area whose mixed output is sorted afterwards. ` +
      `Crafters: ${display(row.machine)} with ${row.n_qual} quality${row.n_prod ? ` + ${row.n_prod} productivity` : ""} modules` +
      `${model.n ? ` and ${model.n} ${beq} beacons in range (${slots} ${mq} speed modules each)` : ""}; ` +
      `${bq} buildings run ${data.tierMultiplier[bq]}× faster than normal ones. ` +
      `Power and area are estimates; input and output rates are exact for this model.`;
  }


  // ---------- mixed routes (network.py) ----------
  // A mix has no fixed loop shape: stages (a recipe in one module setup at one input quality)
  // plus the edges between stage groups, so it gets its own cards, tables and flowchart.
  function renderNetwork(row, pu) {
    const perMin = perEl.value === "min";
    const unit = perMin ? "/min" : "/s";
    const perSec = Math.max(0, parseFloat(rateEl.value) || 0) / (perMin ? 60 : 1);
    const flow = perSec * (perMin ? 60 : 1);
    const bq = bqEl.value, mq = data.moduleTier;
    const k = perSec / data.tierMultiplier[bq];
    const tiers = data.tiers, top = tiers.length - 1;
    beaconControls.style.display = "none";

    const crafts = pu.stages.filter((s) => s.kind === "craft");
    const recycles = pu.stages.filter((s) => s.kind === "recycle");
    // crafters round up per recipe, setup and quality (each is its own building line); recyclers once
    const nCrafters = sum(crafts.map((s) => whole(s.machines * k)));
    const nRecyclers = whole(sum(recycles.map((s) => s.machines * k)));
    const qualityModules = sum(crafts.map((s) => whole(s.machines * k) * s.n_qual)) + nRecyclers * row.recycler_slots;
    const prodModules = sum(crafts.map((s) => whole(s.machines * k) * s.n_prod));
    const sup = row.supply;
    const [power, powerUnit] = fmtPower((pu.power_w + (sup ? sup.power_w : 0)) * k);
    const [supPower, supPowerUnit] = sup ? fmtPower(sup.power_w * k) : ["", ""];

    document.getElementById("plan-title").innerHTML =
      `Build plan: <span class="q-legendary">${pu.recipes.map(display).join(" + ")}</span> mixed route`;
    let cards = card("Crafting machines", fmt(nCrafters), `${crafts.length} recipe × setup × quality lines`, iconHtml(row.machine, 24, bq));
    cards += card("Recyclers", fmt(nRecyclers), `one shared area · exact ${fmt(sum(recycles.map((s) => s.machines * k)))}`, iconHtml("recycler", 24, bq));
    cards += card("Quality modules", fmt(qualityModules), "set per machine line, see the table", iconHtml("quality-module-3", 24, mq));
    if (prodModules) cards += card("Productivity modules", fmt(prodModules), "set per machine line", iconHtml("productivity-module-3", 24, mq));
    if (sup) {
      cards += card("Input machines", fmt(sum(sup.stages.map((s) => whole(s.machines * k)))),
        `${sup.stages.length} stages from mined resources · ${supPower} ${supPowerUnit}` + supplyModules(sup, k));
    }
    cards += card("Power", `${power} ${powerUnit}`, "at full load, incl. the beacons of all-productivity lines" +
      (sup ? ` · incl. ${supPower} ${supPowerUnit} for the inputs` : ""));
    cards += card("Area", `~${fmt((pu.size + (sup ? sup.size : 0)) * row.size_penalty * k)}`,
      `tiles · ${row.host}${sup ? ` · incl. ~${fmt(sup.size * row.size_penalty * k)} for the inputs` : ""}`);
    document.getElementById("plan-summary").innerHTML = cards;

    renderSupply(row, k, bq);
    renderNetworkBelts(pu, perSec, flow, unit);
    renderNetworkTable(pu, k, unit);
    renderNetworkFlow(row, pu, k, flow, unit);
    document.getElementById("plan-note").textContent =
      `Mixed route: the cheapest mix of ${pu.recipes.map(display).join(", ")} (and recycling) found by a linear program over ` +
      `every module setup and quality, optimised for ${row.goal === "resource" ? "the fewest raw items" : "the ranking score"}. ` +
      `Beacons: every all-productivity line gets the same number in range as the other loops assume on ${row.host} (fixed here). ` +
      `Crafter lines round up per recipe, setup and quality; recyclers round up once, as one shared area. ` +
      `${bq} buildings run ${data.tierMultiplier[bq]}× faster than normal ones. Power and area are estimates; flows are exact for this model.`;
  }

  // what each item needs on belts: everything that goes into machines, by quality
  function renderNetworkBelts(pu, perSec, flow, unit) {
    const tiers = data.tiers, top = tiers.length - 1;
    const beltRate = parseFloat(beltEl.value);
    const lines = [];
    for (const [name, groups] of Object.entries(pu.items)) {
      const used = tiers.map((_, t) => sum(Object.values(groups.used).map((v) => v[t])));
      if (sum(used) > 1e-9) lines.push([`${iconHtml(name, 16)}${display(name)} <span class="exact">into machines</span>`, used,
        pu.inputs.some((i) => i.name === name && i.type === "fluid")]);
    }
    for (const inp of pu.inputs.filter((i) => i.type === "fluid")) {
      lines.push([`${iconHtml(inp.name, 16)}${display(inp.name)} <span class="exact">in</span>`, tiers.map((_, t) => (t === 0 ? inp.rate : 0)), true]);
    }
    lines.push([`${iconHtml(data.item, 16)}${display(data.item)} <span class="exact">out</span>`, tiers.map((_, t) => (t === top ? 1 : 0))]);
    const cell = (v) => `<td>${v > 1e-12 ? fmt(v * flow) : '<span class="zero">–</span>'}</td>`;
    let html = `<thead><tr><th>Flow (${unit.slice(1)})</th>` +
      tiers.map((t) => `<th class="q-${t}">${iconHtml(`quality-${t}`, 16)}</th>`).join("") +
      `<th>Total${unit}</th><th>Belts</th></tr></thead><tbody>`;
    for (const [label, values, fluid] of lines) {
      const total = sum(values), belts = total * perSec / beltRate;
      html += `<tr><td class="flow">${label}</td>${values.map(cell).join("")}<td>${fmt(total * flow)}</td>` +
        `<td>${fluid ? '<span class="exact">pipe</span>' : `<span class="belts">${whole(belts)}</span><span class="exact">${fmt(belts)}</span>`}</td></tr>`;
    }
    document.getElementById("plan-belts").innerHTML = html + "</tbody>";
  }

  // machines per stage group: one row per recipe (recyclers last), tiers across, with each
  // quality's module setup, since a mix may craft the low tiers differently from the top one
  function renderNetworkTable(pu, k, unit) {
    const tiers = data.tiers;
    const groups = new Map();
    for (const s of pu.stages) {
      const id = s.kind === "recycle" ? `${s.recipe}-recycling` : s.recipe;
      if (!groups.has(id)) groups.set(id, { id, machine: s.machine, kind: s.kind, byTier: tiers.map(() => null) });
      groups.get(id).byTier[s.tier] = s;
    }
    const ordered = [...groups.values()].sort((a, b) => (a.kind === "recycle") - (b.kind === "recycle"));
    let html = `<thead><tr><th>Stage</th>${tiers.map((t) => `<th class="q-${t}">${iconHtml(`quality-${t}`, 16)}</th>`).join("")}<th>Machines</th></tr></thead><tbody>`;
    for (const g of ordered) {
      const cells = g.byTier.map((s) => {
        if (!s) return '<td><span class="zero">–</span></td>';
        const setup = s.kind === "recycle" ? "" : `<span class="exact">${s.n_qual}Q${s.n_prod ? ` ${s.n_prod}P` : ""}</span>`;
        return `<td>${g.kind === "recycle" ? fmt(s.machines * k) : whole(s.machines * k)} ${setup}<br><span class="exact">${fmt(s.crafts * k)}/s</span></td>`;
      });
      const total = g.kind === "recycle" ? whole(sum(g.byTier.filter(Boolean).map((s) => s.machines * k)))
        : sum(g.byTier.filter(Boolean).map((s) => whole(s.machines * k)));
      html += `<tr><td class="flow">${iconHtml(g.machine, 16, bqEl.value)} ${display(g.id)}</td>${cells.join("")}<td>${fmt(total)}</td></tr>`;
    }
    document.getElementById("plan-tiers").innerHTML = html + "</tbody>";
  }

  // one box per stage group, laid out in layers by what feeds what; recycler returns curve back underneath
  function renderNetworkFlow(row, pu, k, flow, unit) {
    const svg = document.getElementById("plan-flow");
    svg.replaceChildren();
    svg.append(arrowDefs());
    const tiers = data.tiers, top = tiers.length - 1, bq = bqEl.value;
    const groups = new Map();
    for (const s of pu.stages) {
      const id = s.kind === "recycle" ? `${s.recipe}-recycling` : s.recipe;
      if (!groups.has(id)) groups.set(id, { id, machine: s.machine, kind: s.kind, count: 0, exact: 0, setups: new Map() });
      const g = groups.get(id);
      g.count += s.kind === "recycle" ? 0 : whole(s.machines * k);
      g.exact += s.machines * k;
      if (s.kind === "craft") g.setups.set(`${s.n_qual}Q${s.n_prod}P`, (g.setups.get(`${s.n_qual}Q${s.n_prod}P`) || []).concat(["N", "U", "R", "E", "L"][s.tier]));
    }
    for (const g of groups.values()) if (g.kind === "recycle") g.count = whole(g.exact);
    // the legendary output leaves from whichever stages make more of it than they use
    const edges = pu.edges.map((e) => ({ ...e }));
    for (const [g, v] of Object.entries(pu.items[data.item]?.made || {})) {
      const surplus = v[top] - ((pu.items[data.item].used[g] || [])[top] || 0);
      if (g !== "buy" && surplus > 1e-9) edges.push({ source: g, target: "out", item: data.item, rate: surplus, tiers: tiers.map((_, t) => (t === top ? surplus : 0)) });
    }
    const ids = ["buy", ...groups.keys(), "out"];
    const layer = Object.fromEntries(ids.map((i) => [i, 0]));
    const isRec = (id) => groups.get(id)?.kind === "recycle";
    for (let n = 0; n < ids.length; n++) {
      for (const e of edges) if (!isRec(e.source) && e.target !== "buy" && layer[e.target] < layer[e.source] + 1 && layer[e.source] < ids.length) layer[e.target] = layer[e.source] + 1;
    }
    const maxLayer = Math.max(...ids.filter((i) => i !== "out").map((i) => layer[i]));
    for (const id of groups.keys()) if (isRec(id)) layer[id] = Math.max(layer[id], maxLayer);
    const lastLayer = Math.max(...ids.filter((i) => i !== "out").map((i) => layer[i])) + 1;
    layer.out = lastLayer;
    const boxW = 170, boxH = 74, gapX = 70, gapY = 22, x0 = 20;
    const byLayer = [];
    ids.forEach((id) => (byLayer[layer[id]] = byLayer[layer[id]] || []).push(id));
    const pos = {};
    let H = 0;
    byLayer.forEach((col, li) => {
      col.forEach((id, i) => { pos[id] = { x: x0 + li * (boxW + gapX), y: 20 + i * (boxH + gapY), h: id === "buy" ? 28 + Math.max(1, pu.inputs.length) * 20 : boxH }; });
      H = Math.max(H, 20 + col.reduce((a, id) => a + pos[id].h + gapY, 0));
    });
    const W = x0 * 2 + byLayer.length * (boxW + gapX) - gapX;
    const under = H + 30;
    const maxRate = Math.max(...edges.map((e) => e.rate), 1e-9);
    const edgeLayer = el("g", {});
    svg.append(edgeLayer);

    for (const [id, p] of Object.entries(pos)) {
      if (id === "buy") {
        listBox(svg, p.x, p.y, boxW + 20, "Bought, normal quality", pu.inputs.map((i) => ({
          rate: fmt(i.rate * flow), name: i.name, color: i.type === "fluid" ? "#7fc4ff" : "#e8e8e8", note: i.type === "fluid" ? "fluid" : "" })));
        p.w = boxW + 20;
      } else if (id === "out") {
        listBox(svg, p.x, p.y, boxW, "Legendary output", [{ rate: fmt(flow), name: data.item, color: TIER_COLORS.legendary }]);
        pos[id].h = 68;
      } else {
        const g = groups.get(id);
        const grp = el("g", {});
        const color = g.kind === "recycle" ? "#9c9a96" : TIER_COLORS.legendary;
        grp.append(el("rect", { x: p.x, y: p.y, width: boxW, height: boxH, fill: "#242324", stroke: color, "stroke-width": 2 }));
        icon(grp, g.kind === "recycle" ? g.id.replace(/-recycling$/, "") : g.id, p.x + 6, p.y + 6, 24);
        text(grp, p.x + 36, p.y + 22, clip(display(g.kind === "recycle" ? g.id.replace(/-recycling$/, "") : g.id), 17), { "font-size": 13, "font-weight": 700 });
        const hasIcon = icon(grp, g.machine, p.x + 6, p.y + 36, 28, bq);
        text(grp, p.x + (hasIcon ? 40 : 8), p.y + 56, `${fmt(g.count)} ×`, { "font-size": 18, "font-weight": 700, fill: "#fff" });
        const setups = [...g.setups.entries()].map(([s, ts]) => `${s.replace(/0P$/, "")} ${ts.join("")}`).join(" · ");
        text(grp, p.x + boxW - 6, p.y + 54, g.kind === "recycle" ? "recyclers" : setups, { "text-anchor": "end", "font-size": 10, fill: "#d6d3ce" });
        text(grp, p.x + boxW - 6, p.y + 68, `exact ${fmt(g.exact)}`, { "text-anchor": "end", "font-size": 10, fill: "#9c9a96" });
        svg.append(grp);
        p.w = boxW;
      }
    }
    // edges: right side of the source to the left side of the target; loops back under everything
    let backN = 0;
    for (const e of edges) {
      const a = pos[e.source], b = pos[e.target];
      if (!a || !b) continue;
      const sx = a.x + (a.w || boxW), sy = a.y + Math.min(a.h, boxH) / 2, tx = b.x, ty = b.y + Math.min(b.h, boxH) / 2;
      const w = 1 + 5 * Math.sqrt(e.rate / maxRate);
      const back = tx <= sx - 1;
      const yy = under + 8 * backN;
      const d = back ? `M${sx},${sy} C${sx + 60},${yy} ${tx - 60},${yy} ${tx},${ty}` : `M${sx},${sy} C${sx + 45},${sy} ${tx - 45},${ty} ${tx},${ty}`;
      if (back) backN++;
      const tip = `${display(e.item)}: ${fmt(e.rate * flow)}${unit} (` + e.tiers.map((v, t) => (v > 1e-9 ? `${tiers[t]} ${fmt(v * flow)}` : "")).filter(Boolean).join(", ") + ")";
      // colour by the highest quality that carries most of the flow
      const main = e.tiers.indexOf(Math.max(...e.tiers));
      edge(edgeLayer, d, TIER_COLORS[tiers[main]], w, tip, false);
      const mx = (sx + tx) / 2, my = back ? (sy + 6 * yy + ty) / 8 : (sy + ty) / 2;   // the curve's midpoint
      icon(svg, e.item, mx - 8, my - 8, 16);
    }
    svg.setAttribute("viewBox", `0 0 ${Math.max(W, 760)} ${under + 8 * backN + 20}`);
  }

  // The machines that make the normal-quality inputs from mined resources (supply.py), one row
  // per recipe or ore, shared by every quality tier since these all run at normal quality.
  // productivity modules in the input machines, for the card text
  function supplyModules(sup, k) {
    const n = sum(sup.stages.map((s) => whole(s.machines * k) * (s.n_prod || 0)));
    return n ? ` · ${fmt(n)} productivity modules` : "";
  }

  function renderSupply(row, k, bq) {
    const head = document.getElementById("plan-supply-head");
    const wrap = document.getElementById("plan-supply-wrap");
    const sup = row.supply;
    head.hidden = wrap.hidden = !sup;
    if (!sup) return;
    head.innerHTML = `Making the inputs <span>normal quality${sup.host ? `, on ${display(sup.host)}` : ""}</span>`;
    const rows = sup.stages.map((s) => `<tr><th>${iconHtml(s.name, 20)} ${display(s.name)}${s.kind === "mining" ? " (mined)" : ""}</th>` +
      `<td>${iconHtml(s.machine, 20, bq)} ${display(s.machine)}${s.n_prod ? ` <span class="exact">${s.n_prod}P</span>` : ""}</td><td>${fmt(whole(s.machines * k))}</td>` +
      `<td><span class="exact">${fmt(s.machines * k)}</span></td><td>${fmt(s.tiles * k)}</td></tr>`);
    const imports = Object.entries(sup.imports).map(([n, r]) => `${display(n)} ${fmt(r * k)}/s`);
    document.getElementById("plan-supply").innerHTML =
      "<thead><tr><th>Stage</th><th>Machine</th><th>Machines</th><th>Exact</th><th>Tiles</th></tr></thead><tbody>" +
      rows.join("") + "</tbody>" +
      (imports.length ? `<tfoot><tr><td colspan="5">Brought in from other surfaces: ${imports.join(", ")}</td></tr></tfoot>` : "");
  }

  // Every flow that needs belting, per quality, with its total and the belts it takes.
  // Values are per 1 legendary/s; perSec scales them to belt load, flow to the display unit.
  function renderBelts(row, pu, perSec, flow, unit) {
    const tiers = data.tiers, top = tiers.length - 1;
    const beltRate = parseFloat(beltEl.value);
    const kind = pu.kind;
    const colSum = (edges, t) => sum(edges.map((targets) => targets[t]));
    const atTier = (t, v) => tiers.map((_, i) => (i === t ? v : 0));
    const lines = [];   // [label html, per-tier values, isFluid, isSum]

    for (const inp of pu.inputs) {
      lines.push([`${iconHtml(inp.name, 16)}${display(inp.name)} <span class="exact">in</span>`, atTier(0, inp.rate), inp.type === "fluid"]);
    }
    // crafters -> recyclers (a self/decay loop keeps its legendary items instead)
    const toRecyclers = tiers.map((_, t) => (kind !== "extract" && t === top ? 0 : colSum(pu.craft_edges, t)));
    const bq = bqEl.value;
    if (pu.detour) {
      lines.push([`${iconHtml(row.machine, 16, bq)}${display(row.machine)}s → ${display(pu.detour)} crafters`, toRecyclers]);
      lines.push([`${iconHtml(pu.detour_machine, 16, bq)}${display(pu.detour)} crafters → recyclers`, pu.detour_items]);
    } else if (!pu.recycle_only) lines.push([`${iconHtml(row.machine, 16, bq)}${display(row.machine)}s → recyclers`, toRecyclers]);
    if (kind === "decay") {
      const loop = tiers.map((_, t) => (t === top ? 0 : colSum(pu.recycle_edges, t)));
      lines.push([`${iconHtml("recycler", 16, bq)}Recyclers → recyclers (loop)`, loop]);
    } else {
      // recycler output per ingredient, mixed on the belt until it's sorted by quality
      const items = pu.inputs.filter((i) => i.type === "item");
      const perIngredient = items.map((i) => tiers.map((_, t) => colSum(pu.recycle_edges, t) * i.amount));
      items.forEach((i, n) => lines.push([`${iconHtml("recycler", 16, bq)}Recyclers → ${display(i.name)}`, perIngredient[n]]));
      if (items.length > 1) {
        lines.push(["Recycler output, all mixed", tiers.map((_, t) => sum(perIngredient.map((v) => v[t]))), false, true]);
      }
    }
    lines.push([`${iconHtml("recycler", 16, bq)}Recycler input, all qualities`, pu.recycled, false, true]);
    for (const out of pu.outputs) {
      lines.push([`${iconHtml(out.name, 16)}${display(out.name)} <span class="exact">out${out.target ? "" : ", by-product"}</span>`, atTier(top, out.rate)]);
    }

    const cell = (v) => `<td>${v > 1e-12 ? fmt(v * flow) : '<span class="zero">–</span>'}</td>`;
    let html = `<thead><tr><th>Flow (${unit.slice(1)})</th>` +
      tiers.map((t) => `<th class="q-${t}">${iconHtml(`quality-${t}`, 16)}</th>`).join("") +
      `<th>Total${unit}</th><th>Belts</th></tr></thead><tbody>`;
    for (const [label, values, fluid, isSum] of lines) {
      const total = sum(values);
      const belts = total * perSec / beltRate;
      html += `<tr${isSum ? ' class="sum"' : ""}><td class="flow">${label}</td>` +
        values.map(cell).join("") + `<td>${fmt(total * flow)}</td>` +
        `<td>${fluid ? '<span class="exact">pipe</span>' : `<span class="belts">${whole(belts)}</span><span class="exact">${fmt(belts)}</span>`}</td></tr>`;
    }
    document.getElementById("plan-belts").innerHTML = html + "</tbody>";
  }

  function renderTable(row, pu, crafters, recyclers, detour, flow, unit) {
    const exact = (x) => (x > 0 ? `<span class="exact">${fmt(x)}</span>` : "");
    const back = pu.kind === "decay" ? "Items back" : "Sets back";
    const craft = !pu.recycle_only;   // a recyclers-only loop has no crafter columns
    let html = `<thead><tr><th>Quality</th>` +
      (craft ? `<th>${display(row.machine)}s</th><th>Crafts${unit}</th><th>Items made${unit}</th>` : `<th>Fed in${unit}</th>`) +
      (detour ? `<th>${display(pu.detour)} crafters</th><th>${display(pu.detour)} made${unit}</th>` : "") +
      `<th>Recycler share</th><th>Recycled${unit}</th><th>${back}${unit}</th></tr></thead><tbody>`;
    data.tiers.forEach((t, i) => {
      html += `<tr><td class="q-${t}">${iconHtml(`quality-${t}`, 16)} ${display(t)}</td>` +
        (craft ? `<td>${whole(crafters[i])}${exact(crafters[i])}</td><td>${fmt(pu.crafts[i] * flow)}</td>` : "") +
        `<td>${fmt(pu.items[i] * flow)}</td>` +
        (detour ? `<td>${whole(detour[i])}${exact(detour[i])}</td><td>${fmt(pu.detour_items[i] * flow)}</td>` : "") +
        `<td>${fmt(recyclers[i])}</td>` +
        `<td>${fmt(pu.recycled[i] * flow)}</td><td>${fmt(pu.returned[i] * flow)}</td></tr>`;
    });
    html += `</tbody><tfoot><tr><td>Total</td>` +
      (craft ? `<td>${sum(crafters.map(whole))}</td><td>${fmt(sum(pu.crafts) * flow)}</td>` : "") +
      `<td>${fmt(sum(pu.items) * flow)}</td>` +
      (detour ? `<td>${sum(detour.map(whole))}</td><td>${fmt(sum(pu.detour_items) * flow)}</td>` : "") +
      `<td>${whole(sum(recyclers))}${exact(sum(recyclers))}</td><td>${fmt(sum(pu.recycled) * flow)}</td>` +
      `<td>${fmt(sum(pu.returned) * flow)}</td></tr></tfoot>`;
    document.getElementById("plan-tiers").innerHTML = html;
  }

  // ---------- flowchart ----------
  function el(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function text(parent, x, y, str, attrs = {}) {
    parent.append(el("text", { x, y, "font-size": 12, fill: "#e8e8e8", ...attrs }, str));
  }

  // nested <svg> viewing one cell of the sprite sheet, plus the quality badge (see iconHtml)
  function icon(parent, name, x, y, size, quality) {
    const pos = sheet && sheet.icons[name];
    if (!pos) return false;
    const s = el("svg", { x, y, width: size, height: size, viewBox: `${pos[0]} ${pos[1]} ${sheet.cell} ${sheet.cell}` });
    s.append(el("image", { href: sheet.url, width: sheet.width, height: sheet.height }));
    parent.append(s);
    if (hasQuality(quality)) {
      const b = badgeSize(size);
      icon(parent, `quality-${quality}`, x, y + size - b, b);
    }
    return true;
  }

  function edge(parent, d, color, width, tooltip, dashed) {
    const path = el("path", {
      d, stroke: color, "stroke-width": width, fill: "none", class: "edge",
      "marker-end": `url(#arrow-${color.slice(1)})`, "stroke-dasharray": dashed ? "5 4" : "none",
    });
    if (tooltip) path.append(el("title", {}, tooltip));
    parent.append(path);
  }

  // one arrowhead marker per line colour
  function arrowDefs() {
    const defs = el("defs", {});
    for (const color of [...Object.values(TIER_COLORS), BEACON_COLOR, "#cfcfcf"]) {
      const m = el("marker", {
        id: `arrow-${color.slice(1)}`, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 9, markerHeight: 9,
        markerUnits: "userSpaceOnUse", orient: "auto-start-reverse",
      });
      m.append(el("path", { d: "M0,0 L10,5 L0,10 z", fill: color }));
      defs.append(m);
    }
    return defs;
  }

  const vCurve = (sx, sy, tx, ty) => {
    const dy = (ty - sy) / 2;
    return `M${sx},${sy} C${sx},${sy + dy} ${tx},${ty - dy} ${tx},${ty}`;
  };
  const hCurve = (sx, sy, tx, ty, bend) =>
    `M${sx},${sy} C${sx},${sy + bend} ${tx - 70},${ty} ${tx},${ty}`;

  function listBox(svg, x, y, w, title, lines) {
    const h = 28 + lines.length * 20;
    svg.append(el("rect", { x, y, width: w, height: h, fill: "#313031", stroke: "#000", "stroke-width": 1 }));
    text(svg, x + 10, y + 18, title, { "font-size": 13, "font-weight": 700, fill: "#ffe6c0" });
    lines.forEach(({ rate, name, color, note }, i) => {
      const ty = y + 40 + i * 20;
      text(svg, x + 64, ty, rate, { "text-anchor": "end", "font-size": 13, "font-weight": 700, fill: color });
      const hasIcon = icon(svg, name, x + 70, ty - 13, 16);
      const chars = Math.floor((w - 100 - (note ? 100 : 0)) / 7);   // ~7px per character at 13px
      text(svg, x + (hasIcon ? 90 : 72), ty, clip(display(name), chars), { "font-size": 13, fill: color });
      if (note) text(svg, x + w - 8, ty, note, { "text-anchor": "end", "font-size": 11, fill: "#9c9a96" });
    });
    return h;
  }

  // header strip: quality icon + name, then the machine's modules (icon ×count)
  function machineBox(svg, x, y, w, h, tier, machine, modules, count, exact, rateText, faded) {
    const bq = bqEl.value, mq = data.moduleTier;
    const color = TIER_COLORS[tier];
    const g = el("g", { opacity: faded ? 0.3 : 1 });
    g.append(el("rect", { x, y, width: w, height: h, fill: "#242324", stroke: color, "stroke-width": 2 }));
    g.append(el("rect", { x: x + 1, y: y + 1, width: w - 2, height: 18, fill: color, opacity: 0.2 }));
    const hasQ = icon(g, `quality-${tier}`, x + 4, y + 3, 13);
    text(g, x + (hasQ ? 20 : 6), y + 14, tier.toUpperCase(), { "font-size": 10, "font-weight": 700, fill: color });
    let mx = x + w - 4;
    for (const [name, n] of modules.slice().reverse()) {
      if (!n) continue;
      text(g, mx, y + 14, `×${n}`, { "text-anchor": "end", "font-size": 10, "font-weight": 700, fill: "#fff" });
      mx -= 6 + 3 * String(n).length + 6;
      if (!icon(g, name, mx - 13, y + 3, 14, mq)) text(g, mx, y + 14, name.startsWith("quality") ? "Q" : "P", { "text-anchor": "end", "font-size": 10, fill: "#fff" });
      mx -= 18;
    }
    if (faded) {
      text(g, x + w / 2, y + 48, "none", { "text-anchor": "middle", fill: "#cfcfcf" });
    } else {
      const hasIcon = icon(g, machine, x + 6, y + 23, 28, bq);
      const tx = x + (hasIcon ? 40 : 8);
      text(g, tx, y + 43, `${count} ×`, { "font-size": 18, "font-weight": 700, fill: "#fff" });
      text(g, x + w - 6, y + 42, `(${fmt(exact)})`, { "text-anchor": "end", "font-size": 11, fill: "#9c9a96" });
      text(g, x + 8, y + h - 8, rateText, { "font-size": 11, fill: "#d6d3ce" });
    }
    svg.append(g);
  }

  // beacons in range of each crafter below (not a count: that depends on the layout)
  function beaconBox(svg, x, y, w, h, n) {
    const g = el("g", {});
    g.append(el("rect", { x, y, width: w, height: h, fill: "#1d2a36", stroke: BEACON_COLOR, "stroke-width": 1.5 }));
    const hasIcon = icon(g, "beacon", x + 5, y + 4, h - 8, beqEl.value);
    text(g, x + (hasIcon ? h + 2 : 8), y + h / 2 + 5, `${n} in range`,
      { "font-size": 13, "font-weight": 700, fill: "#fff" });
    if (icon(g, "speed-module-3", x + w - 34, y + 9, 14, data.moduleTier)) {
      text(g, x + w - 6, y + 21, `×${data.model.beacons.slots}`, { "text-anchor": "end", "font-size": 10, "font-weight": 700, fill: "#fff" });
    }
    svg.append(g);
  }

  function renderFlow(row, pu, crafters, recyclers, detour, beaconsInRange, flow, unit) {
    const svg = document.getElementById("plan-flow");
    svg.replaceChildren();
    const tiers = data.tiers, top = tiers.length - 1;
    const W = 1060, x0 = 40, colW = 136, gap = 20, boxH = 74, outW = 220;
    const colX = (i) => x0 + i * (colW + gap);
    const kind = pu.kind;
    const machine = display(row.machine);

    svg.append(arrowDefs());
    // a detour loop's recycler -> crafter lines cross the detour row: draw them behind its boxes
    const back = el("g", {});
    svg.append(back);
    const loopLayer = detour ? back : svg;

    // inputs, entering the normal crafters from the left
    const inLines = pu.inputs.map((inp) => ({
      rate: fmt(inp.rate * flow) + unit, name: inp.name, color: "#c2c2c2",
      note: inp.type === "fluid" ? "fluid, every craft" : "normal",
    }));
    const inH = listBox(svg, x0 - 24, 8, 3 * colW + 2 * gap + 24, "Inputs", inLines);
    const hasBeacons = beaconsInRange > 0;
    const beaconY = 8 + inH + 26, beaconH = 32;
    const craftY = hasBeacons ? beaconY + beaconH + 34 : 8 + inH + 34;
    const detY = craftY + boxH + 90;   // detour crafters (only when pu.detour)
    const recY = detour ? detY + boxH + 130 : craftY + boxH + 180;
    const bottom = recY + boxH + 20;
    edge(svg, `M${x0 - 16},${8 + inH} V${craftY + boxH / 2} H${colX(0) - 2}`, "#cfcfcf", 2, "Normal-quality inputs");

    // boxes
    const craftModules = [["quality-module-3", row.n_qual], ["productivity-module-3", row.n_prod]];
    const recModules = [["quality-module-3", row.recycler_slots]];
    tiers.forEach((t, i) => {
      const x = colX(i);
      machineBox(svg, x, craftY, colW, boxH, t, row.machine, craftModules, whole(crafters[i]), crafters[i],
        `${fmt(pu.crafts[i] * flow)} crafts${unit}`, crafters[i] < 1e-9);
      if (detour) {
        machineBox(svg, x, detY, colW, boxH, t, pu.detour_machine,
          [["quality-module-3", pu.detour_n_qual], ["productivity-module-3", pu.detour_n_prod]],
          whole(detour[i]), detour[i], `${fmt(pu.detour_items_in[i] * flow)} items${unit} in`, detour[i] < 1e-9);
      }
      if (detour || !(kind === "self" && i === top)) {   // a self loop keeps its legendary items (a detour loop recycles legendary hazard concrete)
        machineBox(svg, x, recY, colW, boxH, t, "recycler", recModules, whole(recyclers[i]), recyclers[i],
          `${fmt(pu.recycled[i] * flow)} items${unit} in`, recyclers[i] < 1e-9);
      }
      if (hasBeacons && crafters[i] > 1e-9) {
        beaconBox(svg, x, beaconY, colW, beaconH, beaconsInRange);
        edge(svg, `M${x + colW / 2},${beaconY + beaconH} V${craftY - 2}`, BEACON_COLOR, 2,
          `${beaconsInRange} ${beqEl.value} beacons in range of every ${t} ${machine}`, true);
      }
    });

    // output, to the right between the two rows
    const outLines = pu.outputs.map((o) => ({
      rate: fmt(o.rate * flow) + unit, name: o.name,
      color: o.target ? TIER_COLORS.legendary : "#c2c2c2", note: "",   // grey = by-product
    }));
    const outX = W - 16 - outW;
    const outH = 28 + outLines.length * 20;
    const outY = Math.max(craftY + boxH + 10, (craftY + boxH + recY) / 2 - outH / 2);
    listBox(svg, outX, outY, outW, "Legendary output", outLines);
    const outPort = (s) => outY + 12 + s * ((outH - 24) / top);

    // quality-roll edges: width ~ sqrt(flow share), colour = quality of what flows
    const all = [...pu.craft_edges.flat(), ...pu.recycle_edges.flat(), ...(detour ? pu.detour_edges.flat() : [])];
    const maxFlow = Math.max(...all, 1e-12);
    const width = (v) => 1 + 5 * Math.sqrt(v / maxFlow);
    const outPortX = (x, t) => x + 10 + t * 11;              // bottom/left ports, by target tier
    const inPortX = (x, s) => x + colW - 54 + s * 11;         // top/right ports, by source tier

    pu.craft_edges.forEach((targets, s) => targets.forEach((v, t) => {
      if (v < maxFlow * 1e-6) return;
      const color = TIER_COLORS[tiers[t]];
      const tip = `${display(tiers[s])} ${machine}s → ${tiers[t]} ${display(row.name)}: ${fmt(v * flow)}${unit}`;
      const sx = outPortX(colX(s), t), sy = craftY + boxH;
      if (kind === "self" && t === top) {
        edge(svg, hCurve(sx, sy, outX - 2, outPort(s), 50), color, width(v), `${tip} (kept)`);
      } else if (detour) {
        edge(svg, vCurve(sx, sy, outPortX(colX(t), s), detY - 2), color, width(v), `${tip} (into ${display(pu.detour)} crafters)`);
      } else {
        edge(svg, vCurve(sx, sy, outPortX(colX(t), s), recY - 2), color, width(v), tip);
      }
    }));

    if (detour) {
      pu.detour_edges.forEach((targets, s) => targets.forEach((v, t) => {
        if (v < maxFlow * 1e-6) return;
        const tip = `${display(tiers[s])} ${display(pu.detour)} crafters → ${tiers[t]} ${display(pu.detour)}: ${fmt(v * flow)}${unit}`;
        edge(svg, vCurve(outPortX(colX(s), t), detY + boxH, outPortX(colX(t), s), recY - 2), TIER_COLORS[tiers[t]], width(v), tip);
      }));
      text(svg, colX(0), detY - 8, `${display(pu.detour)} crafters: 1:1, one more quality roll, no loss`,
        { fill: "#cfcfcf", "font-size": 11, stroke: "#1b1b1b", "stroke-width": 4, "paint-order": "stroke" });
    }

    pu.recycle_edges.forEach((targets, s) => targets.forEach((v, t) => {
      if (v < maxFlow * 1e-6) return;
      const color = TIER_COLORS[tiers[t]];
      const tip = `${display(tiers[s])} recyclers → ${tiers[t]} ingredient sets: ${fmt(v * flow)}${unit}`;
      const x = colX(s);
      if (t === top && kind === "extract") {
        edge(svg, hCurve(inPortX(x, t), recY, outX - 2, outPort(s), -50), color, width(v), `${tip} (output)`);
      } else {
        edge(loopLayer, vCurve(inPortX(x, t), recY, inPortX(colX(t), s), craftY + boxH + 2), color, width(v), tip);
      }
    }));

    text(svg, x0 - 24, bottom + 4,
      "Line colour = quality of what flows, width = amount; hover a line for its rate. Grey outputs are by-products.",
      { fill: "#9c9a96" });
    svg.setAttribute("viewBox", `0 0 ${W} ${bottom + 14}`);
  }

  // Recycle-only loop: one crafter stage, then ONE shared recycler area whose output loops
  // back into itself (recyclers switch recipe by what's inserted, so nobody splits them per
  // quality); only legendary leaves the loop.
  function renderDecayFlow(row, pu, crafters, recyclers, flow, unit) {
    const svg = document.getElementById("plan-flow");
    svg.replaceChildren();
    const tiers = data.tiers, top = tiers.length - 1;
    const W = 1060, x0 = 40, colW = 136, boxH = 74, outW = 220;
    const colSum = (edges, t) => sum(edges.map((targets) => targets[t]));
    svg.append(arrowDefs());

    const inLines = pu.inputs.map((inp) => ({
      rate: fmt(inp.rate * flow) + unit, name: inp.name, color: "#c2c2c2",
      note: inp.type === "fluid" ? "fluid, every craft" : "normal",
    }));
    const inH = listBox(svg, x0 - 24, 8, 3 * colW + 64, "Inputs", inLines);
    const craftY = 8 + inH + 34;
    const poolX = x0 + colW + 120, poolW = 300, poolY = craftY + (pu.recycle_only ? 40 : boxH + 110);
    const loopDepth = 30 + top * 16;
    const outX = W - 16 - outW, outY = craftY;

    if (pu.recycle_only) {
      // no crafter: the normal items go straight into the recyclers
      edge(svg, `M${x0 - 16},${8 + inH} V${poolY + boxH / 2} H${poolX - 2}`, "#cfcfcf", 2,
        `Normal ${display(row.name)} into the recyclers: ${fmt(pu.inputs[0].rate * flow)}${unit}`);
    } else {
    edge(svg, `M${x0 - 16},${8 + inH} V${craftY + boxH / 2} H${x0 - 2}`, "#cfcfcf", 2, "Normal-quality inputs");
    machineBox(svg, x0, craftY, colW, boxH, "normal", row.machine,
      [["quality-module-3", row.n_qual], ["productivity-module-3", row.n_prod]],
      whole(crafters[0]), crafters[0], `${fmt(pu.crafts[0] * flow)} crafts${unit}`, false);
    }

    // the shared recycler area
    const g = el("g", {});
    g.append(el("rect", { x: poolX, y: poolY, width: poolW, height: boxH, fill: "#242324", stroke: "#cfcfcf", "stroke-width": 2 }));
    g.append(el("rect", { x: poolX + 1, y: poolY + 1, width: poolW - 2, height: 18, fill: "#cfcfcf", opacity: 0.15 }));
    text(g, poolX + 8, poolY + 14, "RECYCLERS · ONE SHARED AREA, ALL QUALITIES", { "font-size": 10, "font-weight": 700, fill: "#ffe6c0" });
    if (icon(g, "quality-module-3", poolX + poolW - 34, poolY + 3, 14, data.moduleTier)) {
      text(g, poolX + poolW - 4, poolY + 14, `×${row.recycler_slots}`, { "text-anchor": "end", "font-size": 10, "font-weight": 700, fill: "#fff" });
    }
    const hasIcon = icon(g, "recycler", poolX + 8, poolY + 23, 28, bqEl.value);
    text(g, poolX + (hasIcon ? 42 : 8), poolY + 43, `${whole(sum(recyclers))} ×`, { "font-size": 18, "font-weight": 700, fill: "#fff" });
    text(g, poolX + poolW - 8, poolY + 42, `(${fmt(sum(recyclers))})`, { "text-anchor": "end", "font-size": 11, fill: "#9c9a96" });
    text(g, poolX + 8, poolY + boxH - 8, `${fmt(sum(pu.recycled) * flow)} items${unit} in, all qualities`, { "font-size": 11, fill: "#d6d3ce" });
    svg.append(g);

    const outLines = pu.outputs.map((o) => ({ rate: fmt(o.rate * flow) + unit, name: o.name, color: TIER_COLORS.legendary, note: "" }));
    const outH = listBox(svg, outX, outY, outW, "Legendary output", outLines);

    const all = [...pu.craft_edges[0], ...tiers.map((_, t) => colSum(pu.recycle_edges, t))];
    const maxFlow = Math.max(...all, 1e-12);
    const width = (v) => 1.5 + 6 * Math.sqrt(v / maxFlow);
    const rateLabel = (x, y, v, color, anchor = "middle") =>
      text(svg, x, y, `${fmt(v * flow)}${unit}`, { "text-anchor": anchor, "font-size": 11, "font-weight": 700, fill: color });

    // crafter -> recyclers, one line per quality rolled; legendary goes straight out
    pu.craft_edges[0].forEach((v, t) => {
      if (v < maxFlow * 1e-6) return;
      const color = TIER_COLORS[tiers[t]];
      const sx = x0 + 14 + t * 12, sy = craftY + boxH;
      const tip = `${display(row.machine)}s → ${tiers[t]} ${display(row.name)}: ${fmt(v * flow)}${unit}`;
      if (t === top) {
        edge(svg, `M${x0 + colW},${craftY + 20} C${x0 + colW + 200},${craftY + 20} ${outX - 120},${outY + outH / 2} ${outX - 2},${outY + outH / 2}`,
          color, width(v), `${tip} (kept)`);
        rateLabel(x0 + colW + 10, craftY + 14, v, color, "start");
        return;
      }
      const tx = poolX + 20 + t * 22;
      edge(svg, vCurve(sx, sy, tx, poolY - 2), color, width(v), tip);
      rateLabel(tx + 4, poolY - 8 - (top - t) * 13, v, color, "start");
    });

    // recyclers -> themselves: nested loops under the box, one per quality
    tiers.forEach((t, i) => {
      const v = colSum(pu.recycle_edges, i);
      if (v < maxFlow * 1e-6) return;
      const color = TIER_COLORS[t];
      const tip = `Recyclers → ${t} ${display(row.name)}: ${fmt(v * flow)}${unit}`;
      if (i === top) {
        const sx = poolX + poolW, sy = poolY + boxH / 2;
        edge(svg, `M${sx},${sy} C${sx + 160},${sy} ${outX - 120},${outY + outH / 2 + 10} ${outX - 2},${outY + outH / 2 + 10}`,
          color, width(v), `${tip} (output)`);
        rateLabel(sx + 8, sy - 6, v, color, "start");
        return;
      }
      const inset = 34 + (top - 1 - i) * 26;        // outer loop = normal, inner = epic
      const depth = 24 + (top - i) * 16;
      const lx = poolX + poolW - inset, rx = poolX + poolW + 20 + (top - i) * 14;
      const y = poolY + boxH;
      edge(svg, `M${lx},${y} V${y + depth - 10} Q${lx},${y + depth} ${lx + 10},${y + depth} H${rx - 10} ` +
        `Q${rx},${y + depth} ${rx},${y + depth - 10} V${poolY + 10} H${poolX + poolW + 2}`, color, width(v), tip);
      rateLabel((lx + rx) / 2, y + depth - 5, v, color);
    });

    const bottom = poolY + boxH + loopDepth + 40;
    text(svg, x0 - 24, bottom,
      "Everything below legendary goes back into the same recyclers until it rolls legendary. Hover a line for its rate.",
      { fill: "#9c9a96" });
    svg.setAttribute("viewBox", `0 0 ${W} ${bottom + 10}`);
  }

  // ---------- initial selection ----------
  updateRanking();
  const fromUrl = parseInt(params.get("pick"), 10);
  const beaconsFromUrl = params.has("beacons") ? params.get("beacons") : null;
  if (params.has("pick") && data.rows[fromUrl]) select(fromUrl, false, false, beaconsFromUrl);
  else if (data.rows.length) select(0, false, false);
})();
