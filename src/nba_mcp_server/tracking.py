"""Verified identity joins and bounded NBA inputs for the original STIG tools."""

import json
import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta

from . import server as s

CODES = {"SA": "SAS", "GS": "GSW", "NY": "NYK", "NO": "NOP", "WSH": "WAS", "UTAH": "UTA"}


def key(name):
    return re.sub("jr$", "", re.sub("[^a-z]", "", unicodedata.normalize("NFKD", name.lower())))


def unpack(block):
    return [dict(zip(block["headers"], r, strict=True)) for r in block["rowSet"]]


async def inputs(season, cutoff):
    end = s._assist_cutoff(cutoff)
    params = dict(
        Counter=0,
        Direction="DESC",
        LeagueID="00",
        PlayerOrTeam="P",
        Season=season,
        SeasonType="Regular Season",
        Sorter="DATE",
        DateFrom="",
        DateTo=end,
    )
    raw = await s.fetch_nba_data(s.NBA_STATS_API + "/leaguegamelog", params)
    logs = defaultdict(list)
    if raw:
        for r in unpack(raw["resultSets"][0]):
            if r["GAME_DATE"] <= cutoff and r["MIN"] > 0:
                logs[str(r["PLAYER_ID"])].append(r)
    params = dict.fromkeys(
        "College Country DraftPick DraftYear Height Weight Conference DateFrom Division GameScope GameSegment Location Outcome PlayerExperience PlayerPosition SeasonSegment ShotClockRange StarterBench VsConference VsDivision".split(),
        "",
    )
    params.update(
        {
            "DateTo": end,
            "DistanceRange": "By Zone",
            "MeasureType": "Base",
            "PerMode": "Totals",
            "LeagueID": "00",
            "Season": season,
            "SeasonType": "Regular Season",
            "LastNGames": 0,
            "Month": 0,
            "OpponentTeamID": 0,
            "PORound": 0,
            "PaceAdjust": "N",
            "Period": 0,
            "PlusMinus": "N",
            "Rank": "N",
            "TeamID": 0,
        }
    )
    raw = await s.fetch_nba_data(s.NBA_STATS_API + "/leaguedashplayershotlocations", params)
    zones = {}
    zone_error = None
    zone_gaps = {}
    try:
        if not raw:
            raise ValueError("NBA shot locations unavailable")
        block = raw.get("resultSets", raw.get("resultSet"))
        if isinstance(block, list):
            block = block[0]
        cat, cols = block["headers"]
        for row in block["rowSet"]:
            group = {"corner": [0, 0], "above": [0, 0]}
            for label in ["Left Corner 3", "Right Corner 3", "Above the Break 3", "Backcourt"]:
                i = cat["columnsToSkip"] + cat["columnSpan"] * cat["columnNames"].index(label)
                if cols["columnNames"][i : i + 2] != ["FGM", "FGA"]:
                    raise ValueError("Unexpected NBA zone schema")
                pair = group["corner" if "Corner" in label else "above"]
                made, attempted = row[i : i + 2]
                if made is None or attempted is None or not 0 <= made <= attempted:
                    zone_gaps[str(row[0])] = f"Missing or invalid zone: {label}"
                    break
                pair[0] += attempted
                pair[1] += made
            else:
                zones[str(row[0])] = group
    except (TypeError, ValueError, IndexError, KeyError) as exc:
        zones = {}
        zone_error = f"shot locations: {exc}"
    return dict(logs=logs, zones=zones, zone_error=zone_error, zone_gaps=zone_gaps)


async def engine(fn, rows, season, cutoff):
    result = json.loads((await fn(rows, season=season, date_to=cutoff))[0].text)
    return result.get("data") or {"error": result.get("error", "No data")}


async def predict(rows, season, cutoff, bulk, *, shooting=False):
    token = s._slate_inputs.set(bulk)
    try:
        ra = {} if shooting else await engine(s.get_stig_slate_rankings, rows, season, cutoff)
        th = await engine(s.get_stig_three_point_slate, rows, season, cutoff)
    finally:
        s._slate_inputs.reset(token)
    if shooting and ("error" in th or "players" not in th):
        raise RuntimeError("Shooting request failed")
    results = {r["player"]: {"minutes": r["minutes"], "missing": {}} for r in rows}
    for stat in ("3PT",) if shooting else ("REB", "AST", "3PT"):
        data = th if stat == "3PT" else ra
        for r in data.get("players" if stat == "3PT" else stat.lower(), []):
            target = results[r["player"]]
            if stat != "3PT":
                target[stat] = dict(
                    mean=r["projection"],
                    source="STIG tracking",
                    season=r["season_chances"],
                    recent=r["recent_chances"],
                    conversion=r["conversion"],
                )
            else:

                def splits(window):
                    return {
                        k: [v["FG3A"], v["FG3M"]] for k, v in r[window + "_distance_splits"].items()
                    }

                target[stat] = dict(
                    mean=r["makes"],
                    adjustments=r["adjustments"],
                    simulations=r["simulations"],
                    source="STIG tracking"
                    if r["volume_source"] == "tracking_cross_checked"
                    else "STIG box-volume fallback",
                    reason=r["fallback_reason"],
                    attempts=r["attempts"],
                    season=r["season_minutes_match"]["attempts"],
                    recent=r["recent_minutes_match"]["attempts"],
                    zones=r["adjustments"].get("shot_zones"),
                    distance=splits("season"),
                    recent_distance=splits("recent"),
                    prob=r["probabilities"],
                    style=r["style_tracking_available"],
                    missing_adjustments=r["missing_adjustments"],
                )
        for pid, target in results.items():
            if stat not in target:
                target["missing"][stat] = next(
                    (
                        x["reason"]
                        for x in data.get("missing", [])
                        if x["player"] == pid and x.get("stat", stat.lower()) == stat.lower()
                    ),
                    data.get("error", "No tracking row"),
                )
    return results


async def attach(output, day, db):
    cutoff = (day - timedelta(days=1)).isoformat()
    year = day.year - int(day.month < 7)
    season = f"{year}-{str(year + 1)[-2:]}"
    bulk = await inputs(season, cutoff)
    if not bulk["logs"]:
        raise ValueError("NBA logs unavailable. Prior snapshot retained. Retry to resume.")
    await identify(output, season, bulk)
    teams = sum(output["games"], [])
    used = set()
    requests = []
    for t in teams:
        for p, r in zip(t["players"], t["scenarios"][0]["rows"], strict=True):
            p.pop("birth", None)
            pid = p.get("nba_id")
            if not pid:
                continue
            if pid in used:
                raise ValueError("Duplicate NBA identity")
            used.add(pid)
            if pid not in bulk["logs"]:
                continue
            factors = t["matchup"]
            requests.append(
                dict(
                    player=pid,
                    minutes=r["MIN"] or 24,
                    reb_factor=factors["REB"],
                    ast_factor=factors["AST"],
                    defense_multiplier=factors["3PT"],
                )
            )
    db.execute("CREATE TABLE IF NOT EXISTS engine_batches(k TEXT PRIMARY KEY,stamp REAL,data TEXT)")
    predictions = {}
    for i in range(0, len(requests), 50):
        rows = requests[i : i + 50]
        k = json.dumps([cutoff, rows], sort_keys=True)
        checkpoint = db.execute("SELECT stamp,data FROM engine_batches WHERE k=?", (k,)).fetchone()
        if checkpoint and time.time() - checkpoint[0] < 900:
            batch = json.loads(checkpoint[1])
        else:
            batch = await predict(rows, season, cutoff, bulk)
            if all(any(stat in p for p in batch.values()) for stat in ("REB", "AST", "3PT")):
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO engine_batches VALUES(?,?,?)",
                        (k, time.time(), json.dumps(batch)),
                    )
        if not any(stat in p for p in batch.values() for stat in ("REB", "AST", "3PT")):
            raise ValueError("NBA engines unavailable. Prior snapshot retained. Retry to resume.")
        predictions.update(batch)
    for t in teams:
        for p in t["players"]:
            p["model"] = predictions.get(
                p.get("nba_id"),
                {
                    "missing": dict.fromkeys(
                        ("REB", "AST", "3PT"),
                        "No NBA minutes through cutoff"
                        if p.get("nba_id")
                        else "Unverified NBA identity",
                    )
                },
            )
            for stat, reason in list(p["model"]["missing"].items()):
                if reason.strip("'").isdigit():
                    p["model"]["missing"][stat] = "Season or recent tracking row unavailable"
            p["fallback"] = {}
            for stat in ("REB", "AST", "3PT"):
                if stat in p["model"]:
                    continue
                p["fallback"][stat] = "ESPN box fallback" if p["games"] else "Missing"
        for scenario in t["scenarios"]:
            for p, r in zip(t["players"], scenario["rows"], strict=True):
                for stat in ("REB", "AST", "3PT"):
                    if stat in p["model"]:
                        r[stat] = round(
                            p["model"][stat]["mean"] * r["MIN"] / p["model"]["minutes"], 3
                        )
    output.update(
        source="NBA Stats + ESPN", cutoff=cutoff, generated=datetime.now().astimezone().isoformat()
    )


async def identify(output, season, bulk):
    teams = sum(output["games"], [])
    index = defaultdict(dict)
    codes = {}
    for pid, log in bulk["logs"].items():
        r = max(log, key=lambda x: x["GAME_DATE"])
        code = r["TEAM_ABBREVIATION"]
        codes[code] = r["TEAM_ID"]
        index[code, key(r["PLAYER_NAME"])][pid] = "NBA game log"
    for t in teams:
        code = CODES.get(t["team"], t["team"])
        if code not in codes:
            continue
        roster = await s.fetch_nba_data(
            s.NBA_STATS_API + "/commonteamroster", dict(TeamID=str(codes[code]), Season=season)
        )
        roster_index = defaultdict(dict)
        if roster:
            for r in unpack(roster["resultSets"][0]):
                if str(r["TeamID"]) == str(codes[code]):
                    roster_index[key(r["PLAYER"])][str(r["PLAYER_ID"])] = "NBA roster"
        for p in t["players"]:
            matches = roster_index[key(p["name"])] or index[code, key(p["name"])]
            if len(matches) == 1:
                p["nba_id"], p["verified_by"] = next(iter(matches.items()))
    # Inactive players may have no team roster or league game log. Require
    # an exact NBA bio name and date-of-birth match before attaching an ID.
    for t in teams:
        for p in t["players"]:
            if p.get("nba_id"):
                continue
            birth = p.get("birth")
            if not birth:
                continue
            candidates = [
                pid
                for pid, name, _ in await s._fetch_player_lookup()
                if key(name) == key(p["name"])
            ]
            if len(candidates) != 1:
                continue
            raw = await s.fetch_nba_data(
                s.NBA_STATS_API + "/commonplayerinfo", {"PlayerID": str(candidates[0])}
            )
            if not raw:
                continue
            for bio in unpack(raw["resultSets"][0]):
                if (
                    key(bio["DISPLAY_FIRST_LAST"]) == key(p["name"])
                    and str(bio["BIRTHDATE"])[:10] == birth
                ):
                    p.update(nba_id=str(bio["PERSON_ID"]), verified_by="NBA bio (team unconfirmed)")


async def shooting_feeds(season, cutoff, recent):
    """Fetch each window once. Missing player bins stay absent even on a totals match."""
    issues = {}

    async def load(split, label, n=0):
        index = {}
        try:
            result = await s.get_three_point_tracking(
                season=season, date_to=cutoff, last_n_games=n, split=split
            )
            response = json.loads(result[0].text)
            data = response.get("data") or {}
            groups = data.get("groups", {})
            distance = split == "Closest Defender"
            if data.get("missing") or len(groups) != (4 if distance else 1):
                issues[label] = str(
                    data.get("missing") or response.get("error") or "missing groups"
                )
            for group, rows in groups.items():
                for row in rows:
                    pid = str(row["PLAYER_ID"])
                    if not pid.isdecimal() or int(pid) <= 0:
                        raise ValueError("invalid tracking identity")
                    a, m, g = (float(row[k]) for k in ("FG3A", "FG3M", "GP"))
                    if not (0 <= m <= a and g > 0 and all(v.is_integer() for v in (a, m, g))):
                        raise ValueError("invalid tracking counts")
                    if distance:
                        bins = index.setdefault(pid, {})
                        if group in bins:
                            raise ValueError(f"duplicate {pid} in {group}")
                        bins[group] = row
                        index.setdefault(row["PLAYER_NAME"].strip().casefold(), bins)
                    else:
                        if pid in index:
                            raise ValueError(f"duplicate {pid}")
                        index[pid] = row
        except Exception as exc:
            issues[label] = f"{type(exc).__name__}: {exc}"
            return {}
        return index

    return (
        await load("Closest Defender", "season"),
        await load("Closest Defender", "recent", recent),
        await load("Catch and Shoot", "catch"),
        await load("Pullups", "pull"),
        issues,
    )


async def context(snapshot, season, cutoff, bulk):
    teams = sum(snapshot["games"], [])
    for team in teams:
        for p in team["players"]:
            pid = str(p.get("nba_id", ""))
            if not re.fullmatch("[1-9][0-9]*", pid):
                p.pop("nba_id", None)
            else:
                p["nba_id"] = pid
    if not any(t.get("opponent") for t in teams):
        return
    params = dict.fromkeys(
        "Conference DateFrom Division GameScope GameSegment Location Outcome PlayerExperience PlayerPosition SeasonSegment ShotClockRange StarterBench VsConference VsDivision".split(),
        "",
    )
    params.update(
        DateTo=s._assist_cutoff(cutoff),
        LastNGames=0,
        LeagueID="00",
        MeasureType="Advanced",
        Month=0,
        OpponentTeamID=0,
        PORound=0,
        PaceAdjust="N",
        PerMode="PerGame",
        Period=0,
        PlusMinus="N",
        Rank="N",
        Season=season,
        SeasonType="Regular Season",
        TeamID=0,
    )
    try:
        raw = await s.fetch_nba_data(s.NBA_STATS_API + "/leaguedashteamstats", params)
        pace = {
            str(r["TEAM_ID"]): float(r["PACE"])
            for r in s._assist_rows(raw, "PACE")
            if 0 < float(r["PACE"]) < 200
        }
    except (TypeError, KeyError, ValueError) as exc:
        for t in teams:
            t["pace_error"] = f"NBA pace: {exc}"
        return
    codes = {
        r["TEAM_ABBREVIATION"]: str(r["TEAM_ID"]) for rows in bulk["logs"].values() for r in rows
    }
    for t in teams:
        try:
            own, opp = (pace[codes[CODES.get(x, x)]] for x in (t["team"], t["opponent"]))
            t["pace_multiplier"] = (own + opp) / (2 * own)
            t["opponent_id"] = codes[CODES.get(t["opponent"], t["opponent"])]
        except KeyError as exc:
            t["pace_error"] = f"Missing team pace: {exc}"
