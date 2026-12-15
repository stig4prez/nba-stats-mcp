"""Walk-forward evaluation of baseline and participation-adjusted STIG."""
import math
from stig_v2_core import simulate, score
from stig_v2_roles import project

def backtest(fixtures, n=10000, seed=42, thresholds=range(4,11)):
    """Each fixture: game_id, tipoff, forecast_at, baseline (pregame scenario),
    history (disjoint from baseline training), injury_scenarios (pregame only),
    actual_reb, actual_ast. Caller must verify provenance of baseline and scenarios.
    No tuning on evaluation fixtures. Missing forecasts fail explicitly.
    """
    thresholds=tuple(thresholds)
    if not fixtures or not thresholds or any(not isinstance(k,int) or not 1<=k<=20 for k in thresholds):
        raise ValueError("Invalid fixtures or thresholds")
    rows={m:{s:[] for s in ("reb","ast")} for m in ("baseline","adjusted")}
    seen=set()
    for f in sorted(fixtures,key=lambda x:x["tipoff"]):
        gid=f["game_id"]
        if gid in seen: raise ValueError("Duplicate fixture")
        seen.add(gid)
        at,tip=f["forecast_at"],f["tipoff"]
        if at.utcoffset() is None or tip.utcoffset() is None or at>=tip:
            raise ValueError("Invalid forecast timestamp")
        history=[g for g in f["history"] if g["game_id"]!=gid and g["available_at"]<at]
        base=dict(f["baseline"],weight=1)
        predictions={"baseline":simulate([base],n=n,seed=seed),
                     "adjusted":project(base,history,f["injury_scenarios"],at,n=n,seed=seed)["projection"]}
        for m,p in predictions.items():
            for s in ("reb","ast"):
                actual=f["actual_"+s]
                if not math.isfinite(actual) or actual<0 or int(actual)!=actual:
                    raise ValueError("Invalid outcome")
                for k in thresholds:
                    rows[m][s].append(dict(prediction=p[s+"_mean"],actual=actual,
                        probability=p[s+"_alt"][k],threshold=k,forecast_at=at,tipoff=tip))
    def summarize(rs):
        metrics=score(rs)
        metrics["games"]=len(rs)//len(thresholds)
        metrics["threshold_events"]=metrics.pop("n")
        metrics["by_threshold"]={k:score([r for r in rs if r["threshold"]==k]) for k in thresholds}
        bins=[]
        for i in range(10):
            group=[r for r in rs if min(9,int(r["probability"]*10))==i]
            if group:
                bins.append(dict(lower=i/10,upper=(i+1)/10,n=len(group),
                    predicted=sum(r["probability"] for r in group)/len(group),
                    observed=sum(r["actual"]>=r["threshold"] for r in group)/len(group)))
        metrics["reliability"]=bins
        return metrics
    report={m:{s:summarize(rs) for s,rs in stats.items()} for m,stats in rows.items()}
    report["delta_adjusted_minus_baseline"]={s:{k:report["adjusted"][s][k]-report["baseline"][s][k] for k in ("mae","rmse","brier","bias")} for s in ("reb","ast")}
    return report
