import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

BINS = {
    "DribbleRange": ["0 Dribbles", "1 Dribble", "2 Dribbles", "3-6 Dribbles", "7+ Dribbles"],
    "TouchTimeRange": ["Touch < 2 Seconds", "Touch 2-6 Seconds", "Touch 6+ Seconds"],
    "ShotClockRange": [
        "24-22",
        "22-18 Very Early",
        "18-15 Early",
        "15-7 Average",
        "7-4 Late",
        "4-0 Very Late",
    ],
    "CloseDefDistRange": [
        "0-2 Feet - Very Tight",
        "2-4 Feet - Tight",
        "4-6 Feet - Open",
        "6+ Feet - Wide Open",
    ],
}


def get(path, url):
    if path.exists():
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    data = subprocess.check_output(
        [
            "curl",
            "--max-time",
            "15",
            "-fsSL",
            "-A",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "-e",
            "https://www.nba.com/",
            url,
        ]
    )
    if path.suffix == ".json":
        json.loads(data)["resultSets"]
    elif not data.startswith(b"%PDF"):
        raise ValueError("not PDF")
    path.with_suffix(".meta").write_text(
        json.dumps(dict(url=url, received=datetime.now(timezone.utc).isoformat()))
    )
    path.write_bytes(data)


def feeds(folder, days, recent=0):
    for day in days:
        for field, groups in BINS.items():
            if recent and field != "CloseDefDistRange":
                continue
            if field == "CloseDefDistRange" and day not in ("12/18/2026", "12/17/2026"):
                continue
            for i, group in enumerate(groups):
                q = dict.fromkeys(
                    "College Conference Country DateFrom Division DraftPick DraftYear GameScope GeneralRange Height Location Outcome PlayerExperience PlayerPosition SeasonSegment ShotClockRange ShotDistRange StarterBench TouchTimeRange DribbleRange VsConference VsDivision Weight CloseDefDistRange".split(),
                    "",
                )
                q.update(
                    DateTo=day,
                    LeagueID="00",
                    LastNGames=recent,
                    Month=0,
                    OpponentTeamID=0,
                    PORound=0,
                    PerMode="Totals",
                    Season="2026-27",
                    SeasonType="Regular Season",
                    TeamID=0,
                )
                q[field] = group
                try:
                    get(
                        (folder / "recent" if recent else folder)
                        / (day.replace("/", "-") + f"-{field}-{i}.json"),
                        "https://stats.nba.com/stats/leaguedashplayerptshot?"
                        + urlencode(sorted(q.items())),
                    )
                except Exception as e:
                    print(day, group, type(e).__name__, flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    for url in sys.argv[2:]:
        get(root / url.split("/")[-1], url)
    feeds(
        root, ["12/17/2026", "12/18/2026", "11/30/2026", "12/07/2026", "12/14/2026", "11/23/2026"]
    )
    feeds(root, ["12/17/2026"], 10)
