"""Tests for check_scrape_status.check_status (sensor scrape gating)."""

import json
import sys
from pathlib import Path

import pytest

# Import from scraper script
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from check_scrape_status import check_status
from scrapers import SCRAPERS

RUN_AT = "2026-07-01T06:00:00+00:00"
FRESH = "2026-07-01T06:05:00+00:00"  # written during the run
STALE = "2026-03-01T17:30:01+00:00"  # left over from a previous run


def _write_source(sensors_dir: Path, key: str, *, scraped_at: str = FRESH,
                  sensor_count: int = 42, errors: int = 0) -> None:
    """Write a minimal per-source JSON matching write_source_json's shape."""
    sensors_dir.mkdir(parents=True, exist_ok=True)
    (sensors_dir / f"{key}.json").write_text(json.dumps({
        "source": key,
        "source_url": "https://example.com",
        "scraped_at": scraped_at,
        "stats": {"sensor_count": sensor_count, "errors": errors},
        "sensors": [],
    }))


def _status(keys: list[str], run_at: str = RUN_AT, **overrides) -> dict:
    """Build a status dict with all keys ok, applying per-key overrides."""
    sources = {key: {"ok": True, "error": None} for key in keys}
    sources.update(overrides)
    return {"run_at": run_at, "sources": sources}


class TestCheckStatus:
    def test_all_ok_no_failures(self, tmp_path):
        keys = ["src_a", "src_b"]
        for key in keys:
            _write_source(tmp_path, key)
        failures = check_status(_status(keys), tmp_path, keys=keys)
        assert failures == []

    def test_missing_status_entry_reported(self, tmp_path):
        _write_source(tmp_path, "src_a")
        _write_source(tmp_path, "src_b")
        # src_b never ran, so it has no status entry
        status = _status(["src_a"])
        failures = check_status(status, tmp_path, keys=["src_a", "src_b"])
        assert len(failures) == 1
        assert "src_b" in failures[0]
        assert "no status entry" in failures[0]

    def test_ok_false_reported_with_error(self, tmp_path):
        keys = ["src_a", "src_b"]
        for key in keys:
            _write_source(tmp_path, key)
        status = _status(keys, src_b={"ok": False, "error": "gh api exploded"})
        failures = check_status(status, tmp_path, keys=keys)
        assert len(failures) == 1
        assert "src_b" in failures[0]
        assert "gh api exploded" in failures[0]

    def test_refused_source_keeps_its_last_data_however_old(self, tmp_path):
        status = _status(["src_a", "src_b"], src_b={"ok": False, "error": "HTTP 503", "refused": True})
        _write_source(tmp_path, "src_a")
        failure, = check_status(status, tmp_path, keys=["src_a", "src_b"])
        assert "src_b" in failure

        (tmp_path / "src_b.json").write_text(json.dumps({
            "scraped_at": "2025-01-01T06:05:00+00:00", "stats": {"sensor_count": 0, "errors": 82},
            "sensors": [{"id": "bme280"}],
        }), encoding="utf-8")
        warnings = []
        assert check_status(status, tmp_path, keys=["src_a", "src_b"], warnings=warnings) == []
        assert len(warnings) == 1 and "src_b" in warnings[0]

    def test_missing_json_file_reported(self, tmp_path):
        keys = ["src_a", "src_b"]
        _write_source(tmp_path, "src_a")
        # src_b.json was never written despite ok status
        failures = check_status(_status(keys), tmp_path, keys=keys)
        assert len(failures) == 1
        assert "src_b" in failures[0]
        assert "missing" in failures[0]

    def test_stale_scraped_at_reported(self, tmp_path):
        keys = ["src_a", "src_b"]
        _write_source(tmp_path, "src_a")
        _write_source(tmp_path, "src_b", scraped_at=STALE)
        failures = check_status(_status(keys), tmp_path, keys=keys)
        assert len(failures) == 1
        assert "src_b" in failures[0]
        assert "stale" in failures[0]

    def test_zero_sensor_count_reported(self, tmp_path):
        keys = ["src_a", "src_b"]
        _write_source(tmp_path, "src_a")
        _write_source(tmp_path, "src_b", sensor_count=0)
        failures = check_status(_status(keys), tmp_path, keys=keys)
        assert len(failures) == 1
        assert "src_b" in failures[0]
        assert "sensor_count is 0" in failures[0]

    def test_too_many_errors_reported(self, tmp_path):
        keys = ["src_a", "src_b"]
        _write_source(tmp_path, "src_a")
        _write_source(tmp_path, "src_b", errors=6)
        failures = check_status(_status(keys), tmp_path, keys=keys)
        assert len(failures) == 1
        assert "src_b" in failures[0]
        assert "6" in failures[0]

    def test_errors_at_threshold_pass(self, tmp_path):
        """errors == 5 is the boundary — allowed, only >5 fails."""
        keys = ["src_a"]
        _write_source(tmp_path, "src_a", errors=5)
        failures = check_status(_status(keys), tmp_path, keys=keys)
        assert failures == []

    def test_unreadable_json_reported(self, tmp_path):
        keys = ["src_a"]
        tmp_path.mkdir(exist_ok=True)
        (tmp_path / "src_a.json").write_text("{not json")
        failures = check_status(_status(keys), tmp_path, keys=keys)
        assert len(failures) == 1
        assert "src_a" in failures[0]

    def test_invalid_run_at_reported(self, tmp_path):
        keys = ["src_a"]
        _write_source(tmp_path, "src_a")
        failures = check_status(_status(keys, run_at="not-a-date"), tmp_path, keys=keys)
        assert any("run_at" in f for f in failures)

    def test_multiple_failures_all_reported(self, tmp_path):
        """One failure per bad source — a single bad source must not mask others."""
        keys = ["src_a", "src_b", "src_c"]
        _write_source(tmp_path, "src_a", scraped_at=STALE)
        _write_source(tmp_path, "src_c", sensor_count=0)
        status = _status(keys, src_b={"ok": False, "error": "boom"})
        failures = check_status(status, tmp_path, keys=keys)
        assert len(failures) == 3
        assert {f.split(":")[0] for f in failures} == set(keys)

    def test_default_keys_use_scraper_registry(self, tmp_path):
        """Without explicit keys, every registered scraper is checked."""
        failures = check_status({"run_at": RUN_AT, "sources": {}}, tmp_path)
        assert len(failures) == len(SCRAPERS)


def test_catalog_build_gate_warns_and_status_check_rejects_missing_curated_id(tmp_path, monkeypatch, capsys):
    import build_sensor_db as builder
    import check_scrape_status as checker

    monkeypatch.setattr(builder, 'MIN_SENSOR_COUNT', 0)
    sensors = tmp_path / 'sensors'
    for key in SCRAPERS:
        _write_source(sensors, key)
    (sensors / '_scrape_status.json').write_text(json.dumps(_status(list(SCRAPERS))))
    (sensors / 'arduino.json').write_text(json.dumps({
        'scraped_at': FRESH, 'stats': {'sensor_count': 1, 'errors': 0},
        'sensors': [{'id': 'ads1293', 'name': 'ADS1293', 'measures': ['voltage']}],
    }))
    (sensors / 'curated.json').write_text(json.dumps({'ads1293': {'voltage': {
        'value': '2.7-5.5', 'evidence': {'url': 'https://example.com/datasheet'},
        'review_date': '2026-11-10',
    }}}))
    database = tmp_path / 'sensor.db'
    database.write_bytes(b'existing catalog must survive validation')
    monkeypatch.setattr(sys, 'argv', ['check_scrape_status.py', '--sensors-dir', str(sensors), '--build-only'])
    assert checker.main() == 0
    assert database.read_bytes() == b'existing catalog must survive validation'
    # A fresh, successful scrape can still lose a curated device. The pre-commit gate lets the
    # month's data land and warns (failing it discarded every source's data); the status check
    # after the commit fails, so the deploy waits for curated.json.
    _write_source(sensors, 'arduino')
    assert checker.check_status(_status(list(SCRAPERS)), sensors) == []
    capsys.readouterr()
    assert checker.main() == 0
    assert "WARN: curated sensor IDs with no catalog record: ads1293" in capsys.readouterr().out
    assert database.read_bytes() == b'existing catalog must survive validation'
    monkeypatch.setattr(sys, 'argv', ['check_scrape_status.py', '--sensors-dir', str(sensors)])
    assert checker.main() == 1
    assert "curated sensor IDs with no catalog record: ads1293" in capsys.readouterr().out


def test_workflow_build_gate_precedes_commit_and_retains_freshness_gate():
    workflow = (Path(__file__).parent.parent / '.github/workflows/scrape-sensors.yml').read_text(encoding="utf-8")
    build_gate = 'python scripts/check_scrape_status.py --build-only --hold-drops $ALLOW_DROP'
    assert workflow.index('python scripts/scrape_sensors.py') < workflow.index(build_gate)
    assert workflow.index(build_gate) < workflow.index('git add data/sensors/')
    assert workflow.index('git push') < workflow.index('python scripts/check_scrape_status.py $ALLOW_DROP\n') < workflow.index('gh workflow run docker-build.yml')


def test_build_check_validates_the_given_directory_whatever_its_name(tmp_path):
    """A custom --sensors-dir built its parent's "sensors" sibling instead."""
    import shutil
    from pathlib import Path
    from check_scrape_status import check_catalog_build
    root = Path(__file__).parent.parent / "data" / "sensors"
    custom = tmp_path / "cache-copy"
    shutil.copytree(root, custom)
    assert check_catalog_build(custom) == []
    curated = custom / "curated.json"
    import json
    data = json.loads(curated.read_text(encoding="utf-8"))
    data["nosuchsensor"] = {"voltage": {"value": "3.3", "evidence": {"url": "https://example.com"},
                                         "review_date": "2026-11-10"}}
    curated.write_text(json.dumps(data), encoding="utf-8")
    assert "nosuchsensor" in check_catalog_build(custom)[0]
    assert check_catalog_build(custom, allow_stale=True) == []


def _fake_scraper(key: str):
    def scrape(output_dir: Path) -> None:
        _write_source(output_dir, key, scraped_at="2026-07-02T09:00:00+00:00")
    return scrape


def test_one_source_scraped_again_keeps_the_others_status(tmp_path, monkeypatch):
    """0.10.17: `--source winsen` wrote a status file naming only Winsen, which the deploy gate failed."""
    import scrape_sensors
    keys = list(SCRAPERS)
    for key in keys:
        _write_source(tmp_path, key)
    (tmp_path / "_scrape_status.json").write_text(json.dumps(_status(keys)), encoding="utf-8")
    monkeypatch.setattr(scrape_sensors, "SCRAPERS", {key: (key, _fake_scraper(key)) for key in keys})
    monkeypatch.setattr(sys, "argv", ["scrape_sensors.py", "--output", str(tmp_path), "--source", keys[0], "-q"])
    scrape_sensors.main()
    status = json.loads((tmp_path / "_scrape_status.json").read_text(encoding="utf-8"))
    assert status["run_at"] == RUN_AT and set(status["sources"]) == set(keys)
    assert check_status(status, tmp_path) == []


def test_a_full_run_writes_a_new_status(tmp_path, monkeypatch):
    import scrape_sensors
    keys = list(SCRAPERS)[:2]
    (tmp_path / "_scrape_status.json").write_text(json.dumps(_status(["gone"])), encoding="utf-8")
    monkeypatch.setattr(scrape_sensors, "SCRAPERS", {key: (key, _fake_scraper(key)) for key in keys})
    monkeypatch.setattr(sys, "argv", ["scrape_sensors.py", "--output", str(tmp_path), "-q"])
    scrape_sensors.main()
    status = json.loads((tmp_path / "_scrape_status.json").read_text(encoding="utf-8"))
    assert status["run_at"] != RUN_AT and set(status["sources"]) == set(keys)


def _stats_file(sensors_dir: Path, key: str, **stats) -> Path:
    sensors_dir.mkdir(parents=True, exist_ok=True)
    path = sensors_dir / f"{key}.json"
    path.write_text(json.dumps({"scraped_at": FRESH, "stats": stats, "sensors": []}), encoding="utf-8")
    return path


def test_a_silent_drop_keeps_the_committed_file(tmp_path, capsys):
    """The workflow commits before its deploy gate, and the daily catalog deploy ships main: a
    source that silently lost sensors (ESPHome 222 -> 159, 2026-12-02) gets its committed file back
    before the commit. Page errors count as found."""
    from check_scrape_status import hold_dropped_sources
    _stats_file(tmp_path, "dropped", sensor_count=159, previous_sensor_count=222)
    _stats_file(tmp_path, "errors", sensor_count=17, errors=4, previous_sensor_count=21)
    _stats_file(tmp_path, "steady", sensor_count=40, previous_sensor_count=40)
    _stats_file(tmp_path, "first", sensor_count=40)
    restored = []
    assert hold_dropped_sources(tmp_path, keys=["dropped", "errors", "steady", "first", "missing"],
                                restore=lambda path: restored.append(path.name) or True) == []
    assert restored == ["dropped.json"]
    assert "HOLD: dropped: found 159 sensors, 28% fewer than the last scrape's 222" in capsys.readouterr().out


def test_a_drop_with_nothing_committed_fails_the_commit_gate(tmp_path):
    from check_scrape_status import hold_dropped_sources
    _stats_file(tmp_path, "dropped", sensor_count=10, previous_sensor_count=40)
    failures = hold_dropped_sources(tmp_path, keys=["dropped"], restore=lambda path: False)
    assert failures == ["dropped: found 10 sensors, 75% fewer than the last scrape's 40 (max 15%): check the "
                        "scraper; the committed dropped.json couldn't be restored"]


def test_nothing_found_is_held_too(tmp_path):
    from check_scrape_status import hold_dropped_sources
    _stats_file(tmp_path, "empty", sensor_count=0, previous_sensor_count=40)
    restored = []
    assert hold_dropped_sources(tmp_path, keys=["empty"], restore=lambda path: restored.append(path.name) or True) == []
    assert restored == ["empty.json"]


def test_a_run_by_hand_reports_a_drop_and_puts_nothing_back(tmp_path):
    """Without --hold-drops (a developer checking a local scrape) nothing is restored: the drop fails
    the check, and --allow-drop accepts one that is real."""
    import check_scrape_status as checker
    _stats_file(tmp_path, "dropped", sensor_count=10, previous_sensor_count=40)
    failures = checker.hold_dropped_sources(tmp_path, keys=["dropped"], restore=None)
    assert failures == ["dropped: found 10 sensors, 75% fewer than the last scrape's 40 (max 15%): check the "
                        "scraper (--allow-drop accepts a drop you have checked)"]
    status = {"run_at": RUN_AT, "sources": {"dropped": {"ok": True, "error": None}}}
    assert checker.check_status(status, tmp_path, keys=["dropped"], allow_drop=True) == []


@pytest.mark.parametrize("source", ["atlas_scientific", "hilink", "winsen"])
@pytest.mark.parametrize("status", [None, 403, 503], ids=["challenge", "403", "503"])
def test_a_refused_site_is_reported_as_refused_not_as_an_empty_source(tmp_path, monkeypatch, source, status):
    import importlib
    import wafer
    import scrape_sensors

    class Blocked:
        def get(self, url, **kwargs):
            if status is None:
                raise wafer.ChallengeDetected("cloudflare", url, 403)
            return wafer.WaferResponse(status_code=status, content=b"", headers={}, url=url)

    module = importlib.import_module(f"scrapers.{source}")
    monkeypatch.setattr(module, "make_session", lambda *a, **k: Blocked())
    monkeypatch.setattr(scrape_sensors, "SCRAPERS", {source: scrape_sensors.SCRAPERS[source]})
    monkeypatch.setattr(sys, "argv", ["scrape_sensors.py", "--output", str(tmp_path)])
    scrape_sensors.main()
    entry = json.loads((tmp_path / "_scrape_status.json").read_text(encoding="utf-8"))["sources"][source]
    assert (entry["ok"], entry.get("refused")) == (False, True)
    assert not (tmp_path / f"{source}.json").exists()


def test_refused_github_downloads_keep_what_they_gave(tmp_path, monkeypatch):
    """DFRobot's library.properties files and ESPHome's docs listing: refused, they cost
    descriptions and documentation links without a warning."""
    from types import SimpleNamespace
    from scrapers import dfrobot, esphome

    answer = {"returncode": 1, "stdout": "", "stderr": "gh: API rate limit exceeded (HTTP 403)"}
    monkeypatch.setattr(dfrobot, "_run_gh_api", lambda _: [{"name": f"DFRobot_XYZ{n}"} for n in range(101, 109)])
    monkeypatch.setattr(dfrobot.subprocess, "run", lambda args, **kwargs: SimpleNamespace(
        **answer if "XYZ101" in args[2] else {"returncode": 1, "stdout": "", "stderr": "gh: Not Found (HTTP 404)"}))
    record = {"id": "xyz101", "name": "XYZ101", "measures": ["light"], "platforms": ["arduino"],
              "description": "Light sensor", "urls": ["https://github.com/DFRobot/DFRobot_XYZ101"]}
    docs = "https://esphome.io/components/sensor/xyz101"
    for source, kept in (("dfrobot", record), ("esphome", {**record, "urls": [docs]})):
        (tmp_path / f"{source}.json").write_text(json.dumps({"scraped_at": STALE, "stats": {"sensor_count": 1},
                                                             "sensors": [kept]}), encoding="utf-8")
    dfrobot.scrape_dfrobot(tmp_path)
    data = json.loads((tmp_path / "dfrobot.json").read_text(encoding="utf-8"))
    assert len(data["sensors"]) == 8 and data["sensors"][0] == record

    monkeypatch.setattr(esphome, "_esphome_docs_pages", lambda branch, tmpdir: set())
    monkeypatch.setattr(esphome.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0))
    monkeypatch.setattr(esphome, "scan_esphome_components", lambda path: ({"xyz101": {
        "comp_name": "xyz101", "component_dirs": ["xyz101"], "measures": {"light"}, "protocols": set(),
        "i2c_addresses": set()}}, 0, 1))
    esphome.scrape_esphome(tmp_path)
    assert json.loads((tmp_path / "esphome.json").read_text(encoding="utf-8"))["sensors"][0]["urls"] == [docs]

    warnings: list[str] = []
    status = {"run_at": STALE, "sources": {key: {"ok": True} for key in ("dfrobot", "esphome")}}
    assert check_status(status, tmp_path, keys=["dfrobot", "esphome"], warnings=warnings) == []
    assert len(warnings) == 2


def test_a_repository_that_is_gone_is_not_a_refusal(monkeypatch):
    """A renamed repository would otherwise keep its old data for good with only a warning."""
    import subprocess
    from types import SimpleNamespace
    from scrapers import dfrobot
    from scrapers.common import is_refusal

    for stderr, refused in (("gh: Not Found (HTTP 404)", False), ("gh: API rate limit exceeded (HTTP 403)", True)):
        monkeypatch.setattr(dfrobot.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr=stderr))
        with pytest.raises(Exception) as caught:
            dfrobot._run_gh_api("orgs/DFRobot/repos")
        assert is_refusal(caught.value) is refused
    for stderr, refused in ((b"fatal: repository 'https://github.com/a/b' not found", False),
                            (b"fatal: unable to access: Could not resolve host: github.com", True)):
        assert is_refusal(subprocess.CalledProcessError(128, "git", stderr=stderr)) is refused
