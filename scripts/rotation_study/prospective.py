"""December 19 pregame lock and final-only paired grading. No database access."""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

from nba_mcp_server.stig_3pt import project

DIGEST = "cf652ed8ffdb570192d3632373a176e91292461ffe5addcaea341a7907a5eb0d"
GAMES = {
    "0022600396": ["POR", "CHA"],
    "0022600397": ["ORL", "ATL"],
    "0022600398": ["CHI", "DAL"],
    "0022600399": ["LAL", "DEN"],
}
LOCK = datetime.fromisoformat("2026-12-19T23:00:00+00:00")


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def require(ok):
    if not ok:
        raise ValueError("Integrity or cutoff check failed")


def rebuild(p, h, bulk):
    model = p["model"]
    ad = model["adjustments"]
    f = model["factors"]
    n = 10
    if p["source"] == "STIG tracking":
        groups = bulk["feeds"]["recent"][p["nba_id"]]
        require({k: [r["FG3A"], r["FG3M"]] for k, r in groups.items()} == model["recent_distance"])
        gps = {r["GP"] for r in groups.values()}
        require(len(gps) == 1)
        n = int(gps.pop())

    def box(rows):
        return [sum(r[k] for r in rows) for k in ("MIN", "FG3A", "FG3M")]

    sm, sa, sy = box(h)
    rm, ra, ry = box(h[:n])
    require(sa == model["season"] and ra == model["recent"])
    w = min(0.5, rm / 400)
    rate = (1 - w) * sa / sm + w * ra / rm
    pct = (1 - w) * (sy + 18) / (sa + 50) + w * (ry + 18) / (ra + 50)
    style = ad.get("style_efficiency")
    if style:
        pct = (1 - style["weight"]) * pct + style["weight"] * (
            (style["makes"] + 18) / (style["attempts"] + 50)
        )
    z = ad.get("shot_zones")
    share = 0
    corner = above = pct
    if z:
        ca, cm = z["corner"]
        aa, am = z["above"]
        require(ca + aa == sa and cm + am == sy)
        share = ca / sa
        delta = ad.get("opponent_zone_efficiency", {}).get("deltas", {})
        corner = min(1, max(0, (cm + 50 * pct) / (ca + 50) + delta.get("corner", 0)))
        above = min(1, max(0, (am + 50 * pct) / (aa + 50) + delta.get("above", 0)))
    return dict(
        attempts_per_minute=rate,
        corner_share=share,
        corner_pct=corner,
        above_pct=above,
        role_multiplier=ad.get("teammate_off", {}).get("factor", 1),
        pace_multiplier=f["pace_multiplier"],
        defense_multiplier=f["defense_multiplier"],
    )


def forecast(m, kw):
    result = project(minutes=m, **kw)
    return dict(minutes=m, a=result["attempts"], m=result["makes"], prob=result["probabilities"])


def freeze(source, cache, out):
    require(datetime.now(timezone.utc) < LOCK)
    payload = json.loads(source.read_bytes())["payload"]
    require(hashlib.sha256(canonical(payload)).hexdigest() == DIGEST)
    bulk = json.loads(cache.read_bytes())
    rows = []
    for p in payload["players"]:
        pid = p["nba_id"]
        row = {k: p[k] for k in ("id", "nba_id", "team", "player", "status")}
        row["game"] = next(g for g, t in GAMES.items() if p["team"] in t)
        if p.get("probabilities"):
            h = sorted(bulk["logs"][pid], key=lambda r: r["GAME_DATE"], reverse=True)
            require(
                all(
                    r["GAME_DATE"] < "2026-12-19" and str(r["PLAYER_ID"]) == pid and r["MIN"] > 0
                    for r in h
                )
                and len({r["GAME_ID"] for r in h}) == len(h)
            )
            kw = rebuild(p, h, bulk)
            prod = forecast(p["minutes"], kw)
            require(
                prod
                == dict(
                    minutes=p["minutes"], a=p["attempts"], m=p["makes"], prob=p["probabilities"]
                )
            )
            minutes = min(
                48, 0.5 * mean(r["MIN"] for r in h[:3]) + 0.5 * mean(r["MIN"] for r in h[:10])
            )
            row.update(
                production=prod,
                shadow=forecast(minutes, kw),
                samples=[min(3, len(h)), min(10, len(h))],
            )
        else:
            row["missing"] = p["missing"]
        rows.append(row)
    stamp = datetime.now(timezone.utc)
    require(
        stamp < LOCK
        and len(rows) == len({p["id"] for p in rows}) == 119
        and sum("shadow" in r for r in rows) == 112
    )
    raw = canonical(
        dict(
            created=stamp.isoformat(),
            source=DIGEST,
            cache_sha256=hashlib.sha256(cache.read_bytes()).hexdigest(),
            players=rows,
        )
    )
    with out.open("xb") as f:
        f.write(raw)
    print(stamp.isoformat(), hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    freeze(*map(Path, sys.argv[1:]))
