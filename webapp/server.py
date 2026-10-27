"""
Controller for the web UI: routes requests, asks AnalysisService (the model) for cached
results, and renders the Jinja templates (the views). Standard library HTTP server, so
the only dependencies are the ones quality_tool.py already needs plus jinja2.

Routes:
    GET /                     search dialog (/?item=x redirects to /x)
    GET /<item>               ranked loops for that item + build planner
    GET /api/items.json       item names the search box suggests
    GET /api/<item>.json      the raw cached analysis
    GET /static/<file>        CSS/JS
Options on /<item> and /api/<item>.json: ?modules=<tier>&research=<percent>
"""
import argparse
import json
import math
import mimetypes
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, unquote

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import service as svc

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(WEB_DIR, "static")

templates = Environment(loader=FileSystemLoader(os.path.join(WEB_DIR, "templates")),
                        autoescape=select_autoescape())
templates.filters["display"] = svc.display_name

# The four comparison bars on the ranking table. Every value is "per 1 legendary item/s",
# so only the ratio between candidates matters -- see bar_rows().
METRICS = [
    dict(key="input", label="Input", unit="normal input per legendary",
         help="Normal-quality input consumed per legendary output. Ingredient loops count the "
              "item itself; self loops count whole ingredient sets."),
    dict(key="area", label="Area", unit="tiles per legendary/s",
         help="Rough floor space incl. beacons and the host planet's size penalty."),
    dict(key="power", label="Power", unit="MW per legendary/s",
         help="Electric power of crafters, recyclers and beacons."),
    dict(key="quality_modules", label="Quality modules", unit="modules per legendary/s",
         help="Quality modules in crafters and recyclers."),
]


def metric_values(row):
    pu = row["per_unit"]
    if pu is None:   # decay loop: only the ratio is known
        return dict(input=row["ratio"], area=None, power=None, quality_modules=None)
    return dict(input=row["ratio"], area=pu["size"] * row["size_penalty"],
                power=pu["power_w"] / 1e6, quality_modules=pu["quality_modules"])


def bar_rows(rows):
    """Per row and metric: value, factor vs the best candidate, and a bar fill (0..1) on a
    log scale between the best and worst candidate -- the spread between loops is often
    several orders of magnitude, which a linear bar would flatten to nothing."""
    values = [metric_values(r) for r in rows]
    out = [{} for _ in rows]
    for m in METRICS:
        known = [v[m["key"]] for v in values if v[m["key"]] is not None and v[m["key"]] > 0]
        lo, hi = (min(known), max(known)) if known else (1.0, 1.0)
        span = math.log(hi / lo) if hi > lo else 0.0
        for i, v in enumerate(values):
            x = v[m["key"]]
            if x is None:
                out[i][m["key"]] = None
                continue
            if x <= 0 or span == 0:
                fill = 0.04
            else:
                fill = 0.04 + 0.96 * math.log(x / lo) / span
            out[i][m["key"]] = dict(value=x, factor=x / lo if lo else 1.0, fill=fill)
    return out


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


class Handler(BaseHTTPRequestHandler):
    service: svc.AnalysisService = None   # set by serve()
    server_version = "LegendaryPlanner/1"

    def do_GET(self):
        url = urlsplit(self.path)
        path = unquote(url.path)
        query = dict(parse_qsl(url.query))
        try:
            if path == "/":
                if query.get("item"):
                    return self.redirect_to_item(query.pop("item"), query)
                return self.render("index.html", items=self.service.items())
            if path.startswith("/static/"):
                return self.send_static(path[len("/static/"):])
            if path == "/api/items.json":
                return self.send_json(self.service.items())
            if path.startswith("/api/") and path.endswith(".json"):
                item = svc.normalize_item(path[len("/api/"):-len(".json")])
                return self.send_json(self.service.analysis(item, svc.parse_options(query)))
            if path == "/favicon.ico":
                return self.send_static("favicon.svg")
            return self.item_page(path.strip("/"), query)
        except BrokenPipeError:
            pass

    def item_page(self, raw_item, query):
        item = svc.normalize_item(raw_item)
        if not item or "/" in item:
            return self.render("index.html", status=HTTPStatus.NOT_FOUND, items=self.service.items(),
                               error="That doesn't look like an item name.")
        if item != raw_item:
            return self.redirect_to_item(item, query)
        options = svc.parse_options(query)
        result = self.service.analysis(item, options)
        if not result["rows"]:
            return self.render("index.html", status=HTTPStatus.NOT_FOUND, items=self.service.items(),
                               query=item, suggestions=self.service.suggestions(item),
                               error=f"No craft + recycle loop found for “{item}”.")
        return self.render("item.html", item=item, options=options, rows=result["rows"],
                           bars=bar_rows(result["rows"]), metrics=METRICS, tiers=svc.TIERS,
                           tier_multiplier=svc.TIER_MULTIPLIER, items=self.service.items())

    def redirect_to_item(self, item, query):
        location = "/" + quote(svc.normalize_item(item))
        if query:
            location += "?" + urlencode(query)
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def render(self, template, status=HTTPStatus.OK, **context):
        body = templates.get_template(template).render(**context).encode()
        self.send_body(status, "text/html; charset=utf-8", body)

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
    args = p.parse_args()

    Handler.service = svc.AnalysisService()
    print("Loading game data...", flush=True)
    Handler.service.items()   # load the dumps now rather than on the first request
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Serving on http://{args.host}:{args.port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
