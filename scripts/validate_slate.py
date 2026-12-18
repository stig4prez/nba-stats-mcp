"""Replay past NBA slates using only features through the previous day."""

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path
from statistics import mean

from nba_mcp_server.tracking import inputs, predict


async def replay():
    season = "2026-27"
    truth = (await inputs(season, "2026-12-16"))["logs"]
    records = []
    for day in (8, 10, 12, 14, 16):
        target = date(2026, 12, day)
        cutoff = (target - timedelta(days=1)).isoformat()
        bulk = await inputs(season, cutoff)
        bulk["window_start"] = (target - timedelta(days=21)).strftime("%m/%d/%Y")
        # Score conditional on appearance. No target minutes or results enter the model.
        actual = {
            pid: r
            for pid, log in truth.items()
            for r in log
            if r["GAME_DATE"] == target.isoformat()
        }
        rows = []
        for pid, history in bulk["logs"].items():
            assert all(r["GAME_DATE"] < target.isoformat() for r in history)
            if len(history) < 5 or pid not in actual:
                continue
            recent = sorted(history, key=lambda r: r["GAME_DATE"])[-10:]
            rows.append(dict(player=pid, minutes=min(48, mean(r["MIN"] for r in recent))))
        print(target, len(actual), len(rows), flush=True)
        for i in range(0, len(rows), 60):
            predictions = await predict(rows[i : i + 60], season, cutoff, bulk)
            for pid, p in predictions.items():
                for stat, col in [("REB", "REB"), ("AST", "AST"), ("3PT", "FG3M")]:
                    if stat not in p:
                        continue
                    entry = p[stat]
                    records.append(
                        dict(
                            date=str(target),
                            id=pid,
                            category=stat,
                            source=entry["source"],
                            predicted=entry["mean"],
                            actual=actual[pid][col],
                            prob=entry.get("prob"),
                        )
                    )
        Path("validation.json").write_text(json.dumps(records))


if __name__ == "__main__":
    asyncio.run(replay())
