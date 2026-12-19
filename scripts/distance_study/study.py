"""Isolated efficiency sensitivity replay. Never loaded by the server."""

import csv
import json
import random
import sys
from collections import defaultdict
from datetime import datetime
from math import sqrt
from pathlib import Path
from statistics import mean
from types import SimpleNamespace
from unittest.mock import patch

from bounded import start
from capture import DATES

from nba_mcp_server import distance_grade as dg
from nba_mcp_server import stig_3pt


def bounded(folder):
    groups = defaultdict(dict)
    labels = set()
    for f in folder.glob("*.bounded"):
        d = json.loads(f.read_bytes())
        p = d["parameters"]
        label = p["CloseDefDistRange"]
        assert p["DateFrom"] == start(folder.name) and p["DateTo"] == datetime.fromisoformat(
            folder.name
        ).strftime("%m/%d/%Y")
        assert (
            p["LastNGames"] == 0
            and p["Season"] == "2026-27"
            and p["SeasonType"] == "Regular Season"
        )
        assert label in dg.BINS and label not in labels
        labels.add(label)
        t = d["resultSets"][0]
        for values in t["rowSet"]:
            r = dict(zip(t["headers"], values, strict=True))
            pid = str(r["PLAYER_ID"])
            assert label not in groups[pid]
            groups[pid][label] = r
    assert len(labels) == 4
    return groups


def validate(bulk, pid, groups, recent=False):
    ref = dg.evidence(bulk, pid, groups, recent)
    return dg.window(ref, ref.get("bins"))


def shift(window, groups, prior):
    if window["label"] == dg.FALLBACK:
        return 0
    n = window["attempts"]
    estimate = (
        sum(r["FG3A"] * (r["FG3M"] + 30 * prior) / (r["FG3A"] + 30) for r in groups.values()) / n
    )
    return 0.10 * (window["percent"] / 100) * n / (n + 80) * (estimate - prior)


def simulate(kw, delta):
    # Same underlying beta draws and arrival process as the production model.
    class Paired(random.Random):
        def betavariate(self, a, b):
            return max(0.0, min(1.0, super().betavariate(a, b) + delta))

    with patch.object(stig_3pt, "random", SimpleNamespace(Random=Paired)):
        return stig_3pt.project(**kw, simulations=5000, seed=42)


def write(file, rows):
    with file.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def metrics(rows):
    result = {"n": len(rows)}
    for k in ["a", "m"]:
        err = [r[k] - r["y" + k] for r in rows]
        result.update(
            {
                k + "_mae": mean(map(abs, err)),
                k + "_rmse": sqrt(mean(x * x for x in err)),
                k + "_bias": mean(err),
            }
        )
    for k in range(1, 8):
        bins = defaultdict(list)
        for r in rows:
            p = r[str(k) + "+"]
            bins[min(9, int(10 * p))].append(p - int(r["ym"] >= k))
        result[f"brier{k}"] = mean(x * x for b in bins.values() for x in b)
        result[f"ece{k}"] = sum(abs(sum(b)) for b in bins.values()) / len(rows)
    for key in ("brier", "ece"):
        result[key] = mean(result[key + str(k)] for k in range(1, 8))
    return result


def run(root, out):
    records = []
    seen = set()
    day = None
    with (root / "prod.jsonl").open() as a, (root / "pr20.jsonl").open() as b:
        for left, right in zip(a, b, strict=True):
            base, q = json.loads(left), json.loads(right)
            grade = q.pop("grade")
            assert base.pop("grade") is None and q == base
            if day != q["day"]:
                day = q["day"]
                bulk = json.loads((root / day / "bulk.json").read_bytes())
                fixed = bounded(root / day)
                interval = dict(logs=bulk["logs"], window_start=start(day))
                print(day, flush=True)
            pid = q["pid"]
            assert (day, pid) not in seen and day < q["target"]
            seen.add((day, pid))
            s = bulk["feeds"]["season"].get(pid, {})
            r = fixed.get(pid, {})
            season = validate(bulk, pid, s)
            recent = validate(interval, pid, r, True)
            assert season == grade["season"]
            kw = q["kwargs"]
            skill = (
                kw["corner_share"] * kw["corner_pct"] + (1 - kw["corner_share"]) * kw["above_pct"]
            )
            ds = shift(season, s, skill)
            dr = shift(recent, r, skill)
            for name, delta in [
                ("production", 0),
                ("PR20", 0),
                ("season", ds),
                ("14day", dr),
                ("combined", ds + dr),
            ]:
                row = dict(
                    target=q["target"],
                    pid=pid,
                    classification=grade["label"],
                    season=season["label"],
                    recent10=grade["recent"]["label"],
                    recent14=recent["label"],
                    model=name,
                    delta=delta,
                    ya=q["y"][0],
                    ym=q["y"][1],
                    a=q["a"],
                    m=q["m"],
                    **q["prob"],
                )
                if delta:
                    prediction = simulate(kw, delta)
                    assert prediction["attempts"] == q["a"]
                    row.update(m=prediction["makes"], **prediction["probabilities"])
                records.append(row)
    assert len(seen) >= 1000 and day == DATES[-2]
    write(out / "paired.csv", records)
    grouped = defaultdict(list)
    for row in records:
        for sample in ["all", row["target"], row["classification"]]:
            grouped[sample, row["model"]].append(row)
    write(
        out / "scores.csv",
        [
            dict(sample=k, model=m, changed=sum(bool(r["delta"]) for r in v), **metrics(v))
            for (k, m), v in grouped.items()
        ],
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
