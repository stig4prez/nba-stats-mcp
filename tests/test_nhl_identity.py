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
    schema = diagnostic["attempts"][0].pop("responseSchema")
    assert schema == nhl_results.response_shape(data)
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
    schema = detail["identityLookup"]["attempts"][0].pop("responseSchema")
    assert schema["sample"]["error"]["sample"] == {"code": "string", "message": "string"}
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
    assert game["prices"] == 70
    diagnostic = game["identityLookup"]
    assert diagnostic["requested"] == 35
    assert diagnostic["resolved"] >= 34, diagnostic
    assert diagnostic["attempts"][0]["endpoint"] == "/v4/players"
    assert diagnostic["attempts"][0]["resolved"] >= 34, diagnostic
    assert diagnostic["matchedObservations"] >= 64, diagnostic


def test_schema_survives_both_http_200_failures(monkeypatch):
    # Reproduce the observed error pair without assuming an unseen directory payload.
    monkeypatch.setattr(
        nhl,
        "_fetch",
        Mock(
            side_effect=[
                {
                    "data": [
                        {"participantId": 234, "name": "not a player", "private-field": "hidden"}
                    ]
                },
                {"fixtureId": FIXTURE, "statusId": 2, "hasOdds": False},
            ]
        ),
    )
    diag = {}
    ids = {str(i) for i in range(1, 36)}
    assert not nhl._names(KEY, FIXTURE, ids, [], diag)
    assert diag["unresolved"] == 35
    directory, odds = diag["attempts"]
    assert directory["httpStatus"] == odds["httpStatus"] == 200
    assert directory["reason"] == "invalid_player_directory"
    assert odds["reason"] == "missing_bookmaker_odds"
    sample = directory["responseSchema"]["sample"]["data"]
    assert sample["type"] == "array"
    assert sample["sample"]["sample"]["participantId"] == "number"
    assert odds["responseSchema"]["keys"] == ["fixtureId", "statusId", "hasOdds"]
    assert all(
        v not in json.dumps(diag) for v in ["private-field", "hidden", "not a player", FIXTURE]
    )


def test_schema_masks_dynamic_fields_and_secrets(monkeypatch):
    data = {"players": {"1117331": {"playerName": KEY, KEY: {"apiKey": KEY}, "token": KEY}}}
    monkeypatch.setattr(nhl, "_fetch", Mock(return_value=data))
    diag = {}
    assert not nhl._names(KEY, FIXTURE, {"1117331"}, [], diag)
    text = json.dumps(diag)
    for secret in (KEY, "apiKey", "1117331", "token"):
        assert secret not in text
    assert "<id>" in text and "<other>" in text


def test_documented_odds_and_history_shapes():
    # Field subsets from https://oddspapi.io/docs/get-odds and /get-historical-odds.
    current = {
        "active": True,
        "changedAt": "2026-04-13T09:00:11.194Z",
        "limit": 125,
        "playerName": None,
        "price": 4.01,
        "priceAmerican": "301",
        "mainLine": False,
    }
    historical = [
        {
            "createdAt": "2025-04-16T21:12:10.506331+00:00",
            "price": 9.11,
            "limit": 1191.25,
            "active": False,
            "exchangeMeta": None,
        }
    ]
    for root, mid, oid, record in (
        ("bookmakerOdds", "10286", "10287", current),
        ("bookmakers", "101", "101", historical),
    ):
        market = {"outcomes": {oid: {"players": {"0": record}}}}
        payload = {
            "fixtureId": "id1000001761301153",
            root: {"pinnacle+30": {"markets": {mid: market}}},
        }
        assert nhl_results.identities(payload) == {}
        shape = nhl_results.response_shape(payload)
        for field in (root, "<other>", "markets", "<id>", "outcomes", "<id>", "players", "<id>"):
            shape = shape["sample"][field]
        if root == "bookmakers":
            assert shape["type"] == "array"
            assert shape["sample"]["sample"]["createdAt"] == "string"
        else:
            assert shape["sample"]["playerName"] == "null"


def test_batch_schema_samples_leave_cached_diagnostics_intact():
    lookup = {
        "historySchema": {"type": "object"},
        "attempts": [{"endpoint": "/v4/players", "responseSchema": {"type": "array"}}],
    }
    details = [{"identityLookup": lookup}, {"identityLookup": lookup}]
    nhl_study._compact_schemas(details)
    assert details[0]["identityLookup"] == lookup
    assert "historySchema" not in details[1]["identityLookup"]
    assert "responseSchema" not in details[1]["identityLookup"]["attempts"][0]
    assert "responseSchema" in lookup["attempts"][0]


@pytest.mark.parametrize(
    "code,expected", [("INVALID_PARAMETER", "INVALID_PARAMETER"), (KEY, "UNRECOGNIZED_CODE")]
)
def test_http_200_error_schema_is_safe(monkeypatch, code, expected):
    sensitive = "https://example.invalid/?apiKey=" + KEY
    body = {
        "error": {
            "code": code,
            "details": [{"playerName": "Private Name", "playerId": 1117331, sensitive: KEY}] * 35,
        }
    }
    monkeypatch.setattr(nhl, "_fetch", Mock(return_value=body))
    diag = {}
    assert not nhl._names(KEY, FIXTURE, {"1117331"}, [], diag)
    for attempt in diag["attempts"]:
        assert attempt["httpStatus"] == 200
        assert attempt["providerCode"] == expected
        details = attempt["responseSchema"]["sample"]["error"]["sample"]["details"]
        assert details["length"] == 35
        assert details["sample"]["sample"] == {
            "playerName": "string",
            "playerId": "number",
            "<other>": "string",
        }
    for private in (KEY, "1117331", "https://", "Private Name"):
        assert private not in json.dumps(diag)


def test_schema_cache_replay(monkeypatch):
    fetch = Mock(return_value={"42": "Example One", "43": "Example Two"})
    monkeypatch.setattr(nhl, "_fetch", fetch)
    first, second = {}, {}
    nhl._names(KEY, "example", {"42"}, [], first)
    nhl._names(KEY, "other", {"43"}, [], second)
    assert first["attempts"][0]["responseSchema"] == second["attempts"][0]["responseSchema"]
    assert second["attempts"][0]["cacheHit"]
    assert fetch.call_count == 1


def test_confirmed_participant_directory_with_35_ids_and_70_prices(monkeypatch):
    # Synthetic records mirror the observed shape and counts, never live mappings.
    def roster(start, stop):
        return {
            "players": [
                {"playerId": i, "playerName": f"Test Skater {i}"} for i in range(start, stop)
            ]
        }

    payload = {"participants": {"501": roster(1, 24), "502": roster(24, 46)}}
    fetch = Mock(return_value=payload)
    monkeypatch.setattr(nhl, "_fetch", fetch)
    records = {
        f"testskater{i}": dict(
            nhlPlayerId=1000 + i, teamName="Team A" if i < 24 else "Team B", played=True, goals=0
        )
        for i in range(1, 36)
    }
    monkeypatch.setattr(nhl_results, "game_records", lambda game: (123, records))
    game = nhl._fixture(
        dict(
            nhl.LEAGUE,
            fixtureId="test",
            participant1Id=501,
            participant2Id=502,
            participant1Name="Team A",
            participant2Name="Team B",
        )
    )
    rows = [
        dict(playerId=str(i), bookmaker=b, marketId="m", outcomeId="y", outcomeName="Yes")
        for b in ("fanatics", "fanduel")
        for i in range(1, 36)
    ]
    result = {"fixture": game, "observations": rows}
    nhl.enrich(KEY, result)
    diag = result["identityLookup"]
    assert diag["requested"] == diag["resolved"] == 35
    assert diag["matchedObservations"] == 70
    assert result["lookupErrors"] == []
    assert [a["endpoint"] for a in diag["attempts"]] == ["/v4/players"]
    assert rows[0]["playerName"] == "Test Skater 1"
    assert [r["participantId"] for r in rows[:35]] == ["501"] * 23 + ["502"] * 12
    assert "Test Skater" not in json.dumps(diag)
    assert nhl_study.grade(rows, records, {})[1] == {"voidOrUnconfirmed": 70}
    for expected_cache in (35, 0):
        if not expected_cache:
            nhl._identity_cache.clear()
        result["observations"] = [dict(playerId=r["playerId"]) for r in rows]
        nhl.enrich(KEY, result)
        assert result["identityLookup"]["cached"] == expected_cache
        assert result["observations"][-1]["participantId"] == "502"
    fetch.assert_called_once_with("players", {"sportId": 15, "language": "en"}, KEY)


def test_directory_does_not_infer_missing_or_conflicting_names():
    data = {
        "participants": {
            "10": {
                "players": [
                    None,
                    {},
                    {"playerId": 0, "playerName": "No Player"},
                    {"playerName": "Missing ID"},
                    {"playerId": 2, "playerName": None},
                    {"playerId": 3, "playerName": "First Name"},
                    {"playerId": 4, "playerName": "Same Name"},
                ]
            },
            "11": {
                "players": [
                    {"playerId": 3, "playerName": "Different Name"},
                    {"playerId": 4, "playerName": "Same Name"},
                ]
            },
            "12": {"players": None},
        }
    }
    assert nhl_results.directory(data) == {"4": "Same Name"}
    assert nhl_results.directory(data, include_participants=True) == {
        "4": {"name": "Same Name", "participantIds": ["10", "11"]}
    }


def test_directory_team_cross_check_and_missing_id(monkeypatch):
    payload = {
        "participants": {
            "10": {
                "players": [
                    {"playerId": 1, "playerName": "Test One"},
                    {"playerId": 2, "playerName": "Test Two"},
                ]
            },
            "11": {"players": [{"playerId": 2, "playerName": "Test Two"}]},
        }
    }
    fetch = Mock(side_effect=[payload, {"fixtureId": "test", "statusId": 2}])
    monkeypatch.setattr(nhl, "_fetch", fetch)
    records = {
        "testone": dict(nhlPlayerId=8, teamName="Team B"),
        "testtwo": dict(nhlPlayerId=9, teamName="Team B"),
    }
    monkeypatch.setattr(nhl_results, "game_records", lambda game: (123, records))
    rows = [{"playerId": str(i)} for i in (1, 2, 3)]
    result = dict(
        fixture=dict(
            fixtureId="test",
            participant1Id=10,
            participant2Id=11,
            participant1Name="Team A",
            participant2Name="Team B",
        ),
        observations=rows,
    )
    nhl.enrich(KEY, result)
    assert rows[0]["nhlPlayerId"] is None
    assert rows[1]["participantId"] == "11" and rows[1]["nhlPlayerId"] == 9
    assert rows[2]["playerName"] is None
    assert result["identityLookup"]["unresolved"] == 1
    assert result["identityLookup"]["matchedObservations"] == 1
    assert result["lookupErrors"] == ["missing_bookmaker_odds"]


@pytest.mark.parametrize("fallback", ["missing_bookmaker_odds", "forbidden"])
def test_partial_directory_independent_settlement(monkeypatch, fallback):
    # Synthetic skaters and settlements. A failed fallback for one ID must not
    # veto the independently verified observations from the directory.
    game = dict(
        nhl.LEAGUE,
        fixtureId="partial",
        startTime="2026-04-01T00:00:00Z",
        participant1Id=10,
        participant1Name="Team A",
        participant2Id=20,
        participant2Name="Team B",
    )
    monkeypatch.setattr(nhl, "completed_fixture", lambda *args: game)
    directory = {
        "participants": {
            "10": {
                "players": [
                    {"playerId": i, "playerName": f"Skáter-{i}, Test"} for i in range(1, 35)
                ]
            }
        }
    }
    records = {
        f"testskater{i}": dict(
            teamName="Team A" if i != 32 else "Team B",
            played=True,
            goals=int(i == 1),
            nhlPlayerId=1000 + i,
        )
        for i in range(1, 33)
    }
    monkeypatch.setattr(nhl_results, "game_records", lambda game: (123, records))
    results = {
        "1": {"result": "WIN"},
        "2": {"result": "LOSE"},
        "3": {"result": "CANCELLED"},
        "5": None,
        "4": {"result": "WIN"},
        "32": {"result": "LOSE"},
    }

    def fetch(endpoint, params, key):
        if endpoint == "players":
            return directory
        if endpoint == "odds":
            if fallback == "forbidden":
                raise nhl.ResearchError("forbidden", 403)
            return game
        assert endpoint == "settlements"
        return {"fixtureId": "partial", "markets": {"m": {"outcomes": {"y": {"players": results}}}}}

    mock_fetch = Mock(side_effect=fetch)
    monkeypatch.setattr(nhl, "_fetch", mock_fetch)

    def research(key, game, books):
        rows = [
            dict(
                playerId=str(i),
                marketId="m",
                outcomeId="y",
                outcomeName="Yes",
                bookmaker=book,
                decimalPrice=2.5,
            )
            for book in books[:2]
            for i in range(1, 36)
        ]
        data = {"fixture": game, "observations": rows, "observationCount": len(rows)}
        return data, nhl.enrich(key, data)

    monkeypatch.setattr(nhl, "research_records", research)
    study = nhl_study.study(KEY, fixture_id="partial")
    detail = study["games"][0]
    assert detail["lookupErrors"] == [fallback]
    assert detail["identityLookup"]["resolved"] == 34
    stages = detail["matchingStages"]
    assert stages["identity"] == {"resolved": 68, "unresolved": 2}
    assert stages["name"] == {"matched": 64, "notFoundOrAmbiguous": 4}
    assert stages["team"]["verified"] == 62
    assert stages["team"]["conflict"] == 2
    assert stages["settlement"] == dict(
        status="checked",
        included=4,
        excluded=dict(unmatched=8, conflictingResult=2, voidOrUnconfirmed=56),
    )
    assert study["sportsbooks"]["fanatics"]["count"] == 2
    assert study["sportsbooks"]["fanduel"]["scoringFrequency"] == 0.5
    assert [c.args[0] for c in mock_fetch.call_args_list] == ["players", "odds", "settlements"]


def test_surname_first_requires_explicit_order():
    assert nhl_results.player_key("Van Éxample, Jean-Luc") == nhl_results.player_key(
        "Jean Luc Van Example"
    )
    assert nhl_results.player_key("Van Example Jean Luc") != nhl_results.player_key(
        "Jean Luc Van Example"
    )
