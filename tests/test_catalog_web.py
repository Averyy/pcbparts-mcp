import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
from conftest import first_stocked

from pcbparts_mcp import catalog_web, server, stats
from pcbparts_mcp.catalog_web import USAGE_PATH, history_days, public_usage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_catalog_history
from build_catalog_history import write_index

PATH = "/mcp/catalog/search"
HISTORY = "/mcp/catalog/history"


async def test_catalog_search_matches_strict_tool_and_revalidates_under_rate_limit():
    params = {
        "q": "resistor 1%",
        "stock": 100,
        "offset": 12,
        "library": "extended",
        "sort": "price",
        "package": "0603",
        "manufacturer": "YAGEO",
    }
    expected = await server.jlc_search(
        query=params["q"],
        strict=True,
        min_stock=100,
        offset=12,
        limit=12,
        library_type="extended",
        sort_by="price",
        prefer_no_fee=False,
        package="0603",
        manufacturer="YAGEO",
    )
    transport = httpx.ASGITransport(app=server.create_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://localhost"
    ) as client:
        response = await client.get(PATH, params=params)
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == expected["total"]
        assert data["results"] == expected["results"] and len(data["results"]) == 12
        assert data["data_as_of"] == expected["data_as_of"]
        tag = {"If-None-Match": response.headers["etag"]}
        repeat = await client.get(PATH, params=params, headers=tag)
        assert repeat.status_code == 304 and not repeat.content
        assert int(repeat.headers["x-ratelimit-remaining"]) < int(
            response.headers["x-ratelimit-remaining"]
        )
        changed = await client.get(PATH, params={**params, "offset": 0}, headers=tag)
        assert (
            changed.status_code == 200 and changed.json()["results"] != data["results"]
        )


async def test_catalog_search_rejects_invalid_filters_instead_of_broadening():
    transport = httpx.ASGITransport(app=server.create_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://localhost"
    ) as client:
        for invalid in (
            {"q": " "},
            {"q": "a" * 501},
            {"offset": 10001},
            {"stock": "many"},
            {"stock": "1"},
            {"sort": "random"},
            {"library": "bogus"},
            {"strict": "false"},
        ):
            response = await client.get(PATH, params={"q": "RP2040", **invalid})
            assert response.status_code == 400
            assert response.json()["error"]
        conflict = await client.get(PATH, params={"q": "10k 0603", "package": "0402"})
        assert conflict.json()["error"] and not conflict.json()["results"]


async def test_history_ends_at_the_search_snapshot_and_revalidates():
    code = first_stocked("C92489", "C14663", "C2040")
    transport = httpx.ASGITransport(app=server.create_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://localhost"
    ) as client:
        search = (await client.get(PATH, params={"q": code})).json()
        part = next(row for row in search["results"] if row["lcsc"] == code)
        response = await client.get(HISTORY, params={"lcsc": code.lower()})
        assert response.status_code == 200
        data = response.json()
        assert data["lcsc"] == code and data["mpn"] == part["model"]
        last = date.fromisoformat(search["data_as_of"][:10])
        assert [day["date"] for day in data["days"]] == [
            (last - timedelta(days=i)).isoformat() for i in range(30, -1, -1)
        ]
        assert data["days"][-1] == {
            "date": last.isoformat(),
            "stock": part["stock"],
            "price": part["price"],
            "prices_as_of": search["prices_as_of"][:10]
            if part["price"] is not None
            else None,
        }
        repeated = await client.get(
            HISTORY,
            params={"lcsc": code},
            headers={"If-None-Match": response.headers["etag"]},
        )
        assert repeated.status_code == 304 and not repeated.content
        assert int(repeated.headers["x-ratelimit-remaining"]) < int(
            response.headers["x-ratelimit-remaining"]
        )


async def test_history_requires_one_catalog_code():
    transport = httpx.ASGITransport(app=server.create_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://localhost"
    ) as client:
        for query in (
            "",
            "lcsc=BME280",
            "lcsc=C1234567890123456",
            "lcsc=C92489&lcsc=C2040",
            "lcsc=C92489&days=180",
        ):
            assert (await client.get(f"{HISTORY}?{query}")).status_code == 400


def test_bme280_price_dates_follow_first_listing_and_return_after_a_gap(tmp_path):
    weekly = "2026-11-12"
    calendar = [
        (slot, f"2026-11-{day}", weekly)
        for slot, day in enumerate([12, 13, 14, 15, 16, 18])
    ]
    series = {
        b"C92489": [
            b"",
            b"244\t9.0684",
            b"187\t9.0684",
            b"146\t9.0684",
            b"",
            b"13\t9.0783",
        ]
    }
    path = tmp_path / "catalog_history.db"
    write_index(path, tmp_path / "untracked.json", calendar, series)
    days = history_days("C92489", "2026-11-18", 13, 9.0783, weekly, path)
    assert [day["prices_as_of"] for day in days[-7:]] == [
        None,
        "2026-11-13",
        "2026-11-13",
        "2026-11-13",
        None,
        None,
        "2026-11-18",
    ]


def test_sold_out_days_show_zero_stock(tmp_path, monkeypatch):
    snapshots = [
        ("2026-11-14", {"C2040": 510}, ["C92489"]),
        ("2026-11-15", {"C2040": 500, "C92489": 146}, []),
        ("2026-11-16", {"C2040": 490}, []),
        ("2026-11-18", {"C2040": 480, "C92489": 13}, []),
        ("2026-11-19", {"C2040": 470}, ["C92489"]),
    ]
    blobs, sources = {}, []
    for number, (day, stock, sold_out) in enumerate(snapshots):
        revision = f"r{number}"
        blobs[f"{revision}:data/catalog/stock.tsv"] = "".join(f"{c}\t{s}\n" for c, s in stock.items()).encode()
        blobs[f"{revision}:data/catalog/prices.tsv"] = "".join(f"{c}\t9.0684\n" for c in stock).encode()
        if sold_out:
            rows = "".join(json.dumps([code, day, 0, 9.0684]) + "\n" for code in sold_out)
            blobs[f"{revision}:data/catalog/sold_out/2026-11.jsonl"] = rows.encode()
        manifest = {"total_parts": len(stock), "prices_updated_at": "2026-11-12T00:00:00+00:00"}
        sources.append((datetime.fromisoformat(f"{day}T12:00:00+00:00"), revision, manifest))

    def git(*args):
        if args[0] == "ls-tree":
            prefix = f"{args[2]}:data/catalog/sold_out/"
            return "".join(key.partition(":")[2] + "\n" for key in blobs if key.startswith(prefix)).encode()
        return blobs[args[2]]

    monkeypatch.setattr(build_catalog_history, "git", git)
    monkeypatch.setattr(build_catalog_history, "snapshots", lambda: sources)
    path = tmp_path / "catalog_history.db"
    build_catalog_history.build_catalog_history(path, tmp_path / "untracked.json")
    days = history_days("C92489", "2026-11-19", None, None, None, path)
    assert [(day["stock"], day["price"]) for day in days[-6:]] == [
        (0, None),
        (146, 9.0684),
        (0, None),
        (None, None),
        (13, 9.0684),
        (0, None),
    ]


async def test_website_requests_are_counted_by_page_and_outcome():
    code = first_stocked("C92489", "C14663", "C2040")
    site = "http://localhost"
    transport = httpx.ASGITransport(app=server.create_app())
    async with httpx.AsyncClient(transport=transport, base_url=site) as client:
        await client.get(PATH, params={"q": "LM358"}, headers={"Referer": site + "/"})
        await client.get(PATH, params={"q": "LM358"}, headers={"Referer": site + "/"})
        await client.get(PATH, params={"q": "RP2040"}, headers={"Referer": site + "/", "X-Search-Source": "typed"})
        first = await client.get(PATH, params={"q": "RP2040"}, headers={"Referer": site + "/parts/?q=RP2040"})
        await client.get(PATH, params={"q": "RP2040"},
                         headers={"Referer": site + "/parts/", "If-None-Match": first.headers["etag"]})
        await client.get(PATH, params={"q": "zqxv no such part"}, headers={"Referer": site + "/parts/mouser-digikey-mcp/"})
        await client.get(PATH, params={"q": "LM358"})
        await client.get(PATH, params={"q": " "})
        found = await client.get(HISTORY, params={"lcsc": code})
        await client.get(HISTORY, params={"lcsc": code}, headers={"If-None-Match": found.headers["etag"]})
        await client.get(HISTORY, params={"lcsc": "C999999999"})
        await client.get(HISTORY, params={"lcsc": "bad"})
    assert server.stats.usage.summary()["totals"]["website"] == {
        "search_home_demo": 2, "search_home_typed": 1, "search_part_search": 2, "search_distributors": 1,
        "search_other": 1, "search_cached": 4, "search_not_modified": 1, "search_empty": 1, "search_invalid": 1,
        "search_failed": 0, "history": 2, "history_not_modified": 1, "history_not_found": 1, "history_invalid": 1,
        "history_failed": 0,
    }


async def test_homepage_demo_answers_stay_cached_while_visitor_searches_churn(monkeypatch):
    monkeypatch.setattr(catalog_web, "_MAX_ENTRIES", 1)
    site = "http://localhost"
    demo = {"Referer": site + "/"}
    transport = httpx.ASGITransport(app=server.create_app())
    async with httpx.AsyncClient(transport=transport, base_url=site) as client:
        first = await client.get(PATH, params={"q": "BME280"}, headers=demo)
        assert first.headers["cache-control"] == "private, max-age=86400"
        for query in ("LM358", "RP2040", "SMA connector"):
            visitor = await client.get(PATH, params={"q": query}, headers={"Referer": site + "/parts/"})
            assert visitor.headers["cache-control"] == "private, no-cache"
        before = server.stats.usage.summary()["totals"]["website"]["search_cached"]
        again = await client.get(PATH, params={"q": "BME280"}, headers=demo)
    assert again.content == first.content
    assert server.stats.usage.summary()["totals"]["website"]["search_cached"] == before + 1


def test_website_counts_survive_a_restart_and_old_days_stay_null(tmp_path):
    now = datetime(2026, 12, 14, 12, tzinfo=UTC).timestamp()
    path = tmp_path / "usage.json"
    path.write_text(json.dumps({"days": {
        "2026-12-14": {"website": {"history": 3, "search_other": "bad", "q=LM358": 9}},
        "2026-12-13": {},
    }}), encoding="utf-8")
    usage = stats.UsageStats(clock=lambda: now)
    usage.open(path)
    assert usage.summary()["days"][1]["website"] is None
    usage.record_website("history")
    usage.record_website("q=LM358")
    usage.save()
    loaded = stats.UsageStats(clock=lambda: now)
    loaded.open(path)
    assert loaded.summary()["days"][0]["website"] == {**dict.fromkeys(stats.WEBSITE_EVENTS, 0), "history": 4}
    assert "LM358" not in path.read_text(encoding="utf-8")


def test_public_usage_counts_whole_days_only():
    def latency(*counts):
        return {"jlc_search": {"counts": [*counts, 0, 0, 0, 0, 0, 0, 0, 0]}}

    summary = {
        "latency_bounds_ms": [50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000],
        "days": [
            {"date": "2026-12-14", "calls": 500, "latency": latency(0, 0, 9)},
            {"date": "2026-12-13", "calls": 300, "latency": latency(6, 3, 2)},
            {"date": "2026-12-12", "calls": 200, "latency": latency(1, 4, 0)},
            {"date": "2026-10-17", "calls": 100},
        ],
        "daily_users": [
            {"date": "2026-12-14", "users": 10, "complete": False},
            *({"date": f"2026-12-{day:02d}", "users": 900 + day, "complete": True} for day in range(13, 5, -1)),
        ],
    }
    assert public_usage(summary, "2026-12-14") == {
        "calls": 600, "calls_from": "2026-10-17", "calls_to": "2026-12-13",
        "daily_users": 910, "users_from": "2026-12-07", "users_to": "2026-12-13",
        "median_ms": 100, "latency_from": "2026-12-12", "latency_to": "2026-12-13",
    }


async def test_public_usage_route_is_public_and_cached_until_midnight_utc():
    transport = httpx.ASGITransport(app=server.create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        response = await client.get(USAGE_PATH)
    assert response.status_code == 200
    kind, age = response.headers["cache-control"].split(", max-age=")
    assert kind == "public" and 60 <= int(age) <= 86400
    assert set(response.json()) == {"calls", "calls_from", "calls_to", "daily_users", "users_from", "users_to",
                                    "median_ms", "latency_from", "latency_to"}
