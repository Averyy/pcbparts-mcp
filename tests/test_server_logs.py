"""GET /mcp/logs and scripts/server_logs.py: who may read the log, what is filtered and masked."""

import datetime
import sys
from pathlib import Path

import httpx
import pytest

from pcbparts_mcp import server
from pcbparts_mcp.log_reader import mask_addresses

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import server_logs  # noqa: E402

DAY = "2026-12-29"
SITE = "pcbparts_mcp.mouser"
LINES = [
    f"{DAY}T17:21:05Z INFO pcbparts_mcp.server: started",
    f"{DAY}T18:00:00Z INFO pcbparts_mcp.cache: Mouser requests sent 17:00-18:00 UTC: 9 from 2 IPs; "
    "top: 203.0.113.7 6, 2001:db8:1:2::/64 3",
    f"{DAY}T21:10:00Z ERROR {SITE}: Mouser answer not understood",
    f'{DAY}T21:10:00Z ERROR {SITE}:   File "mouser.py", line 300, in parse',
    f"{DAY}T21:10:01Z ERROR pcbparts_mcp.server: Mouser part lookup failed: key secret-key refused",
    f"{DAY}T21:11:00Z WARNING pcbparts_mcp.digikey: slow",
]


@pytest.fixture
def log(tmp_path, monkeypatch):
    base = tmp_path / "application.log"
    base.write_text("2026-12-30T00:00:01Z INFO pcbparts_mcp.server: today\n", encoding="utf-8")
    (tmp_path / f"application.log.{DAY}").write_text("\n".join(LINES) + "\n", encoding="utf-8")
    monkeypatch.setattr(server, "LOG_PATH", str(base))
    monkeypatch.setattr(server, "MOUSER_API_KEY", "secret-key")
    return base


async def _get(params, headers):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()),
                                 base_url="http://localhost") as client:
        return await client.get("/mcp/logs", params=params, headers=headers)


@pytest.mark.parametrize("sent", [{}, {"Authorization": "Bearer wrong"}], ids=["missing", "wrong"])
async def test_refuses_without_the_token(log, stats_headers, sent):
    reply = await _get({"date": DAY}, sent)
    assert reply.status_code == 401 and reply.json() == {"error": "Unauthorized"}


async def test_unset_token_refuses_everyone(log):
    reply = await _get({"date": DAY}, {"Authorization": "Bearer "})
    assert reply.status_code == 401


async def test_a_day_filtered_with_addresses_and_keys_hidden(log, stats_headers):
    reply = await _get({"date": DAY, "match": ["mouser"]}, stats_headers)
    text = "\n".join(reply.json()["lines"])
    assert len(reply.json()["lines"]) == 4 and not reply.json()["more"] and "started" not in text and "in parse" in text
    assert "203.0.113.7" not in text and "2001:db8" not in text and "secret-key" not in text
    assert "9 from 2 IPs; top: [address] 6, [address]/64 3" in text
    assert reply.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("hidden", ["203.0.113.7", "2001:db8", "secret-key", "test-stats-token"],
                         ids=["ipv4", "ipv6", "key", "token"])
async def test_hidden_text_cannot_be_searched_for(log, stats_headers, hidden):
    dated = log.with_name(f"{log.name}.{DAY}")
    dated.write_text(dated.read_text(encoding="utf-8") + f"{DAY}T22:00:00Z ERROR x: test-stats-token\n", encoding="utf-8")
    assert hidden in dated.read_text(encoding="utf-8")
    assert (await _get({"date": DAY, "match": [hidden]}, stats_headers)).json() == {"date": DAY, "more": False, "lines": []}


async def test_the_current_days_file_and_any_of_several_words(log, stats_headers):
    today = (await _get({"date": "2026-12-30"}, stats_headers)).json()
    assert today["lines"] == ["2026-12-30T00:00:01Z INFO pcbparts_mcp.server: today"]
    either = (await _get({"date": DAY, "match": ["started", "slow"]}, stats_headers)).json()
    assert [line.rsplit(" ", 1)[1] for line in either["lines"]] == ["started", "slow"]


async def test_without_a_log_file_setting(stats_headers, monkeypatch):
    monkeypatch.setattr(server, "LOG_PATH", "")
    assert (await _get({}, stats_headers)).status_code == 404


async def test_level_and_newest_lines(log, stats_headers):
    body = (await _get({"date": DAY, "level": "warning", "lines": 2}, stats_headers)).json()
    assert body["more"] and [line[11:19] for line in body["lines"]] == ["21:10:01", "21:11:00"]


@pytest.mark.parametrize("params", [{"date": "../../etc/passwd"}, {"date": "20261229"}, {"level": "loud"}, {"lines": "x"}],
                         ids=["path", "format", "level", "lines"])
async def test_bad_values_are_refused(log, stats_headers, params):
    assert (await _get(params, stats_headers)).status_code == 400


async def test_a_day_without_a_file_is_empty(log, stats_headers):
    assert (await _get({"date": "2026-12-01"}, stats_headers)).json() == {"date": "2026-12-01", "more": False, "lines": []}


@pytest.mark.parametrize("line", ["2026-12-30T02:10:00Z took 02:10:00", "wafer 0.8.6, Chrome 159.0.8154.112", "std::vector x:"],
                         ids=["time", "version", "code"])
def test_only_addresses_are_masked(line):
    assert mask_addresses(line) == line


@pytest.mark.parametrize("text", ["ip:2001:db8::1", "[2001:db8::1]:443", "::ffff:203.0.113.7...", "('203.0.113.7', 51)"],
                         ids=["colon", "port", "dots", "tuple"])
def test_addresses_are_masked_whatever_surrounds_them(text):
    masked = mask_addresses(text)
    assert "[address]" in masked and "db8" not in masked and "203.0" not in masked


def test_script_joins_utc_days_and_shows_local_time():
    asked = []

    def answer(request):
        day = request.url.params["date"]
        asked.append((day, request.url.params.get_list("match")))
        lines = {DAY: LINES[2:3], "2026-12-30": ["2026-12-30T02:40:00Z ERROR x: la\x1b[2Kte"]}
        return httpx.Response(200, json={"date": day, "more": True, "lines": lines[day]})

    start = datetime.datetime(2026, 12, 29, 21, tzinfo=datetime.timezone.utc)
    with httpx.Client(transport=httpx.MockTransport(answer), base_url="http://localhost") as client:
        lines, left_out = server_logs.fetch(client, ["mouser"], "info", 500, start, start + datetime.timedelta(hours=6))
        assert asked == [(DAY, ["mouser"]), ("2026-12-30", ["mouser"])] and left_out
        later = start + datetime.timedelta(hours=6)
        assert server_logs.fetch(client, ["mouser"], "info", 500, later, later) == ([], False)
    est = datetime.timezone(datetime.timedelta(hours=-5), "EST")
    assert [server_logs.local(line, est) for line in lines] == [
        f"2026-12-29 16:10:00 EST ERROR {SITE}: Mouser answer not understood", "2026-12-29 21:40:00 EST ERROR x: la\\x1b[2Kte"]
