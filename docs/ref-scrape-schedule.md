# Daily scrape schedule

The JLCPCB catalog scrape (`.github/workflows/scrape-components.yml`) must run every morning: since
0.10.2 `jlc_get_part` answers from the snapshot by default, so the snapshot's age is what users see.

GitHub's own schedule isn't reliable enough for that. In November 2026 its scheduled runs started 6
to 10 hours late and one day (2026-11-17) didn't run at all. So the scrape is started from outside:

- **Primary:** a cron job on the server starts the workflow through GitHub's `workflow_dispatch` API
  at a fixed time.
- **Backup:** the workflow's own `schedule` (12:21 UTC) still fires. Its `check` job scrapes only when
  `scraped_at` in `data/manifest.json` on `main` is older than the server's last 11:30 UTC trigger,
  counted from 30 minutes after it, as when the trigger missed, and then marks the run with a "Backup
  scrape" warning. A run that starts while the trigger's scrape is still going waits for it (the
  workflow's concurrency group) and then reads `main`. So however late GitHub starts it, a backup run
  scrapes after a missed trigger and never a second time after one that worked. The check's
  `TRIGGER_HOUR`/`TRIGGER_MINUTE` must match the server's crontab. (Until 0.10.17 it compared UTC
  dates: GitHub started its runs 12 to 23 hours late by December 2026, and one that started after
  midnight UTC, before the trigger, scraped too, on 2026-11-24, 12-01 and 12-02. An age limit can't
  replace the trigger time: an on-time run after a miss sees a scrape about 24.5 hours old, and a late
  run after a trigger that worked one up to 24 hours old.)

`/health` shows the snapshot's age (`snapshot.age_hours`) and `snapshot.stale: true` once it is over
30 hours old: check it if answers look out of date.

## Setting up the server's cron job

**Check the server's clock first** (`timedatectl`): the entries below give the time in UTC, and
Debian's and Ubuntu's cron runs every job in the server's own time zone and ignores `CRON_TZ`
(`man 5 crontab` doesn't mention it there). On a server set to UTC, as prod is, 11:30 is 11:30 UTC.
On any other zone, convert the time, or use a systemd timer (`OnCalendar=*-*-* 11:30:00 UTC`).

**If the server already has the GitHub CLI logged in** (`gh auth status` shows the `repo` scope), no
new token is needed. Use `gh`'s full path, since cron has a minimal `PATH` (`which gh`):

```cron
30 11 * * * { date -u; /usr/bin/gh workflow run scrape-components.yml --repo OWNER/REPO --ref main; } >> /var/log/pcbparts-scrape-trigger.log 2>&1
```

That login can do much more than start a workflow. For a credential that can do only that, use a
dedicated token instead:

1. **Create a token** at GitHub → Settings → Developer settings → Fine-grained tokens:
   - Repository access: only this repository.
   - Permissions: **Actions: Read and write** (nothing else).
   - Expiry: your choice; put a reminder in your calendar, since an expired token stops the trigger
     (the backup schedule then takes over, late).
2. **Store it on the server**, readable by root only:

   ```bash
   umask 077 && printf '%s' 'github_pat_...' > /root/.pcbparts-scrape-token
   ```

3. **Add the cron entry** (`crontab -e` as root). 11:30 UTC is 6:30 AM EST (7:30 PM in China, after
   the day's stock changes), and the scrape and deploy take about 35 minutes:

   ```cron
   30 11 * * * curl -fsS -X POST -H "Authorization: Bearer $(cat /root/.pcbparts-scrape-token)" -H "Accept: application/vnd.github+json" https://api.github.com/repos/OWNER/REPO/actions/workflows/scrape-components.yml/dispatches -d '{"ref":"main"}' >> /var/log/pcbparts-scrape-trigger.log 2>&1 || echo "$(date -u +\%FT\%TZ) trigger failed" >> /var/log/pcbparts-scrape-trigger.log
   ```

   Replace `OWNER/REPO` with the repository. A successful trigger prints nothing (HTTP 204).
4. **Test it once by hand:** run the `curl` command from the entry, then look for a new
   "Scrape JLCPCB Components" run with the event `workflow_dispatch` under the repository's Actions.

The token can only start, cancel and read workflow runs in this one repository. It cannot push code
or read secrets.
