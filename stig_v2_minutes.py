"""Experimental pregame minutes engine. Availability must be timestamped."""
import math
import statistics

def estimate(history, cutoff, status, status_at, play_probability=None,
             cap=None, rotation_delta=0.0, prior_minutes=None):
    """History rows: available_at, minutes. DNPs excluded from active minutes.
    Status: out, available, questionable, doubtful, probable, unknown.
    Uncertain availability requires explicit probability; no inferred injury odds.
    cap and rotation_delta are caller-supplied pregame assumptions.
    """
    if cutoff.utcoffset() is None or status_at.utcoffset() is None or status_at>=cutoff:
        raise ValueError("Availability must precede cutoff")
    if status not in ("out","available","questionable","doubtful","probable","unknown"):
        raise ValueError("Unknown status")
    if status=="out": return {"play_probability":0.0,"conditional_minutes":None,"scenarios":[{"weight":1.0,"minutes":0.0}],"calibrated":False}
    p=1.0 if status=="available" else play_probability
    if p is None or not math.isfinite(p) or not 0<=p<=1: raise ValueError("Explicit play probability required")
    active=[]
    for row in history:
        at=row["available_at"]
        if at.utcoffset() is None: raise ValueError("Timezone required")
        if at>=cutoff: continue
        m=row["minutes"]
        if not math.isfinite(m) or not 0<=m<=60: raise ValueError("Invalid minutes")
        if m>0: active.append((at,m))
    active=[m for _,m in sorted(active)]
    if not active and prior_minutes is None: raise ValueError("No active history or prior")
    if prior_minutes is not None and (not math.isfinite(prior_minutes) or not 0<=prior_minutes<=48): raise ValueError("Invalid prior")
    if not math.isfinite(rotation_delta): raise ValueError("Invalid rotation adjustment")
    if cap is not None and (not math.isfinite(cap) or not 0<=cap<=48): raise ValueError("Invalid cap")
    base=statistics.mean(active) if active else prior_minutes
    recent=statistics.mean(active[-3:]) if active else base
    center=0.7*base+0.3*recent+rotation_delta
    spread=max(3.0,statistics.stdev(active[-10:]) if len(active)>1 else 5.0)
    limit=48 if cap is None else cap
    scenarios=[{"weight":w,"minutes":max(0,min(limit,center+d*spread))} for w,d in ((0.2,-1),(0.6,0),(0.2,1))]
    mean=sum(s["weight"]*s["minutes"] for s in scenarios)
    return {"play_probability":p,"conditional_minutes":mean,"expected_minutes":p*mean,
            "scenarios":scenarios,"active_games":len(active),"calibrated":False}
