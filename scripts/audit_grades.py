"""Replay immutable, pre-tip STIG exports. Never load signing credentials."""

import csv
import json
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from math import sqrt
from pathlib import Path
from statistics import mean

from nba_mcp_server import distance_grade as dg
from nba_mcp_server import shooting_backups as backups
from nba_mcp_server.tracking import CODES


def load(path, **params):
    d = json.loads(path.read_bytes())
    if any(str(d["parameters"][k]) != str(v) for k, v in params.items()):
        raise ValueError(path)
    b = d["resultSets"][0]
    return [dict(zip(b["headers"], r, strict=True)) for r in b["rowSet"]]


def reference(root, logs, end):
    history = defaultdict(list)
    for r in logs:
        if r["GAME_DATE"] <= end and r["MIN"] > 0:
            history[str(r["PLAYER_ID"])].append(r)
    bulk = dict(logs=history)
    ref = defaultdict(dict)
    for window, n in [("season", 0), ("recent", 10)]:
        groups = defaultdict(dict)
        for i, label in enumerate(dg.BINS):
            path = (root / "recent" if n else root) / f"{end[5:]}-2026-CloseDefDistRange-{i}.json"
            for r in load(
                path,
                Season="2026-27",
                DateTo=end[5:].replace("-", "/") + "/2026",
                LastNGames=n,
                CloseDefDistRange=label,
                PerMode="Totals",
                SeasonType="Regular Season",
            ):
                pid = str(r["PLAYER_ID"])
                if label in groups[pid]:
                    raise ValueError("Duplicate bin")
                groups[pid][label] = r
        for pid, h in history.items():
            ref[pid][window] = dg.evidence(bulk, pid, groups[pid], bool(n))
    return ref


def write(path, rows):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def compare(path, day, ref):
    envelope = json.loads(path.read_bytes())
    data = envelope["payload"]
    if backups.sha(backups.encode(data)) != envelope["sha256"]:
        raise ValueError("Digest")
    backups.validate(data, day)
    results = []
    revised = deepcopy(data["players"])
    dg.attach(revised, ref)
    for p, candidate in zip(data["players"], revised, strict=True):
        if {k: v for k, v in candidate.items() if k != "tracking_grade"} != p:
            raise ValueError("Projection or input changed")
        m = p.get("model", {})
        pid = str(p.get("nba_id") or "")
        q = candidate["tracking_grade"]
        old = (
            ("Tracking" if m.get("style") else "Partial")
            if p["source"] == "STIG tracking"
            else ("Fallback" if p.get("probabilities") else "Unavailable")
        )
        row = dict(
            id=p["id"],
            nba_id=pid,
            team=p["team"],
            player=p["player"],
            previous=old,
            source=p["source"],
            classification=q["label"],
            minutes=p.get("minutes"),
            status=p["status"],
        )
        for k in ("season", "recent"):
            w = q.get(k, {})
            for field in ("label", "percent", "attempts", "box_attempts", "reason"):
                row[k + "_" + field] = w.get(field)
        # Classification is a post-processing step. Keep all production forecasts frozen.
        for k in ("attempts", "makes"):
            row["old_" + k] = p.get(k)
            row["new_" + k] = candidate.get(k)
            row["delta_" + k] = None if p.get(k) is None else row["new_" + k] - row["old_" + k]
        row["missing"] = " | ".join(
            filter(None, [p.get("missing"), *m.get("missing_adjustments", [])])
        )
        row["legacy_reason"] = m.get("reason")
        results.append(row)
    print(day, len(results), Counter(r["classification"] for r in results))
    return results, list(zip(data["players"], revised, strict=True))


def metrics(pairs):
    out = dict(n=len(pairs))
    for key, actual in [("attempts", "FG3A"), ("makes", "FG3M")]:
        e = [p[key] - r[actual] for p, r in pairs]
        out[key + "_mae"] = mean(map(abs, e))
        out[key + "_rmse"] = sqrt(mean(v * v for v in e))
        out[key + "_bias"] = mean(e)
    for line in range(1, 8):
        probs = [(p["probabilities"][f"{line}+"], int(r["FG3M"] >= line)) for p, r in pairs]
        bins = defaultdict(list)
        for v, y in probs:
            bins[min(9, int(v * 10))].append(v - y)
        out[f"brier_{line}"] = mean((v - y) ** 2 for v, y in probs)
        out[f"ece_{line}"] = sum(abs(sum(b)) for b in bins.values()) / len(probs)
    for k in ("brier", "ece"):
        out[k] = mean(out[f"{k}_{i}"] for i in range(1, 8))
    return out


def run(current, prior, today, yesterday, out):
    logs = load(
        current / "league.json", Season="2026-27", SeasonType="Regular Season", DateTo="12/18/2026"
    )
    ref = reference(current, logs, "2026-12-18")
    (out / "distance_20261218.json").write_text(
        "{\n"
        + ",\n".join(
            json.dumps(k) + ":" + json.dumps(v, sort_keys=True, separators=(",", ":"))
            for k, v in sorted(ref.items())
        )
        + "\n}\n"
    )
    rows, _ = compare(today, "2026-12-19", ref)
    write(out / "players.csv", rows)
    previous = reference(prior, logs, "2026-12-17")
    rows, players = compare(yesterday, "2026-12-18", previous)
    actual = {}
    for r in logs:
        if r["GAME_DATE"] == "2026-12-18" and r["MIN"] > 0:
            k = (str(r["PLAYER_ID"]), r["TEAM_ABBREVIATION"])
            if k in actual:
                raise ValueError("Duplicate outcome")
            actual[k] = r
    grouped = defaultdict(list)
    for row, p in zip(rows, players, strict=True):
        r = actual.get((row["nba_id"], CODES.get(row["team"], row["team"])))
        if r and p[0].get("probabilities"):
            for k in ["All", row["classification"]]:
                grouped[k].append((p, r))
    scores = []
    for k, pairs in grouped.items():
        for idx, model in enumerate(("production", "graduated")):
            scores.append(
                dict(classification=k, model=model, **metrics([(p[idx], r) for p, r in pairs]))
            )
    write(out / "metrics.csv", scores)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
