"""Isolated directory and fallback tests. No real player-to-price assignments."""

import json
import os
from unittest.mock import Mock

import pytest

from nba_mcp_server import nhl, nhl_results, nhl_study

KEY = "private-test-credential"
FIXTURE = "id1500023472909834"


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    for name in ("_cache", "_identity_cache", "_next_call"):
        monkeypatch.setattr(nhl, name, nhl.OrderedDict())
    monkeypatch.setattr(nhl_study, "_grades", nhl.OrderedDict())


@pytest.mark.parametrize(
    "data",
    [
        {"42": "Example Skater"},
        {"players": {"42": {"playerName": "Example Skater"}}},
        [{"playerId": 42, "name": "Example Skater"}],
    ],
)
def test_directory_transport_and_cache(data, monkeypatch):
    client = Mock()
    monkeypatch.setattr(nhl, "HTTPSConnection", client)
    response = client.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps(data).encode()
    diagnostic = {}
    assert nhl._names(KEY, "example", {"42"}, [], diagnostic) == {"42": "Example Skater"}
    assert diagnostic["attempts"] == [
        dict(endpoint="/v4/players", httpStatus=200, cacheHit=False, resolved=1, availableNames=1)
    ]
    assert nhl._names(KEY, "second", {"42"}) == {"42": "Example Skater"}
    client.return_value.request.assert_called_once_with(
        "GET", "/v4/players?sportId=15&language=en&apiKey=" + KEY
    )


def test_reject_ambiguous_and_inconsistent_ids():
    data = [
        {"playerId": 3, "name": "Example A"},
        {"playerId": 3, "name": "Example B"},
        {"name": "Example C"},
        {"playerId": 4, "playerName": "Example D"},
    ]
    assert nhl_results.directory(data) == {"4": "Example D"}
    with pytest.raises(ValueError):
        nhl_results.directory({"3": {"playerId": 4, "name": "Example E"}})


def test_partial_directory_and_sparse_odds(monkeypatch):
    odds = {
        "fixtureId": "example",
        "bookmakerOdds": {
            "missing": None,
            "empty": {"markets": None},
            "valid": {
                "markets": {
                    "1": {
                        "outcomes": {
                            "a": {},
                            "b": {"players": {"42": None, "43": {"playerName": "Example Two"}}},
                        }
                    }
                }
            },
        },
    }
    fetch = Mock(side_effect=[{"42": "Example One"}, odds])
    monkeypatch.setattr(nhl, "_fetch", fetch)
    diag = {}
    assert nhl._names(KEY, "example", {"42", "43"}, [], diag) == {
        "42": "Example One",
        "43": "Example Two",
    }
    assert [a["resolved"] for a in diag["attempts"]] == [1, 1]
    assert diag["unresolved"] == 0


@pytest.mark.parametrize(
    "status,code,reason",
    [
        (403, "RESTRICTED_ACCESS", "forbidden"),
        (429, "RATE_LIMITED", "rate_limited"),
        (401, "INVALID_API_KEY", "unauthorized"),
    ],
)
def test_study_retains_safe_diagnostics_on_failure(monkeypatch, caplog, status, code, reason):
    game = {"fixtureId": FIXTURE, "startTime": "2026-12-10T00:00:00Z"}
    monkeypatch.setattr(nhl, "completed_fixture", lambda *args: game)
    client = Mock()
    monkeypatch.setattr(nhl, "HTTPSConnection", client)
    response = client.return_value.getresponse.return_value
    response.status = status
    response.read.return_value = json.dumps(
        {"error": {"code": code, "message": "apiKey=" + KEY}}
    ).encode()

    def research(key, game, books):
        data = {"fixture": game, "observations": [{"playerId": "1117331"}], "observationCount": 1}
        return data, nhl.enrich(key, data)

    monkeypatch.setattr(nhl, "research_records", research)
    result = nhl_study.study(KEY, fixture_id=FIXTURE)
    detail = result["games"][0]
    assert detail["error"] == reason
    assert detail["identityLookup"]["attempts"][0] == dict(
        endpoint="/v4/players",
        httpStatus=status,
        reason=reason,
        providerCode=code,
        cacheHit=False,
        resolved=0,
    )
    assert client.call_count == (2 if status == 403 else 1)
    assert KEY not in json.dumps(result) + caplog.text


def test_malformed_payload_and_timeout(monkeypatch):
    client = Mock()
    monkeypatch.setattr(nhl, "HTTPSConnection", client)
    response = client.return_value.getresponse.return_value
    response.status = 200
    response.read.side_effect = [b'{"unexpected":true}', TimeoutError(KEY)]
    errors, diag = [], {}
    assert not nhl._names(KEY, FIXTURE, {"1117331"}, errors, diag)
    assert [(a["httpStatus"], a["reason"]) for a in diag["attempts"]] == [
        (200, "invalid_player_directory"),
        (200, "timeout"),
    ]
    assert KEY not in json.dumps([errors, diag])


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_ODDSPAPI") != "1" or not os.getenv("ODDSPAPI_API_KEY"),
    reason="Requires a configured OddsPapi account and uses live quota",
)
@pytest.mark.asyncio
async def test_live_devils_red_wings_identity():
    result = await nhl.run(nhl_study.study, None, 1, FIXTURE)
    assert result["status"] == "ok"
    game = result["games"][0]
    assert game.get("nhlGameId") == 2026020496, game
    assert game["prices"] > 0
    diagnostic = game["identityLookup"]
    assert diagnostic["resolved"] > 0, diagnostic
    assert diagnostic["matchedObservations"] > 0, diagnostic
