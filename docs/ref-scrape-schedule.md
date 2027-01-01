# Daily scrape schedule

The JLCPCB catalog scrape (`.github/workflows/scrape-components.yml`) must run every morning, because `jlc_get_part` answers from the snapshot by default. GitHub's own schedule starts hours late and sometimes not at all, so the scrape is started from outside.

- **Primary:** a cron job on the server starts the workflow through GitHub's `workflow_dispatch` API at 11:30 UTC.
- **Backup:** the workflow's own `schedule` (12:21 UTC). Its `check` job scrapes only if `main` has no scrape since the last trigger, however late GitHub starts it, and then marks the run with a "Backup scrape" warning: the trigger missed. The check's `TRIGGER_HOUR`/`TRIGGER_MINUTE` must match the server's crontab.

`/health` shows the snapshot's age (`snapshot.age_hours`) and `snapshot.stale: true` over 30 hours.

## Setting up the cron job

**Check the server's clock first** (`timedatectl`). Debian's and Ubuntu's cron uses the server's time zone and ignores `CRON_TZ`. The entries below assume a UTC server, as prod is; otherwise convert the time or use a systemd timer (`OnCalendar=*-*-* 11:30:00 UTC`).

### With a logged-in GitHub CLI

If `gh auth status` on the server shows the `repo` scope, no new token is needed. Use `gh`'s full path (`which gh`), since cron has a minimal `PATH`:

```cron
30 11 * * * { date -u; /usr/bin/gh workflow run scrape-components.yml --repo OWNER/REPO --ref main; } >> /var/log/pcbparts-scrape-trigger.log 2>&1
```

### With a dedicated token

That login can do much more than start a workflow. For a narrower credential:

1. Create a fine-grained token (GitHub Settings, Developer settings) for this repository only, with **Actions: Read and write** and nothing else. It can't push code or read secrets. An expired token stops the trigger (the late backup takes over), so set a reminder.
2. Store it on the server, readable by root only:

   ```bash
   umask 077 && printf '%s' 'github_pat_...' > /root/.pcbparts-scrape-token
   ```

3. Add the entry with `crontab -e` as root, replacing `OWNER/REPO`. A successful trigger prints nothing (HTTP 204).

   ```cron
   30 11 * * * curl -fsS -X POST -H "Authorization: Bearer $(cat /root/.pcbparts-scrape-token)" -H "Accept: application/vnd.github+json" https://api.github.com/repos/OWNER/REPO/actions/workflows/scrape-components.yml/dispatches -d '{"ref":"main"}' >> /var/log/pcbparts-scrape-trigger.log 2>&1 || echo "$(date -u +\%FT\%TZ) trigger failed" >> /var/log/pcbparts-scrape-trigger.log
   ```

4. Test it by running the `curl` command by hand, then look under the repository's Actions for a new "Scrape JLCPCB Components" run with the event `workflow_dispatch`.
