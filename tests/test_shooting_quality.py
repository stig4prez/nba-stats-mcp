import json
from types import SimpleNamespace

import pytest

from nba_mcp_server import shadow_distance as tracking
from nba_mcp_server import shooting_quality as q

BOX = dict(attempts=100, makes=40, games=12)


def row(a=25, m=10, pid=1, games=12):
    return dict(FG3A=a, FG3M=m, GP=games, PLAYER_ID=pid)


def bins():
    return {i: row() for i in range(4)}


@pytest.mark.parametrize(
    "change,status",
    [(0, "exact"), (1, "adjusted"), (5, "adjusted"), (6, "rejected"), (11, "rejected")],
)
def test_limits(change, status, monkeypatch):
    groups = bins()
    groups[0]["FG3A"] += change
    assert q.distance(groups, "1", BOX)["status"] == status
    monkeypatch.setattr(q, "TOLERANCE", 0.10)
    assert bool(q.distance(groups, "1", BOX)["weight"]) == (change <= 10)


@pytest.mark.parametrize("bad", [row(pid=2), row(games=11), row(-1), row(2, 3), row(0.5, 0)])
def test_invalid_window_preserves_other(bad):
    broken = bins()
    broken[0] = bad
    for first, second in [(broken, bins()), (bins(), broken)]:
        _, details, _ = q.blend("1", BOX, BOX, first, second, {}, {}, 0.3, 0.36)
        assert details["classification"] == "Partial Tracking"
        assert sum(details[k]["weight"] > 0 for k in ("season", "recent")) == 1


def test_partial_not_imputed_and_style_independent():
    group = bins()
    del group[0]
    result = q.distance(group, "1", BOX)
    assert result["bins"] == 3 and result["status"] == "partial"
    assert 0 < result["weight"] < q.distance(bins(), "1", BOX)["weight"]
    _, details, adjust = q.blend("1", BOX, BOX, {}, {}, {"1": row()}, {"1": row(pid=2)}, 0.3, 0.36)
    assert details["style_gaps"] == ["pullup"]
    assert "catch" in adjust["style_efficiency"]
    assert "pullup" not in adjust["style_efficiency"]


def test_zero_and_small_samples():
    groups = {i: row(0, 0) for i in range(4)}
    assert not q.distance(groups, "1", dict(BOX, attempts=0, makes=0))["weight"]
    groups[0] = row(1, 1)
    assert not q.distance(groups, "1", dict(BOX, attempts=2, makes=1))["weight"]
    assert 0 < q.distance(groups, "1", dict(BOX, attempts=1, makes=1))["weight"] < 0.003


def test_zone_remainder():
    fields, valid = q.zone_inputs({"corner": [20, 9], "above": [5, 10]}, BOX, 0.35)
    assert valid == {"corner": [20, 9]}
    assert fields["above_pct"] == 0.35 and fields["corner_share"] == 0.2
    assert q.zone_inputs({"above": [95, 40], "corner": [10, 2]}, BOX, 0.35) == ({}, {})


def test_bench_appearances():
    games = [dict(GAME_DATE=str(i), GAME_ID=i, TEAM_ID=2) for i in range(5)]
    bulk = {"logs": {"1": games[::2], "2": games}}
    assert q.recent_games(bulk, "1", 2, 3) == 1


@pytest.mark.asyncio
async def test_incomplete_bulk_feed(monkeypatch):
    async def fetch(**kwargs):
        data = {
            "groups": {"open": [row(), row(-1, pid=2), row(pid=3), row(pid=3)]},
            "missing": {"tight": "timeout"},
        }
        return [SimpleNamespace(text=json.dumps({"data": data}))]

    monkeypatch.setattr(tracking.s, "get_three_point_tracking", fetch)
    index = await tracking._feed("season", "2026-27", "2026-12-17", 10)
    assert index["1"] == {"open": row()}
    assert not index.get("2") and not index.get("3")


def test_explicit_window_uses_dates_instead_of_current_team_schedule():
    log = [dict(GAME_DATE=f"2026-12-{i:02}") for i in range(1, 14)]
    bulk = {"logs": {"1": log}, "window_start": "12/03/2026"}
    assert q.recent_games(bulk, "1", 10, 13) == 11


def test_both_windows_blend_efficiency_without_adding_shots():
    groups = bins()
    pct, report, _ = q.blend("1", BOX, BOX, groups, groups, {}, {}, 0.4, 0.36)
    assert 0.36 < pct < 0.4
    assert report["classification"] == "Full Tracking"
    assert sum(report[k]["weight"] for k in ("season", "recent")) < 0.2
    groups[0]["FG3A"] += 1
    _, adjusted, _ = q.blend("1", BOX, BOX, groups, bins(), {}, {}, 0.4, 0.36)
    assert adjusted["classification"] == "Adjusted Tracking"
    assert adjusted["season"]["weight"] < report["season"]["weight"]


@pytest.mark.asyncio
async def test_missing_one_player_does_not_repeat_bulk_requests(monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("A missing league row must not trigger another identical request")

    monkeypatch.setattr(tracking, "_feed", unexpected)
    feeds = {label: {"2": row(pid=2)} for label in tracking._SPLITS}
    *_, issues = await tracking.player_feeds(feeds, "1", "2026-27", "2026-12-17", 10)
    assert set(issues) == set(feeds)


async def test_shadow_window_failure(monkeypatch):
    calls = []

    async def read(label, *args):
        calls.append(label)
        if label == "recent":
            raise TimeoutError
        return {"1": bins()}

    monkeypatch.setattr(tracking, "_feed", read)
    result = await tracking.recover("2026-27", "2026-12-18", 10, {"1": (BOX, BOX)})
    assert calls == ["season", "recent"]
    assert result["1"]["season"]["status"] == "exact"
    assert "weight" not in result["1"]["season"]
    assert result["1"]["recent"]["feed_error"] == "TimeoutError"
