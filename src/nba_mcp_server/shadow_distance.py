"""Opt-in shadow feed reader. No worker or model registration."""

import asyncio
import json

from . import server as s

_SPLITS = {
    "season": "Closest Defender",
    "recent": "Closest Defender",
    "catch": "Catch and Shoot",
    "pull": "Pullups",
}
_direct_gate = asyncio.Lock()


async def _feed(label, season, cutoff, recent, player=""):
    kwargs = dict(
        season=season,
        date_to=cutoff,
        last_n_games=recent if label == "recent" else 0,
        split=_SPLITS[label],
    )
    if player:
        # The NBA query is league-wide even for a player. Filter before indexing
        # so an unrelated invalid row cannot invalidate a direct recovery.
        async with _direct_gate:
            await asyncio.sleep(0.5)
            result = await s.get_three_point_tracking(player=player, **kwargs)
    else:
        result = await s.get_three_point_tracking(**kwargs)
    response = json.loads(result[0].text)
    data = response.get("data") or {}
    groups = data.get("groups") or {}
    distance = label in ("season", "recent")
    if response.get("error") or not groups or len(groups) > (4 if distance else 1):
        raise ValueError("incomplete groups")
    index = {}
    seen = set()
    for group, rows in groups.items():
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            pid = str(row.get("PLAYER_ID", ""))
            if not pid.isdecimal() or int(pid) <= 0 or (player and pid != player):
                continue
            identity = pid, group
            if identity in seen:
                if distance:
                    index.get(pid, {}).pop(group, None)
                else:
                    index.pop(pid, None)
                continue
            seen.add(identity)
            try:
                a, m, g = (float(row[k]) for k in ("FG3A", "FG3M", "GP"))
                if not (0 <= m <= a and g > 0 and all(v.is_integer() for v in (a, m, g))):
                    continue
            except (TypeError, KeyError, ValueError):
                continue
            if distance:
                bins = index.setdefault(pid, {})
                bins[group] = row
            else:
                index[pid] = row
    if not index:
        raise ValueError("no valid tracking rows")
    return index


async def player_feeds(feeds, key, season, cutoff, recent):
    local = feeds.copy()
    issues = {}
    for label in _SPLITS:
        if label in feeds:
            # A populated league response may omit this player entirely.
            # Observed bins are validated downstream against matching box logs.
            if key not in feeds[label]:
                issues[label] = "player absent from league feed"
            # A direct query uses exactly this cached league response.
            continue
        if key.isdecimal():
            try:
                local[label] = await _feed(label, season, cutoff, recent, player=key)
                s.logger.info("STIG direct recovery input=%s success", label)
                continue
            except Exception as exc:
                s.logger.warning(
                    "STIG direct recovery input=%s failure=%s", label, type(exc).__name__
                )
        issues[label] = "tracking unavailable"
    return (
        local.get("season", {}).get(key, {}),
        local.get("recent", {}).get(key, {}),
        local.get("catch", {}),
        local.get("pull", {}),
        issues,
    )


async def recover(season, cutoff, recent, samples):
    """Read two league windows once. samples maps NBA ID to (season, team-window) boxes."""
    from .shooting_quality import distance

    if not cutoff or not 1 <= recent <= 30:
        raise ValueError("Date and recent team window required")
    result = {}
    for index, label in enumerate(("season", "recent")):
        try:
            data = await _feed(label, season, cutoff, recent)
        except Exception as exc:
            data = {}
            failure = type(exc).__name__
        else:
            failure = None
        for pid, boxes in samples.items():
            if not str(pid).isdecimal() or int(pid) <= 0:
                raise ValueError("Expected NBA ID")
            row = distance(data.get(str(pid), {}), str(pid), boxes[index])
            if failure:
                row["feed_error"] = failure
            # Do not expose provisional projection weights through the recovery API.
            row.pop("weight")
            result.setdefault(str(pid), {})[label] = row
    return result
