"""Observed defender-distance coverage. This module never changes a projection."""

import json
from pathlib import Path

from .shooting_quality import recent_games

BINS = ("0-2 Feet - Very Tight", "2-4 Feet - Tight", "4-6 Feet - Open", "6+ Feet - Wide Open")
FULL, ADJUSTED, PARTIAL, FALLBACK, UNAVAILABLE = (
    "Full Tracking",
    "Adjusted Tracking",
    "Partial Tracking",
    "Fallback",
    "Unavailable",
)


def count(x):
    if type(x) not in (int, float) or x < 0 or int(x) != x:
        raise ValueError
    return int(x)


def box(log):
    if not log or len({r["GAME_ID"] for r in log}) != len(log):
        raise ValueError
    a = m = 0
    for r in log:
        x, y = count(r["FG3A"]), count(r["FG3M"])
        if y > x:
            raise ValueError
        a += x
        m += y
    return [len(log), a, m]


def evidence(bulk, pid, groups, recent=False, limit=10):
    try:
        log = sorted(bulk["logs"].get(pid, []), key=lambda r: r["GAME_DATE"], reverse=True)
        if not pid.isdecimal() or any(str(r["PLAYER_ID"]) != pid for r in log):
            raise ValueError
        if recent:
            if not log or not log[0].get("TEAM_ID"):
                raise ValueError
            log = log[: recent_games(bulk, pid, limit, len(log))]
        sample = box(log)
        bins = {}
        for label, row in groups.items():
            if label not in BINS or str(row["PLAYER_ID"]) != pid or count(row["GP"]) != sample[0]:
                return dict(error="Identity, bin or appearance mismatch")
            bins[label] = [count(row["FG3A"]), count(row["FG3M"])]
        return dict(box=sample, bins=bins)
    except (ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
        return dict(error="Unverified game log or counts")


def window(ref, observed):
    result = dict(label=FALLBACK, percent=None)
    if not ref or ref.get("error"):
        return dict(result, reason=(ref or {}).get("error", "No independent window evidence"))
    if not observed:
        return dict(result, reason="Missing distance data")
    if observed != ref["bins"]:
        return dict(result, reason="Saved bins differ from validation feed")
    games, n, m = ref["box"]
    a = made = 0
    for x, y in observed.values():
        if y > x:
            return dict(result, reason="Invalid bin counts")
        a += x
        made += y
    result.update(games=games, attempts=a, box_attempts=n, makes=made)
    if made > m or a - made > n - m:
        return dict(result, reason="Tracked makes or misses exceed box")
    if not n:
        return dict(result, reason="No box attempts")
    result["percent"] = 100 * a / n
    result["label"] = (
        FULL
        if a == n
        else ADJUSTED
        if 10 * a >= 9 * n
        else PARTIAL
        if 10 * a >= 7 * n
        else FALLBACK
    )
    if a < n:
        result["reason"] = f"Untracked attempts · {n - a}"
    return result


def grade(ref, season, recent):
    windows = [window(ref.get(k), v) for k, v in (("season", season), ("recent", recent))]
    # The windows overlap. Never pool attempts or let one conceal a failed check.
    rank = [FALLBACK, PARTIAL, ADJUSTED, FULL]
    return dict(
        label=min((w["label"] for w in windows), key=rank.index),
        season=windows[0],
        recent=windows[1],
    )


def assess(bulk, pid, a, b, limit):
    ref = {
        k: evidence(bulk, pid, g, k == "recent", limit) for k, g in (("season", a), ("recent", b))
    }
    return grade(ref, *(r.get("bins") for r in ref.values()))


def annotate(day, rows):
    reference = {}
    if day == "2026-12-19":
        try:
            reference = json.loads(Path(__file__).with_name("distance_20261218.json").read_bytes())
        except (OSError, ValueError):
            pass
    attach(rows, reference)


def attach(rows, reference):
    for p in rows:
        model = p.get("model") or {}
        if not p.get("probabilities") or p.get("attempts") is None or p.get("makes") is None:
            p["tracking_grade"] = {"label": UNAVAILABLE}
        elif model.get("tracking_grade"):
            p["tracking_grade"] = model["tracking_grade"]
        else:
            ref = reference.get(str(p.get("nba_id")), {})
            p["tracking_grade"] = grade(ref, model.get("distance"), model.get("recent_distance"))
