// Build planner for the item page. The server sends every loop's numbers per 1 legendary
// item/s (row.per_unit); everything here is linear, so the planner only scales them by the
// requested rate and the building-quality speed multiplier -- no server round-trip.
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
    return x.toExponential(1);
  }

  function fmtPower(watts) {
    if (watts >= 1e9) return [(watts / 1e9).toFixed(2), "GW"];
    if (watts >= 1e6) return [fmt(watts / 1e6), "MW"];
    return [fmt(watts / 1e3), "kW"];
  }

  // ---------- icons (sprite sheet built from the local game install, may be absent) ----------
  const sheet = data.icons;

  function iconHtml(name, size) {
    const pos = sheet && sheet.icons[name];
    if (!pos) return "";
    const k = size / sheet.cell;
    return `<span class="icon" title="${display(name)}" style="width:${size}px;height:${size}px;` +
      `background-position:-${pos[0] * k}px -${pos[1] * k}px;background-size:${sheet.width * k}px ${sheet.height * k}px"></span>`;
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
    if (!data.rows[i]) return;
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
  function card(label, value, sub, icon = "") {
    return `<div class="card"><div class="card-label">${label}</div>` +
      `<div class="card-value">${icon}${value}</div>${sub ? `<div class="card-sub">${sub}</div>` : ""}</div>`;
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
    // beacons are shared per crafter, so split them over the tiers like the crafters
    const totalCrafters = sum(crafters);
    const beacons = crafters.map((x) => (totalCrafters ? pu.beacons * k * x / totalCrafters : 0));
    const nCrafters = sum(crafters.map(whole));
    const nRecyclers = sum(recyclers.map(whole));
    const nBeacons = sum(beacons.map(whole));
    const qualityModules = nCrafters * row.n_qual + nRecyclers * row.recycler_slots;
    const [power, powerUnit] = fmtPower(pu.power_w * k);
    const kindName = { extract: "extraction loop", self: "self loop", decay: "recycle-only loop" }[pu.kind];

    document.getElementById("plan-title").innerHTML =
      `Build plan: <span class="q-legendary">${display(row.name)}</span> ${kindName}`;

    let cards = card("Crafting machines", fmt(nCrafters), `${display(row.machine)} · exact ${fmt(totalCrafters)}`, iconHtml(row.machine, 24));
    cards += card("Recyclers", fmt(nRecyclers), `exact ${fmt(sum(recyclers))}`, iconHtml("recycler", 24));
    cards += card("Quality modules", fmt(qualityModules),
      `${row.n_qual} per crafter, ${row.recycler_slots} per recycler`, iconHtml("quality-module-3", 24));
    if (row.n_prod) {
      cards += card("Productivity modules", fmt(nCrafters * row.n_prod), `${row.n_prod} per crafter`, iconHtml("productivity-module-3", 24));
    }
    if (nBeacons) {
      cards += card("Beacons", fmt(nBeacons), `2 speed modules each, ${pu.beacons_per_machine} reach each crafter`, iconHtml("beacon", 24));
    }
    cards += card("Power", `${power} ${powerUnit}`,
      row.machine_electric ? "at full load" : `incl. ${display(row.machine)} fuel (+20% for spoilage)`);
    cards += card("Area", `~${fmt(pu.size * row.size_penalty * k)}`, `tiles · ${row.host}`);
    document.getElementById("plan-summary").innerHTML = cards;

    renderTable(row, pu, crafters, recyclers, flow, unit);
    renderFlow(row, pu, crafters, recyclers, beacons, flow, unit);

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
    const back = pu.kind === "decay" ? "Items back" : "Sets back";
    let html = `<thead><tr><th>Quality</th><th>${display(row.machine)}s</th><th>Crafts${unit}</th>` +
      `<th>Items made${unit}</th><th>Recyclers</th><th>Recycled${unit}</th><th>${back}${unit}</th></tr></thead><tbody>`;
    data.tiers.forEach((t, i) => {
      html += `<tr><td class="q-${t}">${iconHtml(`quality-${t}`, 16)} ${display(t)}</td>` +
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

  function text(parent, x, y, str, attrs = {}) {
    parent.append(el("text", { x, y, "font-size": 12, fill: "#e8e8e8", ...attrs }, str));
  }

  // nested <svg> viewing one cell of the sprite sheet
  function icon(parent, name, x, y, size) {
    const pos = sheet && sheet.icons[name];
    if (!pos) return false;
    const s = el("svg", { x, y, width: size, height: size, viewBox: `${pos[0]} ${pos[1]} ${sheet.cell} ${sheet.cell}` });
    s.append(el("image", { href: sheet.url, width: sheet.width, height: sheet.height }));
    parent.append(s);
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
      if (!icon(g, name, mx - 13, y + 3, 14)) text(g, mx, y + 14, name.startsWith("quality") ? "Q" : "P", { "text-anchor": "end", "font-size": 10, fill: "#fff" });
      mx -= 18;
    }
    if (faded) {
      text(g, x + w / 2, y + 48, "none", { "text-anchor": "middle", fill: "#cfcfcf" });
    } else {
      const hasIcon = icon(g, machine, x + 6, y + 23, 28);
      const tx = x + (hasIcon ? 40 : 8);
      text(g, tx, y + 43, `${count} ×`, { "font-size": 18, "font-weight": 700, fill: "#fff" });
      text(g, x + w - 6, y + 42, `(${fmt(exact)})`, { "text-anchor": "end", "font-size": 11, fill: "#9c9a96" });
      text(g, x + 8, y + h - 8, rateText, { "font-size": 11, fill: "#d6d3ce" });
    }
    svg.append(g);
  }

  function beaconBox(svg, x, y, w, h, count) {
    const g = el("g", {});
    g.append(el("rect", { x, y, width: w, height: h, fill: "#1d2a36", stroke: BEACON_COLOR, "stroke-width": 1.5 }));
    const hasIcon = icon(g, "beacon", x + 5, y + 4, h - 8);
    text(g, x + (hasIcon ? h + 2 : 8), y + h / 2 + 5, hasIcon ? `${count} ×` : `${count} × beacon`,
      { "font-size": 13, "font-weight": 700, fill: "#fff" });
    if (icon(g, "speed-module-3", x + w - 34, y + 9, 14)) {
      text(g, x + w - 6, y + 21, "×2", { "text-anchor": "end", "font-size": 10, "font-weight": 700, fill: "#fff" });
    }
    svg.append(g);
  }

  function renderFlow(row, pu, crafters, recyclers, beacons, flow, unit) {
    const svg = document.getElementById("plan-flow");
    svg.replaceChildren();
    const tiers = data.tiers, top = tiers.length - 1;
    const W = 1060, x0 = 40, colW = 136, gap = 20, boxH = 74, outW = 220;
    const colX = (i) => x0 + i * (colW + gap);
    const kind = pu.kind;
    const machine = display(row.machine);

    const defs = el("defs", {});
    for (const color of [...Object.values(TIER_COLORS), BEACON_COLOR, "#cfcfcf"]) {
      const m = el("marker", {
        id: `arrow-${color.slice(1)}`, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 9, markerHeight: 9,
        markerUnits: "userSpaceOnUse", orient: "auto-start-reverse",
      });
      m.append(el("path", { d: "M0,0 L10,5 L0,10 z", fill: color }));
      defs.append(m);
    }
    svg.append(defs);

    // inputs, entering the normal crafters from the left
    const inLines = pu.inputs.map((inp) => ({
      rate: fmt(inp.rate * flow) + unit, name: inp.name, color: "#c2c2c2",
      note: inp.type === "fluid" ? "fluid, every craft" : "normal",
    }));
    const inH = listBox(svg, x0 - 24, 8, 3 * colW + 2 * gap + 24, "Inputs", inLines);
    const hasBeacons = sum(beacons) > 1e-9;
    const beaconY = 8 + inH + 26, beaconH = 32;
    const craftY = hasBeacons ? beaconY + beaconH + 34 : 8 + inH + 34;
    const recY = craftY + boxH + 180;
    const bottom = recY + boxH + (kind === "decay" ? 70 : 20);
    edge(svg, `M${x0 - 16},${8 + inH} V${craftY + boxH / 2} H${colX(0) - 2}`, "#cfcfcf", 2, "Normal-quality inputs");

    // boxes
    const craftModules = [["quality-module-3", row.n_qual], ["productivity-module-3", row.n_prod]];
    const recModules = [["quality-module-3", row.recycler_slots]];
    tiers.forEach((t, i) => {
      const x = colX(i);
      machineBox(svg, x, craftY, colW, boxH, t, row.machine, craftModules, whole(crafters[i]), crafters[i],
        `${fmt(pu.crafts[i] * flow)} crafts${unit}`, crafters[i] < 1e-9);
      if (!(kind !== "extract" && i === top)) {   // self/decay loops keep legendary items
        machineBox(svg, x, recY, colW, boxH, t, "recycler", recModules, whole(recyclers[i]), recyclers[i],
          `${fmt(pu.recycled[i] * flow)} items${unit} in`, recyclers[i] < 1e-9);
      }
      if (hasBeacons && beacons[i] > 1e-9) {
        beaconBox(svg, x, beaconY, colW, beaconH, whole(beacons[i]));
        edge(svg, `M${x + colW / 2},${beaconY + beaconH} V${craftY - 2}`, BEACON_COLOR, 2,
          `${whole(beacons[i])} beacons speed up the ${t} ${machine}s`, true);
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
    const all = [...pu.craft_edges.flat(), ...pu.recycle_edges.flat()];
    const maxFlow = Math.max(...all, 1e-12);
    const width = (v) => 1 + 5 * Math.sqrt(v / maxFlow);
    const outPortX = (x, t) => x + 10 + t * 11;              // bottom/left ports, by target tier
    const inPortX = (x, s) => x + colW - 54 + s * 11;         // top/right ports, by source tier
    const what = kind === "extract" || kind === "self" ? "ingredient sets" : "items";

    pu.craft_edges.forEach((targets, s) => targets.forEach((v, t) => {
      if (v < maxFlow * 1e-6) return;
      const color = TIER_COLORS[tiers[t]];
      const tip = `${display(tiers[s])} ${machine}s → ${tiers[t]} ${display(row.name)}: ${fmt(v * flow)}${unit}`;
      const sx = outPortX(colX(s), t), sy = craftY + boxH;
      if (kind !== "extract" && t === top) {
        edge(svg, hCurve(sx, sy, outX - 2, outPort(s), 50), color, width(v), `${tip} (kept)`);
      } else {
        edge(svg, vCurve(sx, sy, outPortX(colX(t), s), recY - 2), color, width(v), tip);
      }
    }));

    pu.recycle_edges.forEach((targets, s) => targets.forEach((v, t) => {
      if (v < maxFlow * 1e-6) return;
      const color = TIER_COLORS[tiers[t]];
      const tip = `${display(tiers[s])} recyclers → ${tiers[t]} ${what}: ${fmt(v * flow)}${unit}`;
      const x = colX(s);
      if (t === top && kind !== "self") {
        edge(svg, hCurve(inPortX(x, t), recY, outX - 2, outPort(s), -50), color, width(v), `${tip} (output)`);
      } else if (kind === "decay") {
        // recycling gives the item itself back: into the recyclers again, drawn below the row
        const sx = outPortX(x, t), tx = inPortX(colX(t), s), y = recY + boxH;
        const dip = t === s ? 34 : 48;
        edge(svg, `M${sx},${y} C${sx},${y + dip} ${tx},${y + dip} ${tx},${y + 2}`, color, width(v), tip);
      } else {
        edge(svg, vCurve(inPortX(x, t), recY, inPortX(colX(t), s), craftY + boxH + 2), color, width(v), tip);
      }
    }));

    text(svg, x0 - 24, bottom + 4,
      "Line colour = quality of what flows, width = amount; hover a line for its rate. Grey outputs are by-products.",
      { fill: "#9c9a96" });
    svg.setAttribute("viewBox", `0 0 ${W} ${bottom + 14}`);
  }

  // ---------- initial selection ----------
  const fromUrl = parseInt(params.get("pick"), 10);
  if (params.has("pick") && data.rows[fromUrl]) select(fromUrl, false, false);
  else if (data.rows.length) select(0, false, false);
})();
