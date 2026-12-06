// Search box, "not found" handling and the settings dropdowns, on every page. The site is
// static files (python3 -m webapp.build), so everything that used to be a query-string
// route on the server happens here:
//   - submitting a search goes to /<item>/ (keeping the current page's settings);
//   - an unknown item shows "did you mean" suggestions on the search dialog, which is also
//     what /404.html and /?item=<text> render;
//   - changing a setting on an item page goes to /<item>/<modules>-<research>/.
(() => {
  // same as service.normalize_item: 'Tungsten Plate' -> 'tungsten-plate'
  const normalize = (text) => text.trim().toLowerCase().replace(/_/g, " ").split(/\s+/).filter(Boolean).join("-");
  const display = (name) => name.replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase());
  const segments = location.pathname.split("/").filter(Boolean).map(decodeURIComponent);
  const itemPage = !!document.getElementById("settings");
  const searchError = document.getElementById("search-error");

  // the settings part of the current URL ("epic-none/"), so a search keeps them
  const settingsSuffix = () => (itemPage && segments[1] ? `${encodeURIComponent(segments[1])}/` : "");
  const itemUrl = (item, suffix = "") => `/${encodeURIComponent(item)}/${suffix}`;

  const items = fetch("/items.json").then((r) => r.json()).then((list) => {
    const datalist = document.getElementById("item-list");
    for (const name of list) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = display(name);
      datalist.append(opt);
    }
    return new Set(list);
  });

  // character-bigram similarity (Dice), with a bonus for substrings: close enough to
  // difflib.get_close_matches for typos and partial names
  function bigrams(s) {
    const out = new Map();
    for (let i = 0; i < s.length - 1; i++) out.set(s.slice(i, i + 2), (out.get(s.slice(i, i + 2)) || 0) + 1);
    return out;
  }
  function similarity(a, b) {
    if (a === b) return 1;
    const x = bigrams(a), y = bigrams(b);
    let common = 0;
    for (const [k, n] of x) common += Math.min(n, y.get(k) || 0);
    const total = Math.max(1, a.length - 1 + b.length - 1);
    return Math.max(2 * common / total, b.includes(a) && a.length >= 3 ? 0.6 : 0);
  }
  function suggestions(query, set, n = 6) {
    return [...set].map((name) => [similarity(query, name), name])
      .filter(([s]) => s >= 0.5).sort((a, b) => b[0] - a[0]).slice(0, n).map(([, name]) => name);
  }

  function showNotFound(query, set) {
    if (!searchError) {   // item page: the search dialog shows the error
      location.href = `/?item=${encodeURIComponent(query)}`;
      return;
    }
    searchError.textContent = `No craft + recycle loop found for “${query}”.`;
    const close = suggestions(normalize(query), set);
    if (close.length) {
      searchError.append(document.createElement("br"), "Did you mean ");
      close.forEach((name, i) => {
        const a = document.createElement("a");
        a.href = itemUrl(name);
        a.textContent = display(name);
        searchError.append(a, i < close.length - 1 ? ", " : "?");
      });
    }
    searchError.hidden = false;
    const input = document.getElementById("item");
    if (input && !input.value) input.value = query;
  }

  for (const form of document.querySelectorAll("form[data-search]")) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const raw = form.elements.namedItem("item").value;   // not .item: that is the collection's item() method
      const set = await items;
      const item = normalize(raw);
      if (set.has(item)) location.href = itemUrl(item, settingsSuffix());
      else showNotFound(raw, set);
    });
  }

  // the search dialog: /?item=<text>, or the 404 page for /<something>/...
  if (searchError) {
    const query = new URLSearchParams(location.search).get("item") ?? segments[0];
    if (query) {
      items.then((set) => {
        const item = normalize(query);
        // a sloppy spelling of a real item ('/Tungsten_Plate'): go to the real page
        const slug = segments[1] && /^[a-z]+-[a-z]+$/.test(segments[1]) ? `${segments[1]}/` : "";
        if (set.has(item)) location.replace(itemUrl(item, slug));
        else showNotFound(query, set);
      });
    }
  }

  // item page: the settings dropdowns are links to the page for those settings. The
  // planner's own state (rate, belts, ...) is kept, but not the picked loop or its beacon
  // count, since the ranking can differ.
  const settings = document.getElementById("settings");
  if (settings) {
    settings.addEventListener("submit", (event) => event.preventDefault());
    settings.addEventListener("change", () => {
      const e = settings.elements;
      const slug = `${e.modules.value}-${e.research.value}-${e.intermediates.value}`;
      // the URL slug leaves out "off" and spells "on" as "chain": epic-none-chain
      const params = new URLSearchParams(location.search);
      params.delete("pick");
      params.delete("beacons");
      const query = params.size ? `?${params}` : "";
      const path = slug === settings.dataset.default ? "" : `${slug.replace(/-off$/, "").replace(/-on$/, "-chain")}/`;
      location.href = itemUrl(settings.dataset.item, path) + query;
    });
  }
})();
