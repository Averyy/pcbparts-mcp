# PCB Parts MCP server

Electronic component search (JLCPCB snapshot plus live lookups, Mouser, DigiKey), sensor recommendation, reference boards and design rules. Site https://pcbparts.dev, endpoint https://pcbparts.dev/mcp.

Rules and gotchas only. Read `CONTRIBUTING.md` before changing code or data. How things work: `docs/ref-*.md`. History: `CHANGELOG.md`.

## Commands

```bash
uv venv && uv pip install -e ".[dev]"           # always uv, never plain pip
uv run pytest tests/ -q -p no:cacheprovider     # unit tests
uv run pytest tests/ -v -m integration          # hits live APIs: read "Outside services" first
uv run python scripts/build_database.py         # rebuild data/components.db (about 30 s)
uv run python scripts/server_logs.py mouser --hours 3   # prod's log, 30 days (needs STATS_TOKEN or --token-file); docker logs reset at each deploy
cd dashboard && uv run pytest -q -p no:cacheprovider && node --test tests/frontend/   # usage dashboard, own uv project
```

## Workflow

- `git pull` first: CI commits new parts data daily. Once a day, check open issues and PRs with `gh` and mention anything new.
- Never commit, push, merge or deploy without the user's permission. No Claude attribution.
- Don't comment on, label or close issues or PRs without a go-ahead: draft the reply.
- Reported bug: reproduce it locally, test the fix with the reporter's inputs, and write `Fixes #17` in the commit and changelog.
- One version covers all unreleased work: bump `pyproject.toml` and `uv.lock` only once the last version is out. Patch by default, ask before a minor or major. A breaking change needs a major version.
- `CHANGELOG.md`: `## X.Y.Z (YYYY-MM-DD)`, then bullets of one or two lines under `### Breaking`/`Added`/`Changed`/`Fixed`, without reasons or measurements. Breaking is what can break an existing client: a removed or renamed argument or field, a changed reply shape, an error for a call that used to work.
- The `release` job tags and publishes after a deploy: never create releases or tags by hand.
- After a merge, watch `main`'s own Tests run: it uses newer parts data.

## Testing

- The MCP tools in Claude Code reach the deployed server, never local code. Test changes locally, with a database less than a day old.
- Tests must pass on Windows: no wall-clock timing (inject a fake clock), `encoding="utf-8"` on reads and writes, close SQLite before deleting its file, short test ids, no `bash`.
- Catalog tests must survive stock changes: use `require_stocked`/`first_stocked` from `tests/conftest.py`.

## Outside services

- **Mouser and DigiKey:** never call them from tests or probes: everyone using pcbparts.dev shares their daily limits. Before any test with prod's credentials, check `distributor_quota` in `/mcp/stats`.
- **JLCPCB:** only through `wafer.AsyncSession` set up as in `client.py` (raw httpx gets 403s), always with both `timeout=` (total) and `attempt_timeout=`.
- **EasyEDA `/api/products`:** one request per 15 s per IP, bursts of 5. Run integration tests in one process, with nothing else using the IP. After a 403, stop: no retries or re-runs. Details: `docs/ref-easyeda-api.md`.
- **EasyEDA seed scripts:** only on your own machine, never on prod, in CI, or beside integration tests or each other.
- **`scripts/load_test.py`:** only against a local container.

## Limits and privacy

- A refusal at normal load is a bug: prefer making the caller wait.
- Never set a limit from the load test alone: it has neither prod's slow searches nor its bursts. After a limiter change, check `per_ip_refusals` and `refused_hours` in prod's `/mcp/stats` (`Authorization: Bearer <STATS_TOKEN>`).
- 429 bodies keep `retry_after`: clients read it.
- Stats never hold IPs. Call-log rows never hold IPs, caller IDs, search text or part numbers. Refused IPs appear only in the hourly log lines, failed searches only in their 7-day files.
- `/mcp/stats` and `/mcp/logs` stay same-origin.

## Code and data

- Don't do work on the server that the calling AI can do itself, such as reading PDFs.
- Only a tool docstring's first section and `Args` reach clients, in every session: keep them short, with details in `landing/llms.txt`.
- Count every new upstream request or cache for `/mcp/stats` (`_sent()`/`_count_upstream()`).
- Batch many `run_db` jobs into one.
- JLCPCB's field names are backwards: `firstSortName` is the subcategory, `secondSortName` the category.
- Before any `mcp` bump, compare the old and new servers with `scripts/compare_servers.py`: even minor releases changed replies.
- Never commit `data/catalog/price_tiers.tsv.gz`, and never let a bad one fail a build.
- Never hand-edit `data/catalog/sold_out/*.jsonl`: `scripts/backfill_sold_out.py` rebuilds them. Searches, counts and alternatives must not show those parts.
- Wrong sensor data: fix the scraper or build rule if the cause is general, otherwise correct the field in `data/sensors/curated.json`, with evidence. It always wins over scraped data.

## Docs

- `landing/llms.txt`: every fact an AI needs to use the tools, nothing else. Update it when arguments, defaults, limits or reply fields change.
- `README.md` stays a short overview; query rules go in `docs/search-guide.md`.
- `docs/do-later.md` is the backlog, uncommitted on purpose.
- Design work: use the `/frontend-design` skill and read `docs/branding-style-guide.md` first.
