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
