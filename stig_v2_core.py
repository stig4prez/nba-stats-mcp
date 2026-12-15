"""STIG v2 experimental baseline; inputs must be pregame estimates."""
import math
import random
import statistics

def simulate(scenarios, n=10000, seed=42, max_line=20):
    """Scenarios contain weight, minutes, reb_rate, ast_rate (opportunities/min),
    reb_conversion, ast_conversion. Conditional on playing; not calibrated."""
    if not scenarios or not isinstance(n,int) or not 1 <= n <= 100000 or not 1 <= max_line <= 100:
        raise ValueError("Invalid simulation size or scenarios")
    keys = ("weight","minutes","reb_rate","ast_rate","reb_conversion","ast_conversion")
    for s in scenarios:
        if any(not math.isfinite(s[k]) or s[k]<0 for k in keys):
            raise ValueError("Invalid scenario")
        if s["minutes"]>60 or max(s["reb_conversion"],s["ast_conversion"])>1 or max(s["reb_rate"],s["ast_rate"])>5:
            raise ValueError("Invalid minutes, rate or conversion")
    weights=[s["weight"] for s in scenarios]
    if not sum(weights): raise ValueError("Zero weights")
    rng=random.Random(seed)
    def poisson(mu):
        limit=math.exp(-mu)
        p=1.0
        k=0
        while p>limit:
            p*=rng.random()
            k+=1
        return max(0,k-1)
    pairs=[]
    for s in rng.choices(scenarios,weights=weights,k=n):
        m=s["minutes"]
        pairs.append((poisson(m*s["reb_rate"]*s["reb_conversion"]),
                      poisson(m*s["ast_rate"]*s["ast_conversion"])))
    return {"version":"2.0-experimental","calibrated":False,"n":n,"seed":seed,
            "reb_mean":statistics.mean(r for r,a in pairs),
            "ast_mean":statistics.mean(a for r,a in pairs),
            "reb_alt":{k:sum(r>=k for r,a in pairs)/n for k in range(1,max_line+1)},
            "ast_alt":{k:sum(a>=k for r,a in pairs)/n for k in range(1,max_line+1)},
            "joint":{f"{i}+{j}":sum(r>=i and a>=j for r,a in pairs)/n
                     for i in range(4,11) for j in range(4,11)}}

def score(rows):
    """Score frozen pregame forecasts. Each row: prediction, actual, probability,
    threshold, forecast_at and tipoff (timezone-aware datetime objects)."""
    if not rows: raise ValueError("No forecasts")
    for r in rows:
        if r["forecast_at"].utcoffset() is None or r["tipoff"].utcoffset() is None or r["forecast_at"]>=r["tipoff"]:
            raise ValueError("Forecast must precede tipoff")
        if not all(math.isfinite(r[k]) for k in ("prediction","actual","probability","threshold")) or not 0<=r["probability"]<=1:
            raise ValueError("Invalid forecast")
    errors=[r["prediction"]-r["actual"] for r in rows]
    return {"n":len(rows),"mae":statistics.mean(map(abs,errors)),
            "bias":statistics.mean(errors),"rmse":math.sqrt(statistics.mean(e*e for e in errors)),
            "brier":statistics.mean((r["probability"]-int(r["actual"]>=r["threshold"]))**2 for r in rows)}
