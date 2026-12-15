"""Experimental injury-role adjustment, using disjoint historical game samples."""
import math
from stig_v2_core import simulate

def adjust(baseline, games, absent, cutoff, prior_minutes=300, prior_games=10):
    """baseline: core scenario dict from games with target teammates available.
    games: one row per game, with game_id, available_at (aware datetime),
    absent (complete known absence set), minutes, reb_chances, potential_ast.
    Caller must ensure baseline is pregame and disjoint from matched games.
    Exact absence sets only; no stacking individual injury multipliers."""
    if cutoff.utcoffset() is None or not math.isfinite(prior_minutes) or prior_minutes<=0 or not math.isfinite(prior_games) or prior_games<=0:
        raise ValueError("Invalid cutoff or priors")
    target=set(absent)
    matched=[]
    seen=set()
    for g in games:
        if g["available_at"].utcoffset() is None:
            raise ValueError("Timezone required")
        if g["available_at"]>=cutoff or g["absent"] is None or set(g["absent"])!=target:
            continue
        if g["game_id"] in seen:
            raise ValueError("Duplicate game")
        seen.add(g["game_id"])
        if any(not math.isfinite(g[k]) or g[k]<0 for k in ("minutes","reb_chances","potential_ast")) or g["minutes"]>60:
            raise ValueError("Invalid tracking data")
        if g["minutes"]>0:
            matched.append(g)
    m=sum(g["minutes"] for g in matched)
    n=len(matched)
    out=dict(baseline)
    for key,field in (("reb_rate","reb_chances"),("ast_rate","potential_ast")):
        out[key]=(sum(g[field] for g in matched)+prior_minutes*baseline[key])/(m+prior_minutes)
    out["minutes"]=(m+prior_games*baseline["minutes"])/(n+prior_games)
    return {"scenario":out,"matched_games":n,"matched_minutes":m,
            "rate_sample_weight":m/(m+prior_minutes),"minutes_sample_weight":n/(n+prior_games),
            "calibrated":False,"fallback":n==0}

def project(baseline, games, injury_scenarios, cutoff, n=10000, seed=42):
    """injury_scenarios: list of absence sets with explicit scenario weights."""
    details=[]
    for s in injury_scenarios:
        result=adjust(baseline,games,s["absent"],cutoff)
        result["scenario"]["weight"]=s["weight"]
        result["absent"]=sorted(s["absent"])
        details.append(result)
    return {"adjustments":details,"projection":simulate([d["scenario"] for d in details],n=n,seed=seed)}
