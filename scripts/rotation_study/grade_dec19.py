"""Read the locked forecasts and score official NBA finals. No production writes."""

import csv
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from prospective import DIGEST, GAMES, LOCK, require

LOCKED = "cc82402676dfb5e69360cee54c45b7cf05da1d0ad5201232d6bf4a3f846de014"


def load_forecasts(path):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == LOCKED)
    d = json.loads(raw)
    require(datetime.fromisoformat(d["created"]) < LOCK and d["source"] == DIGEST)
    return d["players"]


def actual(game, gid):
    require(game["gameId"] == gid and game["gameStatus"] == 3)
    result = {}
    for side, team in zip(("awayTeam", "homeTeam"), GAMES[gid], strict=True):
        club = game[side]
        require(club["teamTricode"] == team)
        for p in club["players"]:
            key = (team, str(p["personId"]))
            require(key not in result)
            if str(p["played"]) == "0":
                result[key] = None
                continue
            require(str(p["played"]) == "1")
            s = p["statistics"]
            duration = re.fullmatch(r"PT(\d+)M(\d+(?:\.\d+)?)S", s["minutes"])
            require(duration is not None)
            mins = int(duration[1]) + float(duration[2]) / 60
            a, m = s["threePointersAttempted"], s["threePointersMade"]
            require(type(a) is int and type(m) is int and 0 <= m <= a)
            result[key] = (mins, a, m)
    return result


def grade(players, boxes):
    rows = []
    for p in players:
        key = p["team"], p["nba_id"]
        box = boxes[p["game"]]
        row = {k: p[k] for k in ("id", "nba_id", "player", "team", "game")}
        if "shadow" not in p:
            row["result"] = "no projection"
        elif key not in box:
            row["result"] = "unmatched"
        elif not box[key] or box[key][0] <= 0:
            row["result"] = "DNP or zero minutes"
        else:
            minutes, a, m = box[key]
            row.update(result="graded", actual_minutes=minutes, ya=a, ym=m)
        rows.append(row)
    return rows


def run(folder):
    import numpy as np
    from score import KEYS, metrics, stats, write

    players = load_forecasts(folder / "forecasts.json")
    boxes = {}
    for gid in GAMES:
        file = folder / (gid + ".json")
        if file.exists():
            raw = file.read_bytes()
        else:
            raw = subprocess.check_output(
                [
                    "curl",
                    "-fsS",
                    "--max-time",
                    "25",
                    "--retry",
                    "2",
                    "-A",
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "-e",
                    "https://www.nba.com/",
                    f"https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{gid}.json",
                ]
            )
        game = json.loads(raw)["game"]
        if game["gameStatus"] != 3:
            raise SystemExit("Pending final " + gid)
        boxes[gid] = actual(game, gid)
        if not file.exists():
            with file.open("xb") as f:
                f.write(raw)
    rows = grade(players, boxes)
    scores = []
    for model in ["production", "shadow"]:
        pairs = []
        for p, r in zip(players, rows, strict=True):
            if r["result"] != "graded":
                continue
            v = p[model]
            pairs.append(
                dict(
                    r,
                    minutes=v["minutes"],
                    a=v["a"],
                    m=v["m"],
                    **{f"p{k}": v["prob"][f"{k}+"] for k in range(1, 8)},
                )
            )
        require(len(pairs) > 0)
        scores.append(
            dict(
                model=model,
                n=len(pairs),
                **dict(zip(KEYS, metrics(np.array([stats(pairs)]))[0], strict=True)),
            )
        )
    require(not (folder / "scores.csv").exists())
    with (folder / "outcomes.csv").open("x", newline="") as f:
        w = csv.DictWriter(
            f, ["id", "nba_id", "player", "team", "game", "result", "actual_minutes", "ya", "ym"]
        )
        w.writeheader()
        w.writerows(rows)
    write(folder / "scores.csv", scores)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
