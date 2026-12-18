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


def player_key(name):
    """Convert an explicit surname-first listing to the NHL roster order."""
    if name.count(",") == 1:
        family, given = (part.strip() for part in name.split(","))
        if family and given:
            name = f"{given} {family}"
    return normalize(name)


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
            names[str(pid)][player_key(name)] = name.strip()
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
message details success metadata errors errorCode error_code
""".split()
)


# Only documented codes may cross the diagnostic boundary. Arbitrary strings
# in code fields can be request echoes, identifiers or credentials.
_PROVIDER_CODES = frozenset(
    """
RESTRICTED_ACCESS MISSING_PARAMETER MISSING_PARAMETERS INVALID_PARAMETER
MISSING_LANGUAGE NOT_FOUND FIXTURE_NOT_FOUND INVALID_API_KEY MISSING_API_KEY
REQUEST_LIMIT_EXCEEDED RATE_LIMITED TOO_MANY_BOOKMAKERS PAYMENT_ERROR
MAINTENANCE INTERNAL_ERROR
""".split()
)


def provider_code(payload):
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, dict):
        candidate = error.get("code")
    else:
        candidate = payload.get("errorCode", payload.get("error_code", payload.get("code", error)))
    if candidate is None:
        return None
    if isinstance(candidate, str) and candidate in _PROVIDER_CODES:
        return candidate
    return "UNRECOGNIZED_CODE"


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


def directory(data, *, include_participants=False):
    """Accept explicit player IDs only. Never infer IDs from list positions or teams."""
    if isinstance(data, dict) and "participants" in data:
        participants = data["participants"]
        if not isinstance(participants, dict):
            raise ValueError
        memberships = defaultdict(set)
        pairs = []
        for team_id, participant in participants.items():
            players = participant.get("players") if isinstance(participant, dict) else None
            if not isinstance(players, list):
                continue
            for player in players:
                if not isinstance(player, dict):
                    continue
                pid, name = player.get("playerId"), player.get("playerName")
                if type(pid) not in (int, str) or not str(pid).isdecimal() or int(pid) <= 0:
                    continue
                if not isinstance(name, str) or not normalize(name):
                    continue
                pid = str(pid)
                pairs.append((pid, name))
                memberships[pid].add(str(team_id))
        # The same player may appear on several rosters. Keep every membership
        # for fixture-specific matching, but never pick between conflicting names.
        names = _unique(pairs)
        if include_participants:
            return {
                pid: {"name": name, "participantIds": sorted(memberships[pid])}
                for pid, name in names.items()
            }
        return names

    if isinstance(data, dict) and "players" in data:
        data = data["players"]
    if isinstance(data, list):
        items = ((None, p) for p in data)
    elif isinstance(data, dict):
        items = data.items()
    else:
        raise ValueError
    pairs = []
    for pid, player in items:
        if isinstance(player, dict):
            explicit = player.get("playerId")
            if explicit is not None:
                if pid is not None and str(pid) != str(explicit):
                    continue
                pid = explicit
            player = player.get("playerName") or player.get("name")
        pairs.append((pid, player))
    result = _unique(pairs)
    if data and not result:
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
