"""Sequential NBA pregame queries, with immutable URL-keyed cache."""

import asyncio
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from nba_mcp_server import server, tracking

DATES = ["2026-12-01", "2026-12-09", "2026-12-13", "2026-12-15", "2026-12-17", "2026-12-18"]
SEASON = "2026-27"


async def capture(root, day):
    folder = root / day
    folder.mkdir(parents=True, exist_ok=True)

    async def fetch(url, params):
        assert params["DateTo"] == server._assist_cutoff(day)
        url += "?" + urlencode(sorted(params.items()))
        file = folder / (hashlib.sha256(url.encode()).hexdigest() + ".json")
        if not file.exists():
            for retry in range(3):
                try:
                    raw = subprocess.check_output(
                        [
                            "curl",
                            "-fsS",
                            "--max-time",
                            "20",
                            "-A",
                            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                            "-e",
                            "https://www.nba.com/",
                            url,
                        ]
                    )
                    data = json.loads(raw)
                    if not data.get("resultSets", data.get("resultSet")):
                        raise ValueError()
                    file.write_bytes(raw)
                    file.with_suffix(".url").write_text(url)
                    break
                except (subprocess.CalledProcessError, ValueError):
                    time.sleep(1 + retry)
        return json.loads(file.read_bytes())

    with patch.object(server, "fetch_nba_data", fetch):
        bulk = await tracking.inputs(SEASON, day)
        assert bulk["logs"] and bulk["zones"]
        bulk["feeds"] = {
            label: await tracking._feed(label, SEASON, day, 10)
            for label in ("season", "recent", "catch", "pull")
        }
    for key in ("season", "recent"):
        bulk["feeds"][key] = {k: v for k, v in bulk["feeds"][key].items() if k.isdecimal()}
    (folder / "bulk.json").write_text(json.dumps(bulk))
    print(day, len(bulk["logs"]), flush=True)


if __name__ == "__main__":
    for day in DATES:
        asyncio.run(capture(Path(sys.argv[1]), day))
