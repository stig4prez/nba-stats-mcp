"""Read-only audit of the verified December 19 morning export."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from study import bounded, dg, start, validate, write

from nba_mcp_server.shooting_quality import recent_games


def detail(bulk, pid, groups, recent):
    log = sorted(bulk["logs"][pid], key=lambda x: x["GAME_DATE"], reverse=True)
    if recent:
        log = log[: recent_games(bulk, pid, 10, len(log))]
    games = len(log)
    n = sum(r["FG3A"] for r in log)
    m = sum(r["FG3M"] for r in log)
    gp = {r["GP"] for r in groups.values()}
    a = sum(r["FG3A"] for r in groups.values())
    y = sum(r["FG3M"] for r in groups.values())
    assert all(str(r["PLAYER_ID"]) == pid for r in groups.values())
    assert set(groups) <= set(dg.BINS)
    if games == 0:
        reason = "No recent team appearances"
    elif not groups:
        reason = "No feed"
    elif gp != {games}:
        reason = (
            "GP short" if max(gp) < games else "GP excess" if min(gp) > games else "GP conflict"
        )
    elif y > m or a - y > n - m:
        reason = "Excess " + " and ".join(
            k for k, d in [("makes", y - m), ("misses", a - y - n + m)] if d > 0
        )
    elif not n:
        reason = "Zero box attempts"
    elif 10 * a < 7 * n:
        reason = "Below 70%"
    else:
        reason = "Valid"
    w = validate(bulk, pid, groups, recent)
    assert (w["label"] != dg.FALLBACK) == (reason == "Valid")
    return dict(
        reason=reason,
        games=games,
        feed_games="|".join(map(str, sorted(gp))),
        box_a=n,
        box_m=m,
        tracked_a=a,
        tracked_m=y,
        bins=len(groups),
        grade=w["label"],
        coverage=w["percent"],
    )


def run(folder, source, out):
    envelope = json.loads(source.read_bytes())
    data = envelope["payload"]
    assert (
        hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        == envelope["sha256"]
        == "cf652ed8ffdb570192d3632373a176e91292461ffe5addcaea341a7907a5eb0d"
    )
    b = json.loads((folder / "bulk.json").read_bytes())
    fixed = bounded(folder)
    interval = dict(logs=b["logs"], window_start=start(folder.name))
    prior = json.loads((folder.parent / "2026-12-17" / "bulk.json").read_bytes())
    rows = []
    for p in data["players"]:
        if not p.get("probabilities"):
            continue
        pid = p["nba_id"]
        model = p["model"]
        row = dict(
            team=p["team"],
            player=p["player"],
            pid=pid,
            source=p["source"],
            legacy_reason=model["reason"],
        )
        for k, key in [("season", "distance"), ("recent", "recent_distance")]:
            groups = b["feeds"][k].get(pid, {})
            assert {label: [r["FG3A"], r["FG3M"]] for label, r in groups.items()} == model[key]
            row.update(
                {k + "_" + field: v for field, v in detail(b, pid, groups, k == "recent").items()}
            )
        row["explicit14"] = validate(interval, pid, fixed.get(pid, {}), True)["label"]
        # A delayed season feed may be used only as a separate, dated sample.
        # Never correct the current window by subtracting a guessed game.
        stale = prior["feeds"]["season"].get(pid, {})
        row["prior_season"] = validate(prior, pid, stale)["label"]

        def fingerprint(groups):
            return {k: (v["GP"], v["FG3A"], v["FG3M"]) for k, v in groups.items()}

        row["unchanged_from_prior"] = fingerprint(stale) == fingerprint(
            b["feeds"]["season"].get(pid, {})
        )
        if row["season_reason"] != "Valid" or row["recent_reason"] != "Valid":
            rows.append(row)
    assert len(rows) == 53
    write(out / "fallback.csv", rows)
    for k in ("season", "recent"):
        print(k, Counter(r[k + "_reason"] for r in rows))
    print(
        Counter(
            (
                r["season_reason"] == "Valid",
                r["recent_reason"] == "Valid",
                r["explicit14"] != dg.FALLBACK,
            )
            for r in rows
        )
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
