// Build planner for the item page. The server sends every loop's numbers per 1 legendary
// item/s (row.per_unit); everything here is linear, so the planner only scales them by the
// requested rate and the building-quality speed multiplier -- no server round-trip.
(() => {
  const data = JSON.parse(document.getElementById("loop-data").textContent);
  const TIER_COLORS = {
    normal: "#c2c2c2", uncommon: "#4ccf63", rare: "#4a9cf0", epic: "#bd5cf0", legendary: "#ffa53a",
  };
  const SVG_NS = "http://www.w3.org/2000/svg";

  const planner = document.getElementById("planner");
  const rateEl = document.getElementById("plan-rate");
  const perEl = document.getElementById("plan-per");
  const bqEl = document.getElementById("plan-bq");
  const rowEls = [...document.querySelectorAll(".rank-row")];
  let pick = null;

  const display = (name) => name.replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase());
  const whole = (x) => (x < 1e-9 ? 0 : Math.ceil(x - 1e-9));
  const sum = (xs) => xs.reduce((a, b) => a + b, 0);

  function fmt(x) {
    if (!isFinite(x)) return "–";
    if (Number.isInteger(x)) return x.toLocaleString("en-US");
    if (x >= 1000) return Math.round(x).toLocaleString("en-US");
    if (x >= 100) return x.toFixed(0);
    if (x >= 10) return x.toFixed(1);
    if (x >= 0.01) return x.toFixed(2);
    return x.toExponential(1);
  }

  function fmtPower(watts) {
    if (watts >= 1e9) return [(watts / 1e9).toFixed(2), "GW"];
    if (watts >= 1e6) return [fmt(watts / 1e6), "MW"];
    return [fmt(watts / 1e3), "kW"];
  }

  // ---------- state <-> URL ----------
  const params = new URLSearchParams(location.search);
  if (params.has("rate")) rateEl.value = params.get("rate");
  if (params.get("per") === "min") perEl.value = "min";
  if (data.tierMultiplier[params.get("bq")]) bqEl.value = params.get("bq");

  function saveState() {
    const p = new URLSearchParams(location.search);
    p.set("pick", pick);
    p.set("rate", rateEl.value);
    p.set("per", perEl.value);
    p.set("bq", bqEl.value);
    history.replaceState(null, "", `${location.pathname}?${p}`);
  }

  function select(i, scroll, save = true) {
    if (!data.rows[i] || !data.rows[i].per_unit) return;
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

  rowEls.forEach((el, i) => el.addEventListener("click", () => select(i, true)));
  [rateEl, perEl, bqEl].forEach((el) => el.addEventListener("input", () => { render(); saveState(); }));

  // ---------- rendering ----------
  function card(label, value, sub) {
    return `<div class="card"><div class="card-label">${label}</div>` +
      `<div class="card-value">${value}</div>${sub ? `<div class="card-sub">${sub}</div>` : ""}</div>`;
  }

  function render() {
    const row = data.rows[pick];
    const pu = row.per_unit;
    const perMin = perEl.value === "min";
    const unit = perMin ? "/min" : "/s";
    const perSec = Math.max(0, parseFloat(rateEl.value) || 0) / (perMin ? 60 : 1);
    const flow = perSec * (perMin ? 60 : 1);    // per-unit flows -> chosen display unit
    const k = perSec / data.tierMultiplier[bqEl.value];   // machine counts shrink with building speed

    const crafters = pu.craft_machines.map((x) => x * k);
    const recyclers = pu.recycle_machines.map((x) => x * k);
    const craftersWhole = crafters.map(whole);
    const recyclersWhole = recyclers.map(whole);
    const nCrafters = sum(craftersWhole);
    const nRecyclers = sum(recyclersWhole);
    const qualityModules = nCrafters * row.n_qual + nRecyclers * row.recycler_slots;
    const beacons = whole(pu.beacons * k);
    const [power, powerUnit] = fmtPower(pu.power_w * k);

    document.getElementById("plan-title").innerHTML =
      `Build plan: <span class="q-legendary">${display(row.name)}</span> ${row.mode === "ingredient" ? "extraction" : "self"} loop`;

    let cards = card("Crafting machines", fmt(nCrafters), `${display(row.machine)} · exact ${fmt(sum(crafters))}`);
    cards += card("Recyclers", fmt(nRecyclers), `exact ${fmt(sum(recyclers))}`);
    cards += card("Quality modules", fmt(qualityModules),
      `${row.n_qual} per crafter, ${row.recycler_slots} per recycler`);
    if (row.n_prod) cards += card("Productivity modules", fmt(nCrafters * row.n_prod), `${row.n_prod} per crafter`);
    if (beacons) cards += card("Beacons", fmt(beacons), `${pu.beacons_per_machine} reach each crafter`);
    cards += card("Power", `${power} ${powerUnit}`, row.machine_electric ? "electric, at full load" : "recyclers + beacons; crafters burn fuel");
    cards += card("Area", `~${fmt(pu.size * row.size_penalty * k)}`, `tiles · ${row.host}`);
    document.getElementById("plan-summary").innerHTML = cards;

    renderTable(row, pu, crafters, recyclers, flow, unit);
    renderFlow(row, pu, crafters, recyclers, flow, unit);

    const bq = bqEl.value;
    document.getElementById("plan-note").textContent =
      `Machine counts round up per quality tier (each tier is its own production line). ` +
      `Crafters: ${display(row.machine)} with ${row.n_qual} quality${row.n_prod ? ` + ${row.n_prod} productivity` : ""} modules` +
      `${pu.beacons_per_machine ? ` and ${pu.beacons_per_machine} speed beacons` : ""}; ` +
      `${bq} buildings run ${data.tierMultiplier[bq]}× faster than normal ones. ` +
      `Power and area are estimates; input and output rates are exact for this model.`;
  }

  function renderTable(row, pu, crafters, recyclers, flow, unit) {
    const exact = (x) => (x > 0 ? `<span class="exact">${fmt(x)}</span>` : "");
    let html = `<thead><tr><th>Quality</th><th>${display(row.machine)}s</th><th>Crafts${unit}</th>` +
      `<th>Items made${unit}</th><th>Recyclers</th><th>Recycled${unit}</th><th>Sets back${unit}</th></tr></thead><tbody>`;
    data.tiers.forEach((t, i) => {
      html += `<tr><td class="q-${t}">${display(t)}</td>` +
        `<td>${whole(crafters[i])}${exact(crafters[i])}</td>` +
        `<td>${fmt(pu.crafts[i] * flow)}</td><td>${fmt(pu.items[i] * flow)}</td>` +
        `<td>${whole(recyclers[i])}${exact(recyclers[i])}</td>` +
        `<td>${fmt(pu.recycled[i] * flow)}</td><td>${fmt(pu.returned[i] * flow)}</td></tr>`;
    });
    html += `</tbody><tfoot><tr><td>Total</td><td>${sum(crafters.map(whole))}</td>` +
      `<td>${fmt(sum(pu.crafts) * flow)}</td><td>${fmt(sum(pu.items) * flow)}</td>` +
      `<td>${sum(recyclers.map(whole))}</td><td>${fmt(sum(pu.recycled) * flow)}</td>` +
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

  function arrow(svg, x1, y1, x2, y2, opts = {}) {
    svg.append(el("path", {
      d: `M${x1},${y1} L${x2},${y2}`, stroke: opts.color || "#cfcfcf", "stroke-width": opts.width || 2,
      fill: "none", "marker-end": "url(#arrowhead)", "stroke-dasharray": opts.dashed ? "4 4" : "none",
      opacity: opts.opacity || 1,
    }));
  }

  function label(svg, x, y, text, anchor = "start", color = "#e8e8e8") {
    svg.append(el("text", { x, y, "text-anchor": anchor, "font-size": 12, fill: color }, text));
  }

  function listBox(svg, x, y, w, title, lines) {
    const h = 26 + lines.length * 17;
    svg.append(el("rect", { x, y, width: w, height: h, fill: "#313031", stroke: "#000", "stroke-width": 1 }));
    svg.append(el("text", { x: x + 10, y: y + 17, "font-size": 13, "font-weight": 700, fill: "#ffe6c0" }, title));
    lines.forEach(([rate, name, color, note], i) => {
      const ty = y + 36 + i * 17;
      svg.append(el("text", { x: x + 70, y: ty, "text-anchor": "end", "font-size": 13, "font-weight": 700, fill: color }, rate));
      svg.append(el("text", { x: x + 78, y: ty, "font-size": 13, fill: color }, name));
      if (note) svg.append(el("text", { x: x + w - 8, y: ty, "text-anchor": "end", "font-size": 11, fill: "#9c9a96" }, note));
    });
    return h;
  }

  function machineBox(svg, x, y, w, h, tier, count, exact, name, faded) {
    const g = el("g", { opacity: faded ? 0.35 : 1 });
    g.append(el("rect", { x, y, width: w, height: h, fill: "#242324", stroke: TIER_COLORS[tier], "stroke-width": 2 }));
    g.append(el("rect", { x, y, width: w, height: 17, fill: TIER_COLORS[tier], opacity: 0.22 }));
    g.append(el("text", { x: x + 8, y: y + 13, "font-size": 11, "font-weight": 700, fill: TIER_COLORS[tier] }, tier.toUpperCase()));
    if (faded) {
      g.append(el("text", { x: x + w / 2, y: y + 42, "text-anchor": "middle", "font-size": 12, fill: "#cfcfcf" }, "none"));
    } else {
      g.append(el("text", { x: x + 8, y: y + 38, "font-size": 18, "font-weight": 700, fill: "#fff" }, `${count} ×`));
      g.append(el("text", { x: x + w - 8, y: y + 37, "text-anchor": "end", "font-size": 11, fill: "#9c9a96" }, `(${fmt(exact)})`));
      g.append(el("text", { x: x + 8, y: y + 55, "font-size": 12, fill: "#d6d3ce" }, name));
    }
    svg.append(g);
  }

  function renderFlow(row, pu, crafters, recyclers, flow, unit) {
    const svg = document.getElementById("plan-flow");
    svg.replaceChildren();
    const W = 820, colW = 136, gap = 20, x0 = 24, boxH = 62, top = data.tiers.length - 1;
    const colX = (i) => x0 + i * (colW + gap);
    const extract = row.mode === "ingredient";

    const defs = el("defs", {});
    const marker = el("marker", { id: "arrowhead", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" });
    marker.append(el("path", { d: "M0,0 L10,5 L0,10 z", fill: "#cfcfcf" }));
    defs.append(marker);
    svg.append(defs);

    // inputs
    const inputs = pu.inputs.map((inp) => [
      fmt(inp.rate * flow) + unit, display(inp.name), "#c2c2c2",
      inp.type === "fluid" ? "fluid, every craft" : "normal",
    ]);
    const inH = listBox(svg, x0, 8, 3 * colW + 2 * gap, "Inputs", inputs);
    const craftY = 8 + inH + 46;
    const recY = craftY + boxH + 84;
    arrow(svg, colX(0) + 30, 8 + inH, colX(0) + 30, craftY - 2);

    data.tiers.forEach((t, i) => {
      const x = colX(i), cx = x + colW / 2;
      const craftFaded = crafters[i] < 1e-9;
      const recFaded = recyclers[i] < 1e-9;
      machineBox(svg, x, craftY, colW, boxH, t, whole(crafters[i]), crafters[i], display(row.machine), craftFaded);
      const toOutput = !extract && i === top;   // self loop keeps legendary items
      if (!toOutput) {
        machineBox(svg, x, recY, colW, boxH, t, whole(recyclers[i]), recyclers[i], "Recycler", recFaded);
      }
      // items of this quality -> recyclers of this quality
      if (!toOutput && pu.items[i] > 1e-12) {
        arrow(svg, cx - 26, craftY + boxH, cx - 26, recY - 2);
        label(svg, cx - 32, craftY + boxH + 30, fmt(pu.items[i] * flow), "end");
        label(svg, cx - 32, craftY + boxH + 44, `items${unit}`, "end", "#9c9a96");
      }
      // ingredient sets of this quality -> crafters of this quality
      if (!(extract && i === top) && pu.returned[i] > 1e-12) {
        arrow(svg, cx + 26, recY, cx + 26, craftY + boxH + 2);
        label(svg, cx + 32, craftY + boxH + 30, fmt(pu.returned[i] * flow));
        label(svg, cx + 32, craftY + boxH + 44, `sets${unit}`, "start", "#9c9a96");
      }
      // part of every craft/recycle rolls a higher quality
      if (i < top) {
        const nx = colX(i + 1);
        if (!(!extract && i + 1 === top)) arrow(svg, x + colW - 6, craftY + boxH, nx + 8, recY - 2, { dashed: true, width: 1, opacity: 0.5 });
        if (!(extract && i + 1 === top)) arrow(svg, x + colW - 6, recY, nx + 8, craftY + boxH + 2, { dashed: true, width: 1, opacity: 0.5 });
      }
    });

    // outputs
    const outLines = pu.outputs.map((o) => [
      fmt(o.rate * flow) + unit, display(o.name),
      o.target ? TIER_COLORS.legendary : "#c2c2c2", o.target ? "legendary" : "legendary by-product",
    ]);
    const outY = recY + boxH + 46;
    const outW = 3 * colW + 2 * gap;
    const outX = colX(top) + colW - outW;
    const outH = listBox(svg, outX, outY, outW, "Output", outLines);
    const lx = colX(top) + colW / 2;
    if (extract) arrow(svg, lx, recY + boxH, lx, outY - 2, { color: TIER_COLORS.legendary });
    else arrow(svg, lx, craftY + boxH, lx, outY - 2, { color: TIER_COLORS.legendary });

    const legendY = outY + outH + 22;
    label(svg, x0, legendY, "Solid arrows: flow per quality tier. Dashed: part of every craft and recycle rolls a higher quality.", "start", "#9c9a96");
    svg.setAttribute("viewBox", `0 0 ${W} ${legendY + 10}`);
  }

  // ---------- initial selection ----------
  const fromUrl = parseInt(params.get("pick"), 10);
  const first = data.rows.findIndex((r) => r.per_unit);
  if (params.has("pick") && data.rows[fromUrl]?.per_unit) select(fromUrl, false, false);
  else if (first >= 0) select(first, false, false);
})();
