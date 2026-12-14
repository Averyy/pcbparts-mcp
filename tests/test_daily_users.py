"""Estimated daily users per Eastern day (daily_users.py) and their place in /mcp/stats."""

import datetime
import json

from pcbparts_mcp import daily_users, stats
from pcbparts_mcp.daily_users import DailyUsers, eastern_date
from pcbparts_mcp.server import AppsByAddress


def _utc(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc)


class Clock:
    def __init__(self, text: str = "2026-12-04 15:00"):
        self.now = _utc(text).timestamp()

    def set(self, text: str) -> None:
        self.now = _utc(text).timestamp()

    def __call__(self) -> float:
        return self.now


def test_eastern_date_follows_us_daylight_rule():
    assert eastern_date(_utc("2026-12-05 04:59")) == "2026-12-04"  # EST: UTC-5
    assert eastern_date(_utc("2026-12-05 05:00")) == "2026-12-05"
    assert eastern_date(_utc("2026-07-01 03:59")) == "2026-06-30"  # EDT: UTC-4
    assert eastern_date(_utc("2026-07-01 04:00")) == "2026-07-01"
    # 2026: daylight time from Mar 8 07:00 UTC to Nov 1 06:00 UTC
    assert eastern_date(_utc("2026-03-08 06:59")) == "2026-03-08"  # 01:59 EST
    assert eastern_date(_utc("2026-03-09 03:59")) == "2026-03-08"  # 23:59 EDT
    assert eastern_date(_utc("2026-11-01 04:30")) == "2026-11-01"  # 00:30 EDT
    assert eastern_date(_utc("2026-11-02 04:59")) == "2026-11-01"  # 23:59 EST


def test_counts_address_app_and_version_once_a_day():
    users = DailyUsers(Clock())
    for _ in range(3):
        users.record("203.0.113.1", "claude-code", "2.1.0")
    users.record("203.0.113.1", "Cursor", "1.0")  # another app on the same address
    users.record("203.0.113.1", "claude-code", "2.2.0")  # another version
    users.record("203.0.113.2", "backplane-check", "1")
    users.record("2001:db8:1:2::/64", None)  # no app known
    users.record(None, "claude-code")  # not over HTTP: not counted
    [day] = users.view(30)
    assert day["date"] == "2026-12-04"
    assert (day["users"], day["direct"], day["in_apps"]) == (5, 3, 1)
    assert day["apps"] == {"claude-code": 2, "Cursor": 1, "backplane-check": 1, "unknown": 1}
    assert day["complete"] is False


def test_platform_calls_are_hosted_not_users():
    users = DailyUsers(Clock())
    users.record("198.51.100.7", "Anthropic/ClaudeAI", "1", platform=True)
    users.record("198.51.100.8", "Anthropic/ClaudeAI", "1", platform=True)
    [day] = users.view(30)
    assert day["users"] == 0 and day["apps"] == {}
    assert day["hosted_calls"] == {"Anthropic/ClaudeAI": 2}


def test_estimate_close_for_many_users(monkeypatch):
    # A fixed salt: with random ones the small count is off by more than 3 in about 1 run of 55
    monkeypatch.setattr(daily_users.secrets, "token_bytes", bytes)
    users = DailyUsers(Clock())
    for n in range(20_000):
        users.record(f"10.{n >> 16}.{(n >> 8) & 255}.{n & 255}", "claude-code", "1")
    [day] = users.view(30)
    assert abs(day["users"] - 20_000) < 20_000 * 0.03
    small = DailyUsers(Clock())
    for n in range(300):
        small.record(f"192.0.{n // 256}.{n % 256}", "codex-mcp-client", "1")
    assert abs(small.view(1)[0]["users"] - 300) <= 3


def test_restart_same_day_does_not_count_twice(tmp_path):
    clock = Clock()
    path = tmp_path / "daily_users.json"
    first = DailyUsers(clock)
    first.open(path)
    first.record("203.0.113.1", "claude-code", "2")
    path.write_text(first.snapshot()[1], encoding="utf-8")
    again = DailyUsers(clock)
    again.open(path)
    again.record("203.0.113.1", "claude-code", "2")
    again.record("203.0.113.9", "claude-code", "2")
    [day] = again.view(30)
    assert day["users"] == 2
    assert day["apps"] == {"claude-code": 2}


def test_new_day_drops_salt_and_keeps_counts(tmp_path):
    clock = Clock("2026-12-04 15:00")
    path = tmp_path / "daily_users.json"
    users = DailyUsers(clock)
    users.open(path)
    users.record("203.0.113.1", "claude-code", "2")
    first = json.loads(users.snapshot()[1])
    clock.set("2026-12-05 06:00")  # Dec 5, 1 AM EST
    saved = json.loads(users.snapshot()[1])  # an idle rollover still writes
    assert saved["current"]["date"] == "2026-12-05"
    assert saved["current"]["salt"] != first["current"]["salt"]
    assert saved["current"]["sketches"] == {}
    assert saved["days"]["2026-12-04"]["users"] == 1
    users.record("203.0.113.1", "claude-code", "2")
    newest, older = users.view(30)
    assert (newest["date"], newest["users"], newest["complete"]) == ("2026-12-05", 1, False)
    # the first day counted without saved state began partway through
    assert (older["date"], older["complete"]) == ("2026-12-04", False)


def test_day_after_saved_state_is_complete(tmp_path):
    clock = Clock("2026-12-04 15:00")
    path = tmp_path / "daily_users.json"
    users = DailyUsers(clock)
    users.open(path)
    users.record("203.0.113.1", "claude-code", "2")
    path.write_text(users.snapshot()[1], encoding="utf-8")
    clock.set("2026-12-06 15:00")
    later = DailyUsers(clock)
    later.open(path)  # yesterday's sketches aren't restored on a later day
    later.record("203.0.113.1", "claude-code", "2")
    clock.set("2026-12-07 15:00")
    assert [(d["date"], d["complete"]) for d in later.view(30)] == [("2026-12-06", True), ("2026-12-04", False)]


def test_unreadable_file_starts_over(tmp_path):
    path = tmp_path / "daily_users.json"
    path.write_text("{not json", encoding="utf-8")
    users = DailyUsers(Clock())
    users.open(path)
    users.record("203.0.113.1", "claude-code", "2")
    assert users.view(30)[0]["users"] == 1
    path.write_text(json.dumps({"days": {}, "current": {"date": "2026-12-04", "salt": "zz", "sketches": {}}}),
                    encoding="utf-8")
    again = DailyUsers(Clock())
    again.open(path)
    again.record("203.0.113.1", "claude-code", "2")
    assert again.view(30)[0]["users"] == 1


def test_stats_summary_serves_counts_only(tmp_path):
    usage = stats.UsageStats(clock=Clock())
    usage.open(tmp_path / "usage_stats.json")
    usage.users.record("203.0.113.1", "claude-code", "2.1.0")
    usage.save()
    saved = json.loads((tmp_path / stats.DAILY_USERS_FILE).read_text(encoding="utf-8"))
    assert saved["current"]["salt"]
    reply = json.dumps(usage.summary(30))
    assert "daily_users" in reply
    for secret in (saved["current"]["salt"], "203.0.113.1", "2.1.0", "\"sketches\""):
        assert secret not in reply
    assert (tmp_path / stats.DAILY_USERS_FILE).stat().st_mode & 0o777 == 0o600 or __import__("os").name == "nt"


def test_apps_by_address_keeps_version():
    apps = AppsByAddress(clock=lambda: 0.0)
    apps.remember("2001:db8::1", "claude-code", "2.1.0")
    assert apps.client_for("2001:db8::2") == ("claude-code", "2.1.0")  # same /64
    assert apps.app_for("2001:db8::2") == "claude-code"
    apps.remember("203.0.113.5", "Cursor")
    assert apps.client_for("203.0.113.5") == ("Cursor", None)


def test_corrupt_sketch_marks_today_partial(tmp_path):
    clock = Clock()
    path = tmp_path / "daily_users.json"
    users = DailyUsers(clock)
    users.open(path)
    users.record("203.0.113.1", "claude-code", "2")
    saved = json.loads(users.snapshot()[1])
    saved["current"]["sketches"]["users"] = "bm90IHpsaWI="  # base64, not zlib
    path.write_text(json.dumps(saved), encoding="utf-8")
    again = DailyUsers(clock)
    again.open(path)
    again.record("203.0.113.2", "claude-code", "2")
    [day] = again.view(30)
    assert day["users"] == 1 and day["complete"] is False

