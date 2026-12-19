import csv, gc, re, json, sys
from pathlib import Path
from collections import Counter
from compat import parse
from fetch import schedule, TEAMS, DAY


def write(path, rows):
    if not rows:
        return
    tmp = path.with_suffix(".part")
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def seconds(s):
    m, t = re.fullmatch(r"PT(\d+)M([\d.]+)S", s).groups()
    return 60 * int(m) + float(t)


def offensive_end(events, teams):
    # NBA appends a teamless game marker to the final possession.
    for event in reversed(events):
        if event.offense_team_id in teams:
            return event
    raise ValueError("No offensive team in segment")


def reconstruct(root, gid):
    b = json.loads((root / f"game_details/live_{gid}.json").read_text())["game"]
    if b["gameId"] != gid or b["gameStatus"] != 3:
        raise ValueError("not final")
    g = parse(root, gid)
    teams = {x["teamId"]: x for x in (b["homeTeam"], b["awayTeam"])}
    times = Counter()
    poss = []
    shots = []
    stints = []
    for n, p in enumerate(g.items):
        for e in p.events:
            if e.previous_event and e.previous_event.period == e.period:
                dt = e.seconds_since_previous_event
                if dt > 0:
                    for tid, ids in e.previous_event.current_players.items():
                        for i in ids:
                            times[i] += dt
                        stints.append([tid, sorted(ids), dt, e.period, e.clock])
            if e.action_type == "3pt":
                shots.append(
                    [
                        e.team_id,
                        e.player1_id,
                        int(e.is_made),
                        (
                            "corner"
                            if e.is_corner_3
                            else "above" if hasattr(e, "locY") else "unknown"
                        ),
                        sorted(e.current_players[e.team_id]),
                        abs(e.score_margin) <= 10,
                        n,
                        e.period,
                        e.clock,
                        e.event_num,
                    ]
                )
        end = offensive_end(p.events, teams)
        tid = end.offense_team_id
        if tid in teams:
            poss.append(
                [
                    tid,
                    sorted(end.current_players[tid]),
                    n,
                    end.period,
                    end.clock,
                    1,  # all segments in the reconciliation candidate
                    sorted(end.current_players[next(t for t in teams if t != tid)]),
                    int(p.events[-1].count_as_possession),
                ]
            )
    players = []
    for tid, team in teams.items():
        for player in team["players"]:
            i = player["personId"]
            s = player["statistics"]
            if player["played"] != "1" and not times[i]:
                continue
            att = [a for a in shots if a[1] == i]
            players.append(
                dict(
                    team=team["teamTricode"],
                    tid=tid,
                    id=i,
                    name=player["name"],
                    seconds=round(times[i], 3),
                    box_seconds=seconds(s["minutes"]),
                    a=len(att),
                    m=sum(a[2] for a in att),
                    box_a=s["threePointersAttempted"],
                    box_m=s["threePointersMade"],
                    poss=sum(x[5] for x in poss if i in x[1]),
                )
            )
    return dict(players=players, shots=shots, poss=poss, stints=stints)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    (root / "derived").mkdir(exist_ok=True)
    overrides = root / "overrides" / "missing_period_starters.json"
    overrides.parent.mkdir(exist_ok=True)
    if not overrides.exists():
        overrides.write_bytes(Path(__file__).with_name(overrides.name).read_bytes())
    for gid, (day, tip, teams, status) in schedule(root):
        dest = root / f"derived/{gid}.json"
        if day == DAY or status != 3 or dest.exists():
            continue
        try:
            game = reconstruct(root, gid)
            tmp = dest.with_suffix(".part")
            tmp.write_text(json.dumps(game))
            tmp.replace(dest)
        except Exception as e:
            print(gid, type(e).__name__, str(e)[:180], flush=True)
        gc.collect()
