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


def _unique(pairs):
    names = defaultdict(dict)
    for pid, name in pairs:
        if (
            isinstance(pid, (str, int))
            and str(pid).isdecimal()
            and int(pid) > 0
            and isinstance(name, str)
            and normalize(name)
        ):
            names[str(pid)][normalize(name)] = name.strip()
    return {pid: next(iter(values.values())) for pid, values in names.items() if len(values) == 1}


# A field name can itself contain a credential or personally identifying data.
# Only emit fixed schema labels, never record values or dynamic map keys.
_SCHEMA_FIELDS = frozenset(
    """
data result results response items records players player athletes roster teams participants
playerId player_id id playerName player_name name fullName full_name firstName lastName
first_name last_name shortName displayName default en names translations language
teamId teamName participantId participantName sportId tournamentId fixtureId statusId
participant1Id participant2Id participant1Name participant2Name startTime trueStartTime
hasOdds statusName bookmakerOdds bookmakers markets outcomes odds active price createdAt
limit exchangeMeta marketId outcomeId updatedAt pagination page count total error code
changedAt bookmakerChangedAt priceAmerican priceFractional mainLine marketActive suspended
bookmakerIsActive bookmakerFixtureId bookmakerMarketId bookmakerOutcomeId
message details success metadata
""".split()
)


def response_shape(payload):
    """Bound both the depth and the total number of sample fields returned."""
    budget = 80

    def describe(value, depth):
        nonlocal budget
        budget -= 1
        if isinstance(value, dict):
            fields = {}
            for key, child in value.items():
                label = (
                    key
                    if key in _SCHEMA_FIELDS
                    else ("<id>" if str(key).isdecimal() else "<other>")
                )
                if label not in fields:
                    fields[label] = child
                if len(fields) >= 32:
                    break
            shape = {"type": "object", "keys": list(fields)}
            if depth and budget > 0:
                sample = {}
                for label, child in fields.items():
                    if budget <= 0:
                        break
                    sample[label] = describe(child, depth - 1)
                shape["sample"] = sample
            return shape
        if isinstance(value, list):
            shape = {"type": "array", "length": len(value)}
            if value and depth and budget > 0:
                shape["sample"] = describe(value[0], depth - 1)
            return shape
        return {
            str: "string",
            int: "number",
            float: "number",
            bool: "boolean",
            type(None): "null",
        }.get(type(value), "unknown")

    return describe(payload, 10)


def _player_names(record):
    for field in ("playerName", "player_name", "fullName", "full_name", "name"):
        name = record.get(field)
        if isinstance(name, dict):
            name = name.get("en") or name.get("default")
        if isinstance(name, str) and normalize(name):
            yield name
            return
    for first, last in (("firstName", "lastName"), ("first_name", "last_name")):
        parts = [record.get(first), record.get(last)]
        if all(isinstance(s, str) and s.strip() for s in parts):
            yield " ".join(s.strip() for s in parts)
            return


def _directory_pairs(node, depth=0):
    """Only use IDs tied to a player record. Never reuse a team or array index."""
    if depth > 6:
        return
    if isinstance(node, list):
        for record in node:
            if isinstance(record, dict):
                yield from _directory_pairs(record, depth + 1)
        return
    if not isinstance(node, dict):
        return
    for field in ("players", "data", "results", "items", "records"):
        if isinstance(node.get(field), (dict, list)):
            yield from _directory_pairs(node[field], depth + 1)
            return
    if (
        "playerId" in node
        or "player_id" in node
        or ("id" in node and ("playerName" in node or "player_name" in node))
    ):
        yield from _record_pairs(None, node)
        return
    for pid, record in node.items():
        if not str(pid).isdecimal():
            continue
        if isinstance(record, str):
            yield pid, record
        elif isinstance(record, dict):
            if "players" in record:
                yield from _directory_pairs(record["players"], depth + 1)
            else:
                yield from _record_pairs(pid, record)
        elif isinstance(record, list):
            yield from _directory_pairs(record, depth + 1)


def _record_pairs(pid, record):
    ids = {str(record[k]) for k in ("playerId", "player_id") if k in record}
    if pid is not None:
        ids.add(str(pid))
    if "id" in record and ("playerName" in record or "player_name" in record):
        ids.add(str(record["id"]))
    if len(ids) == 1:
        player_id = ids.pop()
        for name in _player_names(record):
            yield player_id, name


def directory(data):
    result = _unique(_directory_pairs(data))
    if not result and data not in ([], {}, {"players": []}, {"players": {}}):
        raise ValueError
    return result


def _values(obj, field):
    value = obj.get(field) if isinstance(obj, dict) else None
    return value.values() if isinstance(value, dict) else ()


def identities(data):
    """One empty or suspended market must not discard the other books' names."""
    return _unique(
        (pid, player.get("playerName"))
        for book in _values(data, "bookmakerOdds")
        for market in _values(book, "markets")
        for outcome in _values(market, "outcomes")
        if isinstance(outcome, dict) and isinstance(outcome.get("players"), dict)
        for pid, player in outcome["players"].items()
        if isinstance(player, dict)
    )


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
