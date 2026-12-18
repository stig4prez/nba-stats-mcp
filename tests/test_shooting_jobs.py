from contextlib import closing
from unittest.mock import AsyncMock

import pytest
from nba_mcp_server import shooting_jobs as jobs, server

DAY = "2026-12-19"


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.setenv("STIG_DB", str(tmp_path / "jobs.db"))
    monkeypatch.delenv("STIG_FACTORS", raising=False)
    players = [
        dict(id=str(i), name=str(i), games=1, nba_id=str(i), status="Unlisted") for i in range(6)
    ]
    players[-1]["status"] = "Out"
    team = dict(
        team="OKC",
        players=players,
        matchup={"3PT": 1},
        scenarios=[dict(rows=[{"MIN": 24} for p in players])],
    )
    monkeypatch.setattr(jobs.full_slate, "run", AsyncMock(return_value={"games": [[team]]}))
    monkeypatch.setattr(jobs.tracking, "identify", AsyncMock())
    monkeypatch.setattr(jobs.tracking, "inputs", AsyncMock(return_value={"logs": {"1": [{}]}}))
    monkeypatch.setattr(jobs.asyncio, "sleep", AsyncMock())
    return team


async def test_checkpoint_restart(queue, monkeypatch):
    assert await server.start_stig_3pt_slate(DAY) == await server.start_stig_3pt_slate(DAY)
    seen = []

    async def project(item, *args):
        seen.append(item[1]["id"])
        if len(seen) == 4:
            raise TimeoutError("private detail")
        return {"player": seen[-1]}

    monkeypatch.setattr(jobs, "project_one", project)
    with closing(jobs.connect()) as db:
        await jobs.step(db)
    state = await server.get_stig_3pt_results(DAY)
    assert state["done"] == len(state["players"]) == 2
    assert state["state"] == "retrying" and state["error"] == "TimeoutError"
    with closing(jobs.connect()) as db, db:
        db.execute("UPDATE shooting_jobs SET state='running',due=0")
    with closing(jobs.connect()) as db:
        await jobs.step(db)
        assert not await jobs.step(db)
    assert seen == list("0123234")
    assert jobs.control(DAY)["done"] == 5
    assert (await server.resume_stig_3pt_slate(DAY))["state"] == "completed"
    assert jobs.control(DAY, "results", 4)["players"] == [{"player": "4"}]


async def test_missing(queue):
    jobs.control(DAY, "start")
    queue["players"][1]["games"] = 0
    with closing(jobs.connect()) as db:
        await jobs.step(db)
    rows = jobs.progress(DAY)["players"]
    assert len(rows) == 5 and all("missing" in row and "makes" not in row for row in rows)
    assert rows[1]["minutes"] is None


async def test_real_model_box_fallback(queue, monkeypatch):
    monkeypatch.setattr(server, "get_three_point_tracking", AsyncMock(side_effect=ValueError))
    monkeypatch.setattr(server, "_resolve_player", AsyncMock(return_value=(1, "A")))
    log = dict(GAME_ID="a", GAME_DATE="2026-12-17", MIN=24, FG3A=5, FG3M=2)
    bulk = dict(logs={"1": [log]}, zones={})
    row = await jobs.project_one((queue, queue["players"][1], 24), "2026-27", "2026-12-18", bulk)
    assert row["attempts"] > row["makes"] > 0
    assert list(row["probabilities"]) == [f"{i}+" for i in range(1, 8)]
    assert "pace_multiplier" in row["model"]["missing_adjustments"]


async def test_automatic_retry_and_manual_resume(queue, monkeypatch):
    jobs.control(DAY, "start")
    jobs.tracking.inputs.side_effect = TimeoutError()
    with closing(jobs.connect()) as db:
        assert await jobs.step(db)
        assert not await jobs.step(db)
        for _ in range(4):
            with db:
                db.execute("UPDATE shooting_jobs SET due=0")
            assert await jobs.step(db)
        assert jobs.control(DAY)["state"] == "failed"
        assert jobs.control(DAY, "resume")["state"] == "queued"
        jobs.tracking.inputs.side_effect = None
        jobs.tracking.inputs.return_value = {"logs": {"unused": [{}]}}
        assert await jobs.step(db)
        assert jobs.control(DAY)["state"] == "completed"


async def test_stalled_history_retries(queue, monkeypatch):
    async def stalled(*args):
        await jobs.asyncio.Event().wait()

    monkeypatch.setattr(jobs.tracking, "inputs", stalled)
    monkeypatch.setattr(jobs, "STAGE_TIMEOUT", 0.1)
    jobs.control(DAY, "start")
    with closing(jobs.connect()) as db:
        assert await jobs.step(db)
    status = jobs.control(DAY)
    assert status["state"] == "retrying"
    assert status["error"] == "TimeoutError"
    assert status["worker"]["queue"] == {"retrying": 1}
