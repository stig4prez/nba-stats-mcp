"""Compare official cached season and team-window distance bins to dated boxes."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

from nba_mcp_server.shooting_quality import distance


def audit(folder, results, baseline, day):
    groups = defaultdict(dict)
    dates = defaultdict(set)
    apps = list(csv.DictReader((results / "appearances.csv").open()))
    for r in apps:
        if r["day"] <= day:
            dates[r["team"]].add(r["day"])
    for recent, root in ((False, folder), (True, folder / "recent")):
        for idx in range(4):
            obj = json.loads(
                (root / (day[5:] + "-" + day[:4] + f"-CloseDefDistRange-{idx}.json")).read_text()
            )
            params = obj["parameters"]
            if (
                params["DateTo"] != day[5:].replace("-", "/") + "/" + day[:4]
                or int(params["LastNGames"]) != int(recent) * 10
            ):
                raise ValueError("window mismatch")
            b = obj["resultSets"][0]
            for row in b["rowSet"]:
                d = dict(zip(b["headers"], row))
                key = recent, d["PLAYER_LAST_TEAM_ABBREVIATION"], str(d["PLAYER_ID"])
                label = params["CloseDefDistRange"]
                if label in groups[key]:
                    raise ValueError("ambiguous bin")
                groups[key][label] = d
    rows = []
    for p in baseline:
        team = p["team"]
        pid = p["nba_id"]
        record = dict(team=team, id=pid)
        for recent, label in ((False, "season"), (True, "recent")):
            days = sorted(dates[team])[-10:] if recent else dates[team]
            h = [x for x in apps if x["team"] == team and x["id"] == pid and x["day"] in days]
            box = dict(
                attempts=sum(int(x["a"]) for x in h),
                makes=sum(int(x["m"]) for x in h),
                games=len(h),
            )
            result = distance(groups[recent, team, pid], pid, box)
            for key in (
                "status",
                "bins",
                "box_attempts",
                "box_makes",
                "games",
                "attempts",
                "makes",
                "reason",
            ):
                record[label + "_" + key] = result.get(key)
        rows.append(record)
    return rows


if __name__ == "__main__":
    folder, results, baseline = map(Path, sys.argv[1:4])
    rows = audit(folder, results, json.loads(baseline.read_text()), sys.argv[4])
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
