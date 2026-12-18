"""Compare saved production rows and matched offline player-games."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

lines = [f"{k}+" for k in range(1, 8)]


def records(path):
    with open(path) as source:
        yield from map(json.loads, source)


def compare(base, revised, output):
    old = {p["id"]: p for p in json.loads(Path(base).read_text())["players"]}
    new = {p["id"]: p for p in records(revised)}
    assert old.keys() == new.keys() and len(old) == 326
    with open(output, "x") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "id",
                "nba_id",
                "player",
                "team",
                "minutes",
                "old_source",
                "class",
                "old_3pa",
                "new_3pa",
                "old_3pm",
                "new_3pm",
                "delta",
                "reason",
            ]
            + [v + k for v in ("old_", "new_") for k in lines]
        )
        for key, p in old.items():
            r = new[key]
            assert all(p[k] == r[k] for k in ("player", "team", "nba_id", "minutes", "status"))
            q = r.get("model", {}).get("tracking", {})
            delta = round(r["makes"] - p["makes"], 6) if "makes" in r and "makes" in p else None
            w.writerow(
                [
                    key,
                    p["nba_id"],
                    p["player"],
                    p["team"],
                    p["minutes"],
                    p["source"],
                    q.get("classification", "Unavailable"),
                    p.get("attempts"),
                    r.get("attempts"),
                    p.get("makes"),
                    r.get("makes"),
                    delta,
                    q.get("reason", r.get("missing")),
                ]
                + [x.get("probabilities", {}).get(k) for x in (p, r) for k in lines]
            )


def score(control, revised, output):
    datasets = defaultdict(dict)
    for path in (control, revised):
        for limit, date, pid, y, p, prob, label in records(path):
            assert (date, pid) not in datasets[limit]
            datasets[limit][date, pid] = (y, p, prob, label)
    baseline = datasets[None]
    assert set(datasets) == {None, 0, 0.05, 0.1}
    with open(output, "x") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "limit",
                "class",
                "model",
                "n",
                "MAE",
                "RMSE",
                "bias",
                "Brier",
                "line",
                "forecast",
                "observed",
                "gap",
                "ECE_10",
            ]
        )
        for limit in (0, 0.05, 0.10):
            candidate = datasets[limit]
            assert candidate.keys() == baseline.keys()
            groups = defaultdict(list)
            for key, (y, _, _, label) in candidate.items():
                assert baseline[key][0] == y
                groups[label].append(key)
                groups["All"].append(key)
            for label, keys in sorted(groups.items()):
                for name, model in [("old", baseline), ("new", candidate)]:
                    err = [model[k][1] - model[k][0] for k in keys]
                    pairs = {
                        line: [(model[k][2][line], int(model[k][0] >= int(line[0]))) for k in keys]
                        for line in lines
                    }
                    for line, ps in [("all", sum(pairs.values(), [])), *pairs.items()]:
                        bins = defaultdict(float)
                        for p, y in ps:
                            bins[min(9, int(10 * p))] += p - y
                        forecast = mean(p for p, y in ps)
                        observed = mean(y for p, y in ps)
                        stats = [
                            mean(map(abs, err)),
                            mean(e * e for e in err) ** 0.5,
                            mean(err),
                            mean((p - y) ** 2 for p, y in ps),
                            line,
                            forecast,
                            observed,
                            forecast - observed,
                            sum(map(abs, bins.values())) / len(ps),
                        ]
                        w.writerow(
                            [limit, label, name, len(err)]
                            + [round(v, 6) if isinstance(v, float) else v for v in stats]
                        )


if __name__ == "__main__":
    if sys.argv[1] == "slate":
        compare(*sys.argv[2:])
    else:
        score(*sys.argv[2:])
