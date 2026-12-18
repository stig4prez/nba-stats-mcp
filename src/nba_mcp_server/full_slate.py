"""Roster-first full slate using ESPN identifiers and pregame box scores."""

import asyncio
import json
import os
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime
from itertools import combinations, groupby
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

import httpx

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
STATS = ("REB", "AST", "3PT")


async def fetch(client, path):
    for attempt in range(4):
        try:
            response = await client.get(BASE + path)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500 and exc.response.status_code not in (408, 429):
                raise
            error = exc
        except (httpx.TransportError, ValueError) as exc:
            error = exc
        if attempt == 3:
            raise error
        await asyncio.sleep(2**attempt)


async def batch(db, client, paths):
    results = {}
    pending = []
    for path in dict.fromkeys(paths):
        row = db.execute("SELECT stamp,data FROM inputs WHERE path=?", (path,)).fetchone()
        if row and (path.startswith("summary?") or time.time() - row[0] < 900):
            results[path] = json.loads(row[1])
        else:
            pending.append(path)
    errors = []
    for i in range(0, len(pending), 5):
        group = pending[i : i + 5]
        responses = await asyncio.gather(*(fetch(client, p) for p in group), return_exceptions=True)
        for path, data in zip(group, responses):
            if isinstance(data, Exception):
                errors.append((path, str(data)))
                continue
            if path.startswith("summary?"):
                data = data.get("boxscore", {}).get("players", [])
                if len(data) != 2:
                    errors.append((path, "missing box score"))
                    continue
            results[path] = data
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO inputs VALUES(?,?,?)",
                    (path, time.time(), json.dumps(data)),
                )
    if errors:
        raise RuntimeError(f"{len(errors)} inputs failed, rerun to resume: {errors[:3]}")
    return results


async def collect(day, db, *, shooting=False):
    db.execute("CREATE TABLE IF NOT EXISTS inputs(path TEXT PRIMARY KEY,stamp REAL,data TEXT)")
    async with httpx.AsyncClient(timeout=20) as client:
        path = "scoreboard?dates=" + day.strftime("%Y%m%d")
        events = (await batch(db, client, [path]))[path]["events"]
        games = [
            sorted(e["competitions"][0]["competitors"], key=lambda t: t["homeAway"]) for e in events
        ]
        teams = {t["id"]: t["team"]["abbreviation"] for g in games for t in g}
        if not games or len(teams) != 2 * len(games):
            raise ValueError("Missing or invalid slate")
        paths = [f"teams/{t}/{k}" for t in teams for k in ("schedule", "roster")]
        sources = await batch(db, client, paths)
        history = {}
        for t in teams:
            for e in sources[f"teams/{t}/schedule"]["events"]:
                when = (
                    datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
                    .astimezone(ZoneInfo("America/New_York"))
                    .date()
                )
                if (
                    when < day
                    and e["seasonType"]["type"] == 2
                    and e["competitions"][0]["status"]["type"]["completed"]
                ):
                    history["summary?event=" + e["id"]] = when
        boxes = {}
        paths = list(history)
        for start in range(0, len(paths), 5):
            if shooting and start:
                await asyncio.sleep(0.25)
            group = await batch(db, client, paths[start : start + 5])
            for path, pair in group.items():
                # Keep only the fields consumed by train.
                boxes[path] = []
                for side in pair:
                    stats = side["statistics"][0]
                    athletes = [
                        dict(athlete={"id": a["athlete"]["id"]}, stats=a["stats"])
                        for a in stats["athletes"]
                    ]
                    boxes[path].append(
                        dict(
                            team={"id": side["team"]["id"]},
                            statistics=[dict(labels=stats["labels"], athletes=athletes)],
                        )
                    )
    return teams, games, sources, [(history[p], boxes[p]) for p in sorted(history, key=history.get)]


def balance(weights):
    """Allocate integer minutes by largest remainder after capping starters."""
    remaining = 240
    active = {k: v for k, v in weights.items() if v > 0}
    if len(active) < 5:
        raise ValueError("Fewer than five available players with minutes")
    result = dict.fromkeys(weights, 0)
    while active:
        scale = remaining / sum(active.values())
        capped = [k for k, v in active.items() if scale * v >= 48]
        if not capped:
            break
        for k in capped:
            result[k] = 48
            remaining -= 48
            del active[k]
    for k, v in active.items():
        result[k] = int(scale * v)
    order = sorted(active, key=lambda k: scale * active[k] - result[k], reverse=True)
    for k in order[: 240 - sum(result.values())]:
        result[k] += 1
    return result


def rate(log, s):
    # Blend recent and season rates, weighted by playing time.
    def per_min(rows):
        return sum(r[s] for r in rows) / sum(r["MIN"] for r in rows)

    return (per_min(log) + per_min(log[-10:])) / 2


def matchup(allowed, opp, s):
    league = allowed["league"]
    if not league:
        return 1.0
    avg = mean(r[s] for r in league)
    if not avg:
        return 1.0
    rows = allowed[opp]
    return max(0.8, min(1.2, (sum(r[s] for r in rows) / avg + 10) / (len(rows) + 10)))


def train(boxes):
    appearances = defaultdict(list)
    logs = defaultdict(list)
    allowed = defaultdict(list)
    totals = {s: dict(n=0, expected=0.0, actual=0) for s in STATS}
    # Freeze all rates and opponent allowances until that day's games finish.
    for when, games in groupby(boxes, key=lambda box: box[0]):
        pending = []
        for _, pair in games:
            for side, other in (pair, pair[::-1]):
                opp = other["team"]["id"]
                stats = side["statistics"][0]
                factors = {s: matchup(allowed, opp, s) for s in STATS}
                played = set()
                team = dict.fromkeys(STATS, 0)
                for a in stats["athletes"]:
                    row = dict(zip(stats["labels"], a["stats"]))
                    if not row.get("MIN", "").isdigit() or not int(row["MIN"]):
                        continue
                    played.add(a["athlete"]["id"])
                    log = logs[a["athlete"]["id"]]
                    sample = {s: int(row[s].split("-")[0]) for s in (*STATS, "MIN")}
                    for s in STATS:
                        team[s] += sample[s]
                        if len(log) >= 5:
                            # Walk forward, conditional on minutes played.
                            totals[s]["expected"] += sample["MIN"] * rate(log, s) * factors[s]
                            totals[s]["actual"] += sample[s]
                            totals[s]["n"] += 1
                    pending.append((log, sample))
                if not sum(team.values()):
                    raise ValueError(f"Empty box score {when}")
                appearances[side["team"]["id"]].append(played)
                pending.append((allowed[opp], team))
                pending.append((allowed["league"], team))
        for target, value in pending:
            target.append(value)
    for t in totals.values():
        t["factor"] = (t["actual"] + 100) / (t["expected"] + 100)
    return logs, allowed, totals, appearances


def project_team(team, opp, athletes, logs, allowed, cal, recent, *, baseline=False):
    players = []
    for a in athletes:
        pid = a["id"]
        injury = next(iter(a.get("injuries", [])), {})
        status = injury.get("status", "Unlisted")
        report = a.get("official")
        if report:
            status = report
        log = logs[pid]
        players.append(
            dict(
                id=pid,
                name=a["displayName"],
                birth=(a.get("dateOfBirth") or "")[:10],
                status=status,
                injury_source="NBA 7:15pm ET" if report else "ESPN",
                games=len(log),
                weight=mean(r["MIN"] for r in log[-10:])
                * (
                    1
                    if status.lower() in ("questionable", "day-to-day", "doubtful", "probable")
                    else (2 + sum(pid in game for game in recent)) / (2 + len(recent))
                )
                if log
                else 0,
            )
        )
    q = [
        p["id"]
        for p in players
        if p["status"].lower() in ("questionable", "day-to-day", "doubtful", "probable")
    ]
    if len({p["id"] for p in players}) != len(players):
        raise ValueError("Duplicate roster entry")
    factors = {s: matchup(allowed, opp, s) for s in STATS}
    scenarios = []
    for count in range(min(1, len(q)) + 1 if baseline else len(q) + 1):
        for excluded in combinations(q, count):
            minutes = balance(
                {
                    p["id"]: 0
                    if p["id"] in excluded
                    or p["status"].lower() in ("out", "suspended", "out for season")
                    else p["weight"]
                    for p in players
                }
            )
            rows = []
            for p in players:
                pid = p["id"]
                m = minutes[pid]
                rows.append(
                    dict(
                        id=pid,
                        MIN=m,
                        **{
                            s: round(rate(logs[pid], s) * m * factors[s] * cal[s]["factor"], 2)
                            if logs[pid]
                            else None
                            for s in STATS
                        },
                    )
                )
            scenarios.append(dict(out=excluded, rows=rows))
    return dict(team=team, players=players, questionable=q, matchup=factors, scenarios=scenarios)


async def run(day, *, rotations_only=False):
    with closing(sqlite3.connect(os.getenv("STIG_DB", "stig-slate.sqlite3"), timeout=10)) as db:
        teams, games, sources, boxes = await collect(day, db, shooting=rotations_only)
        logs, allowed, cal, appearances = await asyncio.to_thread(train, boxes)
        if any(not appearances[t] for t in teams):
            raise ValueError("Missing season history for a slate team")
        output = dict(
            date=day.isoformat(), source="ESPN", boxes=len(boxes), calibration=cal, games=[]
        )
        if day.isoformat() == "2026-12-18":
            output["injuryReport"] = (
                "NBA injury report Dec 17, 2026 at 7:15 PM ET, supplemented by ESPN."
            )
            report = json.loads(Path(__file__).with_name("injuries_20261218.json").read_text())
            for tid in teams:
                for a in sources[f"teams/{tid}/roster"]["athletes"]:
                    entry = report.get(a["id"])
                    if entry and entry[0] == a["displayName"]:
                        a["official"] = entry[1]
        for game in games:
            sides = []
            for t, o in (game, game[::-1]):
                tid = t["id"]
                sides.append(
                    project_team(
                        teams[tid],
                        o["id"],
                        sources[f"teams/{tid}/roster"]["athletes"],
                        logs,
                        allowed,
                        cal,
                        appearances[tid][-10:],
                        baseline=rotations_only,
                    )
                )
            output["games"].append(sides)
        if rotations_only:
            for sides in output["games"]:
                for team, opponent in (sides, sides[::-1]):
                    team["opponent"] = opponent["team"]
            output["calibrationScope"] = "ESPN fallback per-minute rates only"
            return output
        from .tracking import attach

        await attach(output, day, db)
        output["calibrationScope"] = "ESPN fallback per-minute rates only"
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS slates(day TEXT PRIMARY KEY,data TEXT)")
            db.execute(
                "INSERT OR REPLACE INTO slates VALUES(?,?)", (day.isoformat(), json.dumps(output))
            )
        return output


def dashboard(data):
    return TEMPLATE.replace("__DATA__", json.dumps(data, allow_nan=False).replace("<", "\\u003c"))


TEMPLATE = Path(__file__).with_name("dashboard.html").read_text(encoding="utf8")


def saved(day):
    with closing(sqlite3.connect(os.getenv("STIG_DB", "stig-slate.sqlite3"))) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='slates'").fetchone():
            row = None
        else:
            row = db.execute("SELECT data FROM slates WHERE day=?", (day,)).fetchone()
    if row:
        return json.loads(row[0])
    if day == "2026-12-18":
        return json.loads(Path(__file__).with_name("dec18.json").read_text(encoding="utf8"))
    return None


if __name__ == "__main__":
    import sys

    day = date.fromisoformat(sys.argv[1])
    result = asyncio.run(run(day))
    Path(f"stig-{day}.html").write_text(dashboard(result), encoding="utf8")
