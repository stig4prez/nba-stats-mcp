"""Offline reliability evaluation for conditional-on-appearance shooting forecasts."""

from itertools import groupby
from statistics import mean


def holdout(records):
    dates = sorted({r["date"] for r in records})
    if len(dates) < 2:
        return {"error": "Need at least two distinct forecast dates"}
    cutoff = dates[len(dates) * 2 // 3]
    train = [r for r in records if r["date"] < cutoff]
    test = [r for r in records if r["date"] >= cutoff]

    def samples(rows):
        for row in rows:
            for k in range(1, 8):
                yield row["probabilities"][f"{k}+"], int(row["actual"] >= k)

    # One monotone reliability curve shared across thresholds preserves tail order.
    # Pool adjacent violators, treating equal forecasts as one block.
    blocks = []
    for p, group in groupby(sorted(samples(train)), key=lambda pair: pair[0]):
        outcomes = [y for _, y in group]
        blocks.append((p, sum(outcomes), len(outcomes)))
        while len(blocks) > 1:
            _, a, n = blocks[-2]
            _, b, m = blocks[-1]
            if a * m <= b * n:
                break
            blocks[-2:] = [(p, a + b, n + m)]

    curve = [(upper, hits / n) for upper, hits, n in blocks]

    def calibrated(p):
        return next((q for upper, q in curve if p <= upper), curve[-1][1])

    return dict(
        method="pooled isotonic, 1+ through 7+, evaluation only",
        test_start=cutoff,
        training_games=len(train),
        test_games=len(test),
        curve=curve,
        raw_brier=mean((p - y) ** 2 for p, y in samples(test)),
        calibrated_brier=mean((calibrated(p) - y) ** 2 for p, y in samples(test)),
    )
