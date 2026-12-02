"""The scrape workflow's backup schedule scrapes only when main has no scrape since the VPS's last
11:30 UTC trigger (0.10.17).

Comparing UTC dates let a late backup run starting after midnight UTC, before the trigger, scrape a
second time (2026-11-24, 12-01, 12-02); a 30-hour age limit skipped an on-time run after a missed
trigger. The check runs as Python so these tests can run it, Windows included.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(".github/workflows/scrape-components.yml")


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _check_script():
    step = next(s for s in _workflow()["jobs"]["check"]["steps"] if s.get("id") == "age")
    run = step["run"]
    assert run.startswith("python3 - <<'PY'\n") and run.rstrip().endswith("\nPY")
    return run.split("\n", 1)[1].rstrip().removesuffix("PY")


def _decide(tmp_path, event, manifest, now=None):
    """The check's output ("true"/"false") and its stdout, for a manifest dict or text (None: no file),
    at `now` (an ISO time; None: the clock)."""
    (tmp_path / "data").mkdir(parents=True)
    if manifest is not None:
        text = manifest if isinstance(manifest, str) else json.dumps(manifest)
        (tmp_path / "data/manifest.json").write_text(text, encoding="utf-8")
    output = tmp_path / "github_output"
    env = {**os.environ, "EVENT": event, "GITHUB_OUTPUT": str(output)}
    env.pop("CHECK_NOW", None)
    if now is not None:
        env["CHECK_NOW"] = now
    result = subprocess.run([sys.executable, "-c", _check_script()], cwd=tmp_path, env=env,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].startswith("run=")
    return lines[0].removeprefix("run="), result.stdout


def _scraped(hours_ago):
    return {"scraped_at": (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()}


@pytest.mark.parametrize("now,scraped,run", [
    # The late runs that scraped twice: each started after the day's trigger had scraped
    ("2026-11-24T00:05:00+00:00", "2026-11-23T11:52:00+00:00", "false"),
    ("2026-12-01T02:35:00+00:00", "2026-11-30T11:51:04+00:00", "false"),
    ("2026-12-02T11:00:00+00:00", "2026-12-01T11:50:56+00:00", "false"),
    # On time after a trigger that worked, and after one that missed (24.5 hours old: 30 h skipped it)
    ("2026-12-02T12:21:00+00:00", "2026-12-02T11:51:32+00:00", "false"),
    ("2026-12-02T12:21:00+00:00", "2026-12-01T11:50:56+00:00", "true"),
    # Hours late after a miss, and two days without a scrape
    ("2026-12-02T20:00:00+00:00", "2026-12-01T11:50:56+00:00", "true"),
    ("2026-12-02T18:00:00+00:00", "2026-11-30T11:51:04+00:00", "true"),
    # Within 30 minutes of the trigger its run may still be going: the trigger before counts
    ("2026-12-02T11:45:00+00:00", "2026-12-01T11:50:56+00:00", "false"),
    ("2026-12-02T12:00:00+00:00", "2026-12-01T11:50:56+00:00", "true"),
], ids=["nov24", "dec1", "dec2", "on-time", "on-time-miss", "late-miss", "two-days", "in-grace", "after-grace"])
def test_backup_scrapes_only_after_a_missed_trigger(tmp_path, now, scraped, run):
    decided, stdout = _decide(tmp_path, "schedule", {"scraped_at": scraped}, now=now)
    assert decided == run
    assert ("::notice title=Scrape skipped::" in stdout) is (run == "false")
    assert ("::warning title=Backup scrape::" in stdout) is (run == "true")


def test_the_clock_is_used_without_an_override(tmp_path):
    assert _decide(tmp_path, "schedule", _scraped(0.1))[0] == "false"


def test_naive_timestamp_is_utc(tmp_path):
    # 11:51 UTC: after the 11:30 trigger, so today's counts and yesterday's doesn't
    for day, run in (("02", "false"), ("01", "true")):
        scraped = {"scraped_at": f"2026-12-{day}T11:51:32"}
        assert _decide(tmp_path / day, "schedule", scraped, now="2026-12-02T20:00:00+00:00")[0] == run


@pytest.mark.parametrize("manifest", [None, "not json", {}, {"scraped_at": "yesterday"}],
                         ids=["none", "bad", "empty", "text"])
def test_unreadable_manifest_scrapes(tmp_path, manifest):
    decided, stdout = _decide(tmp_path, "schedule", manifest)
    assert decided == "true" and "unreadable" in stdout


def test_dispatched_run_always_scrapes(tmp_path):
    assert _decide(tmp_path, "workflow_dispatch", _scraped(0.5)) == ("true", "")


def test_scrape_job_follows_the_check():
    jobs = _workflow()["jobs"]
    assert jobs["check"]["outputs"]["run"] == "${{ steps.age.outputs.run }}"
    assert jobs["scrape"]["needs"] == "check"
    assert "needs.check.outputs.run != 'false'" in jobs["scrape"]["if"]
