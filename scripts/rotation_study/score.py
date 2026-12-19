"""Date-cluster paired bootstrap with identical draws for every comparison."""

import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

KEYS = [
    "minutes_mae",
    "minutes_rmse",
    "minutes_bias",
    "a_mae",
    "a_rmse",
    "a_bias",
    "m_mae",
    "m_rmse",
    "m_bias",
    "brier",
    "ece",
]


def stats(rows):
    sums = np.zeros(81)
    for r in rows:
        sums[0] += 1
        for i, (k, v) in enumerate([("minutes", "actual_minutes"), ("a", "ya"), ("m", "ym")]):
            err = float(r[k]) - float(r[v])
            sums[1 + 3 * i : 4 + 3 * i] += [abs(err), err * err, err]
        for j in range(7):
            p = float(r[f"p{j + 1}"])
            e = p - int(float(r["ym"]) >= j + 1)
            sums[10] += e * e / 7
            sums[11 + j * 10 + min(9, int(p * 10))] += e / 7
    return sums


def metrics(z):
    means = z[:, 1:11] / z[:, :1]
    means[:, [1, 4, 7]] = np.sqrt(means[:, [1, 4, 7]])
    return np.column_stack([means, np.abs(z[:, 11:]).sum(axis=1) / z[:, 0]])


def write(path, rows):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def run(folder):
    by = defaultdict(lambda: defaultdict(list))
    with (folder / "paired.csv").open() as f:
        for r in csv.DictReader(f):
            by[r["model"]][r["target"]].append(r)
    dates = sorted(by["baseline"])

    def keys(groups):
        return [
            (r["game"], r["pid"], r["actual_minutes"], r["ya"], r["ym"])
            for d in dates
            for r in groups[d]
        ]

    idx = keys(by["baseline"])
    assert len(idx) == len(set(k[:2] for k in idx)) >= 2000
    n = len(dates)
    weights = np.random.default_rng(20261219).multinomial(n, [1 / n] * n, size=5000)
    scores = []
    daily = []
    intervals = []
    res = {}
    for model, groups in by.items():
        assert sorted(groups) == dates and keys(groups) == idx
        mat = np.array([stats(groups[d]) for d in dates])
        res[model] = metrics(np.vstack([mat.sum(axis=0), mat, weights @ mat]))
        scores.append(
            dict(
                model=model,
                n=len(idx),
                changed=sum(r["changed"] == "True" for d in dates for r in groups[d]),
                **dict(zip(KEYS, res[model][0])),
            )
        )
        for i, d in enumerate(dates):
            daily.append(
                dict(model=model, day=d, n=len(groups[d]), **dict(zip(KEYS, res[model][i + 1])))
            )
    for name, control in [(k, "baseline") for k in res if k != "baseline"] + [
        ("box_bridge", "sync_volume"),
        ("delay_plus_boxes", "delay_old_volume"),
    ]:
        diff = res[name] - res[control]
        for i, metric in enumerate(KEYS):
            low, high = np.quantile(diff[n + 1 :, i], [0.025, 0.975])
            intervals.append(
                dict(
                    model=name,
                    control=control,
                    metric=metric,
                    delta=diff[0, i],
                    lower=low,
                    upper=high,
                    days_lower=int(sum(diff[1 : n + 1, i] < 0)),
                )
            )
    write(folder / "scores.csv", scores)
    write(folder / "dates.csv", daily)
    write(folder / "intervals.csv", intervals)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
