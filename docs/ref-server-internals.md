# Server internals reference

How the server's limits, stored data, logs and `/mcp/stats` work. `CLAUDE.md` holds the rules; the code is
the source of truth.

## MCP layer (`mcpkit.py`)

Both servers are `mcpkit.Server`, a small subclass of the official SDK's `MCPServer`.

- **Calls:** `Server.call_tool()` runs `ArgumentAliasMiddleware` and `UsageStatsMiddleware` as
  `on_call_tool` hooks. Whatever a tool raises becomes the reply's text.
- **Tools:** `make_tool()` publishes the docstring's first section and `Args`, rejects unknown arguments
  and passes string arguments as sent (the SDK would decode `"[1]"` for a list-or-string argument).
- **Connections:** `_each_request` keeps the HTTP request for `get_http_request()` and counts connecting
  apps. It uses the SDK's provisional middleware API, hence the comparison run before any `mcp` bump.
- **HTTP, outermost first:** `Cors` (`/mcp`, `/mcp-design`, `/health` and the server card), `HostGuard`
  (421 for an unlisted Host; this stops DNS rebinding), `SameOrigin` (403 for a foreign Origin elsewhere),
  `BodySizeLimitMiddleware`, `RateLimitMiddleware`, `LoneSurrogates` (replaces unpaired surrogates in
  requests, which the SDK's parser refuses).
- **Off on purpose:** `subscriptions/listen` (it would hold a connection and carry nothing) and the SDK's
  logging setup.
- **Cancelled calls** (disconnect or shutdown) count as `client_left`. Mouser, DigiKey and EasyEDA
  footprint requests already started run to their end so the answer is kept; a live JLCPCB search stops.
- An app can start only once per process: build a new one with `create_app()`.
- **Client limits to stay within** (their docs, 2026): claude.ai waits 240 s for a tool and takes about
  150,000 characters per result; Claude Code warns over 10,000 tokens and cuts at 25,000; Codex waits 60 s
  per tool and 10 s at startup.

The deploy runs `scripts/check_server.py` in the container and fails when it does.

## PCB design server (`/mcp-design`)

`directory_server.py` is a second MCP server in the same app, for Anthropic's connector directory. It
makes no live, Mouser or DigiKey request. Its address is `DIRECTORY_MCP_PATH`; its setup page is
`landing/design.html`.

| Tool | Runs |
|---|---|
| `component_search` | `jlc_search`, plus a few sensors and boards on the first page |
| `component_details` | `jlc_get_part`'s snapshot reply |
| `component_list` | `jlc_get_parts` |
| `sensor_recommend`, `board_search`, `board_get`, `get_design_rules` | the same tools |

`RenamedTools` turns public names into the originals before any other middleware, so stats and the call
log count the original tool. Replies are renamed too, drop `lifecycle` and hints about tools it doesn't
have, and link datasheets as `/mcp/datasheet/<lcsc>`. A tool added to `server.py` appears here only once
added to `create_directory_server`'s handlers.

## Per-IP rate limit

### Limits

- `RATE_LIMIT_REQUESTS`: 300 a minute for an address.
- `PLATFORM_RATE_LIMIT`: 1,000 a minute for addresses in Anthropic's ranges (`config.py`) and OpenAI's
  (`data/platform_ranges/`). It is about half of the 1,800 a minute that `scripts/load_test.py` suggests
  the VPS can sustain (a local container with its CPU cut to 0.33); re-measure before raising it.
- The image build refreshes OpenAI's list and falls back to the committed copy. The server never
  downloads it.
- IPv6 is counted by /64; IPv4 and platform addresses by the full address.
- A request is charged as it starts, before its body is read. `/health` isn't counted; `/mcp/stats` is.
- A bad numeric setting falls back to its default with a startup warning (`config.number_setting`).

Nothing refuses a call because the database queue is long: callers wait. A refusal at normal load is a bug.

### Replies

Replies carry `X-RateLimit-Limit`, `-Remaining` and `-Reset`. A 429 has `Retry-After` and a JSON body
`{error, retry_after, reason, resets_at, tell_user}`. Clients read `retry_after` and branch on `reason`
(`RATE_LIMIT_REASONS`): add reasons, never rename one.

### Refusal counts and logs

`/mcp/stats` counts refusals per day in `per_ip_refusals`, without addresses. Each hour with refusals logs
`Per-IP rate limit refusals ... top: ...` naming the five most-refused addresses:
`docker logs pcbparts-mcp 2>&1 | grep 'limit refusals'` (also kept in the application log).

Those hourly lines are the only place refused addresses appear, and the privacy page describes them.
`too_many_clients` (the address table, `MAX_TRACKED_IPS`, is full) logs its own warning, at most once a
minute.

### Proxy headers and body size

`main()` passes uvicorn `proxy_headers=False`. Keep it: uvicorn's default trusts `X-Forwarded-For` from
the local host and could put every caller's address on access-log lines. The limiter reads the header
itself, so the access log shows only the proxy.

`BodySizeLimitMiddleware` caps bodies at 1,000,000 bytes, checking both `Content-Length` and streamed
bytes, and answers 413. Keep both checks and its streamed replies.

## Database queue and stuck workers

- `COMPONENT_POOL` (`DB_WORKERS`: 3 by default, 4 on pcbparts.dev) runs searches, MPN lookups,
  alternatives and startup work, each thread on its own read connection.
- `LOOKUP_POOL` (2 workers) runs single-part and BOM reads, so they never queue behind searches.
- The other catalogs (stock history, sensors, boards) are serialized.
- A code path that would queue many `run_db` jobs at once should batch them into one.

`/health` shows waiting and running jobs as `database_pressure`. It answers 503 once a pool has had jobs
waiting and started none for `DB_STUCK_WAIT_SECONDS` (60); a long queue that keeps moving never counts.

A pool stalled that long at two minute checks in a row makes the server exit (`_exit_if_stuck`), because a
stuck worker blocks everything queued behind it. Compose restarts exited containers, not unhealthy ones.

Before exiting, a daemon thread gets two seconds to write the exit message and flush stats, logs and the
call log, so a stuck disk can't delay the exit. The minute task runs the stuck check first and does
persistence and pruning in a separate task, at most one at a time, for the same reason.

A filter on a spec no column holds (a colour, a dielectric) matches text in `attributes`. Without a part type
it is limited to the subcategories in `attribute_subcategories` (built with the database) that list the spec;
reading every part took seconds.

Two query traps:

- A low minimum stock is written `+stock >= ?` to keep SQLite off `idx_stock` (`build_stock_clause`).
- `mpns_containing` reads the small `mpns_by_stock` table. Don't replace it with an index on
  `components(stock, mpn)` without comparing search results: the planner could use it for other queries
  and reorder parts with equal stock.

## JLCPCB requests

- `jlc_find_alternatives` starts its live search from the snapshot's copy of the part, beside the live lookup,
  and repeats it only when the live part has another subcategory, primary value or maker.
- `client.py` sets `rotate_every=1`, a fresh session for every request, because a reused session gets 403s.
  Keep it, in probes too.
- `timeout=` is the total budget and `attempt_timeout=` caps each try so rotations fit inside it.
- `JLCPCB_CONCURRENT_LIMIT` (10) slots are shared by all requests. Don't shorten the 30 s
  `REQUEST_TIMEOUT` to clear the queue: a simulated stall failed more calls with 15 s or a shared pause.
- A one-code live lookup (`jlc_get_part`, `jlc_stock_check`) waits `LIVE_FALLBACK_SECONDS` (10 s, slot wait
  included) for JLCPCB. Then, if the snapshot lists the part and it isn't gone, it cancels the request and
  answers with that row and `live_failed: true`. Gone or unlisted parts keep waiting.

## EasyEDA

Stay at one `/api/products` request per 15 s per IP, with bursts of 5; more traffic during a block
lengthens it. `docs/ref-easyeda-api.md` covers what a 403 means and how to recover, the client's budget,
the footprint store and the two seed scripts.

## Catalog data

### Price tiers

`data/catalog/price_tiers.tsv.gz` holds every part's price breaks and stays out of git (about 10 MB a day;
never `git add -f` it).

- `scrape-components.yml` uploads it as the `price-tiers` artifact after pushing the data and before
  triggering the deploy. `docker-build.yml` downloads the newest one.
- A missing or bad file never fails a build: replies have `price_tiers_as_of: null` and the 1-piece price.
- The committed `prices.tsv` is weekly. When the breaks are newer, the build sets `price` to the first
  break (`refresh_prices`), and `prices_as_of` is the breaks' time.

### Sold-out parts

`data/catalog/sold_out/YYYY-MM.jsonl` is committed. The scrape (`update_sold_out()`) adds parts that left
the catalog and drops them when they return. The build loads them into the `sold_out` table, read for
replies about parts that left. Search, counts and alternatives must never see it; the one exception is
`jlc_search` labelling an empty part-number search for usage stats, which doesn't change the reply.

Don't edit the files by hand: a malformed row fails the scrape and the build.
`scripts/backfill_sold_out.py` rebuilds them from git history.

### Reading an ambiguous search

Where one spelling can mean two things, the common meaning wins and the rare one needs more evidence. The
traps behind the parser's special cases:

- A frequency with a few pF is a crystal only in crystal ranges: 13.56 MHz is an antenna's tuning capacitor.
- A query with a capacitance and voltage searches ceramic chips first, then `OTHER_CAPACITORS`.
- "x2" is usually a quantity, not a safety class (`_safety_capacitor`).
- A feature word doesn't name the part type in "ADC with internal voltage reference" (`_FEATURE_KEYWORDS`).
- "DNP, LM358DR2G" still names a part, so it isn't a placeholder (`is_placeholder_mpn`).

## Datasheet redirects

`/mcp/datasheet/<lcsc>` reuses a held link, else asks JLCPCB (`datasheet_pdf_url`).
When idle, `DATASHEET_BURST` (20) new links go out at once, then `DATASHEET_SIGNINGS_PER_MINUTE` (60). A
visit waits up to `DATASHEET_MAX_WAIT` (30 s) for a slot; only a later slot gets a 429.

JLCPCB's copy can be an old revision, so the scrape also keeps the maker's link for parts that have both
(`stored_maker_datasheet`), and the snapshot `jlc_get_part(lcsc)` reply gives it as `maker_datasheet`.
A stored link changes only at the weekly refresh (a new one is added at once), so links that come and go
don't rewrite the part files daily.
`datasheet_links.py` and `text.py` must stay standard library only: the scrape workflow installs only wafer.

`DATASHEET_LINK_BASE` sets the short links in replies:

- unset: the request's Host (HTTPS for an allowlisted public host);
- an http(s) URL: that base, for a private proxy that sends an internal Host;
- `direct`: no short links; replies keep the provider's link.

Without an HTTP request there is no short link. Forwarded host headers are not trusted.

## Upstream JSON text

An unpaired surrogate can't be sent as UTF-8 or stored in SQLite. Wrap every new upstream
`response.json()`, and reads of stored upstream JSON, in `text.without_surrogates`.

## Mouser and DigiKey

### Shared limits

Everyone using pcbparts.dev shares these limits:

| | Per minute | Per day | Our per-minute cap |
|---|---|---|---|
| Mouser | 30 | 1,000 | 25 |
| DigiKey | 120 | 1,000, resetting 00:00 UTC | 100, and 5 a second |

DigiKey suspends an app for 10 minutes (403s) for exceeding its per-second threshold.

- `DISTRIBUTOR_DAILY_LIMIT` (1,000) is our daily limit; `0` serves stored answers only.
- Counts and pauses persist in `DISTRIBUTOR_QUOTA_PATH` on the cache volume, so restarts don't overrun a day.
- A DigiKey limit refusal pauses until its reset (429) or for 10 minutes (403).
- Mouser keeps sending until its API refuses the day, whatever our count says.
- Limit errors tell users to self-host with their own key.

Check `distributor_quota` in `/mcp/stats` and `distributor_stored` in `/health` before any test with prod
credentials.

### DigiKey lookups

A lookup is one keyword search. A redirect, 5xx, unreadable 2xx or dropped connection is retried once after
`RETRY_WAIT_SECONDS` (3 s) or a shorter `Retry-After`; a timeout or a longer one isn't. A retry obeys
pauses and caps but isn't charged to the caller again. A lookup sends at most `MAX_SEARCH_SENDS` searches,
and retries stop during an outage (`cache.RetryGuard`). Token requests aren't retried.

### Mouser day and daily refusals

Mouser's day runs 06:00 to 06:00 UTC, as observed (`MOUSER_DAY_START_HOUR`); whether daylight saving moves
it is unconfirmed. DigiKey and the per-address cap reset at 00:00 UTC. The dashboard reads Mouser's reset
hour from `distributor_quota.mouser.resets_at`, so keep that field's `YYYY-MM-DD HH:MM UTC` format.

A daily refusal (`TooManyRequests`, or a 429 with `x-ratelimit-remaining: 0`) sets the next try from our
count when the request was sent (`refuse_daily` in `cache.py`):

- at least half the daily limit: the next day start plus 60 s;
- lower: hourly, but no later than the first day start plus 60 s after the send.

The first lookup after that time checks whether the day has reset and holds other checks for 60 s. Other
lookups wait for it if their 30 s waiting budget allows, and an accepted reply resumes normal use. Late
replies to requests sent before the refusal change nothing. Per-minute refusals pause all Mouser requests.

The quota file keeps the last 30 refusal episodes (`daily_refusals`). New refusals log a WARNING, recovery
an INFO, and startup lists the latest. The history never appears in `/health`, `/mcp/stats` or tool replies.

### Mouser temporary failures

- A 5xx, unreadable reply or non-timeout transport error is retried up to twice, after 3 s and 10 s (or
  `Retry-After`). A lookup waits at most 30 s across all its requests.
- Mouser's own `Timeout` error is asked once more; a second fails the number or splits the batch.
- Our timeouts, 4xx, key rejections and other errors aren't retried. A rejected batch is asked one by one.
- Every send counts toward the minute, day and stats; only a request's first attempt counts toward the
  address.
- The retry guard stops retries when at least 10 attempts in the last five minutes failed transiently and
  they are 90% or more of all attempts.
- The first failure each UTC minute is logged in detail, without the URL; the rest are counted.

### Capped Mouser replies

A reply at Mouser's result cap (`MOUSER_MAX_RESULTS`) proves no miss. Crowded-out numbers are asked once
more, without charging the address. If that is held back or fails they appear in `not_checked` or
`lookup_failed`; if still capped they stay in `not_found` but aren't stored as misses.

### Stored answers and lifecycle

Answers and lifecycle readings are kept per part in SQLite at `DISTRIBUTOR_STORE_PATH`; replies carry
`observed_at`. Lifetimes apply at read time:

| Kept | Lifetime |
|---|---|
| Mouser or DigiKey answer, part with 100 or more in stock | 7 days |
| Answer with less stock | 3 days |
| Miss | 30 days (by the similar parts' stock, 7 or 3, if it lists any) |
| Lifecycle reading | by status (`distributor_store._ttl`) |

- Both distributors share these (`distributor_store.answer_ttl`). To send fewer requests, raise them for everyone.
- Stock is that of the best-stocked listing with the exact part number asked, or of any result when none has it.
- Once a distributor's API day is spent, any kept answer up to 30 days old (`DISTRIBUTOR_DAY_SPENT_TTL`) is
  used instead of an error, so rows stay on disk that long.

`part_lifecycle` answers from the store first. Numbers no distributor can list (values, LCSC codes,
placeholders and the like: `search/mpn.py` `not_sent_reason`) are never sent.

`jlc_get_part` and `jlc_get_parts` rows may carry `lifecycle` from the store alone. The store's one SQLite
connection is shared by threads, so every use must hold `DistributorStore._lock`: without it, concurrent
reads returned other parts' rows or NULLs (`tests/test_distributor_store_threads.py`).

### Per-address daily cap

`DISTRIBUTOR_DAILY_PER_ADDRESS` (300; `0` is off) limits live lookups per address per UTC day, Mouser and
DigiKey together. IPv6 counts by /64 and AI-platform addresses are exempt. Stored answers are free, and
only a lookup's first attempt is counted.

Counts are in memory. A graceful restart carries counts of 100 or more in
`distributor_address_counts.json` beside the quota file, hashed with a daily secret. The secret is in the same file, so a reader
could recover IPv4 addresses; the next startup deletes it. A crash loses the counts. The 6 s
`timeout_graceful_shutdown` leaves time to write the file within Docker's 10 s.

Each distributor logs an hourly `<name> calls held back ...` line listing every held-back address
(`grep 'held back'`). An address reaching the cap logs one `per-address limit` line with its first-lookup
time. To find repeat offenders and same-time-every-day scripts:

```bash
docker exec pcbparts-mcp sh -c 'grep -ah "per-address limit" /app/cache/logs/application.log*' | awk '{print $9}' | sort | uniq -c | sort -rn
docker exec pcbparts-mcp sh -c 'grep -ah "per-address limit" /app/cache/logs/application.log*' | awk '{s = $9 " " $15 " capped " $17; for (i = 19; i <= NF; i++) s = s " " $i; print s}' | sort
```

### Block list

`DISTRIBUTOR_BLOCKED_ADDRESSES` takes comma-separated addresses or CIDR ranges, set only in the operator's
env file. A bare IPv6 address means its /64; `/128` means one address. An entry with host bits set blocks
the whole network. Warnings name an entry's position, never its value.

A blocked caller gets no live lookup, even if exempt or with the cap off. Stored answers are still served,
and the reply has the cap's shape.

### Optional extension (ext)

`extensions.py` loads a `pcbparts_extensions` module if one is installed. None ships here, and without it
the server behaves as described. Its results are matched and stored like the API's, and a broken extension is
logged and skipped. The contract for charging and counting is in the protocol docstrings.

## Application log

`LOG_PATH` (`/app/cache/logs/application.log` in the image) gets the app's INFO lines and all warnings and
errors, in UTC. uvicorn's per-request lines stay in `docker logs`, which is lost at each deploy.

- Today's file is `$LOG_PATH`, earlier days `$LOG_PATH.YYYY-MM-DD`, kept `LOG_KEEP_DAYS` (30) after the day.
- Read today with `docker exec pcbparts-mcp sh -c 'grep -a "held back" "$LOG_PATH"'`.
- `LOG_MAX_BYTES_PER_DAY` (50,000,000) drops records past the budget and reports the count at rollover.
- Each record, traceback included, is cut to 2,000 characters in the file only.
- A record waits 0.25 s for a busy file lock, then skips the file (`lock_dropped_records`).
- A failed write disables the file handler until restart; hourly pruning continues.
- An unexpected tool error logs `Tool <name> failed: <type>` with its traceback; the SDK's disconnect and
  bad-request messages are DEBUG, so they don't appear.

### Reading it over HTTPS

`GET /mcp/logs` uses the `/mcp/stats` token and is same-origin; it is 404 when `LOG_PATH` is unset.

| Parameter | Meaning |
|---|---|
| `date` | UTC day, default today |
| `match` | case-insensitive text; repeat for any of several |
| `level` | lowest level, default `info` |
| `lines` | newest lines, default 500, at most 2,000 |

The reply is `{date, more, lines}`, oldest first. IP addresses are masked, and credentials and the token are
blanked before `match` is applied, so it can't be used to guess them. `scripts/server_logs.py` reads a time
span across days. The call log and failed-query files stay off HTTP, as the privacy page says.

## Call log, failed queries and popular terms

`CALL_LOG_DIR` enables two private stores (`/app/cache/call-log` in the image; empty disables both). They
are written by the minute task and at shutdown, and a failure never changes a reply.

### Call log

`calls-YYYY-MM-DD.jsonl` has one row per tool call, plus refusal counts per UTC minute, reason and platform.

```json
{"t":"2026-11-21T03:04:05Z","tool":"jlc_stock_check","outcome":"not_found","reason":"no_results_words","bad_request_reason":null,"ms":123,"app":"backplane-check","platform":false,"shape":{"args":["query"]}}
```

- Rows never hold IPs, caller IDs, search text, part numbers or manufacturers.
- `app` is kept only if well known or used by 10 distinct callers that day, else `other`.
- `shape` records argument names, batch sizes, input forms and catalog-known category, package and spec
  names. Unknown argument names are kept only if they are short plain words.
- The buffer holds 20,000 rows and 8 MiB, and writes go in chunks of at most 64 KiB. A failed append is
  rolled back; if that fails, the file takes no more rows until repaired.
- `CALL_LOG_MAX_ROWS` (1,000,000 a day) counts the existing file on restart.
- Completed days are gzipped. Files are kept `CALL_LOG_DAYS` (30), today included. Directory 0700, files 0600.
- Startup deletes abandoned `.tmp` files and cuts an incomplete final line from today's file.

### Failed queries

`failed-YYYY-MM-DD.json` counts distinct `(tool, reason, text)` for failed calls and genuine misses,
including misses inside batches. Text is normalized and cut to 200 characters, with no app, caller or time.

```json
{"date":"2026-11-21","dropped":0,"queries":[{"tool":"jlc_stock_check","reason":"no_results_words","text":"unlisted sensor","count":3}]}
```

Files are kept `FAILED_QUERY_DAYS` (7). `FAILED_QUERY_CAP` (50,000 distinct entries a day) is shared: past
it a tool gets new entries only while it holds under 1/25 of the cap, so busy tools can't crowd out others;
the rest count in `dropped`.

### Popular terms

`popular_terms` in the stats file counts single words, never phrases, from the text-search tools
(`QUERY_TOOLS`). A word is saved only after 10 distinct callers use it in a day; all AI-platform addresses
count as one caller and other IPv6 addresses by /48. Salted caller hashes stay in memory. This is a
popularity heuristic, not an anonymity guarantee against someone with many addresses.

### Reports

```text
docker exec pcbparts-mcp python /app/scripts/usage_report.py --date 2026-11-21
docker exec pcbparts-mcp python /app/scripts/usage_report.py --days 7
uv run python scripts/usage_report.py --dir ./call-log --days 7
```

For deeper analysis, copy the files and query them with DuckDB (`union_by_name = true` when combining them).

## Usage stats (`/mcp/stats`)

### Access

- `GET` or `HEAD` with `Authorization: Bearer <STATS_TOKEN>`. A missing or wrong token, or an unset
  `STATS_TOKEN`, is 401.
- `?days=` is 1 to 365, default 30.
- It is under `/mcp` because Caddy forwards only `/mcp*` and `/health`.
- Keep it same-origin. If another site needs it, allow that domain only, never `*`.

The reply's `about` string (`UsageStats.summary()`) documents the fields in detail.

### Stats file

`USAGE_STATS_PATH` is saved each minute and at shutdown, mode 0600, and keeps 365 days. `tool_apps`,
`latency` and `popular_terms` are cleared after 30 days.

An unreadable file is moved to `.corrupt` (deleted after 30 days) and counting restarts from zero. If it
can't be moved, saves stay off until hourly maintenance moves it.

Copy the file before rolling back: an older version can drop nested counts and upstream sources it doesn't
know from every stored day (below 0.13.2, Mouser's ext counts).

### Fields

A field is null or absent on days saved before it was counted.

| Field | What to know |
|---|---|
| `tools` | `calls` is the sum of the outcomes; `similar_only` means only unverified candidates or partial matches |
| `reasons` | one fixed label per `not_found` or `failed` call |
| `bad_request_reasons` | one label per `bad_request`, such as `arg:<parameter>:<error type>` |
| `hours`, `failed_hours`, `refused_hours` | by UTC hour; `refused_hours` is per-IP 429s |
| `per_ip_refusals` | by group; `server_busy` is no longer produced |
| `restarts`, `starts`, `versions` | a restart can double count `callers`, distinct parts and `addresses` |
| `addresses` | distinct addresses rate limited, capped, or blocked and trying; counts only |
| `parts_asked` | Mouser and DigiKey part numbers, total and distinct |
| `distributors` | `ext_sent` is part of `sent`, so API sends are `sent - ext_sent` |
| `distributor_limits` | `held_back` by cause sums to `rate_limited`; `refusals` came from the distributor; `ext_` fields are subsets |
| `distributor_apps` | distributor calls by app, including `blocked` |
| `upstream` | requests, retries, cache answers and holds per source; `waited` means it queued for a slot; `*_ext` sources come from an extension |
| `upstream_status` | one class per sent request; Mouser `TooManyRequests` counts as `429` |
| `lcsc_lookups` | `snapshot`, `live`, `fallback` (JLCPCB slow or down) or `live_failed` |
| `tool_apps` | outcomes by app; past days keep the busiest 14 plus `other` |
| `latency` | only `ok`, `similar_only`, `not_found` and `failed` calls; percentiles are bucket upper bounds |
| `db_waits`, `db_jobs` | database jobs that queued 0.1 s or more, and by tool those that queued or ran 1 s or more |
| `jlcpcb_slot_waits` | queue for the JLCPCB slots; the dashboard warns at 10 s |
| `server_calls` | calls to `/mcp` (`full`) and `/mcp-design` (`design`) |
| `upstream.cse`, `cse_requests` | requests of removed tools; counts on old days only |

`stats.note()` passes facts from a tool to the counter through a context variable that `run_db` copies.
Failed calls also log one WARNING per UTC minute, with labels and counts only.

### Distributor state

`distributor_quota` is the current state, independent of `?days=`. `/health` doesn't expose it.

- `budgets`: one entry per daily budget in pool order, with that budget's own usage and pause. Exactly one
  has `in_use: true`: the budget the pool uses next (`QuotaPool._next_index()`): the active one (DigiKey:
  the first with requests left; Mouser: the one with room this minute and the fewest requests today), or,
  when every day is spent, the one whose day or pause ends first (ties go to pool order).
- The top-level `used_today`, `limit`, `api_remaining`, `resets_at` and `kept_across_restarts` describe that
  same budget.
- The top-level `paused_until` covers the whole pool. A budget that merely used up its count shows that in
  `used_today`, not in `paused_until`.
- `ext` (with an extension) has its own `paused_until` and whether lookups are routed to it. The dashboard
  shows DigiKey as paused while the pool is, unless ext is active and not paused.

### Adding errors, requests and caches

- Every tool error message goes in `ERROR_REPLIES` (`tests/test_usage_stats.py`). Not-found and failed
  ones need a reason in `tool_outcomes.py` (`tests/test_usage_reasons.py`).
- Count every new upstream request or cache with `_sent()` or `_count_upstream()`
  (`tests/test_usage_upstream.py`).

## Homepage figures and website counts

`GET /mcp/usage` (public, `catalog_web.usage_route`) serves the homepage's three figures, built from the
stats file once per UTC day.

The website's `/mcp/catalog/search` and `/mcp/catalog/history` requests count only in `website`, by the page
in the `Referer`. Searches typed into the homepage's box are told apart by `X-Search-Source: typed`, which
`home.js` sends. These requests never reach tool counts, the call log, popular terms or failed queries, and
the access log drops their lines.

## Daily users

`daily_users.py` estimates users per Eastern day, served as `daily_users`.

- A user is an address (IPv6 by /64), app name and app version that made a tool call. The app comes from the
  call's `clientInfo`, else the address's `initialize` of the last 10 minutes, else `unknown`.
- AI-platform calls count per app in `hosted_calls`, not as users.
- `in_apps` is apps that call us inside another product (`EMBEDDING_APPS`); `direct` is other named apps.
  Agents that Backplane runs through other apps count under those apps, so `direct` includes them.
- Counts are HyperLogLog sketches over salted hashes (about 0.8% error). The salt and sketches are saved in
  `daily_users.json`, so restarts don't double count, and replaced at Eastern midnight.
- Today and a partly counted first day are `complete: false`.
- `eastern_date` computes US daylight saving in code: the image and Windows CI have no time zone database.
- Days are kept 365 days. An unreadable file is overwritten, since it holds only estimates.
