import json
import math
from unittest.mock import Mock

import pytest

from nba_mcp_server import nhl, nhl_results, server
from nba_mcp_server import nhl_study as study

FIXTURE = "id1500023472909834"
GAME = dict(
    nhl.LEAGUE,
    fixtureId=FIXTURE,
    startTime="2026-12-10T00:00:00.000Z",
    trueStartTime="2026-12-10T00:08:50.000Z",
    participant1Name="New Jersey Devils",
    participant2Name="Detroit Red Wings",
)
GID = 2026020496


def test_identity_map_and_cache(monkeypatch):
    players = {"1": {"playerName": "Example One"}, "2": {"playerName": None}}
    odds = {
        "bookmakerOdds": {
            "book": {
                "markets": {
                    "1": {
                        "outcomes": {
                            "yes": {"players": players},
                            "no": {"players": {"1": {"playerName": "Example Two"}}},
                        }
                    }
                }
            }
        }
    }
    assert nhl_results.identities(odds) == {}
    del odds["bookmakerOdds"]["book"]["markets"]["1"]["outcomes"]["no"]
    fetch = Mock(side_effect=[{}, dict(odds, fixtureId="example")])
    monkeypatch.setattr(nhl, "_fetch", fetch)
    for attr in ("_identity_cache", "_cache", "_next_call"):
        monkeypatch.setattr(nhl, attr, nhl.OrderedDict())
    assert nhl._names("key", "example", {"1"}) == {"1": "Example One"}
    assert nhl._names("key", "other", {"1"}) == {"1": "Example One"}
    fetch.assert_called_with(
        "odds", {"fixtureId": "example", "verbosity": 3, "language": "en"}, "key"
    )


def test_devils_red_wings(monkeypatch):
    # Selected fields from the NHL score, gamecenter box score and roster, 2026-12-09.
    score = dict(
        id=GID,
        startTimeUTC="2026-12-10T00:00:00Z",
        gameState="OFF",
        homeTeam={"name": {"default": "Devils"}},
        awayTeam={"name": {"default": "Red Wings"}},
    )
    box = dict(
        score,
        homeTeam=dict(id=1, placeName={"default": "New Jersey"}, commonName={"default": "Devils"}),
        awayTeam=dict(id=17, placeName={"default": "Detroit"}, commonName={"default": "Red Wings"}),
        playerByGameStats={
            "homeTeam": {"forwards": [dict(playerId=8479362, goals=0, toi="13:52")], "defense": []},
            "awayTeam": {"forwards": [], "defense": []},
        },
    )
    pbp = dict(
        id=GID,
        rosterSpots=[
            dict(
                teamId=1,
                playerId=8479362,
                firstName={"default": "Riley"},
                lastName={"default": "Tufte"},
            )
        ],
    )
    source = {
        "score/2026-12-09": {"games": [score]},
        f"gamecenter/{GID}/boxscore": box,
        f"gamecenter/{GID}/play-by-play": pbp,
    }
    monkeypatch.setattr(nhl_results, "_public", source.__getitem__)
    gid, records = nhl_results.game_records(GAME)
    assert gid == GID
    assert records["rileytufte"] == dict(
        nhlPlayerId=8479362, teamName="New Jersey Devils", played=True, goals=0
    )
    assert nhl_results.game_records(dict(GAME, participant2Name="Other")) == (None, {})
    monkeypatch.setattr(nhl, "_names", lambda *args: {})
    # Real quote, deliberately no inferred link from odds player ID to an NHL player.
    data = {
        "fixture": GAME,
        "observations": [
            dict(playerId="1117331", bookmaker="fanatics", decimalPrice=2.7, outcomeName="Yes")
        ],
    }
    nhl.enrich("key", data)
    assert data["observations"][0]["playerName"] is None
    assert study.grade(data["observations"], records, {})[1] == {"unmatched": 1}


def test_exclusions():
    rows = []
    records = {}
    settlements = {}
    for i, outcome in enumerate(
        ["WIN", "LOSE", "CANCELLED", "PUSH", None, "LOSE", "WIN", "WIN", "WIN"]
    ):
        name = f"Example {i}"
        rows.append(
            dict(
                playerName=name,
                playerId=str(i + 1),
                nhlPlayerId=i + 1,
                bookmaker="fanatics",
                outcomeName="Yes",
                marketId="m",
                outcomeId="y",
                decimalPrice=2.5,
            )
        )
        if i != 8:
            records[nhl_results.normalize(name)] = dict(
                nhlPlayerId=i + 1, played=i != 6, goals=None if i == 7 else int(i != 1)
            )
        settlements[str(i + 1)] = {"result": outcome}
    graded, excluded = study.grade(
        rows, records, {"m": {"outcomes": {"y": {"players": settlements}}}}
    )
    assert graded == {"fanatics": [(2.5, 1), (2.5, 0)]}
    assert excluded == dict(
        voidOrUnconfirmed=3, conflictingResult=1, noIceTime=1, missingGoals=1, unmatched=1
    )


def test_metrics():
    result = study.metrics([(2, 1), (4, 0)])
    assert result["scoringFrequency"] == 0.5
    assert result["impliedProbability"] == 0.375
    assert result["brierScore"] == 0.15625
    assert result["logLoss"] == pytest.approx(-math.log(0.375) / 2)
    assert result["calibrationError"] == 0.125
    assert result["expectedCalibrationError"] == 0.375
    assert result["byAmericanOdds"]["+300 to +499"]["count"] == 1
    assert study.metrics([])["brierScore"] is None
    assert study.band(1.91) == "negative"
    assert study.band(11) == "+1000+"


@pytest.mark.parametrize("count", [1, 10, 50, 100])
def test_batches(monkeypatch, count):
    games = iter(dict(GAME, fixtureId=str(i)) for i in range(120))
    monkeypatch.setattr(
        nhl, "fixtures", lambda *args: {"fixtures": [next(games) for _ in range(10)]}
    )
    monkeypatch.setattr(study, "_game", lambda *args: ({"included": 1}, {"fanduel": [(3, 0)]}, {}))
    result = study.study("key", "2026-04-01", count)
    assert result["gamesProcessed"] == result["gamesWithSamples"] == count
    assert result["sportsbooks"]["fanduel"]["count"] == count
    assert result["sportsbooks"]["draftkings"]["count"] == 0
    with pytest.raises(nhl.ResearchError):
        study.study("key", "2026-04-01", 2)


@pytest.mark.asyncio
async def test_tool(monkeypatch):
    monkeypatch.setenv("ODDSPAPI_API_KEY", "fake-test-only")
    monkeypatch.setattr(study, "_grades", study.OrderedDict())
    monkeypatch.setattr(nhl, "completed_fixture", lambda *args: dict(GAME, fixtureId="example"))
    data = dict(
        nhlGameId=1,
        observationCount=1,
        lookupErrors=[],
        observations=[
            dict(
                playerName="Example One",
                playerId="1",
                nhlPlayerId=2,
                marketId="1",
                outcomeId="1",
                outcomeName="Yes",
                decimalPrice=2.0,
                bookmaker="fanduel",
            )
        ],
    )
    research = Mock(return_value=(data, {"exampleone": dict(nhlPlayerId=2, played=True, goals=1)}))
    monkeypatch.setattr(nhl, "research_records", research)
    settlement = Mock(
        return_value={"markets": {"1": {"outcomes": {"1": {"players": {"1": {"result": "WIN"}}}}}}}
    )
    monkeypatch.setattr(nhl, "_get", settlement)
    for _ in range(2):
        result = await server.run_nhl_historical_study(fixture_id="example")
        assert json.loads(result[0].text)["data"]["sportsbooks"]["fanduel"]["brierScore"] == 0.25
    settlement.assert_called_once_with("settlements", {"fixtureId": "example"}, "fake-test-only")
    research.assert_called_once()


def test_enrichment_and_fail_closed(monkeypatch):
    monkeypatch.setattr(nhl, "_identity_cache", nhl.OrderedDict())
    lookup = Mock(return_value={"7": "Example Skater"})
    monkeypatch.setattr(nhl, "_get", lookup)
    record = dict(nhlPlayerId=8, teamName="Example Team", played=True, goals=1)
    monkeypatch.setattr(nhl_results, "game_records", lambda game: (1, {"exampleskater": record}))
    row = dict(playerId="7", marketId="m", outcomeId="y", outcomeName="Yes")
    data = {
        "fixture": dict(GAME, fixtureId="example", participant1Name="Example Team"),
        "observations": [row],
    }
    nhl.enrich("first", data)
    assert (row["teamName"], row["playerName"], row["nhlPlayerId"]) == (
        "Example Team",
        "Example Skater",
        8,
    )
    lookup.side_effect = nhl.ResearchError("rate_limited")
    data["observations"].append(dict(row, playerId="9"))
    records = nhl.enrich("first", data)
    assert row["teamName"] == "Example Team"
    assert data["lookupErrors"] == ["rate_limited"]
    assert study.grade(data["observations"], records, {})[1] == {
        "voidOrUnconfirmed": 1,
        "unmatched": 1,
    }
    nhl.enrich("second", data)
    assert row["playerName"] is None
