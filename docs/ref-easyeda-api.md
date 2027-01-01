# EasyEDA API reference

EasyEDA gives a part's symbol, footprint and pads. The API is undocumented, and `/api/products` is rate-limited per IP.

## Endpoints

| Endpoint on `easyeda.com` | Used by | Returns |
|---|---|---|
| `GET /api/products/{lcsc}/components` | `check_easyeda_footprint()` (live part lookups, pinouts, the footprint filter) and the footprint seed script | Whether the part has a footprint, with the symbol and footprint UUIDs |
| `GET /api/components/{uuid}` | Pinouts (symbol), land checks and the pads script (footprint) | Symbol pins or footprint pads |
| `POST /api/components/search` | `scripts/build_easyeda_seed.py` only | Up to 5,000 LCSC-library parts per request, with UUIDs |

- A missing UUID on `/api/components` is HTTP 200 with `{"success": false, "code": 404}` (`EasyEDAComponentNotFound`).
- Symbol data is cached for 1 hour.
- Footprint checks and land fetches use wafer sessions that make a single attempt (no retries or rotations): wafer would otherwise retry a 403 and keep the block going.
- Symbol fetches keep wafer's retries, with `attempt_timeout` paired with `timeout`.

## Rate limit on `/api/products`

**Stay at one request per 15 s per IP, with bursts of 5.**

Measured from a residential IP in November 2026: about one request per 14.3 s sustained, with a reserve of about 7 (one per 15 s held for 160 requests; one per 8 s was blocked on the 16th). EasyEDA publishes no limit and sends no rate-limit headers. The limit has tightened before, so measure again before raising the budget.

## A 403: meaning and recovery

- It is a bare CloudFront 403 ("The request could not be satisfied"), with no `Retry-After` and no challenge to solve.
- It is per IP and per path: `/api/components` keeps working, and a block on your machine doesn't affect prod.
- Changing the fingerprint or client doesn't help.
- It usually clears within 2-6 minutes. One block lasted over 30 minutes while tests were re-run with retries, so heavy traffic during a block probably extends it (not confirmed).

To recover:

1. Stop sending. Don't re-run tests, run single tests or retry by hand.
2. Wait a few minutes before anything else touches EasyEDA.
3. To check prod, search its log (needs `STATS_TOKEN`): `uv run python scripts/server_logs.py "pausing footprint checks" --hours 3`. A `jlc_get_part` call proves nothing, since stored and seeded answers need no request.

Never route around a block (proxies, other IPs). While prod is blocked, every user gets `null` for parts with no stored or seeded answer.

## How the server stays under the limit

This lives in `_check_easyeda_footprint()` (`client.py`), with `EASYEDA_*` settings in `config.py`. The budget and cooldown belong to the `JLCPCBClient` instance, and the server has one.

- **One request per check.**
- **Cooldown:** a 403 or 429 pauses all `/api/products` calls for 2 minutes, doubling on each repeat up to 30 (`Cooldown` in `cache.py`).
- **Budget:** 5 requests per rolling 75 s. Over budget the answer is unknown at once, so a tool call never waits. Running out logs one warning per window.
- **Filter cap:** `find_alternatives(has_easyeda_footprint=...)` checks at most min(2 x limit, 15) candidates. `summary.footprint_filter` says what was skipped, and unknowns are left out.
- **Stored and seeded answers are free,** also during a cooldown.
- **Unknowns don't stick:** a part cached with an unknown footprint is re-checked on its next cache hit.
- Unknown is `has_easyeda_footprint: null`. `jlc_get_pinout` then says it couldn't check, not that there is no symbol.

New server code that calls `/api/products` goes through `_check_easyeda_footprint()`.

Tests: `tests/test_easyeda_guard.py`, `test_easyeda_regressions.py`, `test_easyeda_store.py`, `test_easyeda_seed.py`.

## Integration tests

`tests/conftest.py` and `tests/easyeda_integration.py` pace `pytest -m integration`:

- All clients share 4 `/api/products` sends per rolling 75 s, counting wafer's resends, and share footprint answers.
- The first EasyEDA 403 skips that test and every later EasyEDA call.
- Run in one process (pytest-xdist is refused). The pacer can't see other processes on your IP.
- Send no other EasyEDA traffic for 3 minutes before and after a run. A full run takes several minutes.

## Where a footprint answer comes from

First match wins:

1. **Memory** (per process): live answers for 24 hours, errors for 5 minutes.
2. **Store or seed**, whichever is newer (`easyeda_store.pick_answer()`).
3. **Live** `/api/products`, under the budget and cooldown above.

The **store** is a SQLite file of every live answer at `EASYEDA_STORE_PATH`. The image sets `/app/cache/easyeda.db` on the `pcbparts-cache` volume, so it survives deploys. Unset or unwritable means memory only. Only the server opens it, so tests and scripts never write into a real store.

The **seed** is `data/easyeda/footprints.csv`, loaded into `components.db` at build time. A malformed row fails the build. The CSV itself isn't shipped in the image.

How long an answer lasts:

- "Has a footprint" never expires: EasyEDA edits records in place and keeps their UUIDs.
- "No footprint" expires after 7 days, since EasyEDA draws footprints after parts go on sale.
- A seed row's "no footprint" lasts 90 days: a full seed run takes weeks, and the monthly refresh re-checks those rows.
- Errors, blocks, and "has a footprint" without a usable symbol UUID are never stored (`answer_problem()`).

**Pinouts:** `jlc_get_pinout` takes a snapshot part's details from the database and its symbol UUID from stored answers, and asks `/api/products` only when there is none.

**Self-heal:** if a stored symbol UUID is "not found", `jlc_get_pinout` calls `invalidate_easyeda_footprint()`, re-checks the part once and follows the new UUID. It doesn't re-check if `/api/products` named that same dead UUID within the last hour.

**After a deploy**, check `easyeda_footprints` in `/health`: `seeded` matches the CSV's row count, and `stored` isn't `null` (no usable store) and doesn't drop at the next deploy. It is recounted at most once a minute because `/health` is public and not rate limited.

## Land checks

`find_alternatives(land_compatible=true)` compares footprint pads (`land.py`).

- Footprint UUIDs come from the part, the store or the seed, never from `/api/products`.
- Pads come from memory, then the newer of the store and the pads seed, then one `/api/components` request.
- Limits: 30 candidates per call and 60 fetches per 60 s process-wide. A 403 or 429 pauses fetches with the same doubling cooldown. `/api/components`' own limit has never been measured.
- The server never fetches a footprint it already has. Refreshing is the pads script's job.

## Library search (`/api/components/search`)

Only the footprint seed script calls it, with a form-encoded POST (`SEARCH_FORM`; wafer takes it as `body=`). What the script has to work around:

- Answers match `/api/products`, except for parts with two library components, which search can't tell apart. The script skips those.
- It only proves "has a footprint". A part missing from the results may still have one.
- `pageSize` goes up to 5,000. 10,000 returns HTTP 500, as do some keywords at 5,000 (the script retries at 2,000).
- Results are reordered on every request, so paging repeats some and misses others. Past 10,000 results the pages are mostly repeats. Big pages and repeated crawls recover more.
- One keyword at a time: several words are ANDed, and `|` and `OR` return nothing.
- Manufacturer names are LCSC's (`TI(德州仪器)` for Texas Instruments). A name that doesn't match falls back to its common words, so "X Electronics" returns thousands of unrelated parts.
- Even a good keyword misses parts, so basic and preferred parts are also checked one by one.
- Its own limit is unmeasured (one per 10 s was never blocked), and it counts toward the `/api/products` block. Wait 10 minutes after searching before any `/api/products` step.

## Running the seed scripts safely

Run both on your own machine, never on prod or in CI, and never while integration tests or the other seed script run: they all use your IP's limits. Both read `data/components.db` (build it first) and can be stopped and resumed.

## The footprint seed

`scripts/build_easyeda_seed.py` records whether EasyEDA has a footprint for each part in `components.db`. Its docstring describes each step.

```bash
uv run python scripts/build_easyeda_seed.py manufacturers   # search by manufacturer
uv run python scripts/build_easyeda_seed.py names           # retry poor matches under EasyEDA's names
# wait at least 10 minutes
uv run python scripts/build_easyeda_seed.py validate        # re-check 50 search answers
uv run python scripts/build_easyeda_seed.py parts           # /api/products for unanswered basic and preferred parts
uv run python scripts/build_easyeda_seed.py report          # coverage
```

- Pace: one request per 10 s for search, 15 s for `/api/products` (also the fastest allowed).
- `validate` and `parts` refuse to start within 10 minutes of a search request (`--force` overrides).
- The search steps and `validate` stop on the first 403 or 429 (exit 2). Wait, then run again.
- `parts` runs unattended for weeks. On a block it sends nothing for 30 minutes (60 after a second in a row), then resumes 1 s slower; the third in a row exits 2.
- `parts` also re-checks "no footprint" answers older than `--refresh-days` (30). `--types bpe` adds extended parts.
- `manufacturers --fresh` redoes every manufacturer, for a refresh.
- Progress is in `data/easyeda/seed_state.json` (not committed).

CSV columns: `lcsc,has_footprint,symbol_uuid,footprint_uuid,checked,source`, sorted by part number. `source` is `s` (search) or `p` (`/api/products`).

`checked` is when the answer was recorded, in UTC; the server uses it to pick the newer of seed and store. An unchanged answer keeps it, so a refresh rewrites only changed rows. "No footprint" takes the new time on each re-check, because the server expires those.

## The pads seed

`scripts/build_easyeda_pads.py` collects footprint pads into `data/easyeda/pads.csv`, so land checks need no request.

```bash
uv run python scripts/build_easyeda_pads.py                      # connectors not yet in the seed
uv run python scripts/build_easyeda_pads.py --refresh-days 90    # also re-fetch old rows
```

- Format: `footprint_uuid,pads,fetched`, with pads as `easyeda_store.pack_pads()` writes them (`[]` when EasyEDA has none). The build loads it into `components.db`; a missing file gives an empty table and a malformed row fails the build.
- It fetches the footprint UUIDs the footprint seed knows, for `--categories` (default Connectors, or `all`), most stocked first. A part with no UUID there shows as unknown in land checks.
- `--interval` defaults to 2 s (minimum 1). About 48,000 requests at one per 1-2 s drew no refusal; the connector set takes about 27 hours at the default.
- It stops on the first 403 or 429 (exit 2) and resumes on the next run, saving every 200 rows (`--save-every`) and on exit.
- Unchanged pads keep their `fetched` date. When each was last confirmed is in `data/easyeda/pads_state.json` (not committed).
- Library search returns no pads, so each footprint costs one request.
