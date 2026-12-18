"""Read-only NHL research using https://oddspapi.io/docs/get-historical-odds."""

import asyncio
import gzip
import hashlib
import json
import math
import os
import re
import time
from collections import OrderedDict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
from threading import Lock
from urllib.parse import urlencode

from . import nhl_results

BOOKS = ("fanatics", "fanduel", "draftkings")
LEAGUE = {"sportId": 15, "tournamentId": 234, "statusId": 2}
_lock = Lock()
_next_call = {}
_cache = OrderedDict()
_identity_cache = OrderedDict()


class ResearchError(Exception):
    """Only fixed public status codes may be returned to callers."""

    def __init__(self, reason, status=None, provider_code=None, schema=None):
        super().__init__(reason)
        self.status = status
        self.provider_code = provider_code
        self.schema = schema


def _fetch(endpoint, params, key):
    # No redirects or request URL logs. The query contains the credential.
    with closing(HTTPSConnection("api.oddspapi.io", timeout=30)) as conn:
        conn.set_debuglevel(0)
        conn.request("GET", f"/v4/{endpoint}?" + urlencode(dict(params, apiKey=key)))
        response = conn.getresponse()
        if response.status != 200:
            code = schema = None
            if endpoint in ("players", "odds"):
                try:
                    body = json.loads(response.read(8192))
                    code = nhl_results.provider_code(body)
                    schema = nhl_results.response_shape(body)
                except (ValueError, TypeError, HTTPException, OSError, RecursionError):
                    pass
            reason = {
                400: "invalid_parameters",
                401: "unauthorized",
                403: "forbidden",
                404: "not_found",
                429: "rate_limited",
            }.get(response.status, "service_error")
            if endpoint not in ("players", "odds") and response.status in (400, 404):
                reason = "service_error"
            if code == "REQUEST_LIMIT_EXCEEDED":
                reason = "quota_exhausted"
            raise ResearchError(reason, response.status, code, schema)
        try:
            return json.loads(response.read())
        except (ValueError, OSError, HTTPException) as exc:
            if endpoint not in ("players", "odds"):
                raise
            if isinstance(exc, ValueError):
                reason = "invalid_json"
            elif isinstance(exc, TimeoutError):
                reason = "timeout"
            else:
                reason = "connection_error"
            raise ResearchError(reason, response.status) from None


def _get(endpoint, params, key, diagnostic=None):
    # Serialize cache misses, including simultaneous requests for the same game.
    identity = (hashlib.sha256(key.encode()).digest(), endpoint, urlencode(params))
    historical = endpoint == "historical-odds"
    with _lock:
        now = time.monotonic()
        if identity in _cache:
            expires, compressed = _cache.pop(identity)
            if expires > now:
                _cache[identity] = (expires, compressed)
                if diagnostic is not None:
                    diagnostic["cacheHit"] = True
                cached = json.loads(gzip.decompress(compressed))
                if endpoint in ("players", "odds"):
                    if diagnostic is not None:
                        diagnostic["responseSchema"] = cached["schema"]
                        if cached.get("providerCode"):
                            diagnostic["providerCode"] = cached["providerCode"]
                    return cached["names"]
                return cached
        delay = _next_call.get(endpoint, 0) - now
        if delay > 0:
            time.sleep(delay)
        try:
            data = _fetch(endpoint, params, key)
            if diagnostic is not None:
                diagnostic["httpStatus"] = 200
        finally:
            _next_call[endpoint] = time.monotonic() + (5 if historical else 0.5)
        if endpoint in ("players", "odds"):
            schema = nhl_results.response_shape(data)
            code = nhl_results.provider_code(data)
            if diagnostic is not None:
                diagnostic["responseSchema"] = schema
                if code:
                    diagnostic["providerCode"] = code
        if endpoint == "players":
            try:
                if key in json.dumps(data, ensure_ascii=False):
                    raise ResearchError("invalid_response")
                data = nhl_results.directory(data, include_participants=True)
            except ValueError:
                raise ResearchError("invalid_player_directory") from None
        elif historical:
            if data["fixtureId"] != params["fixtureId"] or not isinstance(data["bookmakers"], dict):
                raise ResearchError("invalid_response")
        elif endpoint in ("fixture", "odds", "settlements"):
            if not isinstance(data, dict) or data.get("fixtureId") != params["fixtureId"]:
                raise ResearchError("invalid_response")
        elif not isinstance(data, list):
            raise ResearchError("invalid_response")
        raw = json.dumps(data, ensure_ascii=False)
        if key in raw:
            raise ResearchError("invalid_response")
        if endpoint == "odds":
            if not isinstance(data.get("bookmakerOdds"), dict):
                raise ResearchError("missing_bookmaker_odds")
            data = nhl_results.identities(data)
        if endpoint in ("players", "odds"):
            raw = json.dumps({"names": data, "schema": schema, "providerCode": code})
        ttl = 259200 if historical or endpoint in ("players", "odds", "settlements") else 900
        _cache[identity] = (time.monotonic() + ttl, gzip.compress(raw.encode(), compresslevel=1))
        while len(_cache) > 16:
            _cache.popitem(last=False)
        return data


def _utc(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError
    return stamp.astimezone(timezone.utc)


def _completed(game):
    return all(game[k] == v for k, v in LEAGUE.items()) and _utc(
        game.get("trueStartTime") or game["startTime"]
    ) < datetime.now(timezone.utc)


def _fixture(game):
    return {
        k: game.get(k)
        for k in (
            *LEAGUE,
            "fixtureId",
            "startTime",
            "trueStartTime",
            "participant1Id",
            "participant2Id",
            "participant1Name",
            "participant2Name",
            "hasOdds",
        )
    }


def fixtures(key, start_date, days=1):
    try:
        start = date.fromisoformat(start_date)
        if not 1 <= days <= 9:
            raise ValueError
        end = start + timedelta(days=days)
    except (ValueError, OverflowError):
        raise ResearchError("invalid_date_range") from None
    games = _get(
        "fixtures", {**LEAGUE, "from": f"{start}T00:00:00Z", "to": f"{end}T00:00:00Z"}, key
    )
    return {
        "fixtures": sorted(
            (
                _fixture(g)
                for g in games
                if _completed(g) and start <= _utc(g["startTime"]).date() < end
            ),
            key=lambda g: g["startTime"],
        )
    }


def markets(key):
    rows = _get("markets", {"language": "en"}, key)
    return {
        "markets": [
            {k: m[k] for k in ("marketId", "marketName", "marketType", "period", "outcomes")}
            for m in rows
            if m["sportId"] == 15 and m["marketType"] == "players-anytimegoalscorer"
        ]
    }


def _last(entries, cutoff):
    latest = None
    count = 0
    for row in entries:
        if (
            row.get("active") is not True
            or row.get("live")
            or row.get("isLive")
            or row.get("inPlay")
        ):
            continue
        price = row.get("price")
        if type(price) not in (int, float) or not math.isfinite(price) or price <= 1:
            continue
        stamp = _utc(row["createdAt"])
        if stamp >= cutoff:
            continue
        count += 1
        if latest is None or stamp > latest[0]:
            latest = (stamp, row)
    return count, latest[1] if latest else None


def _extract(game, catalog, books, history):
    source = "trueStartTime" if game.get("trueStartTime") else "startTime"
    cutoff = _utc(game[source])
    observations = []
    coverage = {}
    for book in books:
        returned = history["bookmakers"].get(book)
        offered = returned["markets"] if returned is not None else {}
        stats = coverage[book] = {
            "returned": returned is not None,
            "totalMarketsReturned": len(offered),
            "marketIds": [],
            "activePregameUpdates": 0,
            "observationCount": 0,
        }
        for market in catalog:
            mid = str(market["marketId"])
            if mid not in offered:
                continue
            stats["marketIds"].append(mid)
            names = {str(o["outcomeId"]): o["outcomeName"] for o in market["outcomes"]}
            for oid, outcome in offered[mid]["outcomes"].items():
                for pid, entries in outcome["players"].items():
                    if not pid.isdecimal() or int(pid) == 0:
                        continue
                    count, row = _last(entries, cutoff)
                    if row is None:
                        continue
                    stats["activePregameUpdates"] += count
                    stats["observationCount"] += 1
                    observations.append(
                        {
                            "bookmaker": book,
                            "marketId": mid,
                            "outcomeId": oid,
                            "outcomeName": names.get(oid),
                            "playerId": pid,
                            "createdAt": row["createdAt"],
                            "decimalPrice": row["price"],
                        }
                    )
    return {
        "fixture": _fixture(game),
        "cutoffSource": source,
        "cutoff": game[source],
        "markets": catalog,
        "coverage": coverage,
        "observationCount": len(observations),
        "observations": observations,
    }


def research_records(key, game, books):
    catalog = [m for m in markets(key)["markets"] if m["period"] == "fulltime"]
    if not catalog:
        raise ResearchError("full_game_market_not_found")
    history = _get(
        "historical-odds",
        {"fixtureId": game["fixtureId"], "bookmakers": ",".join(sorted(books))},
        key,
    )
    result = _extract(game, catalog, books, history)
    records = enrich(key, result)
    result["identityLookup"]["historySchema"] = nhl_results.response_shape(history)
    return result, records


def _research(key, game, books):
    return research_records(key, game, books)[0]


def _names(key, fixture_id, ids, errors=None, diagnostics=None, memberships=None):
    scope = hashlib.sha256(key.encode()).digest()
    with _lock:
        now = time.monotonic()
        identities = {
            pid: identity
            for pid in ids
            for expires, identity in [_identity_cache.get((scope, pid), (0, None))]
            if expires > now
        }
    attempts = []
    if diagnostics is not None:
        diagnostics.update(requested=len(ids), cached=len(identities), attempts=attempts)
    failure = None
    sources = (
        ("players", {"sportId": LEAGUE["sportId"], "language": "en"}),
        ("odds", {"fixtureId": fixture_id, "verbosity": 3, "language": "en"}),
    )
    for endpoint, params in sources:
        missing = ids - identities.keys()
        if not missing:
            break
        attempt = dict(endpoint="/v4/" + endpoint, httpStatus=None, cacheHit=False, resolved=0)
        attempts.append(attempt)
        try:
            fetched = _get(endpoint, params, key, diagnostic=attempt)
        except LOOKUP_ERRORS as exc:
            if isinstance(exc, ResearchError):
                failure = str(exc)
                attempt["httpStatus"] = exc.status or attempt["httpStatus"]
                if exc.schema is not None:
                    attempt["responseSchema"] = exc.schema
                if exc.provider_code:
                    attempt["providerCode"] = exc.provider_code
            elif isinstance(exc, TimeoutError):
                failure = "timeout"
            elif isinstance(exc, (OSError, HTTPException)):
                failure = "connection_error"
            else:
                failure = "invalid_identity_response"
            attempt["reason"] = failure
            if failure in ("unauthorized", "rate_limited", "quota_exhausted"):
                break
            continue
        attempt["availableNames"] = len(fetched)
        new = {pid: fetched[pid] for pid in missing if pid in fetched}
        attempt["resolved"] = len(new)
        if len(new) < len(missing):
            attempt["reason"] = "missing_player_ids" if fetched else "no_player_names"
        with _lock:
            for pid, identity in new.items():
                _identity_cache[scope, pid] = (now + 259200, identity)
            while len(_identity_cache) > 10000:
                _identity_cache.popitem(last=False)
        identities.update(new)
    if diagnostics is not None:
        diagnostics.update(resolved=len(identities), unresolved=len(ids) - len(identities))
    if len(identities) < len(ids) and failure:
        if errors is None:
            raise ResearchError(failure)
        errors.append(failure)
    names = {}
    for pid, identity in identities.items():
        if isinstance(identity, dict):
            names[pid] = identity["name"]
            if memberships is not None:
                memberships[pid] = identity["participantIds"]
        else:
            names[pid] = identity
    return names


LOOKUP_ERRORS = (
    ResearchError,
    OSError,
    HTTPException,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
)


def enrich(key, result):
    game = result["fixture"]
    rows = result["observations"]
    names, records, memberships = {}, {}, {}
    result["nhlGameId"] = None
    result["lookupErrors"] = []
    result["identityLookup"] = {}
    if rows:
        names = _names(
            key,
            game["fixtureId"],
            {r["playerId"] for r in rows},
            result["lookupErrors"],
            result["identityLookup"],
            memberships,
        )
        if game.get("participant1Name") and game.get("participant2Name"):
            try:
                result["nhlGameId"], records = nhl_results.game_records(game)
            except LOOKUP_ERRORS:
                result["lookupErrors"].append("nhl_lookup_failed")
    teams = {
        str(game[f"participant{i}Id"]): game[f"participant{i}Name"]
        for i in (1, 2)
        if game.get(f"participant{i}Id") is not None and game.get(f"participant{i}Name")
    }
    identity = {"resolved": 0, "unresolved": 0}
    name_stage = {"matched": 0, "notFoundOrAmbiguous": 0}
    team_stage = {"verified": 0, "missingMembership": 0, "conflict": 0, "unverified": 0}
    result["matchingStages"] = {"identity": identity, "name": name_stage, "team": team_stage}
    for row in rows:
        pid = row["playerId"]
        name = names.get(pid)
        record = records.get(nhl_results.player_key(name)) if name else None
        candidates = teams.keys() & set(memberships.get(pid, ()))
        identity["resolved" if name else "unresolved"] += 1
        if name:
            name_stage["matched" if record else "notFoundOrAmbiguous"] += 1
        if record:
            if not teams:
                # Older fixture payloads lack participant IDs. Check the NHL game team.
                fixture_teams = {
                    nhl_results.normalize(game[f"participant{i}Name"])
                    for i in (1, 2)
                    if game.get(f"participant{i}Name")
                }
                if nhl_results.normalize(record["teamName"]) in fixture_teams:
                    team_stage["verified"] += 1
                else:
                    team_stage["unverified"] += 1
                    record = None
            elif not candidates:
                team_stage["missingMembership"] += 1
                record = None
            else:
                candidates = {
                    tid
                    for tid in candidates
                    if nhl_results.normalize(teams[tid])
                    == nhl_results.normalize(record["teamName"])
                }
                if len(candidates) == 1:
                    team_stage["verified"] += 1
                else:
                    team_stage["conflict"] += 1
                    record = None
        row.update(
            playerName=name,
            teamName=record["teamName"] if record else None,
            nhlPlayerId=record["nhlPlayerId"] if record else None,
            participantId=next(iter(candidates)) if len(candidates) == 1 else None,
        )
    result["identityLookup"]["matchedObservations"] = sum(
        r["nhlPlayerId"] is not None for r in rows
    )
    return records


def historical(key, fixture_id, bookmakers):
    books = BOOKS if bookmakers is None else bookmakers
    if (
        not 1 <= len(books) <= 3
        or len(set(books)) != len(books)
        or any(not re.fullmatch(r"[a-z0-9_.+-]+", b) for b in books)
    ):
        raise ResearchError("invalid_bookmakers")
    return _research(key, completed_fixture(key, fixture_id), books)


def completed_fixture(key, fixture_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", fixture_id):
        raise ResearchError("invalid_fixture_id")
    game = _get("fixture", {"fixtureId": fixture_id}, key)
    if not _completed(game):
        raise ResearchError("not_completed_nhl_fixture")
    return game


def diagnostic(key, start_date):
    games = fixtures(key, start_date, 7)["fixtures"]
    if not games:
        raise ResearchError("no_completed_nhl_fixture")
    game = next((g for g in games if g["hasOdds"]), games[0])
    return _research(key, game, BOOKS)


async def run(operation, *args):
    key = os.getenv("ODDSPAPI_API_KEY", "").strip()
    if not key:
        return {"status": "missing_key"}
    try:
        result = await asyncio.to_thread(operation, key, *args)
        return {"status": "ok", **result}
    except ResearchError as exc:
        return {"status": str(exc)}
    except (OSError, HTTPException):
        return {"status": "connection_error"}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return {"status": "invalid_response"}
