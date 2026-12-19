"""Join a dated official report to the read-only December 19 snapshot."""

import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


TEAMS = dict(
    zip(
        [
            "Portland Trail Blazers",
            "Charlotte Hornets",
            "Orlando Magic",
            "Atlanta Hawks",
            "Chicago Bulls",
            "Dallas Mavericks",
            "Los Angeles Lakers",
            "Denver Nuggets",
        ],
        "POR CHA ORL ATL CHI DAL LAL DEN".split(),
    )
)


def norm(name):
    return re.sub("[^a-z]", "", unicodedata.normalize("NFKD", name).lower())


def parse(text):
    stamp = datetime.strptime(
        re.search(r"Injury Report:\s*(\d+/\d+/\d+ \d+:\d+ [AP]M)", text)[1], "%m/%d/%y %I:%M %p"
    ).replace(tzinfo=ZoneInfo("America/New_York"))
    team = None
    states = {}
    rows = []
    for line in text.split("12/19/2026", 1)[1].splitlines():
        if re.match(r"\d+/\d+/2026", line.strip()):
            break
        for name, code in TEAMS.items():
            if name in line:
                team = code
                states[team] = "pending" if "NOT YET SUBMITTED" in line else "submitted"
        m = re.search(r"(.+?)\s{2,}(Questionable|Out|Doubtful|Probable|Available)\b", line)
        if m:
            last, first = re.split(r"\s{2,}", m[1].strip())[-1].split(",", 1)
            rows.append((team, first.strip() + " " + last, m[2]))
    if set(states) != set(TEAMS.values()):
        raise ValueError("incomplete report layout")
    return stamp, states, rows


def scenarios(status, minutes):
    if status == "Out":
        return None, 0
    if minutes is None:
        return None, 0 if status in ("Doubtful", "Questionable", "Probable") else None
    return minutes, 0 if status in ("Doubtful", "Questionable", "Probable") else None


def audit(backup, pdf, cutoff, out):
    from rebuild import write
    import hashlib

    envelope = json.loads(backup.read_text())
    data = envelope["payload"]
    digest = hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if digest != envelope["sha256"] or digest != backup.stem:
        raise ValueError("payload checksum mismatch")
    meta = json.loads(pdf.with_suffix(".meta").read_text())
    stamp, states, rows = parse(
        subprocess.check_output(["pdftotext", "-layout", pdf, "-"], text=True)
    )
    if max(stamp, datetime.fromisoformat(meta["received"])) > datetime.fromisoformat(cutoff):
        raise ValueError("future report")
    ids = defaultdict(set)
    for game in data["snapshot"]["games"]:
        for t in game:
            for p in t["players"]:
                if str(p.get("nba_id")).isdecimal():
                    ids[t["team"], norm(p["name"])].add(str(p["nba_id"]))
    for path in pdf.parent.glob("12-18-2026-*.json"):
        if datetime.fromisoformat(
            json.loads(path.with_suffix(".meta").read_text())["received"]
        ) > datetime.fromisoformat(cutoff):
            continue
        block = json.loads(path.read_text())["resultSets"][0]
        for row in block["rowSet"]:
            player = dict(zip(block["headers"], row))
            ids[player["PLAYER_LAST_TEAM_ABBREVIATION"], norm(player["PLAYER_NAME"])].add(
                str(player["PLAYER_ID"])
            )
    report = []
    status = {}
    for team, name, state in rows:
        matches = ids[team, norm(name)]
        if (team, name) == ("POR", "Hansen Yang") and ids[team, "yanghansen"] == {"1642905"}:
            matches = matches | {"1642905"}
        pid = next(iter(matches)) if len(matches) == 1 else ""
        if pid:
            if (team, pid) in status:
                raise ValueError("duplicate ID")
            status[team, pid] = state
        report.append(
            dict(team=team, name=name, nba_id=pid, status=state, issued=stamp.isoformat(), **meta)
        )
    write(out / "injuries.csv", report)
    allrows = []
    gaps = []
    for p in data["players"]:
        t = p["team"]
        pid = str(p.get("nba_id") or "")
        model = p.get("model", {})
        s = status.get((t, pid), "unsubmitted" if states[t] == "pending" else "unlisted")
        minutes = p.get("minutes")
        active, inactive = scenarios(s, minutes)
        problems = {}

        def gap(k, cause, source):
            problems[k] = (cause, source)

        if not pid:
            gap("identity", "No verified NBA ID", "NBA team roster and transaction log")
        if not minutes:
            gap("minutes", p.get("missing"), "NBA rotations and last ten official boxes")
        if not model:
            gap(
                "model",
                p.get("missing"),
                "NBA roster and player game log. Recheck eligibility before using any splits",
            )
        for k in model.get("missing_adjustments", []):
            if "distance" in k:
                gap(
                    k,
                    model.get("reason") or k,
                    "NBA LeagueDashPlayerPtShot defender bins with matched team windows",
                )
            elif k == "fatigue_multiplier":
                gap(k, "No supplied factor", "NBA schedule and dated minutes")
            elif k == "role_multiplier":
                gap(k, "No verified role multiplier", "NBA live lineups and confirmed availability")
            elif k == "injury_status":
                gap(k, "Saved status unlisted", "NBA official injury PDF and transactions")
            elif k in ("corner_pct", "above_pct", "corner_share", "opponent_zone_efficiency"):
                gap(
                    k,
                    model.get("adjustments", {}).get("shot_zone_unavailable")
                    or "No usable shooting zone input",
                    "NBA shot chart or team shot locations",
                )
            else:
                gap(
                    k,
                    "Style absent or incompatible with box totals",
                    "NBA catch-and-shoot and pull-up splits",
                )
        if s in ("unsubmitted", "unlisted"):
            gap("official_availability", s, "Next official injury report and inactive list")
        if s == "Out" and minutes:
            gap(
                "status_conflict",
                "Positive saved minutes despite newer Out designation",
                "Use zero in out scenario only",
            )
        for label, error in model.get("adjustments", {}).get("feed_errors", {}).items():
            gap(label, str(error), "Retry the affected NBA feed")
        base = dict(team=t, player=p["player"], nba_id=pid)
        for key, (cause, source) in problems.items():
            gaps.append(dict(**base, input=key, cause=cause, free_source=source))
        allrows.append(
            dict(
                **base,
                baseline_status=p["status"],
                baseline_minutes=minutes,
                official=s,
                issued=stamp.isoformat(),
                received=meta["received"],
                if_active=active,
                if_out=inactive,
                attempts=p.get("attempts"),
                makes=p.get("makes"),
                present="|".join(p.get("inputs", [])),
                gaps="|".join(problems),
            )
        )
    write(out / "baseline_audit.csv", allrows)
    write(out / "input_gaps.csv", gaps)
    print(
        len(allrows),
        Counter(x["official"] for x in allrows),
        Counter(x["input"] for x in gaps),
        [x["name"] for x in report if not x["nba_id"]],
    )


if __name__ == "__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
