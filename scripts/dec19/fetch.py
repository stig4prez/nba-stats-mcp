import json, sys, subprocess
from pathlib import Path

TEAMS = set("POR CHA ORL ATL CHI DAL LAL DEN".split())
DAY = "2026-12-19"


def schedule(root):
    data = json.loads((root / "schedule.json").read_text())["leagueSchedule"]
    if data["seasonYear"] != "2026-27":
        raise ValueError("season")
    games = {}
    for d in data["gameDates"]:
        for g in d["games"]:
            gid = g["gameId"]
            teams = [g[k + "Team"]["teamTricode"] for k in ("home", "away")]
            day = g["gameDateTimeEst"][:10]
            if gid.startswith("00226") and TEAMS.intersection(teams) and day <= DAY:
                games[gid] = (day, g["gameDateTimeUTC"], teams, g["gameStatus"])
    return sorted(games.items(), key=lambda x: x[1][1])


def download(path, url, gid=None):
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = subprocess.check_output(
        [
            "curl",
            "-fsSL",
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
    if gid and data["game"]["gameId"] != gid:
        raise ValueError("wrong game")
    tmp = path.with_suffix(".part")
    tmp.write_bytes(raw)
    tmp.replace(path)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    download(
        root / "schedule.json",
        "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_2.json",
    )
    for gid, (day, tip, teams, status) in schedule(root):
        if day == DAY or status != 3:
            continue
        for folder, kind in [("game_details", "boxscore"), ("pbp", "playbyplay")]:
            try:
                download(
                    root / folder / f"live_{gid}.json",
                    f"https://cdn.nba.com/static/json/liveData/{kind}/{kind}_{gid}.json",
                    gid,
                )
            except Exception as e:
                print(gid, kind, e, flush=True)
