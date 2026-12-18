"""Save public inputs in a new local directory. Never touch the worker database."""

import asyncio
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.request import urlopen

from nba_mcp_server import server, tracking


async def capture(root):
    root.mkdir()
    url = "https://nba-stats-mcp-1.onrender.com/stig/2026-12-18"
    with urlopen(url + "/shooting?details=1", timeout=90) as response:
        base = json.load(response)
    assert base["state"] == "completed" and len(base["players"]) == 326
    (root / "base").write_text(json.dumps(base))
    with urlopen(url, timeout=90) as response:
        snapshot = json.JSONDecoder().raw_decode(
            response.read().decode().split("const data = ", 1)[1]
        )[0]
    (root / "snapshot").write_text(json.dumps(snapshot))
    for d in (17, 16, 7, 9, 11, 13, 15):
        cutoff = f"2026-12-{d:02}"
        season = "2026-27"
        bulk = await tracking.inputs(season, cutoff)
        assert bulk["logs"]
        if d != 16:
            if d < 16:
                bulk["window_start"] = (date.fromisoformat(cutoff) - timedelta(days=20)).strftime(
                    "%m/%d/%Y"
                )
            token = server._slate_inputs.set(bulk)
            try:
                bulk["feeds"] = await tracking.shooting_feeds(season, cutoff, 10)
                assert len(bulk["feeds"]) == 4
                if d == 17:
                    bulk["opp"] = await server._stig_opponent_zones(season, cutoff)
            finally:
                server._slate_inputs.reset(token)
        (root / f"b{d}").write_text(json.dumps(bulk))


if __name__ == "__main__":
    asyncio.run(capture(Path(sys.argv[1])))
