"""
Controller for the web UI: routes requests, asks AnalysisService (the model) for cached
results, and renders the Jinja templates (the views). Standard library HTTP server, so
the only dependencies are the ones quality_tool.py already needs plus jinja2.

Routes (the same URLs `python3 -m webapp.build` writes as static files):
    GET /                             search dialog
    GET /<item>/                      ranked loops + build planner, default settings
    GET /<item>/<modules>-<research>[-chain]/ the same for other settings, e.g. /tungsten-plate/epic-none/
    GET /items.json                   item names the search box suggests
    GET /static/<file>                CSS/JS/icons
    GET /api/<item>.json              the raw cached analysis (dev server only)
"""
import argparse
import hashlib
import json
import mimetypes
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlsplit, unquote

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from . import icons
from . import service as svc

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(WEB_DIR, "static")

templates = Environment(loader=FileSystemLoader(os.path.join(WEB_DIR, "templates")),
                        autoescape=select_autoescape())
templates.filters["display"] = svc.display_name

ICON_SHEET = None   # icons.load() result, set by serve(); None = no icons


def icon_markup(name, size=32):
    """<span> showing `name`'s icon from the sprite sheet, or nothing without a sheet."""
    pos = ICON_SHEET and ICON_SHEET["icons"].get(name)
    if not pos:
        return Markup("")
    k = size / ICON_SHEET["cell"]
    style = (f"width:{size}px;height:{size}px;background-position:-{pos[0] * k:g}px -{pos[1] * k:g}px;"
             f"background-size:{ICON_SHEET['width'] * k:g}px {ICON_SHEET['height'] * k:g}px")
    return Markup(f'<span class="icon" style="{style}" title="{escape(svc.display_name(name))}"></span>')


def icon_subset(rows, item):
    """The sheet positions the planner's flowchart needs, so the page doesn't embed all of them."""
    if not ICON_SHEET:
        return None
    names = {item, "recycler", "beacon", "quality-module-3", "productivity-module-3", "speed-module-3",
             "transport-belt", "fast-transport-belt", "express-transport-belt", "turbo-transport-belt"}
    names.update("quality-" + t for t in svc.TIERS)
    for r in rows:
        names.update([r["name"], r["machine"]])
        names.update(n for n in (r.get("detour"), r["per_unit"].get("detour_machine")) if n)
        for st in r["per_unit"].get("stages", []):
            names.update([st["machine"], st["recipe"].removesuffix("-recycling") if st["kind"] == "recycle" else st["recipe"]])
        names.update(r["per_unit"].get("recipes", []))
        names.update(i for i in r["per_unit"].get("items", {}))
        names.update(x["name"] for x in r["per_unit"]["inputs"] + r["per_unit"]["outputs"])
        for st in (r.get("supply") or {}).get("stages", []):
            names.update([st["name"], st["machine"]])
    found = {n: ICON_SHEET["icons"][n] for n in names if n in ICON_SHEET["icons"]}
    return dict(url=ICON_SHEET["url"], cell=ICON_SHEET["cell"], width=ICON_SHEET["width"],
                height=ICON_SHEET["height"], icons=found)


templates.globals["icon"] = icon_markup

# The four comparison bars on the ranking table. Every value is "per 1 legendary item/s",
# so only the ratio between candidates matters -- see bar_rows().
METRICS = [
    dict(key="input", label="Resource efficiency", unit="raw items per legendary",
         help="Raw items (ores, stone, coal...) behind every normal-quality input the loop consumes, "
              "per legendary output: the item itself plus any other ingredients its recipe needs. "
              "Fluids from the ground (water, oil) count as nothing."),
    dict(key="area", label="Area efficiency", unit="tiles per legendary/s",
         help="Rough floor space incl. beacons and the host planet's size penalty."),
    dict(key="power", label="Power efficiency", unit="MW per legendary/s",
         help="Electric power of crafters, recyclers and beacons."),
    dict(key="quality_modules", label="Quality modules efficiency", unit="modules per legendary/s",
         help="Quality modules in crafters and recyclers."),
]


def metric_values(row):
    pu = row["per_unit"]
    supply = row.get("supply") or dict(size=0.0, power_w=0.0)   # machines making the inputs, when counted
    return dict(input=row["raw_input"], area=(pu["size"] + supply["size"]) * row["size_penalty"],
                power=(pu["power_w"] + supply["power_w"]) / 1e6, quality_modules=pu["quality_modules"])


def bar_rows(rows):
    """Per row and metric: value, factor vs the best candidate (how many times its need),
    and a bar fill of best/value -- larger is better, the best loop gets a full bar."""
    values = [metric_values(r) for r in rows]
    out = [{} for _ in rows]
    for m in METRICS:
        positive = [v[m["key"]] for v in values if v[m["key"]] > 0]
        lo = min(positive) if positive else 1.0
        for i, v in enumerate(values):
            x = v[m["key"]]
            factor = x / lo if x > 0 else 1.0
            out[i][m["key"]] = dict(value=x, factor=factor, fill=1.0 / factor)
    return out


METRIC_NOUN = dict(input="resources", area="area", power="power", quality_modules="quality modules")


def _factor(x):
    return f"{x:.0f}" if x >= 10 else f"{x:.1f}"


def _joined(words):
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def tradeoffs(rows, dominated):
    """Per row: one plain sentence on how it differs from loop #1, for loops that aren't beaten
    by another (they win some bar and lose others -- the reason to still look at them), else
    None. Metrics with the same factor are merged: 'needs 4.9x the resources, but 13x less
    area, power and quality modules'."""
    values = [metric_values(r) for r in rows]
    out = [None]
    for i in range(1, len(rows)):
        if dominated[i] is not None:
            out.append(None)
            continue
        worse, better = {}, {}
        for m in METRICS:
            a, b = values[i][m["key"]], values[0][m["key"]]
            if a <= 0 or b <= 0:
                continue
            f = a / b
            if f > 1.05:
                worse.setdefault(_factor(f), []).append(METRIC_NOUN[m["key"]])
            elif f < 0.95:
                better.setdefault(_factor(1 / f), []).append(METRIC_NOUN[m["key"]])
        parts = [f"needs {f}× the {_joined(w)}" for f, w in worse.items()]
        good = [f"{f}× less {_joined(w)}" for f, w in better.items()]
        if not parts and not good:
            out.append(None)
        elif parts and good:
            out.append(f"vs #1: {_joined(parts)}, but {_joined(good)}")
        else:
            out.append("vs #1: " + _joined(parts or good))
    return out


def dominated_by(rows):
    """Per row: the index of the best-ranked other row that is at least as good on all four
    metrics and strictly better on one (so this row is never the right choice), or None."""
    values = [[metric_values(r)[m["key"]] for m in METRICS] for r in rows]
    eps = 1e-9

    def beats(a, b):
        return (all(x <= y * (1 + eps) for x, y in zip(a, b))
                and any(x < y * (1 - eps) for x, y in zip(a, b)))

    return [next((j for j, other in enumerate(values) if j != i and beats(other, mine)), None)
            for i, mine in enumerate(values)]


def format_number(x):
    if x is None:
        return "–"
    if x >= 1e6:
        return f"{x / 1e6:.1f}M"
    if x >= 1e4:
        return f"{x / 1e3:.0f}k"
    if x >= 100:
        return f"{x:.0f}"
    if x >= 10:
        return f"{x:.1f}"
    return f"{x:.2f}"


templates.filters["num"] = format_number


def item_path(item, options=svc.DEFAULT_OPTIONS):
    """URL of an item page: /<item>/ for the default settings, /<item>/<modules>-<research>/
    otherwise. Paths only (no query string), so the static build can write every page."""
    slug = svc.options_slug(options)
    return f"/{quote(item)}/" + (f"{slug}/" if slug else "")


def static_url(rel):
    """/static/<rel>?v=<content hash>, so a deploy never mixes new pages with cached assets."""
    with open(os.path.join(STATIC_DIR, rel), "rb") as f:
        return f"/static/{rel}?v={hashlib.sha256(f.read()).hexdigest()[:10]}"


templates.globals["item_path"] = item_path
templates.globals["static_url"] = static_url


def item_context(service, item, options):
    """Everything item.html needs, or None when the item has no loop."""
    result = service.analysis(item, options)
    rows = result["rows"]
    if not rows:
        return None
    # what planner.js needs to redo modules_for_target_rate for another beacon setup
    model = dict(beacons=service.beacons(),
                 speed_module=svc.SPEED_MODULE_3 * svc.TIER_MULTIPLIER[options["modules"]],
                 speed_module_consumption=svc.qt.SPEED_MODULE_CONSUMPTION,
                 min_speed=svc.qt.MIN_SPEED, min_consumption=svc.qt.MIN_CONSUMPTION,
                 beacons_for_power=svc.qt.BEACONS_PER_CRAFTER_FOR_POWER)
    dominated = dominated_by(rows)
    return dict(item=item, options=options, rows=rows, model=model,
                bars=bar_rows(rows), dominated=dominated, tradeoffs=tradeoffs(rows, dominated), metrics=METRICS,
                tiers=svc.TIERS, tier_multiplier=svc.TIER_MULTIPLIER, belts=service.belts(),
                research_levels=svc.RESEARCH_LEVELS, intermediates=svc.INTERMEDIATES, default_options=svc.DEFAULT_OPTIONS,
                icon_data=icon_subset(rows, item))


def render(template, **context):
    context["icon_sheet"] = ICON_SHEET
    return templates.get_template(template).render(**context)


class Handler(BaseHTTPRequestHandler):
    """Development server. It serves the same URLs as the static build (webapp.build), so
    there are no query-string routes: search and "not found" are handled in search.js."""
    service: svc.AnalysisService = None   # set by serve()
    server_version = "LegendaryPlanner/1"

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        try:
            if path == "/":
                return self.send_html(HTTPStatus.OK, render("index.html"))
            if path.startswith("/static/"):
                return self.send_static(path[len("/static/"):])
            if path == "/items.json":
                return self.send_json(self.service.site_items())
            if path.startswith("/api/") and path.endswith(".json"):   # dev only, not in the build
                item = svc.normalize_item(path[len("/api/"):-len(".json")])
                return self.send_json(self.service.analysis(item, svc.DEFAULT_OPTIONS))
            if path == "/favicon.ico":
                return self.send_static("favicon.svg")
            return self.item_page(path)
        except BrokenPipeError:
            pass

    def item_page(self, path):
        parts = path.strip("/").split("/")
        options = svc.parse_options_slug(parts[1]) if len(parts) == 2 else (svc.DEFAULT_OPTIONS if len(parts) == 1 else None)
        if options is None or parts[0] not in self.service.site_items():
            return self.send_html(HTTPStatus.NOT_FOUND, render("index.html", not_found=True))
        target = item_path(parts[0], options)
        if quote(path) != target:   # missing trailing slash, or the default options spelled out
            return self.redirect(target)
        self.send_html(HTTPStatus.OK, render("item.html", **item_context(self.service, parts[0], options)))

    def redirect(self, location):
        self.send_response(HTTPStatus.MOVED_PERMANENTLY)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_html(self, status, html):
        self.send_body(status, "text/html; charset=utf-8", html.encode())

    def send_json(self, data):
        self.send_body(HTTPStatus.OK, "application/json", json.dumps(data).encode())

    def send_static(self, rel):
        path = os.path.realpath(os.path.join(STATIC_DIR, rel))
        if not path.startswith(STATIC_DIR + os.sep) or not os.path.isfile(path):
            return self.send_body(HTTPStatus.NOT_FOUND, "text/plain", b"not found")
        with open(path, "rb") as f:
            body = f.read()
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        self.send_body(HTTPStatus.OK, ctype, body)

    def send_body(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve():
    p = argparse.ArgumentParser(description="Web UI for quality_tool.py.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--game-dir", help="Factorio install to take icons from (default: search common Steam paths)")
    args = p.parse_args()

    global ICON_SHEET
    icons.ensure(args.game_dir)
    ICON_SHEET = icons.load()

    Handler.service = svc.AnalysisService()
    print("Loading game data...", flush=True)
    Handler.service.site_items()   # load the dumps now rather than on the first request
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Serving on http://{args.host}:{args.port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
