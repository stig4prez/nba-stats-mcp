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


async def test_refresh_archive(queue):
    jobs.control(DAY, "start")
    with closing(jobs.connect()) as db:
        await jobs.step(db)
    old = jobs.control(DAY, "results")
    assert old["state"] == "completed"
    new = await server.start_stig_3pt_slate(DAY, force_refresh=True)
    assert new["state"] == "queued" and new["done"] == 0
    assert new == await server.start_stig_3pt_slate(DAY, force_refresh=True)
    (run,) = new["archived_runs"]
    result = await server.get_stig_3pt_results(DAY, archived_run=run)
    assert old["players"] == result["players"]


@pytest.mark.parametrize("attempts,matched", [(4, True), (5, False)])
async def test_tracking_pipeline(queue, monkeypatch, attempts, matched):
    async def feed(url, params):
        style = params["GeneralRange"]
        row = [
            1,
            "Curry",
            1,
            2 if style else 1,
            1 if style else int("Tight" in params["CloseDefDistRange"]),
        ]
        return {
            "resultSets": [
                {"headers": ["PLAYER_ID", "PLAYER_NAME", "GP", "FG3A", "FG3M"], "rowSet": [row]}
            ]
        }

    fetch = AsyncMock(side_effect=feed)
    monkeypatch.setattr(server, "fetch_nba_data", fetch)
    log = dict(GAME_ID="A", GAME_DATE="2026-12-16", MIN=30, FG3A=attempts, FG3M=2)
    bulk = dict(
        logs={"1": [log]},
        zones={"1": {"corner": [1, 1], "above": [attempts - 1, 1]}},
        shooting_cache={},
    )
    player = queue["players"][1]
    player.update(status="Questionable", verified_factors={"fatigue_multiplier": 0.98})
    for _ in range(2):
        r = await jobs.project_one((queue, player, 30), "2026-27", "2026-12-17", bulk)
        assert r["conditional_on_playing"]
        assert (r["source"] == "STIG tracking") == matched
        assert r["model"]["style"] and r["model"]["zones"]
        assert r["model"]["simulations"] == 20000
        assert r["model"]["adjustments"]["fatigue_multiplier"] == 0.98
    assert fetch.await_count == 10


def test_calibration_future_outcomes_do_not_change_fit():
    from nba_mcp_server.calibration import holdout

    records = [
        dict(
            date=f"2026-11-0{i}",
            actual=i,
            probabilities={f"{k}+": 1 / (k + 1) for k in range(1, 8)},
        )
        for i in range(1, 7)
    ]
    before = holdout(records)
    records[-1]["actual"] = 0
    after = holdout(records)
    assert before["curve"] == after["curve"]
    assert before["raw_brier"] != after["raw_brier"]


def test_conditional_rotations():
    from collections import defaultdict

    players = [dict(id=str(i), displayName=str(i)) for i in range(8)]
    players[0]["injuries"] = [{"status": "Questionable"}]
    players[-1]["injuries"] = [{"status": "Doubtful"}]
    logs = defaultdict(list)
    for i in range(7):
        logs[str(i)].append(dict(MIN=30, REB=4, AST=2, **{"3PT": 1}))
    team = jobs.full_slate.project_team(
        "GS",
        "TOR",
        players,
        logs,
        defaultdict(list),
        {k: {"factor": 1} for k in jobs.full_slate.STATS},
        [set(str(i) for i in range(1, 7))] * 10,
        baseline=True,
    )
    assert len(team["scenarios"]) == 3
    for scenario in team["scenarios"]:
        assert sum(r["MIN"] for r in scenario["rows"]) == 240
        assert scenario["rows"][-1]["MIN"] == 0
        assert scenario["rows"][0]["MIN"] in ([0] if "0" in scenario["out"] else [34, 35])


async def test_invalid_id_and_null_zone(monkeypatch):
    from nba_mcp_server import tracking

    team = {"players": [{"nba_id": "not-an-id"}]}
    await tracking.context({"games": [[team]]}, "2026-27", DAY, {})
    assert "nba_id" not in team["players"][0]
    block = {
        "headers": [
            {"columnsToSkip": 1, "columnSpan": 3, "columnNames": ["Left Corner 3"]},
            {"columnNames": ["PLAYER_ID", "FGM", "FGA", "FG_PCT"]},
        ],
        "rowSet": [[1, None, None, None]],
    }
    monkeypatch.setattr(
        server, "fetch_nba_data", AsyncMock(side_effect=[None, {"resultSets": [block]}])
    )
    bulk = await tracking.inputs("2026-27", DAY)
    assert not bulk["zones"] and "Left Corner" in bulk["zone_gaps"]["1"]
