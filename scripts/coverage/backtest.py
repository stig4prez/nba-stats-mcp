"""Only dates strictly earlier than each target enter a prediction."""

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

import numpy as np
from feeds import BINS
from fetch import TEAMS, schedule
from rebuild import write
from study import splits


def score(rows, label):
    result = dict(
        sample=label,
        n=len(rows),
        games=len({r["game"] for r in rows}),
        changed=sum(r["new_a"] != r["pred_a"] or r["new_m"] != r["pred_m"] for r in rows),
    )
    for k in ["a", "m"]:
        for model in ("pred", "new"):
            e = [r[model + "_" + k] - r[k] for r in rows]
            result.update(
                {
                    model + "_" + k + "_mae": mean(map(abs, e)),
                    model + "_" + k + "_rmse": mean(x * x for x in e) ** 0.5,
                    model + "_" + k + "_bias": mean(e),
                }
            )
    return result


def rotation(games):
    return {i: mean(g.get(i, 0) for g in games) for i in set().union(*games)}


def onoff(root, folds, out):
    history = defaultdict(list)
    teams = defaultdict(list)
    records = []
    for gid, (day, tip, clubs, status) in schedule(root):
        if status != 3:
            continue
        g = json.loads((root / f"derived/{gid}.json").read_text())
        for team in sorted(TEAMS.intersection(clubs)):
            players = [p for p in g["players"] if p["team"] == team]
            current = {p["id"]: p["box_seconds"] / 60 for p in players}
            prev = teams[team]
            reference = rotation(prev[-10:-2])
            recent = rotation(prev[-2:])
            # Actual inactive group is a scoring label only.
            absent = {i for i, m in reference.items() if m >= 25 and i not in current}
            shifted = {i for i, m in reference.items() if m >= 20 and m - recent.get(i, 0) >= 10}
            for p in players:
                i = p["id"]
                h = history[team, i]
                fold = folds.get((gid, i))
                if fold:
                    _, pairs, rate = splits(h)
                    changes = []
                    for mate in sorted(shifted - {i}):
                        if mate not in pairs or rate == 0:
                            continue
                        off, on = pairs[mate]
                        if min(off["poss"], on["poss"]) < 50:
                            continue
                        changes.append(
                            (off["shrunk100"] - on["shrunk100"])
                            / (100 * rate)
                            * (reference[mate] - recent.get(mate, 0))
                            / 48
                        )
                    factor = 1 + max(-0.10, min(0.10, mean(changes))) if changes else 1
                    records.append(
                        dict(
                            **fold,
                            major=bool(absent),
                            rotation=bool(shifted - {i}),
                            eligible=len(changes),
                            new_a=fold["pred_a"] * factor,
                            new_m=fold["pred_m"] * factor,
                        )
                    )
                lines = defaultdict(Counter)
                for x in g["poss"]:
                    if i in x[1]:
                        lines[tuple(x[1])]["poss"] += x[5]
                for x in g["shots"]:
                    if x[1] == i:
                        c = lines[tuple(x[4])]
                        c["a"] += 1
                        c["m"] += x[2]
                h.append(Counter(dict(p, roster=list(current), lines=lines)))
            prev.append(current)
    write(out / "onoff_folds.csv", records)
    return [
        score([r for r in records if test(r)], label)
        for label, test in [
            ("major_absence", lambda r: r["major"]),
            ("rotation_change", lambda r: r["rotation"]),
            ("both", lambda r: r["major"] and r["rotation"]),
            ("all", lambda r: True),
        ]
    ]


def load_bins(folder, day, field):
    data = defaultdict(dict)
    for idx, value in enumerate(BINS[field]):
        path = folder / (day[5:] + "-2026-" + field + "-" + str(idx) + ".json")
        obj = json.loads(path.read_text())
        assert (
            obj["parameters"][field] == value
            and obj["parameters"]["DateTo"] == day[5:].replace("-", "/") + "/2026"
        )
        block = obj["resultSets"][0]
        for row in block["rowSet"]:
            d = dict(zip(block["headers"], row))
            key = (d["PLAYER_LAST_TEAM_ABBREVIATION"], int(d["PLAYER_ID"]))
            if idx in data[key]:
                raise ValueError("duplicate split")
            data[key][idx] = d
    return data


def mix(groups, box, size):
    a, m, n = box
    if not groups or not a:
        return "missing", None
    if any(d["GP"] != n or not 0 <= d["FG3M"] <= d["FG3A"] for d in groups.values()):
        return "invalid", None
    counts = [groups[j]["FG3A"] if j in groups else 0 for j in range(size)]
    made = sum(d["FG3M"] for d in groups.values())
    if sum(counts) != a or made != m:
        return "discrepant", None
    # Missing rows can only contribute zero threes when the partition exhausts the box.
    return "exact", np.array(counts) / a


def regress(train, x):
    X = np.array([a for a, b in train])
    Y = np.array([b for a, b in train])
    center = X.mean(axis=0)
    X = X - center
    return (x - center) @ np.linalg.solve(
        X.T @ X + 10 * np.eye(X.shape[1]), X.T @ (Y - Y.mean(axis=0))
    )


def shooting(folder, results, folds, out):
    dates = ["2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-18"]
    apps = list(csv.DictReader((results / "appearances.csv").open()))
    coverage = []
    tested = []
    metrics = []
    for field, groups in BINS.items():
        train = []
        records = []
        for idx, day in enumerate(dates):
            if field == "CloseDefDistRange" and idx != 4:
                continue
            data = load_bins(folder, day, field)
            box = defaultdict(lambda: [0, 0, 0])
            for r in apps:
                if r["day"] <= day and r["team"] in TEAMS:
                    v = box[r["team"], int(r["id"])]
                    v[0] += int(r["a"])
                    v[1] += int(r["m"])
                    v[2] += 1
            features = {}
            for key, b in box.items():
                state, x = mix(data[key], b, len(groups))
                coverage.append(
                    dict(
                        field=field,
                        cutoff=day,
                        team=key[0],
                        id=key[1],
                        box_a=b[0],
                        box_m=b[1],
                        gp=b[2],
                        bins=len(data[key]),
                        state=state,
                    )
                )
                if x is not None:
                    features[key] = x
            if idx == 4:
                break
            batch = []
            for r in folds.values():
                if not day < r["day"] <= dates[idx + 1]:
                    continue
                x = features.get((r["team"], r["id"]))
                if x is None:
                    continue
                if train:
                    da, dm = regress(train, x)
                    a = max(0, r["pred_a"] + da)
                    m = min(a, max(0, r["pred_m"] + dm))
                    records.append(
                        dict(**r, field=field, cutoff=day, training=len(train), new_a=a, new_m=m)
                    )
                batch.append((x, [r["a"] - r["pred_a"], r["m"] - r["pred_m"]]))
            train.extend(batch)
        if records:
            metrics.append(score(records, field))
            tested.extend(records)
    write(out / "coverage.csv", coverage)
    write(out / "split_folds.csv", tested)
    return metrics


if __name__ == "__main__":
    root, results, folder, out = map(Path, sys.argv[1:])
    folds = {}
    for r in csv.DictReader((results / "folds.csv").open()):
        if r["model"] != "baseline":
            continue
        row = {k: r[k] for k in ("day", "game", "team")}
        row["id"] = int(r["id"])
        row.update({k: float(r[k]) for k in ("a", "m", "pred_a", "pred_m")})
        folds[r["game"], row["id"]] = row
    write(out / "metrics.csv", onoff(root, folds, out) + shooting(folder, results, folds, out))
