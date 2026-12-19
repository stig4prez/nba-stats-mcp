import json, sys, math
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, date
from fetch import schedule, DAY, TEAMS
from rebuild import write
from stig_3pt import project


def fatigue(day, tip, dates, h):
    gaps = [(date.fromisoformat(day) - date.fromisoformat(d)).days for d in dates]
    hours = [
        (
            (
                datetime.fromisoformat(tip) - datetime.fromisoformat(g["tip"])
            ).total_seconds()
            / 3600,
            g["box_seconds"] / 60,
        )
        for g in h
    ]
    return dict(
        rest=min(gaps) - 1 if gaps else None,
        b2b=int(1 in gaps),
        three4=int(sum(x <= 3 for x in gaps) >= 2),
        four6=int(sum(x <= 5 for x in gaps) >= 3),
        **{
            f"min{n}": round(sum(m for t, m in hours if 0 < t <= n), 2)
            for n in (24, 48, 72)
        },
    )


def totals(h):
    return Counter(
        {
            k: sum(g[k] for g in h)
            for k in (
                "a",
                "m",
                "box_seconds",
                "poss",
                "corner",
                "corner_m",
                "above",
                "above_m",
                "competitive",
                "competitive_m",
            )
        }
    )


def splits(h):
    # Only current-team appearances. Prior is player's full team rate.
    base = totals(h)
    rate = base["a"] / max(1, base["poss"])
    lines = defaultdict(Counter)
    for g in h:
        for key, c in g["lines"].items():
            lines[key].update(c)

    def estimate(c):
        n = c["poss"]
        return dict(
            poss=n,
            a=c["a"],
            m=c["m"],
            team_a=c["team_a"],
            per100=100 * c["a"] / n if n else None,
            shrunk100=100 * ((c["a"] + 250 * rate) / (n + 250) if n >= 50 else rate),
        )

    mates = {i for g in h for i in g["roster"] if i != g["id"]}
    pairs = {}
    for i in mates:
        sides = [Counter(), Counter()]
        for g in h:
            if i in g["roster"]:
                for key, c in g["lines"].items():
                    sides[int(i in key)].update(c)
        pairs[i] = [estimate(c) for c in sides]
    return {k: estimate(c) for k, c in lines.items()}, pairs, rate


def factors(h, f):
    lines, pairs, r = splits(h)
    # Use most recent rotation as pregame proxy. Never inspect target lineup.
    last = h[-1]["lines"]
    den = sum(v["poss"] for v in last.values())
    expected = sum(v["poss"] * lines[k]["shrunk100"] for k, v in last.items()) / max(
        1, den
    )
    shifts = []
    for i, (off, on) in pairs.items():
        if min(off["poss"], on["poss"]) >= 50:
            recent = sum(v["poss"] for k, v in last.items() if i in k) / max(1, den)
            share = on["poss"] / (on["poss"] + off["poss"])
            shifts.append((recent - share) * (on["shrunk100"] - off["shrunk100"]))
    shift = (expected - 100 * r + sum(shifts) / max(1, len(shifts))) / 2
    role = (
        1 + max(-0.1, min(0.1, shift / (100 * r))) if r and den and len(h) >= 5 else 1
    )
    fatigue = (
        1
        - 0.015 * f["b2b"]
        - 0.01 * f["three4"]
        - 0.005 * f["four6"]
        - 0.0002 * max(0, f["min48"] - 36)
    )
    return role, fatigue


def predict(h, role, fat):
    s, t = totals(h), totals(h[-10:])
    sm, rm = s["box_seconds"] / 60, t["box_seconds"] / 60
    w = min(0.5, rm / 400)
    rate = (1 - w) * s["a"] / sm + w * t["a"] / rm
    pct = (1 - w) * (s["m"] + 18) / (s["a"] + 50) + w * (t["m"] + 18) / (t["a"] + 50)
    for name, mult in [
        ("baseline", 1),
        ("role", role),
        ("fatigue", fat),
        ("combined", role * fat),
    ]:
        yield name, project(
            min(48, rm / 10), rate * mult, 0, pct, pct, simulations=1000
        )


def run(root, out, baseline):
    out.mkdir(exist_ok=True, parents=True)
    hist = defaultdict(list)
    dates = defaultdict(list)
    tips = {}
    pending = set()
    scores = defaultdict(Counter)
    tables = defaultdict(list)
    for gid, (day, tip, teams, status) in schedule(root):
        if day == DAY:
            for team in TEAMS.intersection(teams):
                tips[team] = tip
            continue
        if status != 3:
            if status == 2:
                pending.update(teams)
                for team in teams:
                    dates[team].append(day)
            continue
        g = json.loads((root / f"derived/{gid}.json").read_text())
        adv = json.loads((root / f"advanced/{gid}.json").read_text())[
            "boxScoreAdvanced"
        ]
        if adv["gameId"] != gid:
            raise ValueError(gid)
        for k in ("homeTeam", "awayTeam"):
            t = adv[k]
            tid = adv[k + "Id"]
            official = {
                i["personId"]: i["statistics"]["possessions"] for i in t["players"]
            }
            roster = [p["id"] for p in g["players"] if p["tid"] == tid]
            team = next(p["team"] for p in g["players"] if p["tid"] == tid)
            common = dict(game=gid, day=day, team=team)
            tables["validation"].append(
                dict(
                    **common,
                    poss=sum(x[5] for x in g["poss"] if x[0] == tid),
                    box_poss=(t["statistics"] or {}).get("possessions"),
                )
            )
            for p in g["players"]:
                if p["tid"] != tid:
                    continue
                i = p["id"]
                if (
                    p["a"] != p["box_a"]
                    or p["m"] != p["box_m"]
                    or abs(p["seconds"] - p["box_seconds"]) > 1
                ):
                    raise ValueError((gid, i))
                h = hist[team, i] if team in TEAMS else []
                shots = [x for x in g["shots"] if x[1] == i]
                f = fatigue(day, tip, dates[team], h)
                if team not in TEAMS:
                    f = {key: None for key in f}
                row = dict(
                    game=gid, day=day, tip=tip, **p, box_poss=official.get(i), **f
                )
                for label, idx, val in [
                    ("corner", 3, "corner"),
                    ("above", 3, "above"),
                    ("competitive", 5, True),
                ]:
                    sample = [x for x in shots if x[idx] == val]
                    row[label] = len(sample)
                    row[label + "_m"] = sum(x[2] for x in sample)
                tables["appearances"].append(row)
                if team not in TEAMS:
                    continue
                if len(h) >= 10:
                    role, fat = factors(h, f)
                    for model, pred in predict(h, role, fat):
                        c = scores[model]
                        c["n"] += 1
                        for stat, key in [("a", "attempts"), ("m", "makes")]:
                            e = pred[key] - p[stat]
                            c[stat + "bias"] += e
                            c[stat + "mae"] += abs(e)
                            c[stat + "rmse"] += e * e
                        for threshold, prob in pred["probabilities"].items():
                            c["brier" + threshold] += (
                                prob - (p["m"] >= int(threshold[0]))
                            ) ** 2
                        tables["folds"].append(
                            dict(
                                **common,
                                id=i,
                                model=model,
                                n=len(h),
                                a=p["a"],
                                m=p["m"],
                                pred_a=pred["attempts"],
                                pred_m=pred["makes"],
                                **pred["probabilities"],
                            )
                        )
                lines = defaultdict(Counter)
                for x in g["poss"]:
                    if i in x[1]:
                        lines[tuple(x[1])]["poss"] += x[5]
                for x in g["shots"]:
                    if i in x[4]:
                        c = lines[tuple(x[4])]
                        c["team_a"] += 1
                        if x[1] == i:
                            c["a"] += 1
                            c["m"] += x[2]
                h.append(dict(row, lines=lines, roster=roster))
            dates[team].append(day)
    for model, c in scores.items():
        tables["metrics"].append(
            dict(
                model=model,
                n=c["n"],
                **{
                    k: math.sqrt(v / c["n"]) if k.endswith("rmse") else v / c["n"]
                    for k, v in c.items()
                    if k != "n"
                },
            )
        )
    for (team, i), h in hist.items():
        common = dict(team=team, id=i, name=h[-1]["name"])
        for w in [None, 5, 10, 15]:
            sample = h[-w:] if w else h
            s = totals(sample)
            tables["samples"].append(
                dict(
                    **common,
                    window=w or "season",
                    n=len(sample),
                    **s,
                    per100=100 * s["a"] / s["poss"] if s["poss"] else None,
                )
            )
        lines, pairs, _ = splits(h)
        for key, c in lines.items():
            tables["lineups"].append(
                dict(**common, lineup=" ".join(map(str, key)), **c)
            )
        for mate, sides in pairs.items():
            for state, c in zip(("off", "on"), sides):
                tables["teammates"].append(dict(**common, mate=mate, state=state, **c))
    for p in baseline:
        team = p["team"]
        h = hist.get((team, int(p["nba_id"] or 0)), [])
        f = fatigue(DAY, tips[team], dates[team], h)
        r, z = factors(h, f) if h else (None, None)
        if not h:
            for key in ("min24", "min48", "min72"):
                f[key] = None
        row = dict(**p, pending_minutes=team in pending, n=len(h), poss=totals(h)["poss"], role=r, fatigue=z, **f)
        for k in ("attempts", "makes"):
            v = p[k]
            row["shadow_" + k] = v * r * z if h and v is not None else None
            row["delta_" + k] = v * (r * z - 1) if h and v is not None else None
        tables["shadow"].append(row)
    for name, rows in tables.items():
        write(out / (name + ".csv"), rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_text()))
