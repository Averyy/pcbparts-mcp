# PCB Parts dashboard

A private usage dashboard for the PCB Parts MCP server. It polls the server's
authenticated `/mcp/stats` and public `/health`, keeps every day it has seen in
SQLite, and serves one page with its data at `/api/data`. It is its own uv
project (Python 3.12 or newer).

## Run

Set `STATS_TOKEN` in the environment or in `dashboard/secrets.local`, then:

```sh
cd dashboard
uv sync --extra dev
uv run pcbparts-dashboard serve
uv run pcbparts-dashboard collect --days 365
uv run pcbparts-dashboard import mcp-stats_2026-11-21_1417-EST.json
```

- `serve` prints its URL (by default `http://127.0.0.1:8050`) and takes `--host`,
  `--port` and `--no-poll`.
- `import` loads saved stats replies. The fetch time comes from a
  `mcp-stats_YYYY-MM-DD_HHMM-EST*.json` name (Eastern time), else the file's
  modification time.
- `uv run python -m pcbparts_dashboard` accepts the same commands.
- Settings and data resolve from `dashboard/`, whatever the working directory.
  From the repo root, use `uv run --project dashboard pcbparts-dashboard ...`.

## Test

```sh
uv run --extra dev pytest -q -p no:cacheprovider
node --test tests/frontend/
```

Tests use synthetic replies (`tests/fixtures/`), `httpx.MockTransport`, injected
clocks and temporary databases. They never call the live service or sleep. pytest
also runs the Node tests when Node is installed.

`uv run python tests/benchmark_backend.py` times a synthetic 365-day store.

## Settings

Environment variables win over `secrets.local`, even when empty. The file takes
`KEY=VALUE` lines, optional quotes and whole-line `#` comments.

| Setting | Default | Meaning |
| --- | --- | --- |
| `STATS_TOKEN` | unset | Needed to collect. Without it the page shows the error |
| `STATS_URL` | `https://pcbparts.dev/mcp/stats` | Stats endpoint |
| `HEALTH_URL` | `https://pcbparts.dev/health` | Health endpoint |
| `DASHBOARD_DB` | `data/dashboard.db` | Absolute, or relative to `dashboard/` |
| `POLL_MINUTES` | `60` | Poll interval, at least 5 |
| `DASHBOARD_HOST` | `127.0.0.1` | Bind address |
| `DASHBOARD_PORT` | `8050` | HTTP port |
| `DASHBOARD_PASSWORD` | unset | HTTP Basic auth password |
| `DASHBOARD_USER` | `admin` | HTTP Basic auth username |
| `PROBLEMS_SINCE` | automatic | ISO time with timezone where "since the deploy" counts start |
| `PROBLEMS_VERSION` | automatic | Version label for those counts |

Without a password the server refuses to bind anything but loopback.

## The page

Top to bottom: "Worth a look" (failures, limits, service errors), headline numbers,
Traffic, Tools, Apps, Reasons, Services we call, Limits and queues, Popular search
words, Website, and Deploys, restarts and new apps.

- Ranges are Today (compared with yesterday to the same time), Yesterday, 7, 30 and
  90 days, and All. The multi-day ranges are whole days ending yesterday.
- A day is an `America/New_York` calendar day, so a clock change makes it 23 or 25
  hours.
- Where the range crosses the latest deploy, problem counts also say how many came
  since that version.

When something counts as a problem is set out in `docs/reference.md`.

## How it fits together

| File in `src/pcbparts_dashboard/` | Job |
| --- | --- |
| `collector.py` | Fetches stats then health, validates, saves. Imports files |
| `store.py` | SQLite tables `days`, `snapshots`, `eastern_days`, `health`, `meta`, `dismissals` |
| `eastern.py` | Re-cuts the server's UTC days into Eastern days |
| `payload.py` | `build_payload` defines the `/api/data` reply |
| `server.py` | HTTP routes, poller, refresh, dismissals |
| `static/data.js` | Range totals and comparisons |
| `static/app.js` | Page sections and notices |
| `static/labels.js` | Plain words for the server's labels |
| `static/charts.js`, `static/format.js` | Charts, and number and time formats |

### Polling

- The poller starts at once, then runs on UTC multiples of `POLL_MINUTES` plus 30
  seconds (`:00:30` hourly), so snapshots land near hour boundaries.
- A failed fetch gets one retry after 5 minutes.
- It asks for 365 days on the first run and when the last full fetch is more than 24
  hours old, otherwise 3.
- `POST /api/refresh` collects now (`?full=1` for 365 days). It shares a lock and a
  60-second cooldown with the poller and answers 429 with `retry_after`.

### Storage

- Daily records are kept forever. Snapshots and health samples are pruned after 45
  days.
- The database uses WAL and file mode `0600`.
- `data/` and `secrets.local` stay out of git.

### HTTP

Routes are `/`, `/static/*`, `/api/data`, `/api/dismissals` (GET, POST, DELETE),
`/api/refresh` and `/healthz`.

- With a password, every route but `/healthz` needs Basic auth. Serve it over HTTPS
  behind a reverse proxy.
- Without one, a `Host` that isn't a loopback name gets 403, which stops DNS
  rebinding.
- A POST or DELETE a browser sends for another site gets 403. Dismissal changes
  also need the header `X-Dashboard-Request: 1`.
- Static URLs carry `?v=` and a hash of the static files, so a deploy's new code
  loads at once.

## More

- `docs/reference.md`: the data contract with the server, day counting, problem
  rules and design decisions.
- `docs/deploy.md`: running it on the PCB Parts server.
- What the server counts: "Usage stats" in `../docs/ref-server-internals.md`.
