# Running it online (stats.pcbparts.dev)

The dashboard runs on the same VPS as `pcbparts-mcp`, as its own small container
behind the existing Caddy, with a password.

## How it ships

- CI builds `ghcr.io/averyy/pcbparts-mcp-dashboard` from `dashboard/`
  (`.github/workflows/docker-build.yml`) and tests it (`tests.yml`).
- The `pcbparts-dashboard` service in `docker-compose.yml` is in the `dashboard`
  profile, which the deploy sets; a plain `docker compose up -d` skips it. It has no
  published port (Caddy reaches `pcbparts-dashboard:8050` on the `web` network) and
  keeps its store on the `pcbparts-dashboard-data` volume.
- The deploy updates `pcbparts-mcp` first, so a failed dashboard pull or start never
  holds up the server.
- It reads the public `/mcp/stats` and `/health` URLs. Polling
  `http://pcbparts-mcp:8080` directly would need `pcbparts-mcp` in the server's
  `MCP_ALLOWED_HOSTS`, or every request gets 421.

## One-time setup on the VPS

1. Point `stats.pcbparts.dev` at the VPS (an A record, and AAAA if the site has one).
2. In `/root/pcbparts-mcp/.env`, which already holds `STATS_TOKEN`, add
   `DASHBOARD_PASSWORD=<a long random password>` (the container won't start without
   it). Optional: `DASHBOARD_PROBLEMS_SINCE` and `DASHBOARD_PROBLEMS_VERSION` fix where problems
   start counting. Compose passes neither `DASHBOARD_USER` nor `POLL_MINUTES`
   through, so the user is `admin` and it polls hourly.
3. Add a Caddy site block and reload Caddy:
   ```
   stats.pcbparts.dev {
       reverse_proxy pcbparts-dashboard:8050
   }
   ```
4. GitHub may create the image package as private. If the deploy log says "Usage
   dashboard image not pulled", make the package public or `docker login ghcr.io`,
   then in `/root/pcbparts-mcp` run
   `docker compose pull pcbparts-dashboard && docker compose up -d pcbparts-dashboard`.

## Copying a local history over (optional)

A new store fetches the server's last 365 days on its first poll. Only a local
store's hourly snapshots would be lost. To keep them:

```sh
# locally, in dashboard/
sqlite3 data/dashboard.db ".backup /tmp/dashboard.db"
scp /tmp/dashboard.db <vps>:/tmp/dashboard.db

# on the VPS, in /root/pcbparts-mcp
chmod 644 /tmp/dashboard.db
docker compose stop pcbparts-dashboard
docker compose run --rm --no-deps -v /tmp/dashboard.db:/import.db:ro --entrypoint sh pcbparts-dashboard \
  -c 'rm -f /app/data/dashboard.db-wal /app/data/dashboard.db-shm && cp /import.db /app/data/dashboard.db && chmod 600 /app/data/dashboard.db'
docker compose up -d pcbparts-dashboard
rm /tmp/dashboard.db
```

The `rm -f` matters: stopping the container can leave a WAL file behind, and SQLite
would replay it over the copied database. Afterwards stop the local `serve`, so only
one poller runs.

## Backups

The store holds days the server has already dropped, so back up the
`pcbparts-dashboard-data` volume like `pcbparts-cache`.
