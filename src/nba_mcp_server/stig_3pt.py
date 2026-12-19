"""Uncalibrated three-point model; inputs must be pregame estimates."""
import math
import random


def project(minutes, attempts_per_minute, corner_share, corner_pct, above_pct,
            role_multiplier=1.0, pace_multiplier=1.0, defense_multiplier=1.0,
            minutes_sd=3.0, rate_cv=0.15, efficiency_strength=80,
            simulations=20000, seed=42):
    """Simulate variable minutes, shot volume and efficiency; percentages are fractions."""
    values = (minutes, attempts_per_minute, corner_share, corner_pct, above_pct,
              role_multiplier, pace_multiplier, defense_multiplier, minutes_sd,
              rate_cv, efficiency_strength)
    if not all(math.isfinite(x) for x in values):
        raise ValueError("Inputs must be finite")
    if not 0 <= minutes <= 48 or min(attempts_per_minute, role_multiplier, pace_multiplier,
            defense_multiplier, minutes_sd, rate_cv) < 0:
        raise ValueError("Invalid volume inputs")
    if not all(0 <= x <= 1 for x in (corner_share, corner_pct, above_pct)):
        raise ValueError("Shares and percentages must be fractions")
    if efficiency_strength <= 0 or not 1 <= simulations <= 100000:
        raise ValueError("Invalid simulation settings")
    rng = random.Random(seed)
    counts = [0]*8
    total_a = total_m = 0
    def efficiency(p):
        return rng.betavariate(p*efficiency_strength, (1-p)*efficiency_strength) if 0 < p < 1 else p
    for _ in range(simulations):
        m = min(48, max(0, rng.gauss(minutes, minutes_sd)))
        r = attempts_per_minute
        if rate_cv and r:
            r = rng.gammavariate(1/rate_cv**2, r*rate_cv**2)
        lam = m*r*role_multiplier*pace_multiplier*defense_multiplier
        # Poisson arrivals via exponential waiting times.
        a = 0
        if lam > 0:
            t = rng.expovariate(1)
            while t <= lam:
                a += 1
                t += rng.expovariate(1)
        pc, pa = efficiency(corner_pct), efficiency(above_pct)
        made = sum(rng.random() < (pc if rng.random() < corner_share else pa) for _ in range(a))
        total_a += a
        total_m += made
        for k in range(1, min(made,7)+1):
            counts[k] += 1
    return {"model":"STIG-3PT prototype", "calibrated":False,
            "attempts":total_a/simulations, "makes":total_m/simulations,
            "probabilities":{str(k)+"+":counts[k]/simulations for k in range(1,8)},
            "simulations":simulations}
