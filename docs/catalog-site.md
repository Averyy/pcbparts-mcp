# Catalog pages

The `/parts/` pages: JLCPCB search, the Mouser and DigiKey guide and 16 reference parts.

## Local review

```bash
uv run python scripts/preview_site.py                  # http://localhost:4321/parts/ (--db, --port)
uv run python scripts/build_site.py                    # only regenerate output/site/parts (same --db)
uv run --no-project --offline python scripts/build_catalog_history.py   # local history index
```

The history index needs a checkout with the last month of catalog commits. Without it, search shows only the current observation and guides fall back to their saved ones. `/parts/?q=C92489&history=C92489` opens a part with history.

## Templates and shared files

- [layout.html](../catalog_site/layout.html) owns the document and metadata.
- [header.inc](../catalog_site/header.inc) and [footer.inc](../catalog_site/footer.inc) are used by every page, including the homepage, design server, privacy and terms pages.
- After editing those two, or `landing/home/home.css`, `home.js`, `chrome.css` or `chrome.js`, run `uv run python scripts/build_site.py --chrome`. It copies header and footer into `landing/` and stamps `?v=` versions so browsers never keep an old copy. `tests/test_catalog_site.py` fails when one is stale.
- [component-header.inc](../catalog_site/component-header.inc) is the title and introduction; [supply.inc](../catalog_site/supply.inc) is the stock chart and quantity calculator.
- [pages.toml](../catalog_site/pages.toml) holds URLs, search metadata, names, introductions, order codes and asset lists, used for navigation and search result links too. The lead is trusted editorial HTML. Stock and prices come from the catalog.
- Each [page fragment](../catalog_site/pages/) places `{{intro}}` beside its own diagram. Page styles handle pin placement, drawings and interaction, so one theme covers everything from a TO-92 to a 41-pad module.

## Theme

- Pages use the [site palette](branding-style-guide.md#color-palette-and-themes). Keep `color-scheme` on the root so a saved `data-scheme` also reaches form controls, dialogs and drawings.
- [shell.css](../catalog_site/assets/shell.css) maps catalog names onto it. Add catalog colours there as `light-dark()` pairs, and update the dark default, system-light and explicit-light fallbacks together.
- Use CSS variables for labels, traces and grids, including in generated SVG. Keep physical materials (board masks, plated pads) fixed.
- [stock-chart.js](../catalog_site/assets/stock-chart.js) redraws on a system or `data-scheme` change. Check both with a date selected, also in search history.
- [component-theme.css](../catalog_site/assets/component-theme.css) loads last on reference pages and sets their type and spacing. Override per page under `.reference[data-page="driver"]`.

## Page contracts

- Put board names and aliases that differ from the listing in `search_terms`. Search shows an exact guide match whether or not it is in stock, and never counts it in the results or CSV.
- In [sensors.toml](../catalog_site/sensors.toml), keep model names, variants and pin headers in the same order, with paired model names separated by ` / `. The diagram picks the pad from the header order in [supermini.html](../catalog_site/pages/supermini.html).
- Pair each selectable I²C address with its jumper instruction in `pages.toml`; choosing one also updates the copied YAML.
- Each wiring guide includes its SVG from [drawings](../catalog_site/drawings). The build fails if the drawing's `data-signal` names don't match the wire destinations. A selectable variant uses its LCSC code on the header and the drawing.
- A link with a non-default order code hides model-dependent sections until the selection matches. Without JavaScript the page names the static default.

## Data

- The scraper records daily stock and 1-piece price for the codes in `data/part_observations.json`. A sold-out day is 0 stock and no price; days before a listing or without a scrape are empty.
- 90 days are kept and charts show up to 31. A failed recording leaves the last good file, and the next run fills the gap with nulls. If the file changed on `main` while the scrape ran, that day is skipped, so a hand edit can't block the data push.
- The search route takes GET only, runs a strict search capped at 12 results a page and never calls distributors. Responses carry ETags; its cache is bounded and ends with the database.
- The homepage keeps preset searches in memory for up to a day, and the server lets browsers cache those answers for a day.
- The homepage usage figures come from `GET /mcp/usage` (`catalog_web.public_usage`, complete days only, computed once per UTC day). The HTML holds a copy for crawlers and visitors without JavaScript; refresh it now and then.
- Pin mappings, diagrams and reference circuits are editorial. Check them against their linked sources before changing packages, manufacturers or board revisions.

## Publishing

- Every website step is optional for the MCP server: a failed history index, page build or page copy leaves the image, deploy and release unaffected, and the previous pages stay.
- The Docker build makes the static pages after `components.db`. Without quantity breaks the calculator is unavailable.
- Deploy puts the pages in the web root under `/parts/` first, then copies `landing/`, so the homepage never links to missing pages. The reverse proxy serves the static files and forwards `/mcp/catalog/search` and `/mcp/catalog/history` to the server.
- The pcbparts.dev Caddy block lives on the server, not in this repository:
  - It compresses everything except `/mcp`, `/mcp/` and `/health`.
  - URLs with a `v` query get `Cache-Control: public, max-age=31536000, immutable`; other paths outside `/mcp*` and `/health` get `no-cache`.
  - Deploy copies `landing/` with `cp -rp`, so unchanged files keep their ETag and return 304. This depends on `no-cache`: without it, go back to `cp -r`.

## Adding a reference

1. Verify manufacturer, package and drawing. For a development board, identify the exact revision and separate header pins from module pads. Price the actual order code.
2. Add a section to `pages.toml` with a stable slug, title, hint and navigation group (file order sets the order in a group), and a matching symbol in [parts.svg](../catalog_site/assets/parts.svg).
3. Choose a template:
   - [boards.toml](../catalog_site/boards.toml): board pins, interfaces and primary sources (Nano, DevKitC; top view, USB at the bottom). The SuperMini drawing has USB at the top.
   - [sensors.toml](../catalog_site/sensors.toml): ESPHome projects, wiring, entities, notes and exact variants. Check snippets with ESPHome and a matching ESP32-C3 node.
   - Otherwise a page fragment with the shared heading. The two emitter-first transistors share one TO-92 drawing.
4. For charts, add real observations and exact part identity to `data/part_observations.json`, and the order codes and default supply code to the registry. `?part=` selects a variant.
5. Add the canonical URL to `landing/sitemap.xml`. The search sidebar is a curated selection.

## Checks

```bash
uv run python -m pytest tests/test_catalog_site.py tests/test_catalog_web.py -q
node --test tests/catalog_browser.cjs     # Playwright with WebKit, preview with BME280 history, port 4321 or PREVIEW_URL
```

Before a release, test link sharing, board diagrams, sensor configurations and price variants in WebKit and Chromium.
