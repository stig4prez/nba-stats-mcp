"""Score the frozen historical split, separating tracking and fallback paths."""

import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean


def probability(row, k):
    if row["prob"]:
        return row["prob"][str(k) + "+"]
    mu = row["predicted"]
    return 1 - math.exp(-mu) * sum(mu**i / math.factorial(i) for i in range(k))


def score(records):
    groups = defaultdict(list)
    for row in records:
        groups[row["category"], row["source"]].append(row)
    metrics = []
    for (stat, source), rows in sorted(groups.items()):
        fit = [r for r in rows if r["date"] < "2026-12-14"]
        test = [r for r in rows if r["date"] >= "2026-12-14"]
        factor = (100 + sum(r["actual"] for r in fit)) / (100 + sum(r["predicted"] for r in fit))
        k = {"REB": 5, "AST": 4, "3PT": 2}[stat]
        p = [probability(r, k) for r in test]
        y = [int(r["actual"] >= k) for r in test]
        metrics.append(
            dict(
                category=stat,
                source=source,
                train=len(fit),
                test=len(test),
                factor=factor,
                mae=mean(abs(r["predicted"] - r["actual"]) for r in test),
                corrected_mae=mean(abs(factor * r["predicted"] - r["actual"]) for r in test),
                bias=mean(r["predicted"] - r["actual"] for r in test),
                line=k,
                p=mean(p),
                observed=mean(y),
                brier=mean((a - b) ** 2 for a, b in zip(p, y)),
            )
        )
    return metrics


if __name__ == "__main__":
    print(json.dumps(score(json.loads(Path("validation.json").read_text())), indent=2))
