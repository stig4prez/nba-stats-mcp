"""Compare original 190 games before adding subsequent finals."""

import csv
import gc
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from compat import parse
from rebuild import write


def run(snapshot, out):
    groups = defaultdict(list)
    for r in csv.DictReader((snapshot / "results/counts.csv").open()):
        if r["official"]:
            groups[r["game"]].append(r)
    rows = []
    for gid, teams in groups.items():
        root = snapshot / "cache"
        b = json.loads((root / f"game_details/live_{gid}.json").read_text())["game"]
        mapping = {b[k]["teamId"]: b[k]["teamTricode"] for k in ["homeTeam", "awayTeam"]}
        tags = defaultdict(Counter)
        game = parse(root, gid)
        for p in game.items:
            end = p.events[-1]
            if end.offense_team_id not in mapping:
                tail = next((e for e in reversed(p.events) if e.offense_team_id in mapping), None)
                if tail:
                    c = tags[mapping[tail.offense_team_id]]
                    c["terminal_omitted"] += 1
                    c["terminal_ft"] += int(any(e.action_type == "freethrow" for e in p.events))
                continue
            c = tags[mapping[end.offense_team_id]]
            if not end.count_as_possession:
                c["excluded"] += 1
                c["period_end"] += int(end.seconds_remaining == 0)
                c["ft_excluded"] += int(any(e.action_type == "freethrow" for e in p.events))
            c["ft_segments"] += int(any(e.action_type == "freethrow" for e in p.events))
            c["cross_period"] += int(p.events[0].period != end.period)
            c["bad_lineup"] += int(any(len(v) != 5 for v in end.current_players.values()))
        for r in teams:
            c = tags[r["team"]]
            assert int(r["segments"]) - int(r["counted"]) == c["excluded"]
            rows.append(
                dict(
                    **r,
                    **{
                        k: c[k]
                        for k in [
                            "excluded",
                            "period_end",
                            "ft_excluded",
                            "ft_segments",
                            "cross_period",
                            "bad_lineup",
                            "terminal_omitted",
                            "terminal_ft",
                        ]
                    },
                    fixed_delta=int(r["segments"]) + c["terminal_omitted"] - float(r["official"]),
                    raw_delta=int(r["segments"]) - float(r["official"]),
                )
            )
        del game
        gc.collect()
    write(out / "possessions.csv", rows)
    for sample in (rows, [r for r in rows if float(r["delta"])]):
        d = [float(r["delta"]) for r in sample]
        print(
            len(d),
            mean(map(abs, d)),
            mean(d),
            mean(abs(v) / float(r["official"]) for r, v in zip(sample, d)),
            min(d),
            max(d),
        )
        print(
            {
                k: sum(r[k] for r in sample)
                for k in ("excluded", "period_end", "ft_excluded", "cross_period", "bad_lineup")
            },
            Counter(r["raw_delta"] for r in sample),
            Counter(
                "improved"
                if abs(r["raw_delta"]) < abs(float(r["delta"]))
                else "same"
                if abs(r["raw_delta"]) == abs(float(r["delta"]))
                else "worse"
                for r in sample
            ),
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
