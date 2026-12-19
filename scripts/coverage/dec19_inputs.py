"""Offline, sequential collection. Use a fresh directory for each new issue."""

import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from availability import norm, parse
from feeds import BINS, feeds, get

TEAMS = dict(
    zip(
        "POR CHA ORL ATL CHI DAL LAL DEN".split(),
        [
            1610612757,
            1610612766,
            1610612753,
            1610612737,
            1610612741,
            1610612742,
            1610612747,
            1610612743,
        ],
    )
)
LOG = "https://stats.nba.com/stats/leaguegamelog?Counter=0&DateFrom=&DateTo=12%2F18%2F2026&Direction=DESC&LeagueID=00&PlayerOrTeam=P&Season=2026-27&SeasonType=Regular+Season&Sorter=DATE"


def rows(path, **params):
    doc = json.loads(path.read_bytes())
    if any(str(doc["parameters"][k]) != str(v) for k, v in params.items()):
        raise ValueError(path.name)
    block = doc["resultSets"][0]
    return [dict(zip(block["headers"], r, strict=True)) for r in block["rowSet"]]


def totals(games):
    return [len(games), sum(g["FG3A"] for g in games), sum(g["FG3M"] for g in games)]


def partition(groups, box, size):
    if (
        not groups
        or not box[1]
        or any(g["GP"] != box[0] or not 0 <= g["FG3M"] <= g["FG3A"] for g in groups.values())
    ):
        return None
    if totals(list(groups.values()))[1:] != box[1:]:
        return None
    return [[groups.get(i, {}).get(k, 0) for k in ("FG3A", "FG3M")] for i in range(size)]


def build(root, url):
    if not re.fullmatch(
        r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_2026-12-(18|19)_\d\d_\d\d[AP]M\.pdf",
        url,
    ):
        raise ValueError("official report required")
    pdf = root / "report.pdf"
    get(pdf, url)
    meta = json.loads(pdf.with_suffix(".meta").read_bytes())
    stamp, states, report = parse(
        subprocess.check_output(["pdftotext", "-layout", pdf, "-"], text=True)
    )
    if (
        meta["url"] != url
        or not url.endswith(stamp.strftime("%Y-%m-%d_%I_%M%p.pdf"))
        or stamp > datetime.fromisoformat(meta["received"])
    ):
        raise ValueError("report timestamp")
    ids = {}
    players = {}
    for team, tid in TEAMS.items():
        path = root / (team + ".json")
        get(
            path,
            f"https://stats.nba.com/stats/commonteamroster?LeagueID=00&Season=2026-27&TeamID={tid}",
        )
        for r in rows(path, TeamID=tid, Season="2026-27"):
            pid = str(r["PLAYER_ID"])
            key = team, norm(r["PLAYER"])
            if key in ids or pid in players or not pid.isdecimal():
                raise ValueError("ambiguous roster")
            ids[key] = pid
            players[pid] = dict(team=team, splits={})
    for team, name, status in report:
        pid = ids[team, norm("Yang Hansen" if (team, name) == ("POR", "Hansen Yang") else name)]
        if "status" in players[pid] or states[team] != "submitted":
            raise ValueError("ambiguous report")
        players[pid]["status"] = status
    get(root / "league.json", LOG)
    history = defaultdict(list)
    seen = set()
    for r in rows(
        root / "league.json", Season="2026-27", DateTo="12/18/2026", SeasonType="Regular Season"
    ):
        pid = str(r["PLAYER_ID"])
        gid = r["GAME_ID"]
        if (
            (gid, pid) in seen
            or not gid.startswith("00226")
            or r["GAME_DATE"] >= "2026-12-19"
            or not 0 <= r["FG3M"] <= r["FG3A"]
        ):
            raise ValueError("invalid log")
        seen.add((gid, pid))
        if pid in players and r["MIN"] > 0:
            history[pid].append(r)
    if len({gid for gid, _ in seen}) != 410:
        raise ValueError("incomplete season through Dec 18")
    for pid, h in history.items():
        h.sort(key=lambda r: r["GAME_DATE"], reverse=True)
        players[pid]["samples"] = {
            "season": totals(h),
            **{str(n): totals(h[:n]) for n in (5, 10, 15)},
        }
    feeds(root, ["12/18/2026"])
    for field, bins in BINS.items():
        groups = defaultdict(dict)
        for i, label in enumerate(bins):
            path = root / f"12-18-2026-{field}-{i}.json"
            for r in rows(
                path,
                Season="2026-27",
                DateTo="12/18/2026",
                LastNGames=0,
                PerMode="Totals",
                **{field: label},
            ):
                pid = str(r["PLAYER_ID"])
                if pid in history and players[pid]["team"] == r["PLAYER_LAST_TEAM_ABBREVIATION"]:
                    if i in groups[pid]:
                        raise ValueError("duplicate bin")
                    groups[pid][i] = r
        for pid, g in groups.items():
            split = partition(g, totals(history[pid]), len(bins))
            if split:
                players[pid]["splits"][field] = split
    sources = {}
    for path in sorted([pdf, *root.glob("*.json")]):
        info = json.loads(path.with_suffix(".meta").read_bytes())
        if datetime.fromisoformat(info["received"]) >= datetime.fromisoformat(
            "2026-12-19T18:00:00-05:00"
        ):
            raise ValueError("past first tip")
        sources[path.name] = [info["received"], hashlib.sha256(path.read_bytes()).hexdigest()]
    return dict(
        day="2026-12-19",
        issued=stamp.isoformat(),
        report=url,
        states=states,
        players=players,
        bins=BINS,
        sources=sources,
    )


if __name__ == "__main__":
    result = build(Path(sys.argv[1]), sys.argv[2])
    Path(sys.argv[3]).write_text(json.dumps(result, sort_keys=True, indent=1) + "\n")
