import json
import sys
from pathlib import Path

from fetch import download

root = Path(sys.argv[1])
schedule = json.loads((root / "schedule.json").read_text())
for d in schedule["leagueSchedule"]["gameDates"]:
    for g in d["games"]:
        gid = g["gameId"]
        if gid not in ["0022600393", "0022600395", "0022600388"]:
            continue
        if gid != "0022600388":
            path = root / f"check/final_{gid}.json"
            download(
                path, f"https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{gid}.json", gid
            )
            b = json.loads(path.read_text())["game"]
            print(gid, b["gameStatusText"], flush=True)
            if b["gameStatus"] != 3:
                continue
            dest = root / f"game_details/live_{gid}.json"
            if not dest.exists():
                dest.write_bytes(path.read_bytes())
            download(
                root / f"pbp/live_{gid}.json",
                f"https://cdn.nba.com/static/json/liveData/playbyplay/playbyplay_{gid}.json",
                gid,
            )
            g["gameStatus"] = 3
        path = root / f"check/adv_{gid}.json"
        download(
            path,
            f"https://stats.nba.com/stats/boxscoreadvancedv3?GameID={gid}&StartPeriod=0&EndPeriod=0&StartRange=0&EndRange=0&RangeType=0",
        )
        a = json.loads(path.read_text())["boxScoreAdvanced"]
        print(gid, a["homeTeam"]["teamId"], flush=True)
        target = root / f"advanced/{gid}.json"
        if a["gameId"] == gid and (a["homeTeam"]["teamId"] or not target.exists()):
            target.write_bytes(path.read_bytes())
(root / "schedule.json").write_text(json.dumps(schedule))
