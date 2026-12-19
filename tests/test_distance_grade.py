from copy import deepcopy

import pytest

from nba_mcp_server import distance_grade as dg


def sample(attempts=100, makes=30):
    return {dg.BINS[0]: dict(PLAYER_ID=1, GP=1, FG3A=attempts, FG3M=makes)}


def logs():
    return dict(
        logs={
            "1": [
                dict(
                    PLAYER_ID=1, TEAM_ID=10, GAME_ID="01", GAME_DATE="2026-12-17", FG3A=100, FG3M=30
                )
            ]
        }
    )


@pytest.mark.parametrize(
    "n,label",
    [
        (100, dg.FULL),
        (99, dg.ADJUSTED),
        (90, dg.ADJUSTED),
        (89, dg.PARTIAL),
        (70, dg.PARTIAL),
        (69, dg.FALLBACK),
        (0, dg.FALLBACK),
    ],
)
def test_observed_only(n, label):
    a = sample(n, min(30, n))
    original = deepcopy(a)
    result = dg.assess(logs(), "1", a, sample(), 10)
    assert result["label"] == label
    assert result["season"]["percent"] == n
    assert result["recent"]["label"] == dg.FULL
    assert a == original and len(a) == 1


@pytest.mark.parametrize(
    "key,value",
    [
        ("GP", 2),
        ("PLAYER_ID", 2),
        ("FG3A", 90.5),
        ("FG3A", -1),
        ("FG3M", 31),
        ("FG3M", 29),
        ("FG3A", 101),
        ("FG3A", True),
    ],
)
def test_failed_integrity_preserves_other_window(key, value):
    b = sample()
    b[dg.BINS[0]][key] = value
    r = dg.assess(logs(), "1", sample(), b, 10)
    assert r["label"] == dg.FALLBACK
    assert r["season"]["label"] == dg.FULL
    assert r["recent"]["percent"] is None


def test_team_window():
    data = logs()
    data["logs"]["1"].append(dict(data["logs"]["1"][0], GAME_ID="02", GAME_DATE="2026-12-16"))
    a = sample(180, 60)
    a[dg.BINS[0]]["GP"] = 2
    r = dg.assess(data, "1", a, sample(), 1)
    assert (r["season"]["percent"], r["recent"]["percent"]) == (90, 100)
    assert r["label"] == dg.ADJUSTED


def test_missing_duplicate_or_empty():
    data = logs()
    assert dg.assess(data, "1", {}, sample(), 10)["season"]["percent"] is None
    data["logs"]["1"][0].update(FG3A=0, FG3M=0)
    assert dg.assess(data, "1", sample(0, 0), {}, 10)["season"]["percent"] is None
    data["logs"]["1"] *= 2
    assert "error" in dg.evidence(data, "1", sample())


def test_saved_inputs_are_immutable():
    e = dg.evidence(logs(), "1", sample())
    row = dict(
        nba_id="1",
        minutes=20,
        attempts=4,
        makes=1,
        probabilities={"1+": 0.6},
        model=dict(distance=e["bins"], recent_distance={dg.BINS[0]: [99, 30]}),
    )
    original = deepcopy(row)
    dg.attach([row], {"1": {"season": e, "recent": e}})
    g = row.pop("tracking_grade")
    assert g["label"] == dg.FALLBACK and g["season"]["label"] == dg.FULL
    assert row == original
