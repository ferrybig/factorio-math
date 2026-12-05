"""
Static build of the web UI: renders every page the dev server (webapp.server) can serve
into plain files, so the site can be hosted without Python.

    python3 -m webapp.build [OUT_DIR]      (default: dist/)

Writes:
    index.html, 404.html               search dialog (404.html shows "did you mean" via search.js)
    <item>/index.html                  default settings
    <item>/<modules>-<research>/index.html
    items.json                         item names for the search box
    static/                            CSS, JS, icon sheet

Analyses go through the same AnalysisService (and its .cache/) as the dev server. Icons
come from webapp/static/icons/ (committed); without them the pages simply have no icons.
The web server must serve <dir>/index.html for <dir>/, and 404.html for missing paths.
"""
import argparse
import json
import os
import shutil
import time

from . import icons
from . import server
from . import service as svc

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(out_dir, rel, text):
    path = os.path.join(out_dir, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def build(out_dir, log=print):
    start = time.monotonic()
    server.ICON_SHEET = icons.load()
    if server.ICON_SHEET is None:
        log("No icon sheet in webapp/static/icons/ (python3 -m webapp.icons builds it); building without icons.")
    service = svc.AnalysisService()

    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    shutil.copytree(server.STATIC_DIR, os.path.join(out_dir, "static"))

    items = service.site_items()
    write(out_dir, "items.json", json.dumps(items))
    write(out_dir, "index.html", server.render("index.html"))
    write(out_dir, "404.html", server.render("index.html", not_found=True))

    pages = 0
    for item in items:
        for options in svc.all_options():
            context = server.item_context(service, item, options)
            if context is None:   # no loop with these settings: the URL 404s
                continue
            rel = server.item_path(item, options).strip("/")
            write(out_dir, os.path.join(rel, "index.html"), server.render("item.html", **context))
            pages += 1
    log(f"Wrote {pages} pages for {len(items)} items to {out_dir} in {time.monotonic() - start:.1f}s.")


def main():
    p = argparse.ArgumentParser(description="Build the web UI as static files.")
    p.add_argument("out_dir", nargs="?", default=os.path.join(HERE, "dist"))
    build(p.parse_args().out_dir)


if __name__ == "__main__":
    main()
