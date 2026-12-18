"""Offline replay using separate dated NBA bulk snapshots. Write JSONL to stdout."""

import asyncio
import json
import sys
from pathlib import Path
from statistics import mean

from nba_mcp_server import server, shooting_jobs, stig_3pt, tracking

root = Path(sys.argv[1])
season = "2026-27"


def read(name):
    return json.loads((root / name).read_text())


async def offline(*args, **kwargs):
    raise ValueError("offline")


async def feeds(*args, **kwargs):
    return server._slate_inputs.get()["feeds"]


async def main():
    async def inline(fn, *args, **kw):
        return fn(*args, **kw)

    asyncio.to_thread = inline
    tracking.shooting_feeds = feeds
    tracking._feed = offline
    server.fetch_nba_data = offline
    if len(sys.argv) > 2:
        from nba_mcp_server import shooting_quality

        shooting_quality.TOLERANCE = float(sys.argv[2])
        from functools import lru_cache

        stig_3pt.project = lru_cache(maxsize=2048)(stig_3pt.project)
    if len(sys.argv) > 3:
        bulk = read("b17")
        bulk["shooting_cache"] = {("opp_zones", season, "2026-12-17"): bulk["opp"]}
        snapshot = read("snapshot")
        saved = {r["id"]: r for r in read("base")["players"]}
        for game in snapshot["games"]:
            for team in game:
                team["opponent"] = next(t["team"] for t in game if t != team)
        for team, p, minutes in shooting_jobs.candidates(snapshot):
            old = saved[p["id"]]
            assert old["player"] == p["name"]
            p["verified_factors"] = (old.get("model") or {}).get("factors", {})
            p.update(nba_id=old["nba_id"], status=old["status"])
            team["matchup"]["3PT"] = p["verified_factors"].get(
                "defense_multiplier", team["matchup"]["3PT"]
            )
            row = await shooting_jobs.project_one(
                (team, p, old["minutes"]), season, "2026-12-17", bulk
            )
            print(json.dumps(row), flush=True)
        return
    truth = read("b16")["logs"]
    for day in (7, 9, 11, 13, 15):
        bulk = read(f"b{day}")
        cutoff = f"2026-12-{day:02}"
        target = f"2026-12-{day + 1:02}"
        actual = {i: r["FG3M"] for i, log in truth.items() for r in log if r["GAME_DATE"] == target}
        rows = []
        for pid, log in bulk["logs"].items():
            assert all(r["GAME_DATE"] <= cutoff for r in log)
            if len(log) >= 5 and pid in actual:
                recent = sorted(log, key=lambda r: r["GAME_DATE"])[-10:]
                rows.append(dict(player=pid, minutes=min(48, mean(r["MIN"] for r in recent))))
        for i in range(0, len(rows), 30):
            for limit in [0, 0.05, 0.10] if len(sys.argv) > 2 else [None]:
                if limit is not None:
                    shooting_quality.TOLERANCE = limit
                predictions = await tracking.predict(
                    rows[i : i + 30], season, cutoff, bulk, shooting=True
                )
                for pid, p in predictions.items():
                    shot = p["3PT"]
                    print(
                        json.dumps(
                            [
                                limit,
                                target,
                                pid,
                                actual[pid],
                                shot["mean"],
                                shot["prob"],
                                shot.get("tracking", {}).get("classification", shot["source"]),
                            ]
                        ),
                        flush=True,
                    )


if __name__ == "__main__":
    asyncio.run(main())
