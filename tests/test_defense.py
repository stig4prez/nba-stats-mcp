import json
from unittest.mock import AsyncMock

import pytest

from nba_mcp_server import server


def response(monkeypatch, headers, rows):
    fetch = AsyncMock(return_value={"resultSets": [{"headers": headers, "rowSet": rows}]})
    monkeypatch.setattr(server, "fetch_nba_data", fetch)
    return fetch


async def read(call):
    return json.loads((await call)[0].text)


async def test_zone_columns(monkeypatch):
    names = ["Left Corner 3", "Right Corner 3", "Above the Break 3", "Backcourt"]
    columns = ["TEAM_ID", "TEAM_NAME"] + ["OPP_FGM", "OPP_FGA", "OPP_FG_PCT"] * 4
    headers = [{"name": "SHOT_CATEGORY", "columnsToSkip": 2, "columnSpan": 3,
                "columnNames": names}, {"name": "columns", "columnNames": columns}]
    response(monkeypatch, headers, [[1, "Test", 1, 2, .5, 0, 2, 0, 3, 10, .3, 0, 1, 0]])
    data = (await read(server.get_opponent_shooting()))["data"]
    assert data["query"]["MeasureType"] == "Opponent"
    assert data["rows"][0]["Above the Break 3_FGA"] == 10


@pytest.mark.parametrize("view", ["proximity", "defended"])
async def test_tracking(monkeypatch, view):
    response(monkeypatch, ["TEAM_ID", "FG3A", "FG3_PCT", "NS_FG3_PCT"], [[1, 0, None, None]])
    distance = "6+ Feet - Wide Open" if view == "proximity" else ""
    data = (await read(server.get_opponent_shooting(view, 1, "2026-27", distance)))["data"]
    assert data["rows"][0]["FG3_PCT"] is None
    if distance:
        assert data["query"]["CloseDefDistRange"] == distance
    else:
        assert data["query"]["DefenseCategory"] == "3 Pointers"


async def test_synergy(monkeypatch):
    response(monkeypatch, ["TEAM_ID", "TYPE_GROUPING", "PLAY_TYPE", "PPP", "POSS_PCT"],
             [[1, side, "PRRollMan", 1, .2] for side in ("Offensive", "Defensive")])
    result = await read(server.get_defensive_play_types("PRRollman", season="2026-27"))
    assert result["data"]["total"] == 1
    assert result["data"]["query"]["SeasonYear"] == "2026-27"
    assert "switching" in result["text"]


async def test_matchup_bounds(monkeypatch):
    fetch = response(monkeypatch, ["DEF_PLAYER_ID", "OFF_PLAYER_ID", "PARTIAL_POSS", "MATCHUP_FGA"],
                     [[7, i, 4, 2] for i in range(1, 28)])
    assert "error" in await read(server.get_defensive_matchups(0))
    fetch.assert_not_called()
    data = (await read(server.get_defensive_matchups(7)))["data"]
    assert len(data["rows"]) == data["next_offset"] == 25
    assert data["query"]["DefPlayerID"] == 7
    fetch.return_value = None
    assert "error" in await read(server.get_defensive_matchups(7))
