"""Join OddsPapi prop identities to official game-day NHL records."""

import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from threading import Lock
from zoneinfo import ZoneInfo

import httpx

_nhl_lock = Lock()


@lru_cache(maxsize=384)
def _public(path):
    # No OddsPapi headers, credentials or user-provided URLs on the NHL client.
    with _nhl_lock:
        time.sleep(0.3)
        try:
            response = httpx.get("https://api-web.nhle.com/v1/" + path, timeout=20)
            response.raise_for_status()
        except httpx.HTTPError:
            raise OSError("nhl_unavailable") from None
        data = response.json()
        if path.endswith("/play-by-play"):
            return {"id": data["id"], "rosterSpots": data["rosterSpots"]}
        return data


def normalize(name):
    text = unicodedata.normalize("NFKD", name.casefold())
    return "".join(c for c in text if c.isalnum())


def identities(data):
    """Keep only unambiguous player names from /v4/odds, across all markets."""
    names = defaultdict(dict)
    for book in data["bookmakerOdds"].values():
        for market in book["markets"].values():
            for outcome in market["outcomes"].values():
                for pid, player in outcome["players"].items():
                    name = player.get("playerName")
                    if pid != "0" and isinstance(name, str) and normalize(name):
                        names[pid][normalize(name)] = name.strip()
    return {pid: next(iter(values.values())) for pid, values in names.items() if len(values) == 1}


def _team(team):
    return team["placeName"]["default"] + " " + team["commonName"]["default"]


def _stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def game_records(game):
    start = _stamp(game["startTime"])
    day = start.astimezone(ZoneInfo("America/New_York")).date()
    teams = {normalize(game[f"participant{i}Name"]) for i in (1, 2)}
    candidates = []
    for g in _public(f"score/{day}")["games"]:
        if g["gameState"] not in ("OFF", "FINAL") or _stamp(g["startTimeUTC"]) != start:
            continue
        if all(
            any(name.endswith(normalize(g[side]["name"]["default"])) for name in teams)
            for side in ("homeTeam", "awayTeam")
        ):
            candidates.append(g["id"])
    if len(candidates) != 1:
        return None, {}
    gid = candidates[0]
    box = _public(f"gamecenter/{gid}/boxscore")
    if (
        box["id"] != gid
        or box["gameState"] not in ("OFF", "FINAL")
        or _stamp(box["startTimeUTC"]) != start
        or {normalize(_team(box[side])) for side in ("homeTeam", "awayTeam")} != teams
    ):
        return None, {}
    pbp = _public(f"gamecenter/{gid}/play-by-play")
    if pbp["id"] != gid:
        return None, {}
    return gid, skaters(box, pbp)


def skaters(box, pbp):
    roster = {(p["teamId"], p["playerId"]): p for p in pbp["rosterSpots"]}
    found = defaultdict(list)
    for side in ("homeTeam", "awayTeam"):
        team = box[side]
        for position in ("forwards", "defense"):
            for row in box["playerByGameStats"][side][position]:
                person = roster.get((team["id"], row["playerId"]))
                if not person:
                    continue
                name = person["firstName"]["default"] + " " + person["lastName"]["default"]
                toi = row.get("toi") or ""
                played = bool(re.fullmatch(r"\d+:[0-5]\d", toi) and int(toi.replace(":", "")) > 0)
                found[normalize(name)].append(
                    dict(
                        nhlPlayerId=row["playerId"],
                        teamName=_team(team),
                        played=played,
                        goals=row.get("goals"),
                    )
                )
    return {name: rows[0] for name, rows in found.items() if len(rows) == 1}
