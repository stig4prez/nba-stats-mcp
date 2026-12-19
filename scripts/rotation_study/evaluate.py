"""Offline pregame features and paired conditional expectations for STIG-3PT."""

import csv
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import mean

import numpy as np

from nba_mcp_server import distance_grade as dg


def volume(h):
    recent = h[:10]
    minutes = sum(r["MIN"] for r in recent)
    w = min(0.5, minutes / 400)
    return (1 - w) * sum(r["FG3A"] for r in h) / sum(r["MIN"] for r in h) + w * sum(
        r["FG3A"] for r in recent
    ) / minutes


def prepare(bulk, day, latest):
    teams = defaultdict(lambda: defaultdict(dict))
    for pid, h in bulk["logs"].items():
        h.sort(key=lambda x: x["GAME_DATE"], reverse=True)
        assert all(x["GAME_DATE"] <= day for x in h)
        for x in h:
            teams[x["TEAM_ID"]][(x["GAME_DATE"], x["GAME_ID"])][pid] = x["MIN"]
        g = bulk["feeds"]["season"].get(pid, {})
        ref = dg.evidence(bulk, pid, g)
        w = dg.window(ref, ref.get("bins"))
        if w["label"] != dg.FALLBACK:
            latest[pid] = (
                day,
                w,
                volume(h),
                {x["GAME_ID"]: (x["FG3A"], x["FG3M"], x["MIN"]) for x in h},
            )
    return {tid: sorted(games.items(), reverse=True) for tid, games in teams.items()}


def split_rate(h, marker, active, rate):
    yes = [r for r in h if marker(r)]
    no = [r for r in h if not marker(r)]
    if min(len(yes), len(no)) < 2:
        return rate

    def shrink(group):
        return (sum(r["FG3A"] for r in group) + 200 * rate) / (sum(r["MIN"] for r in group) + 200)

    return rate + 0.5 * (shrink(yes if active else no) - shrink(h))


def features(q, h, games, starts, latest, previous):
    pid = q["pid"]
    kw = q["kwargs"]
    minutes = kw["minutes"]
    rate = kw["attempts_per_minute"]
    arms = {}

    def add(k, m=minutes, r=rate, d=0):
        arms[k] = (max(0, min(48, m)), max(0, r), d)

    add("baseline")
    sync = latest.get(pid)
    age = None
    if sync:
        when, w, oldrate, oldgames = sync
        age = (date.fromisoformat(q["day"]) - date.fromisoformat(when)).days
        check = {
            x["GAME_ID"]: (x["FG3A"], x["FG3M"], x["MIN"]) for x in h if x["GAME_DATE"] <= when
        }
        if age > 7 or check != oldgames:
            sync = None
    if sync:
        # A separately dated estimate on observed attempts only. No shot imputation.
        prior = kw["corner_pct"] * kw["corner_share"] + kw["above_pct"] * (1 - kw["corner_share"])
        d = 0.1 * (w["makes"] - prior * w["attempts"]) / (w["attempts"] + 80)
        add("sync_efficiency", d=d)
        add("sync_volume", r=oldrate if age else rate)
        add("box_bridge", r=volume(h) if age else rate)
    else:
        age = None
        for name in ("sync_efficiency", "sync_volume", "box_bridge"):
            add(name)
    # Stress test one archived refresh late. Freeze the exact same distance evidence
    # in both arms, then add only official unlabelled shot volume and minutes.
    lag = previous.get(pid)
    lag_age = None
    if lag:
        when, w, oldrate, oldgames = lag
        elapsed = (date.fromisoformat(q["day"]) - date.fromisoformat(when)).days
        prefix = {
            x["GAME_ID"]: (x["FG3A"], x["FG3M"], x["MIN"]) for x in h if x["GAME_DATE"] <= when
        }
        if 0 < elapsed <= 7 and prefix == oldgames and len(h) > len(prefix):
            lag_age = elapsed
            frozen = (w["makes"] + 18) / (w["attempts"] + 50)
            prior_pct = kw["corner_pct"] * kw["corner_share"] + kw["above_pct"] * (
                1 - kw["corner_share"]
            )
            tilt = 0.1 * w["attempts"] / (w["attempts"] + 80) * (frozen - prior_pct)
            add("delay_old_volume", r=oldrate, d=tilt)
            add("delay_plus_boxes", r=volume(h), d=tilt)
    if lag_age is None:
        add("delay_old_volume")
        add("delay_plus_boxes")
    add("recent_minutes", m=0.5 * (minutes + mean(x["MIN"] for x in h[:3])))
    add("rotation", m=0.75 * minutes + 0.25 * mean(g.get(pid, 0) for _, g in games[:5]))
    tid = q["y"][3]
    same = [r for r in h if r["TEAM_ID"] == tid]
    index = {key[1]: g for key, g in games}
    by_minutes = defaultdict(float)
    for _, g in games[:15]:
        for i, m in g.items():
            if i != pid:
                by_minutes[i] += m / len(games[:15])
    # Prior participation is a proxy. Never read the target teammate roster.
    leaders = sorted(
        (i for i, v in by_minutes.items() if v >= 20), key=lambda i: (-by_minutes[i], i)
    )
    absent = [i for i in leaders if all(i not in g for _, g in games[:2])]
    mate = next(iter(absent or leaders), None)

    def marker(x):
        return mate in index[x["GAME_ID"]]

    active = not absent
    present_rate = split_rate(same, marker, True, rate)
    absent_rate = split_rate(same, marker, False, rate)
    add("teammate", r=present_rate if active else absent_rate)
    recent = same[:3]
    role = (sum(r["FG3A"] for r in recent) + 160 * rate) / (sum(r["MIN"] for r in recent) + 160)
    add("recent_role", r=role)
    starter = None
    if same:

        def started(x):
            return pid in starts[x["GAME_ID"]]

        starter = sum(started(x) for x in recent) > len(recent) / 2
        starter_group = [x["MIN"] for x in same if started(x) == starter]
        if len(starter_group) >= 2 and len(same) - len(starter_group) >= 2:
            add(
                "starts",
                m=0.7 * minutes + 0.3 * mean(starter_group),
                r=split_rate(same, started, starter, rate),
            )
    if "starts" not in arms:
        add("starts")
    b2b = bool(games and games[0][0][0] == q["day"] and pid in games[0][1])
    add("back_to_back", m=minutes - (min(1.5, games[0][1][pid] / 30) if b2b else 0))
    return arms, dict(
        age=age,
        lag_age=lag_age,
        teammate=mate,
        assumed_out=bool(absent),
        rate_present=present_rate,
        rate_absent=absent_rate,
        starter_proxy=starter,
        b2b=b2b,
    )


def predict(kw, arms, seed):
    # Given drawn minutes, rate and efficiency, makes are a thinned Poisson process.
    rng = np.random.default_rng(seed)
    n = 2048
    mins = rng.normal(0, 3, n)
    cv = 0.15
    scale = rng.gamma(1 / cv**2, cv**2, n)

    def beta(p):
        return rng.beta(p * 80, (1 - p) * 80, n) if 0 < p < 1 else np.full(n, p)

    c, a = beta(kw["corner_pct"]), beta(kw["above_pct"])
    share = kw["corner_share"]
    factor = kw["defense_multiplier"] * kw["role_multiplier"] * kw["pace_multiplier"]
    cache = {}
    for name, params in arms.items():
        if params not in cache:
            m, r, d = params
            lam = np.clip(mins + m, 0, 48) * r * factor * scale
            mu = lam * (share * np.clip(c + d, 0, 1) + (1 - share) * np.clip(a + d, 0, 1))
            term = np.exp(-mu)
            tail = 1 - term
            values = {}
            for k in range(1, 8):
                values[f"p{k}"] = float(np.clip(tail.mean(), 0, 1))
                term = term * mu / k
                tail -= term
            cache[params] = dict(minutes=m, a=lam.mean(), m=mu.mean(), **values)
        yield name, cache[params]


def run(root, out):
    starts = json.loads((root / "starters.json").read_bytes())
    latest = {}
    day = None
    seen = set()
    with (root / "params.jsonl").open() as f, out.open("w", newline="") as dst:
        writer = None
        for line in f:
            q = json.loads(line)
            if q["day"] != day:
                assert day is None or day < q["day"]
                day = q["day"]
                bulk = json.loads((root / day / "bulk.json").read_bytes())
                prior = latest.copy()
                teams = prepare(bulk, day, latest)
            pid = q["pid"]
            ya, ym, minutes, tid, gid = q["y"]
            assert (gid, pid) not in seen and day < q["target"]
            seen.add((gid, pid))
            h = bulk["logs"][pid]
            arms, info = features(q, h, teams[tid], starts, latest, prior)
            for name, p in predict(q["kwargs"], arms, int(gid) * 10000000 + int(pid)):
                row = dict(
                    target=q["target"],
                    pid=pid,
                    game=gid,
                    model=name,
                    actual_minutes=minutes,
                    ya=ya,
                    ym=ym,
                    changed=arms[name] != arms["baseline"],
                    **info,
                    **p,
                )
                if writer is None:
                    writer = csv.DictWriter(dst, list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
    assert len(seen) >= 2000


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
