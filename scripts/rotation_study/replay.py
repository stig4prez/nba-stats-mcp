"""Extract PR #20 shooting parameters at each preceding-day cutoff."""

import asyncio
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from capture import DATES, SEASON

from nba_mcp_server import server, stig_3pt, tracking


async def offline(*args, **kwargs):
    raise ValueError("offline")


async def replay(root, path):
    logging.disable(logging.WARNING)
    original = stig_3pt.project
    calls = []

    def record(**kw):
        calls.append(kw)
        return original(**kw, simulations=1000, seed=42)

    with (
        path.open("x") as out,
        patch.object(tracking, "_feed", offline),
        patch.object(server, "fetch_nba_data", offline),
        patch.object(stig_3pt, "project", record),
    ):
        for day in DATES:
            bulk = json.loads((root / day / "bulk.json").read_text())
            target = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
            actual = {}
            for pid, log in json.loads((root / "2026-12-18" / "bulk.json").read_text())[
                "logs"
            ].items():
                for r in log:
                    if r["GAME_DATE"] == target:
                        assert pid not in actual
                        actual[pid] = [r["FG3A"], r["FG3M"], r["MIN"], r["TEAM_ID"], r["GAME_ID"]]
            assert all(r["GAME_DATE"] <= day for h in bulk["logs"].values() for r in h)
            bulk["shooting_cache"] = {
                (SEASON, day, 10, None, k): v for k, v in bulk["feeds"].items()
            }
            for pid in sorted(actual.keys() & bulk["logs"].keys()):
                history = sorted(bulk["logs"][pid], key=lambda r: r["GAME_DATE"], reverse=True)
                if len(history) < 5:
                    continue
                minutes = min(48, mean(r["MIN"] for r in history[:10]))
                calls.clear()
                m = (
                    await tracking.predict(
                        [dict(player=pid, minutes=minutes)], SEASON, day, bulk, shooting=True
                    )
                )[pid]["3PT"]
                assert len(calls) == 1
                out.write(
                    json.dumps(
                        dict(
                            day=day,
                            target=target,
                            pid=pid,
                            y=actual[pid],
                            kwargs=calls[0],
                            a=m["attempts"],
                            m=m["mean"],
                            prob=m["prob"],
                            source=m["source"],
                            grade=m.get("tracking_grade"),
                        )
                    )
                    + "\n"
                )
            out.flush()
            print(target, flush=True)


if __name__ == "__main__":
    asyncio.run(replay(*map(Path, sys.argv[1:])))
