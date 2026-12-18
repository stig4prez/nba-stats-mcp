"""Export one row per roster entry and check every saved availability scenario."""

import csv
import json
from pathlib import Path


def audit(data):
    seen = set()
    for pair in data["games"]:
        for t in pair:
            for scenario in t["scenarios"]:
                assert sum(r["MIN"] for r in scenario["rows"]) == 240
                for p, r in zip(t["players"], scenario["rows"], strict=True):
                    assert p["id"] == r["id"] and 0 <= r["MIN"] <= 48
                    if p["status"] == "Out" or p["id"] in scenario["out"]:
                        assert not r["MIN"]
            for p, r in zip(t["players"], t["scenarios"][0]["rows"], strict=True):
                assert p["id"] not in seen
                seen.add(p["id"])
                m = p["model"]
                row = dict(
                    team=t["team"],
                    name=p["name"],
                    espn=p["id"],
                    nba=p.get("nba_id"),
                    verification=p.get("verified_by", "Unverified"),
                    status=p["status"],
                    report=p["injury_source"],
                    games=p["games"],
                    minutes=r["MIN"],
                )
                for stat in ["REB", "AST", "3PT"]:
                    entry = m.get(stat, {})
                    row[stat] = r[stat]
                    row[stat + "_source"] = entry.get("source", p["fallback"].get(stat))
                    row[stat + "_reason"] = entry.get("reason") or m["missing"].get(stat)
                    for w in ["season", "recent"]:
                        row[stat + "_" + w + "_opportunities"] = entry.get(w)
                th = m.get("3PT", {})
                row.update(
                    zones=json.dumps(th.get("zones")),
                    season_distance_bins=len(th.get("distance", {})),
                    recent_distance_bins=len(th.get("recent_distance", {})),
                    style_available=th.get("style"),
                    projected_attempts=round(th["attempts"] * r["MIN"] / m["minutes"], 3)
                    if th
                    else None,
                )
                yield row


if __name__ == "__main__":
    rows = list(audit(json.loads(Path("src/nba_mcp_server/dec18.json").read_text())))
    with Path("audit.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
