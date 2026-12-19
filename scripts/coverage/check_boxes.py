import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from fetch import download


def refresh(root):
    for gid in ("0022600388", "0022600393", "0022600395"):
        dest = root / f"advanced/{gid}.json"
        if json.loads(dest.read_text())["boxScoreAdvanced"]["homeTeam"]["teamId"]:
            continue
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        path = root / f"check/refresh_{stamp}_{gid}.json"
        download(
            path,
            f"https://stats.nba.com/stats/boxscoreadvancedv3?EndPeriod=10&EndRange=0&GameID={gid}&RangeType=0&StartPeriod=1&StartRange=0",
        )
        d = json.loads(path.read_text())["boxScoreAdvanced"]
        print(gid, d["homeTeam"]["teamId"])
        if d["gameId"] == gid and all(
            d[k]["teamId"] and d[k]["statistics"] for k in ["homeTeam", "awayTeam"]
        ):
            dest.write_bytes(path.read_bytes())


if __name__ == "__main__":
    refresh(Path(sys.argv[1]))
