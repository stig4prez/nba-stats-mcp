import json
from pathlib import Path

from nba_mcp_server import slate_inputs as inputs

DAY = "2026-12-19"


def test_official_inputs():
    rows = [
        dict(team="POR", nba_id="1642910", minutes=5),
        dict(team="DEN", nba_id=1641715),
        dict(team="CHA", nba_id="1642910"),
        {},
    ]
    before = json.loads(json.dumps(rows))
    assert inputs.annotate("2026-12-18", rows) is None
    assert rows == before
    summary = inputs.annotate(DAY, rows)
    assert len(summary["states"]) == 8
    for r in rows[:2]:
        assert r["pregame"]["availability"] == "Out"
        assert r["pregame"]["if_out"] == 0
        assert "if_active" not in r["pregame"]
    for r in rows[2:]:
        assert r["pregame"] == {"availability": "unverified roster ID"}
    for r in rows:
        del r["pregame"]
    assert rows == before


def test_partition_and_report():
    data = json.loads(Path(inputs.__file__).with_name("dec19_inputs.json").read_bytes())
    assert data["day"] == DAY
    for pid, item in data["players"].items():
        assert pid.isdecimal()
        if data["states"][item["team"]] == "pending":
            assert "status" not in item
        for field, bins in item["splits"].items():
            assert len(bins) == len(data["bins"][field])
            assert all(0 <= made <= a for a, made in bins)
            assert list(map(sum, zip(*bins))) == item["samples"]["season"][1:]
        if "samples" in item:
            for n in (5, 10, 15):
                assert item["samples"][str(n)][0] == min(n, item["samples"]["season"][0])


def test_unavailable_snapshot(monkeypatch):
    monkeypatch.setattr(Path, "read_bytes", lambda self: b"{")
    rows = [{}]
    assert inputs.annotate(DAY, rows) is None
    assert rows == [{}]


def test_only_detailed_progress_is_enriched(monkeypatch, tmp_path):
    from nba_mcp_server import shooting_jobs as jobs

    monkeypatch.setenv("STIG_DB", str(tmp_path / "job.db"))
    monkeypatch.setattr(jobs, "control", lambda day: {"state": "completed", "done": 1})
    saved = [{"team": "POR", "nba_id": "1642910", "attempts": 1.5, "makes": 0.5}]
    monkeypatch.setattr(jobs, "read_rows", lambda *args: saved)
    plain = jobs.progress(DAY)
    detailed = jobs.progress(DAY, details=True)
    assert "pregame" not in plain["players"][0]
    assert detailed["players"][0].pop("pregame")["if_out"] == 0
    assert detailed["players"][0].pop("tracking_grade") == {"label": "Unavailable"}
    assert detailed["players"] == plain["players"]
    assert "pregame" not in saved[0]
