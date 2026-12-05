"""Shared test setup."""

import os
import sqlite3
from contextlib import closing

import pytest

import pcbparts_mcp.server as server
from pcbparts_mcp import call_log, cse, stats
from pcbparts_mcp.catalog_files import read_catalog, write_catalog
from pcbparts_mcp.db import DEFAULT_DB_PATH

# Recorded parts sell out of the daily catalog. A test must fail only when the code is wrong, so a
# test that needs a recorded part calls require_stocked (or first_stocked, with backup parts) and
# skips when the part has gone; the run's summary lists those parts so the test can get a new one.
MIN_STOCK = 10  # jlc_search's default min_stock
_gone_parts: dict[str, set[str]] = {}


def _stocked(codes=(), mpns=(), min_stock=MIN_STOCK) -> set[str]:
    """The given LCSC codes and MPNs that the local catalog lists with stock >= min_stock."""
    if not DEFAULT_DB_PATH.exists():
        return set()
    with closing(sqlite3.connect(f"file:{DEFAULT_DB_PATH.resolve().as_posix()}?mode=ro", uri=True)) as conn:
        found = set()
        if codes:
            found |= {row[0] for row in conn.execute(
                f"SELECT lcsc FROM components WHERE stock >= ? AND lcsc IN ({','.join('?' * len(codes))})",
                (min_stock, *codes))}
        if mpns:
            found |= {row[0] for row in conn.execute(
                f"SELECT mpn FROM components WHERE stock >= ? AND mpn IN ({','.join('?' * len(mpns))})",
                (min_stock, *mpns))}
        return found


def _skip_for(parts) -> None:
    test = os.environ.get("PYTEST_CURRENT_TEST", "?").split(" ")[0]
    for part in parts:
        _gone_parts.setdefault(part, set()).add(test)
    pytest.skip(f"recorded part {', '.join(parts)} no longer stocked: pick a new one")


def require_stocked(*codes: str, mpns=(), min_stock=MIN_STOCK) -> None:
    """Skip the calling test unless every given LCSC code (and MPN) is in the local catalog with at
    least min_stock (raise it for a test that searches with a higher min_stock or asserts on stock)."""
    stocked = _stocked(codes, mpns, min_stock)
    missing = [part for part in (*codes, *mpns) if part not in stocked]
    if missing:
        _skip_for(missing)


def first_stocked(*codes: str, min_stock=MIN_STOCK) -> str:
    """The first of codes (a recorded part, then backups of the same kind) still stocked; skip if none is."""
    stocked = _stocked(codes, min_stock=min_stock)
    for code in codes:
        if code in stocked:
            return code
    _skip_for(codes)


def pytest_terminal_summary(terminalreporter):
    if _gone_parts:
        terminalreporter.section("recorded parts no longer stocked", yellow=True)
        for part, tests in sorted(_gone_parts.items()):
            terminalreporter.write_line(f"{part}: {len(tests)} test(s) skipped: {', '.join(sorted(tests))}")


@pytest.fixture(autouse=True)
def _offline_wafer_transport(request, monkeypatch):
    """Unit tests cannot create a live transport, including on session retirement."""
    if request.node.get_closest_marker("integration") is not None:
        return
    import wreq
    import wreq.blocking
    from test_easyeda_critical_ch import _Transport

    class OfflineTransport(_Transport):
        def __init__(self, **kwargs):
            super().__init__(None)

        def request(self, *args, **kwargs):
            pytest.fail("Unit tests must supply an offline wafer response")

    monkeypatch.setattr(wreq, "Client", OfflineTransport)
    monkeypatch.setattr(wreq.blocking, "Client", OfflineTransport)


@pytest.fixture(scope="session")
def easyeda_integration_pacer(request):
    """All integration clients share one IP budget and a permanent stop on the first 403."""
    if hasattr(request.config, "workerinput"):
        pytest.fail("EasyEDA integration tests must run in one process (no pytest-xdist)")
    from easyeda_integration import EasyEDAIntegrationPacer
    return EasyEDAIntegrationPacer()


@pytest.fixture(autouse=True)
def _pace_easyeda_integration(request, monkeypatch):
    if request.node.get_closest_marker("integration") is not None:
        request.getfixturevalue("easyeda_integration_pacer").install(monkeypatch)


def write_catalog_category(data_dir, slug, parts):
    """Add or replace a category in a temporary catalog using the production writer."""
    catalog_dir = data_dir / "catalog"
    categories = {}
    if (catalog_dir / "stock.tsv").exists():
        for category, part in read_catalog(catalog_dir):
            categories.setdefault(category, []).append(part)
    categories[slug] = [{"c": 1, "s": None, "$": None, **part} for part in parts]
    prices = {part["l"]: part.get("$") for rows in categories.values() for part in rows}
    write_catalog(catalog_dir, categories, prices)


@pytest.fixture
def stored_lifecycle(monkeypatch):
    """A store with a fixed clock; catalog enrichment must never ask either distributor."""
    from types import SimpleNamespace
    from pcbparts_mcp.distributor_store import DistributorStore

    attempted = []

    async def refuse(*args, **kwargs):
        attempted.append((args, kwargs))
        raise AssertionError("catalog lifecycle made a distributor request")

    store = DistributorStore(clock=lambda: 1_800_000_000)
    monkeypatch.setattr(server, "_distributor_store", store)
    monkeypatch.setattr(server, "_mouser_client", SimpleNamespace(lookup=refuse))
    monkeypatch.setattr(server, "_digikey_client", SimpleNamespace(lookup=refuse))
    yield store
    store.close()
    assert attempted == []


@pytest.fixture(autouse=True)
def _no_real_footprint_store(monkeypatch):
    """Tests that start the real server (its lifespan) must not open the stores that
    EASYEDA_STORE_PATH, CSE_STORE_PATH and DISTRIBUTOR_STORE_PATH name, or the files DISTRIBUTOR_QUOTA_PATH and USAGE_STATS_PATH name: in
    the Docker image those are the live files on the volume. Nor may they build Mouser/DigiKey clients
    from credentials in the shell. Each test also counts usage afresh, with no app remembered for
    any address."""
    monkeypatch.setattr(server, "EASYEDA_STORE_PATH", "")
    monkeypatch.setattr(server, "CSE_STORE_PATH", "")
    monkeypatch.setattr(server, "DISTRIBUTOR_QUOTA_PATH", "")
    monkeypatch.setattr(server, "DISTRIBUTOR_STORE_PATH", "")
    monkeypatch.setattr(server, "USAGE_STATS_PATH", "")
    monkeypatch.setattr(server, "STATS_TOKEN", "")
    monkeypatch.setattr(server, "CALL_LOG_DIR", "")
    monkeypatch.setattr(call_log, "recorder", call_log.CallLog())
    monkeypatch.setattr(server, "_observation_errors", set())
    for name in ("MOUSER_API_KEY", "DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET", "DIGIKEY_CLIENT_ID_2", "DIGIKEY_CLIENT_SECRET_2"):
        monkeypatch.setattr(server, name, "")
    monkeypatch.setattr(server, "MOUSER_EXTRA_API_KEYS", [])
    monkeypatch.setattr(server, "MOUSER_KEY_WARNINGS", [])
    monkeypatch.setattr(server, "CSE_LOGIN_WARNINGS", [])
    monkeypatch.setattr(cse, "CSE_EXTRA_LOGINS", [])
    monkeypatch.setattr(stats, "usage", stats.UsageStats())
    monkeypatch.setattr(server, "_apps_by_address", server.AppsByAddress())


@pytest.fixture
def stats_headers(monkeypatch):
    """Opt in to the private stats handler without depending on a secret in the shell."""
    monkeypatch.setattr(server, "STATS_TOKEN", "test-stats-token")
    return {"Authorization": "Bearer test-stats-token"}
