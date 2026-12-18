import json
from unittest.mock import Mock

import pytest

from nba_mcp_server import nhl, server

GAME = dict(
    nhl.LEAGUE,
    fixtureId="id123",
    startTime="2026-04-02T00:00:00Z",
    trueStartTime="2026-04-02T00:05:00Z",
    hasOdds=True,
)
MARKET = dict(
    sportId=15,
    marketType="players-anytimegoalscorer",
    marketId=152401,
    marketName="Anytime Goal Scorer",
    period="fulltime",
    outcomes=[dict(outcomeId=1, outcomeName="Yes"), dict(outcomeId=2, outcomeName="No")],
)


def tick(t, price=3.25, **kw):
    return {"active": True, "createdAt": "2026-04-02T" + t, "price": price, **kw}


_transport = nhl._fetch


@pytest.fixture(autouse=True)
def api(monkeypatch):
    monkeypatch.setenv("ODDSPAPI_API_KEY", "private-test-token")
    monkeypatch.setattr(nhl, "_identity_cache", nhl.OrderedDict())
    monkeypatch.setattr(nhl, "_cache", nhl.OrderedDict())
    monkeypatch.setattr(nhl, "_next_call", {})
    rows = [
        tick("00:05:00Z"),
        tick("00:06:00Z"),
        tick("00:04:59Z", active=False),
        tick("00:04:55Z", isLive=True),
        tick("02:04:30.321+02:00", 4.125),
        tick("00:01:00Z"),
        tick("00:04:40Z", None),
    ]
    offered = {
        "outcomes": {
            "1": {"players": {"73": rows, "0": rows, "74": [tick("00:06:00Z")]}},
            "2": {"players": {"73": [tick("00:01:00Z")]}},
        }
    }
    payloads = {
        "fixtures": [
            dict(GAME, statusId=1),
            dict(GAME, tournamentId=1),
            dict(GAME, sportId=10),
            GAME,
        ],
        "fixture": GAME,
        "players": {},
        "odds": {"fixtureId": "id123", "bookmakerOdds": {}},
        "markets": [
            MARKET,
            dict(MARKET, sportId=10),
            dict(MARKET, marketType="players-firstgoalscorer"),
            dict(MARKET, marketId=99, period="p1"),
        ],
        "historical-odds": {
            "fixtureId": "id123",
            "bookmakers": {
                "fanduel": {"markets": {"152401": offered, "99": offered}},
                "fanatics": {"markets": {"152401": {"outcomes": {}}}},
            },
        },
    }
    fetch = Mock(side_effect=lambda endpoint, params, key: payloads[endpoint])
    monkeypatch.setattr(nhl, "_fetch", fetch)
    return fetch


@pytest.mark.asyncio
async def test_diagnostic(api):
    result = await server.diagnose_nhl_historical_odds()
    data = json.loads(result[0].text)["data"]
    assert data["status"] == "ok"
    assert data["cutoffSource"] == "trueStartTime"
    assert data["observationCount"] == 2
    assert data["observations"][0] == dict(
        bookmaker="fanduel",
        playerId="73",
        playerName=None,
        participantId=None,
        teamName=None,
        nhlPlayerId=None,
        marketId="152401",
        outcomeId="1",
        outcomeName="Yes",
        decimalPrice=4.125,
        createdAt="2026-04-02T02:04:30.321+02:00",
    )
    assert data["observations"][1]["outcomeName"] == "No"
    coverage = data["coverage"]
    assert coverage["fanduel"] == dict(
        returned=True,
        totalMarketsReturned=2,
        marketIds=["152401"],
        activePregameUpdates=3,
        observationCount=2,
    )
    assert coverage["fanatics"]["marketIds"] == ["152401"]
    assert coverage["fanatics"]["observationCount"] == 0
    assert not coverage["draftkings"]["returned"]
    assert api.call_count == 5
    assert api.call_args_list[0].args[1] == {
        **nhl.LEAGUE,
        "from": "2026-04-01T00:00:00Z",
        "to": "2026-04-08T00:00:00Z",
    }
    assert api.call_args_list[2].args[1] == {
        "fixtureId": "id123",
        "bookmakers": "draftkings,fanatics,fanduel",
    }
    assert "private-test-token" not in result[0].text


def test_discovery(api):
    assert len(nhl.fixtures("secret", "2026-04-02")["fixtures"]) == 1
    assert [m["marketId"] for m in nhl.markets("secret")["markets"]] == [152401, 99]


def test_scheduled_fallback():
    game = dict(GAME, trueStartTime=None)
    data = nhl._extract(game, [MARKET], nhl.BOOKS, {"bookmakers": {}})
    assert data["cutoffSource"] == "startTime"
    assert data["observationCount"] == 0
    assert nhl._last([tick("00:00:00Z")], nhl._utc(data["cutoff"])) == (0, None)


@pytest.mark.parametrize("books", [[], ["a", "b", "c", "d"], ["a,b"], ["a", "a"]])
def test_book_limit(api, books):
    with pytest.raises(nhl.ResearchError, match="invalid_bookmakers"):
        nhl.historical("secret", "id123", books)
    api.assert_not_called()


def test_cache_and_cooldown(api, monkeypatch):
    clock = Mock()
    clock.monotonic.return_value = 10
    monkeypatch.setattr(nhl, "time", clock)
    nhl.historical("secret", "id123", None)
    nhl.historical("secret", "id123", list(reversed(nhl.BOOKS)))
    assert api.call_count == 5
    clock.sleep.assert_not_called()
    nhl.historical("secret", "id123", ["fanatics"])
    clock.sleep.assert_called_once_with(5)
    clock.monotonic.return_value = 20
    nhl.historical("different", "id123", None)
    assert api.call_count == 11
    clock.monotonic.return_value = 300000
    nhl.historical("secret", "id123", None)
    assert api.call_count == 16


@pytest.mark.asyncio
async def test_reject_live(api):
    api.side_effect = None
    api.return_value = dict(GAME, statusId=1)
    assert await nhl.run(nhl.historical, "id123", None) == {"status": "not_completed_nhl_fixture"}
    assert api.call_count == 1


@pytest.mark.asyncio
async def test_credentials(api, monkeypatch, caplog):
    api.side_effect = TimeoutError("private-test-token")
    assert await nhl.run(nhl.markets) == {"status": "connection_error"}
    api.side_effect = None
    api.return_value = [dict(MARKET, marketName="private-test-token")]
    assert await nhl.run(nhl.markets) == {"status": "invalid_response"}
    monkeypatch.delenv("ODDSPAPI_API_KEY")
    assert await nhl.run(nhl.diagnostic, "2026-04-02") == {"status": "missing_key"}
    assert api.call_count == 2
    assert "private-test-token" not in caplog.text


def test_transport(monkeypatch, caplog):
    client = Mock()
    monkeypatch.setattr(nhl, "HTTPSConnection", client)
    conn = client.return_value
    response = conn.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"fixtureId":"id123","bookmakers":{}}'
    params = {"fixtureId": "id123", "bookmakers": "fanatics,fanduel,draftkings"}
    assert _transport("historical-odds", params, "private-test-token")["bookmakers"] == {}
    client.assert_called_once_with("api.oddspapi.io", timeout=30)
    conn.request.assert_called_once_with(
        "GET",
        "/v4/historical-odds?fixtureId=id123&bookmakers=fanatics%2Cfanduel%2Cdraftkings&apiKey=private-test-token",
    )
    response.status = 429
    with pytest.raises(nhl.ResearchError, match="^rate_limited$"):
        _transport("historical-odds", params, "private-test-token")
    assert response.read.call_count == 1
    assert "private-test-token" not in caplog.text
