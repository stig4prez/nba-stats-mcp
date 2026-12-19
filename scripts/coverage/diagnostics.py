import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from backtest import BINS, load_bins, mix, write
from fetch import TEAMS


def intervals(rows):
    bygame = defaultdict(list)
    for r in rows:
        bygame[r["game"]].append(
            [
                abs(float(r["new_" + k]) - float(r[k])) - abs(float(r["pred_" + k]) - float(r[k]))
                for k in ("a", "m")
            ]
        )
    totals = np.array([[len(v), *np.sum(v, axis=0)] for v in bygame.values()])
    boot = np.random.default_rng(19).choice(totals, size=(2000, len(totals))).sum(axis=1)
    effects = boot[:, 1:] / boot[:, 0, None]
    return {
        k + label: value
        for i, k in enumerate(["a", "m"])
        for label, value in zip(["_low", "_high"], np.quantile(effects[:, i], [0.025, 0.975]))
    }


def run(folder, results, out):
    rows = list(csv.DictReader((out / "onoff_folds.csv").open()))
    groups = {
        "absence": [r for r in rows if r["major"] == "True"],
        "rotation": [r for r in rows if r["rotation"] == "True"],
        "both": [r for r in rows if r["major"] == r["rotation"] == "True"],
    }
    for r in csv.DictReader((out / "split_folds.csv").open()):
        groups.setdefault(r["field"], []).append(r)
    write(out / "intervals.csv", [dict(group=k, **intervals(v)) for k, v in groups.items()])
    app = list(csv.DictReader((results / "appearances.csv").open()))
    summary = []
    for day in ("2026-12-17", "2026-12-18"):
        box = defaultdict(lambda: [0, 0, 0])
        for r in app:
            if r["team"] in TEAMS and r["day"] <= day:
                b = box[r["team"], int(r["id"])]
                b[0] += int(r["a"])
                b[1] += int(r["m"])
                b[2] += 1
        for field, bins in BINS.items():
            data = load_bins(folder, day, field)
            statuses = Counter(mix(data[k], b, len(bins))[0] for k, b in box.items() if b[0])
            summary.append(
                dict(
                    day=day,
                    field=field,
                    n=sum(statuses.values()),
                    **{k: statuses[k] for k in ("exact", "invalid", "discrepant", "missing")},
                )
            )
    write(out / "coverage_summary.csv", summary)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
