"""Assess overlapping shooting splits against a fixed box-score sample."""

TOLERANCE = 0.05


def counts(row, pid, box):
    if str(row["PLAYER_ID"]) != pid:
        raise ValueError("identity mismatch")
    if float(row["GP"]) != box["games"]:
        raise ValueError("game count mismatch")
    a, m = float(row["FG3A"]), float(row["FG3M"])
    if not (a.is_integer() and m.is_integer() and 0 <= m <= a):
        raise ValueError("invalid counts")
    return a, m


def subset(a, m, box):
    return 0 <= m <= a and m <= box["makes"] and a - m <= box["attempts"] - box["makes"]


def distance(groups, pid, box):
    n = box["attempts"]
    report = dict(
        status="missing",
        bins=len(groups),
        box_attempts=n,
        box_makes=box["makes"],
        games=box["games"],
        weight=0,
    )
    if not groups:
        return report
    try:
        pairs = [counts(r, pid, box) for r in groups.values()]
    except (ValueError, TypeError, KeyError) as exc:
        report.update(
            status="rejected", reason=str(exc) if isinstance(exc, ValueError) else "invalid row"
        )
        return report
    a, m = map(sum, zip(*pairs))
    da, dm = a - n, m - box["makes"]
    report.update(attempts=a, makes=m, delta_attempts=da, delta_makes=dm)
    if not n or not a:
        report.update(status="empty", reason="no usable attempts")
        return report
    confidence = 1
    if len(groups) < 4:
        if not subset(a, m, box):
            report.update(status="rejected", reason="observed bins exceed box counts")
            return report
        status = "partial"
        confidence = 0.5 * a / n
    elif da or dm:
        error = max(abs(da), abs(dm), abs(da - dm)) / n
        if n < 20 or error > TOLERANCE:
            report.update(status="rejected", reason="shot discrepancy exceeds limit")
            return report
        status = "adjusted"
        confidence = 0.5 * (1 - error)
    else:
        status = "exact"
    # Estimate a mix of bin efficiencies, shrinking sparse bins toward box skill.
    prior = (box["makes"] + 18) / (n + 50)
    estimate = sum(x * (y + 30 * prior) / (x + 30) for x, y in pairs) / a
    report.update(status=status, efficiency=estimate, weight=0.2 * confidence * a / (a + 80))
    return report


def blend(pid, sm, rm, a, b, catch, pull, w, pct):
    windows = [distance(g, pid, box) for g, box in ((a, sm), (b, rm))]
    # Convex combination. Recent observations already occur in the season.
    for report, share in zip(windows, (1 - w, w)):
        report["weight"] *= share
    pct += sum(r["weight"] * (r.get("efficiency", pct) - pct) for r in windows)
    styles = {}
    gaps = []
    for label, feed in (("catch", catch), ("pullup", pull)):
        try:
            row = feed[pid]
            x, y = counts(row, pid, sm)
            if x and subset(x, y, sm):
                styles[label] = dict(FG3A=x, FG3M=y)
            else:
                gaps.append(label)
        except (KeyError, ValueError, TypeError):
            gaps.append(label)
    sa = sum(r["FG3A"] for r in styles.values())
    made = sum(r["FG3M"] for r in styles.values())
    adjustments = {}
    if styles and subset(sa, made, sm):
        weight = 0.15 * sa / sm["attempts"]
        pct += weight * ((made + 18) / (sa + 50) - pct)
        adjustments["style_efficiency"] = dict(attempts=sa, makes=made, weight=weight, **styles)
    elif styles:
        gaps.append("conflicting styles")
    statuses = [r["status"] for r in windows]
    if statuses == ["exact", "exact"]:
        label = "Full Tracking"
    elif all(s in ("adjusted", "exact") for s in statuses):
        label = "Adjusted Tracking"
    elif any(r["weight"] for r in windows) or adjustments:
        label = "Partial Tracking"
    else:
        label = "Fallback"
    report = dict(
        classification=label,
        season=windows[0],
        recent=windows[1],
        style_gaps=gaps,
        reason=f"Season {statuses[0]}, recent {statuses[1]}, style {'used' if adjustments else 'unavailable'}",
    )
    return pct, report, adjustments


def recent_games(bulk, pid, limit, available):
    """NBA LastNGames uses team games. Require a contiguous player-history prefix."""
    default = min(limit, available)
    if not bulk or not bulk.get("logs", {}).get(pid):
        return default
    log = sorted(bulk["logs"][pid], key=lambda r: r["GAME_DATE"], reverse=True)
    if bulk.get("window_start"):
        from datetime import datetime

        start = datetime.strptime(bulk["window_start"], "%m/%d/%Y").date().isoformat()
        return sum(r["GAME_DATE"] >= start for r in log)
    team = log[0].get("TEAM_ID")
    if not team:
        return default
    key = ("team_dates", limit)
    if key not in bulk:
        teams = {}
        for history in bulk["logs"].values():
            for row in history:
                teams.setdefault(row.get("TEAM_ID"), set()).add((row["GAME_DATE"], row["GAME_ID"]))
        bulk[key] = {
            t: {gid for _, gid in sorted(games, reverse=True)[:limit]} for t, games in teams.items()
        }
    ids = bulk[key][team]
    games = [r for r in log if r["GAME_ID"] in ids and r["TEAM_ID"] == team]
    if games != log[: len(games)]:
        return 0
    return len(games)


def zone_inputs(zones, box, pct):
    """Use the box prior for the unobserved remainder of a single valid zone."""
    n = box["attempts"]
    valid = {}
    for name in ("corner", "above"):
        try:
            a, m = map(float, zones[name])
            if a.is_integer() and m.is_integer() and subset(a, m, box):
                valid[name] = [a, m]
        except (KeyError, ValueError, TypeError):
            continue
    if (
        not n
        or not valid
        or (len(valid) == 2 and list(map(sum, zip(*valid.values()))) != [n, box["makes"]])
    ):
        return {}, {}
    fields = dict(corner_pct=pct, above_pct=pct)
    for name, (a, m) in valid.items():
        fields[name + "_pct"] = (m + 50 * pct) / (a + 50)
    fields["corner_share"] = (
        valid["corner"][0] / n if "corner" in valid else 1 - valid["above"][0] / n
    )
    return fields, valid
