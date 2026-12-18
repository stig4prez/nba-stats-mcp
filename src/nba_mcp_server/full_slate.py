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


async def collect(day, db):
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
        boxes = await batch(db, client, history)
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


def project_team(team, opp, athletes, logs, allowed, cal, recent):
    players = []
    for a in athletes:
        pid = a["id"]
        injury = next(iter(a.get("injuries", [])), {})
        status = injury.get("status", "Unlisted")
        log = logs[pid]
        players.append(
            dict(
                id=pid,
                name=a["displayName"],
                status=status,
                games=len(log),
                weight=mean(r["MIN"] for r in log[-10:])
                * (2 + sum(pid in game for game in recent))
                / (2 + len(recent))
                if log
                else (5 if status.lower() in ("questionable", "day-to-day", "doubtful") else 0),
            )
        )
    q = [
        p["id"]
        for p in players
        if p["status"].lower() in ("questionable", "day-to-day", "doubtful")
    ]
    factors = {s: matchup(allowed, opp, s) for s in STATS}
    scenarios = []
    for count in range(len(q) + 1):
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


async def run(day):
    with closing(sqlite3.connect(os.getenv("STIG_DB", "stig-slate.sqlite3"), timeout=10)) as db:
        teams, games, sources, boxes = await collect(day, db)
        logs, allowed, cal, appearances = await asyncio.to_thread(train, boxes)
        if any(not appearances[t] for t in teams):
            raise ValueError("Missing season history for a slate team")
        output = dict(
            date=day.isoformat(), source="ESPN", boxes=len(boxes), calibration=cal, games=[]
        )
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
                    )
                )
            output["games"].append(sides)
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS slates(day TEXT PRIMARY KEY,data TEXT)")
            db.execute(
                "INSERT OR REPLACE INTO slates VALUES(?,?)", (day.isoformat(), json.dumps(output))
            )
        return output


def dashboard(data):
    return TEMPLATE.replace("__DATA__", json.dumps(data, allow_nan=False).replace("<", "\\u003c"))


TEMPLATE = """<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>STIG · Full slate</title>
<style>
body{margin:0;background:#091322;color:#edf5ff;font:16px system-ui;font-variant-numeric:tabular-nums}
main{max-width:1040px;margin:auto;padding:4vw}b,summary{color:#65e4cc}h1{font-size:clamp(28px,5vw,54px);margin:8px 0}
p,small,th{color:#abbbd1}select,input,button{font:inherit;background:#192a42;color:inherit;border:1px solid #40516b;border-radius:8px;padding:9px;margin:4px}
button,summary,select{cursor:pointer}button[aria-pressed=true]{color:#77f5cd;border-color:#46bcaf}
section{background:#101f34;padding:16px;margin:18px 0;border-radius:14px;overflow:auto}
table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}
td,th{padding:9px;border-bottom:1px solid #24344b}td:first-child,th:first-child{text-align:left}
tr:hover{background:#1f3350}h2{margin:4px}small{display:block;margin:8px 0}
</style><main><b>STIG / NBA</b><h1>Full slate</h1><p id=meta></p>
<select id=game aria-label="Game"><option value="">All games</option></select>
<select id=sort aria-label="Rank by"></select>
<input id=search placeholder="Find a player" aria-label="Find a player">
<p>Toggle uncertain players to recalculate their team’s rotation. A dash indicates no qualifying history.</p>
<details><summary>Model and calibration</summary><p id=notes></p></details>
<div id=board></div></main><script>
const data=__DATA__, $=id=>document.getElementById(id), out=new Set(), stats=['MIN','REB','AST','3PT'];
function add(parent,tag,text){const el=document.createElement(tag);el.textContent=text;parent.append(el);return el}
$('meta').textContent=data.date+' · '+data.games.length+' games · ESPN roster snapshot · '+data.boxes+' prior games';
$('notes').textContent='Season and recent per-minute rates, opponent allowances and historical bias correction conditional on minutes. 3PT means made threes. Day-to-day players default to IN. Uncertain players without history get a provisional five-minute weight when IN. '+Object.entries(data.calibration).map(([s,c])=>s+' ×'+c.factor.toFixed(3)+' ('+c.n+' samples)').join(' · ');
data.games.forEach((pair,i)=>$('game').add(new Option(pair.map(t=>t.team).join(' @ '),i)));
stats.forEach(s=>$('sort').add(new Option('Rank by '+s,s)));
function draw(){
 $('board').replaceChildren();
 data.games.forEach((pair,i)=>{
 if($('game').value && Number($('game').value)!==i)return;
 pair.forEach((t,j)=>{
 const byId=Object.fromEntries(t.players.map(p=>[p.id,p]));
 const scenario=t.scenarios.find(x=>t.questionable.every(id=>out.has(id)===x.out.includes(id)));
 const rows=scenario.rows.filter(r=>byId[r.id].name.toLowerCase().includes($('search').value.toLowerCase()));
 if(!rows.length)return;
 const box=add($('board'),'section','');
 add(box,'h2',t.team+(j?' vs ':' @ ')+pair[1-j].team+' · '+scenario.rows.reduce((a,r)=>a+r.MIN,0)+' min');
 add(box,'small','Opponent adjustment   '+Object.entries(t.matchup).map(([s,f])=>s+' ×'+f.toFixed(2)).join('   /   '));
 t.questionable.forEach(id=>{
 const btn=add(box,'button',byId[id].name+(out.has(id)?' · OUT':' · IN'));
 btn.setAttribute('aria-pressed',!out.has(id));btn.onclick=()=>{if(out.has(id))out.delete(id);else out.add(id);draw()};
 });
 const table=add(box,'table',''),head=add(table,'tr','');
 ['Player','Report','GP',...stats].forEach(s=>add(head,'th',s));
 const key=$('sort').value;
 rows.sort((a,b)=>b[key]-a[key]).forEach(r=>{
 const p=byId[r.id],tr=add(table,'tr','');
 [p.name,p.status,p.games,...stats.map(s=>r[s]??'—')].forEach(v=>add(tr,'td',v));
 });
 });
 });
 if(!$('board').children.length)$('board').textContent='No matching players';
}
['game','sort','search'].forEach(id=>$(id).oninput=draw);draw()
</script></html>"""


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
