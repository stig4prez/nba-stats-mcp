import asyncio
import sqlite3
from unittest.mock import AsyncMock

import httpx
import pytest

from nba_mcp_server import full_slate as fs


def test_rotation():
    result = fs.balance(dict(enumerate([200, 80, 30, 30, 20, 10, 0])))
    assert sum(result.values()) == 240 and max(result.values()) == 48 and result[6] == 0
    with pytest.raises(ValueError):
        fs.balance(dict.fromkeys(range(4), 20))


async def test_resume(tmp_path, monkeypatch):
    calls = []

    async def fake(client, path):
        calls.append(path)
        if len(calls) == 3:
            raise ValueError("interruption")
        return {"path": path}

    monkeypatch.setattr(fs, "fetch", fake)
    path = tmp_path / "checkpoint"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE inputs(path TEXT PRIMARY KEY,stamp REAL,data TEXT)")
    paths = list("abcdefghi")
    with pytest.raises(RuntimeError):
        await fs.batch(db, None, paths)
    db.close()
    with sqlite3.connect(path) as db:
        assert len(await fs.batch(db, None, paths)) == 9
    assert calls == paths + ["c"]


@pytest.mark.parametrize("status,count", [(429, 4), (503, 4), (404, 1)])
async def test_retries(status, count, monkeypatch):
    client = AsyncMock()
    client.get.return_value = httpx.Response(status, request=httpx.Request("GET", fs.BASE))
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    with pytest.raises(httpx.HTTPStatusError):
        await fs.fetch(client, "test")
    assert client.get.await_count == count


def test_walk_forward():
    def side(team, value):
        return {
            "team": {"id": team},
            "statistics": [
                {
                    "labels": ["MIN", *fs.STATS],
                    "athletes": [
                        {"athlete": {"id": team}, "stats": ["30", str(value), "2", "1-4"]}
                    ],
                }
            ],
        }

    boxes = [(i, [side("a", 4), side("b", 4)]) for i in range(5)]
    _, _, cal, _ = fs.train(boxes + [(5, [side("a", 12), side("b", 4)])])
    assert cal["REB"]["n"] == 2
    assert cal["REB"]["expected"] == 8 and cal["REB"]["factor"] > 1
    assert cal["3PT"]["factor"] == 1


def test_december_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("STIG_DB", str(tmp_path / "empty"))
    d = fs.saved("2026-12-18")
    assert len(d["games"]) == 12
    teams = sum(d["games"], [])
    assert len({t["team"] for t in teams}) == 24
    for t in teams:
        assert len(t["scenarios"]) == 2 ** len(t["questionable"])
        assert set(t["matchup"]) == set(fs.STATS)
        for scenario in t["scenarios"]:
            assert sum(r["MIN"] for r in scenario["rows"]) == 240
            for p, r in zip(t["players"], scenario["rows"], strict=True):
                assert p["id"] == r["id"] and 0 <= r["MIN"] <= 48
                if r["id"] in scenario["out"] or p["status"] == "Out":
                    assert r["MIN"] == 0
                for s in fs.STATS:
                    assert (r[s] is None) == (not p["games"])
    assert "</script><script>" not in fs.dashboard({"name": "</script><script>"})


def test_tracking_audit(monkeypatch, tmp_path):
    monkeypatch.setenv("STIG_DB", str(tmp_path / "db"))
    teams = sum(fs.saved("2026-12-18")["games"], [])
    players = [p for t in teams for p in t["players"]]
    assert len({p["id"] for p in players}) == len(players) == 425
    ids = [p["nba_id"] for p in players if p.get("nba_id")]
    assert len(ids) == len(set(ids)) >= 423
    for p in players:
        for stat in fs.STATS:
            if stat not in p["model"]:
                assert p["model"]["missing"][stat] and p["fallback"][stat] in (
                    "ESPN box fallback",
                    "Missing",
                )
                continue
            assert p["nba_id"]
            model = p["model"][stat]
            if stat == "3PT":
                if model["source"] == "STIG tracking":
                    assert len(model["distance"]) == len(model["recent_distance"]) == 4
                    assert sum(x[0] for x in model["distance"].values()) == model["season"]
                else:
                    assert model["reason"]
                assert all(0 <= x <= 1 for x in model["prob"].values())
            else:
                assert model["season"] > 0 and model["recent"] > 0
    assert sum(len(t["scenarios"]) for t in teams) >= 67


async def test_numeric_engine_join(monkeypatch):
    import json

    from mcp.types import TextContent

    from nba_mcp_server import server as s
    from nba_mcp_server import tracking

    async def fake(**kwargs):
        row = dict(
            PLAYER_ID=111,
            PLAYER_NAME="Same Name",
            MIN=100,
            REB_CHANCES=40,
            REB=20,
            POTENTIAL_AST=20,
            AST=10,
        )
        return [TextContent(type="text", text=json.dumps({"data": {"rows": [row]}}))]

    monkeypatch.setattr(s, "get_rebound_tracking", fake)
    monkeypatch.setattr(s, "get_passing_tracking", fake)
    result = await tracking.engine(
        s.get_stig_slate_rankings,
        [dict(player="111", minutes=30), dict(player="222", minutes=30)],
        "2026-27",
        "2026-12-17",
    )
    assert result["reb"][0]["projection"] == 6 and result["ast"][0]["projection"] == 3
    assert {x["player"] for x in result["missing"]} == {"222"}


async def test_bulk_log_cutoff():
    from nba_mcp_server import server as s

    data = {
        "logs": {
            "123": [
                dict(GAME_DATE="2026-12-17", GAME_ID="1", MIN=30, FG3A=6, FG3M=2),
                dict(GAME_DATE="2026-12-18", GAME_ID="2", MIN=42, FG3A=21, FG3M=10),
            ]
        }
    }
    token = s._slate_inputs.set(data)
    try:
        r = await s._stig_matched_minutes("123", "2026-27", "2026-12-17", 1, 6, 2, True)
        assert r["minutes"] == 30
        with pytest.raises(ValueError, match="shot totals differ"):
            await s._stig_matched_minutes("123", "2026-27", "2026-12-17", 1, 5, 2, True)
    finally:
        s._slate_inputs.reset(token)
