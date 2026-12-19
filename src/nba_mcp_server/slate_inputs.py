"""Read-only pregame evidence. Never imported by projection or backup code."""

import json
from pathlib import Path


def annotate(day, rows):
    if day != "2026-12-19":
        return None
    try:
        data = json.loads(Path(__file__).with_name("dec19_inputs.json").read_bytes())
        if data["day"] != day:
            return None
        summary = {key: data[key] for key in ("issued", "report", "states", "bins")}
        evidence = []
        for row in rows:
            item = data["players"].get(str(row.get("nba_id")))
            if not item or item["team"] != row.get("team"):
                evidence.append({"availability": "unverified roster ID"})
                continue
            pending = data["states"][item["team"]] == "pending"
            status = item.get("status", "pending" if pending else "unlisted")
            details = {
                "availability": status,
                "samples": item.get("samples"),
                "splits": item["splits"],
            }
            if status in ("Out", "Questionable", "Doubtful", "Probable"):
                details["if_out"] = 0
            if status != "Out" and row.get("minutes") is not None:
                details["if_active"] = row["minutes"]
            evidence.append(details)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    for row, entry in zip(rows, evidence, strict=True):
        row["pregame"] = entry
    return summary
