import json
from unittest.mock import AsyncMock

import pytest

from nba_mcp_server import server


def mock_feed(monkeypatch, headers, rows):
    fetch = AsyncMock(return_value={"resultSets": [{"headers": headers, "rowSet": rows}]})
    monkeypatch.setattr(server, "fetch_nba_data", fetch)
    return fetch


async def read(call):
    return json.loads((await call)[0].text)


@pytest.mark.parametrize("split", ["Pull-Up", "Pullups", "pull up shots", "Pull Ups", "pull_up"])
async def test_pullups(monkeypatch, split):
    fetch = mock_feed(monkeypatch, ["PLAYER_ID", "FG3M", "FG3A"], [[1, 2, 5]])
    result = await read(server.get_three_point_tracking(split=split, player="1"))
    assert result["data"]["groups"]["Pullups"][0]["THREE_POINT_CONVERSION"] == .4
    assert fetch.call_args.args[1]["GeneralRange"] == "Pullups"


async def test_team_totals(monkeypatch):
    fetch = mock_feed(monkeypatch, ["TEAM_ID", "FG3M", "FG3A"], [[1, 1, 2], [2, 2, 5]])
    result = await read(server.get_three_point_tracking(split="pull up", level="team", team="2"))
    assert fetch.call_args.args[0].endswith("/leaguedashteamptshot")
    assert fetch.call_args.args[1]["TeamID"] == 0
    assert [r["TEAM_ID"] for r in result["data"]["groups"]["Pullups"]] == [2]


async def test_player_synergy(monkeypatch):
    headers = "PLAYER_ID PLAYER_NAME TEAM_ID TEAM_ABBREVIATION PLAY_TYPE TYPE_GROUPING POSS POSS_PCT PPP FG_PCT EFG_PCT PERCENTILE".split()
    fetch = mock_feed(monkeypatch, headers, [
        [i, "Test", team, "T", "PRRollMan", side, 5, .2, 1, .5, .6, None]
        for i, team, side in [(1, 1, "Offensive"), (2, 2, "Defensive"),
                              (3, 2, "Offensive"), (4, 2, "Offensive")]
    ])
    call = server.get_offensive_play_types
    first = (await read(call("PRRollman", team_id=2, limit=1)))["data"]
    second = (await read(call("PRRollman", team_id=2, limit=1, offset=first["next_offset"])))["data"]
    assert first["total"] == 2 and second["rows"][0]["PLAYER_ID"] == 4
    assert second["next_offset"] is None and second["rows"][0]["PERCENTILE"] is None
    assert fetch.call_args_list[0] == fetch.call_args_list[1]
    assert first["query"]["PlayerOrTeam"] == "P"
    assert first["query"]["TypeGrouping"] == "offensive"


async def test_locations(monkeypatch):
    names = ["Backcourt", "Right Corner 3", "Above the Break 3", "Left Corner 3"]
    cols = "PLAYER_ID PLAYER_NAME TEAM_ID TEAM_ABBREVIATION AGE NICKNAME".split()
    headers = [{"name": "SHOT_CATEGORY", "columnNames": names, "columnSpan": 3, "columnsToSkip": 6},
               {"name": "columns", "columnNames": cols + ["FGM", "FGA", "FG_PCT"] * 4}]
    fetch = mock_feed(monkeypatch, headers, [
        [7, "Test", 2, "T", 25, "T", 0, 1, 0, 1, 2, .5, 3, 10, .3, 0, 0, None]])
    call = server.get_player_three_point_locations
    assert "error" in await read(call(limit=101))
    fetch.assert_not_called()
    row = (await read(call(player_id=7)))["data"]["rows"][0]
    assert row["Left Corner 3_FG_PCT"] is None
    assert row["Right Corner 3_FGM"] == 1
    assert row["Above the Break 3_FGA"] == 10
    assert "Backcourt_FGA" not in row
