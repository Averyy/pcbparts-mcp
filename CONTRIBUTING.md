# Contributing to pcbparts-mcp

Issues and pull requests are welcome. The project is MIT-licensed and powers a live service ([pcbparts.dev/mcp](https://pcbparts.dev/mcp)), so the bar is working code, tests and no silent behaviour changes.

## Before you start

- For anything non-trivial, open an issue with the problem and your proposed approach first.
- A good bug report has a repro: tool call, arguments, actual and expected output.
- Keep PRs small: one concern each, in logical commits.

## Setup

You need Python 3.12+ (the image and CI use 3.14) and [uv](https://docs.astral.sh/uv/). Never use pip directly.

```bash
git clone https://github.com/Averyy/pcbparts-mcp.git
cd pcbparts-mcp
uv venv && uv pip install -e ".[dev]"
uv run python -m pcbparts_mcp.server        # http://localhost:8080/mcp
```

The databases build from the committed data on first use, or with the scripts below. Quantity price tiers aren't committed, so a clone has 1-piece prices only (see "Self-hosting" in the README).

```bash
uv run python scripts/build_database.py     # components.db
uv run python scripts/build_sensor_db.py    # sensor.db
uv run python scripts/build_boards_db.py    # boards.db
```

## Testing

```bash
uv run pytest tests/ -v                     # unit tests (default)
uv run pytest tests/ -v -m quality          # board-quality checks
uv run pytest tests/ -v -m integration      # hits live APIs
uv run pytest tests/ -v -m ""               # everything
```

- The full unit suite must pass before you open a PR. CI runs it on Linux and Windows, plus a board-quality gate.
- For Windows, pass `encoding="utf-8"` to every text-mode `open()`, `read_text()` and `write_text()`, and use `as_posix()` when a path becomes a string key.
- A bug fix needs a regression test that fails without the fix.
- Never test changes against `pcbparts.dev`: it runs the deployed code, not yours.

### Integration tests and EasyEDA

- Not required for PRs; maintainers run them before releases. They use up API quotas and can be flaky from home connections.
- EasyEDA allows about one `/api/products` request per 15 s per IP, with bursts of 5. The tests pace themselves at 4 per 75 s.
- Send no other EasyEDA traffic for 3 minutes before or after a run.
- On a 403, stop and wait; don't re-run. See [docs/ref-easyeda-api.md](docs/ref-easyeda-api.md).
- `scripts/build_easyeda_seed.py` builds `data/easyeda/footprints.csv`. Maintainers run it at home. Don't run it alongside integration tests, or send a PR that regenerates the CSV unless asked.

## Project conventions

Breaking one of these blocks a review.

### HTTP clients

- All scraping, JLCPCB and EasyEDA traffic goes through [wafer](https://pypi.org/project/wafer-py/) (`wafer.AsyncSession` or `SyncSession`, configured as in `client.py` or `scripts/scrape_components.py`). Raw `httpx`, `requests` or `aiohttp` gets a 403 from JLCPCB and can burn the shared IP's reputation, even in a quick test script.
- Plain `httpx` is fine for clean REST APIs (Mouser, DigiKey).
- wafer's session `timeout=` is a total budget across retries, so always pair it with `attempt_timeout=`, or one hung request leaves no retries. Sensor scrapers use `make_session()` and `attempt_cap()` from `scripts/scrapers/common.py`.

### Behaviour and errors

- Don't change what a successful response means without discussing it in an issue. Fixing a bug doesn't mean removing or redefining behaviour.
- Tools return errors as dicts (`{"error": "..."}`). Never raise user-facing exceptions: production masks them.
- List a new or reworded error message in `ERROR_REPLIES` (`tests/test_usage_stats.py`) as `not_found`, `bad_request`, `rate_limited` or `failed`, and add a pattern in `tool_outcomes.py` if none matches. `not_found` and `failed` messages also need a reason there (`tests/test_usage_reasons.py`).
- `basic` and `preferred` parts have no extended-type loading fee in Economic assembly; `extended` parts have one per type. The savings calculator's $3 is a rounded estimate, not a quote, and Standard assembly differs.
- JLCPCB's field names are backwards: `firstSortName` is the subcategory and `secondSortName` the category. The client maps them.

### Parametric filters

- `<`, `<=`, `>` and `>=` need a numeric parser for the spec in `SPEC_PARSERS` (`alternatives.py`). Parsers live in `parsers.py` and need unit tests (`tests/test_parsers.py`).
- A new unit must leave every already parsed value unchanged. Compare `main`'s parsers with yours over every attribute value in `components.db`: database columns, search filters and alternatives all use them.

### Smart query parsing (`smart_parser/`)

- A value goes to the spec its part type lists (`CATEGORY_ATTRIBUTE_MAP`). Give an operator when `>=` is wrong, as for a zener's voltage.
- `jlc_search` uses a spec only if at least 10% of the searched parts list it; otherwise it tries `_PARSED_FILTER_FALLBACKS` (`server.py`) or reports the value in `parsed.adjusted_filters`.
- Alias targets and `SUBCATEGORY_GROUPS` members must be real subcategory names (tested).
- Check a parser change on real queries before and after. `tests/test_search_queries.py` has the ones that broke.

### Alternatives rules (`COMPATIBILITY_RULES`)

- Keys and spec names must be JLCPCB's exactly ("Peak Pulse Power Dissipation (Ppp)", not "Peak Pulse Power"). Copy them from `jlc_search_help(subcategory=...)`.
- A misspelled spec is never compared and nothing fails: it lands in `specs_unparseable`. A test checks only the keys, against `data/subcategories.json`.

### Dependencies

- Every dependency is pinned to an exact version. Keep `pyproject.toml`, `uv.lock` and the scrape workflows in sync, and don't loosen pins.
- A bump needs the full test suite and a Docker build, and a PR note on what changed.

### Data

- CI generates the scraped data under `data/`. Fix a general error in the scraper or build script, not the data.
- A reviewed sensor correction goes in `data/sensors/curated.json`, with evidence (maker URL, page, quote) and a review date.
- `data/*.db` files are never committed.
- Design rules follow `data/design-rules/rules/DESIGN-STYLE-GUIDE.md`.
- Mirror a change to `landing/index.html` in `landing/llms.txt`.

## Component scraper publication

The scraper works in `<output>/.scrape-staging/` and publishes only after every subcategory succeeds and validation passes. A failed run exits nonzero and leaves published data unchanged.

- `--resume` with the same `--output` reuses the scraped progress. A run without it starts over. Run one scraper per output directory.
- Validation rejects failed subcategories, inconsistent totals, a total drop over 5%, or a drop over 30% in a category of 1,000+ parts. `ALLOW_PART_DROP=true` skips only the two drop checks.
- Files are replaced atomically and rolled back on an I/O error. That isn't a transaction across files or power-loss recovery.

Local regression tests, no live scrape:

```bash
uv run pytest tests/test_component_publication.py tests/test_history.py tests/test_do_now_20261108.py -q
```

Live pagination and completeness are checked only by the daily scrape.

## Pull request checklist

1. Branch off `main` and rebase on the latest before opening; the daily scraper commits to it.
2. Full unit suite green.
3. Tests for any behaviour change; a regression test for a bug fix.
4. Bump the patch version (`pyproject.toml`, then `uv lock`) and add a `## X.Y.Z (YYYY-MM-DD)` entry to `CHANGELOG.md`. While that version is unreleased, reuse it and combine entries. Docs-only changes need no bump. The maintainer raises it to minor or major if needed, and releases are tagged automatically after deploy.
5. Match the code style. Comment only where the code can't speak for itself.
6. Describe what and why, with a before/after repro for bug fixes.

CI runs from first-time contributors need a maintainer's approval (a GitHub default).

## Security issues

Use GitHub's private vulnerability reporting ("Security" tab, "Report a vulnerability"), not a public issue.
