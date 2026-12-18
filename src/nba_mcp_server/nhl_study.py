"""Paper-only scoring of settled full-game anytime scorer Yes observations."""

import hashlib
import math
import time
from collections import Counter, OrderedDict, defaultdict
from copy import deepcopy
from datetime import date, timedelta
from threading import Lock

from . import nhl, nhl_results


def band(price):
    # Nearest integer American quote; use the original decimal price for scoring.
    if price < 2:
        return "negative"
    american = round((price - 1) * 100)
    for lower, upper in ((100, 199), (200, 299), (300, 499), (500, 999)):
        if american <= upper:
            return f"+{lower} to +{upper}"
    return "+1000+"


def _scores(samples):
    n = len(samples)
    if not n:
        return dict(
            count=0,
            impliedProbability=None,
            scoringFrequency=None,
            brierScore=None,
            logLoss=None,
            calibrationError=None,
        )
    predicted = sum(p for p, y in samples) / n
    actual = sum(y for p, y in samples) / n
    return dict(
        count=n,
        impliedProbability=predicted,
        scoringFrequency=actual,
        brierScore=sum((p - y) ** 2 for p, y in samples) / n,
        logLoss=-sum(math.log(p) if y else math.log1p(-p) for p, y in samples) / n,
        calibrationError=abs(predicted - actual),
    )


def metrics(rows):
    grouped = defaultdict(list)
    for price, y in rows:
        grouped[band(price)].append((1 / price, y))
    overall = _scores([sample for group in grouped.values() for sample in group])
    bins = {label: _scores(samples) for label, samples in grouped.items()}
    overall["byAmericanOdds"] = bins
    overall["expectedCalibrationError"] = (
        sum(b["count"] * b["calibrationError"] for b in bins.values()) / len(rows) if rows else None
    )
    return overall


def grade(rows, records, settlements):
    samples = defaultdict(list)
    excluded = Counter()
    matches = defaultdict(set)
    for row in rows:
        if row["nhlPlayerId"]:
            matches[row["nhlPlayerId"]].add(row["playerId"])
    for r in rows:
        pid = r["playerId"]
        player = records.get(nhl_results.player_key(r["playerName"] or ""))
        if (r["outcomeName"] or "").casefold() != "yes":
            excluded["nonYes"] += 1
        elif (
            not player
            or r["nhlPlayerId"] != player["nhlPlayerId"]
            or len(matches[player["nhlPlayerId"]]) != 1
        ):
            excluded["unmatched"] += 1
        elif not player["played"]:
            excluded["noIceTime"] += 1
        elif type(player["goals"]) is not int or player["goals"] < 0:
            excluded["missingGoals"] += 1
        else:
            result = settlements
            for field in (r["marketId"], "outcomes", r["outcomeId"], "players", pid, "result"):
                result = result.get(field) if isinstance(result, dict) else None
            scored = int(player["goals"] > 0)
            if result not in ("WIN", "LOSE"):
                excluded["voidOrUnconfirmed"] += 1
            elif (result == "WIN") != bool(scored):
                excluded["conflictingResult"] += 1
            else:
                samples[r["bookmaker"]].append((r["decimalPrice"], scored))
    return samples, excluded


def select_games(key, start_date, count, fixture_id):
    if count not in (1, 10, 50, 100):
        raise nhl.ResearchError("invalid_game_count")
    if fixture_id:
        if count != 1 or start_date:
            raise nhl.ResearchError("provide_fixture_or_date")
        return [nhl.completed_fixture(key, fixture_id)]
    if not start_date:
        raise nhl.ResearchError("provide_fixture_or_date")
    games = {}
    for i in range(12):
        batch = nhl.fixtures(key, start_date, 9)["fixtures"]
        for g in batch:
            games[g["fixtureId"]] = g
            if len(games) == count:
                return list(games.values())
        start_date = (date.fromisoformat(start_date) + timedelta(days=9)).isoformat()
    return list(games.values())


# Keep compact graded samples for repeat studies even after large raw bodies expire
# from the smaller in-memory response cache.
_grades = OrderedDict()
_grade_lock = Lock()


def _game(key, game, detail):
    fid = game["fixtureId"]
    cache_key = (
        hashlib.sha256(key.encode()).digest(),
        fid,
        game.get("trueStartTime"),
        game["startTime"],
    )
    with _grade_lock:
        cached = _grades.get(cache_key)
        if cached and cached[0] > time.monotonic():
            info, graded, rejected = cached[1]
            return dict(info, studyCacheHit=True), graded, rejected
    data, records = nhl.research_records(key, game, nhl.BOOKS)
    detail.update(
        nhlGameId=data["nhlGameId"],
        prices=data["observationCount"],
        lookupErrors=data["lookupErrors"],
        identityLookup=data.get("identityLookup", {}),
        matchingStages=data.get("matchingStages", {}),
    )
    matched = any(r["nhlPlayerId"] for r in data["observations"])
    settlement = {"status": "no_matches", "included": 0}
    detail["matchingStages"]["settlement"] = settlement
    for error in data["lookupErrors"]:
        # A permission error on the optional odds endpoint is not a denial
        # from settlements. Global authentication and quota failures still stop requests.
        if error in ("rate_limited", "unauthorized", "quota_exhausted") or (
            error == "forbidden" and not matched
        ):
            settlement["status"] = "blocked"
            raise nhl.ResearchError(error)
    settlements = {}
    if matched:
        settlement["status"] = "lookup_failed"
        settlements = nhl._get("settlements", {"fixtureId": fid}, key)["markets"]
        if not isinstance(settlements, dict):
            raise nhl.ResearchError("invalid_response")
        settlement["status"] = "checked"
    graded, rejected = grade(data["observations"], records, settlements)
    settlement.update(included=sum(map(len, graded.values())), excluded=dict(rejected))
    info = dict(detail, included=settlement["included"])
    result = info, graded, rejected
    if not data["lookupErrors"] and (info["included"] or not info["prices"]):
        with _grade_lock:
            _grades[cache_key] = (time.monotonic() + 259200, result)
            while len(_grades) > 256:
                _grades.popitem(last=False)
    return result


def _compact_schemas(details):
    """Keep one sample per endpoint and failure reason without modifying cached grades."""
    seen = set()
    for game in details:
        if "identityLookup" not in game:
            continue
        lookup = game["identityLookup"] = deepcopy(game["identityLookup"])
        if "historySchema" in lookup:
            if "history" in seen:
                del lookup["historySchema"]
            seen.add("history")
        for attempt in lookup.get("attempts", []):
            if "responseSchema" in attempt:
                key = (attempt["endpoint"], attempt.get("reason"))
                if key in seen:
                    del attempt["responseSchema"]
                seen.add(key)


def study(key, start_date=None, game_count=1, fixture_id=None):
    games = select_games(key, start_date, game_count, fixture_id)
    totals = defaultdict(list)
    exclusions = Counter()
    details = []
    for game in games:
        fid = game["fixtureId"]
        detail = {"fixtureId": fid}
        details.append(detail)
        try:
            info, graded, rejected = _game(key, game, detail)
            detail.update(info)
            exclusions.update(rejected)
            for book, rows in graded.items():
                totals[book].extend(rows)
        except nhl.LOOKUP_ERRORS as exc:
            detail["error"] = str(exc) if isinstance(exc, nhl.ResearchError) else "lookup_failed"
            if detail["error"] in ("rate_limited", "unauthorized", "forbidden", "quota_exhausted"):
                break
    if len(details) > 1:
        _compact_schemas(details)
    return dict(
        paperOnly=True,
        requestedGames=game_count,
        gamesProcessed=sum("included" in g for g in details),
        gamesWithSamples=sum(bool(g.get("included")) for g in details),
        games=details,
        excluded=dict(exclusions),
        sportsbooks={book: metrics(totals[book]) for book in nhl.BOOKS},
    )
