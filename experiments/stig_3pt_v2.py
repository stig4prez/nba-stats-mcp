"""Experimental walk-forward STIG-3PT V2; does not modify production."""
from statistics import mean
from nba_api.stats.endpoints import playergamelog
import argparse
import json

def evaluate(rows):
    rows = sorted(rows, key=lambda r: r["date"])
    out = []
    for i in range(10, len(rows)):
        h = rows[:i]
        def rate(s):
            return sum(r["attempts"] for r in s) / max(1, sum(r["minutes"] for r in s))
        minutes = .5*mean(r["minutes"] for r in h)+.3*mean(r["minutes"] for r in h[-10:])+.2*mean(r["minutes"] for r in h[-5:])
        attempts = minutes*(.5*rate(h)+.3*rate(h[-10:])+.2*rate(h[-5:]))
        # Beta-style shrinkage toward a fixed league-like prior, not future data.
        pct = (sum(r["makes"] for r in h)+18)/(sum(r["attempts"] for r in h)+50)
        out.append(dict(date=rows[i]["date"], actual=rows[i]["makes"], actual_attempts=rows[i]["attempts"], v2=attempts*pct, attempts=attempts, season_avg=mean(r["makes"] for r in h), recent_avg=mean(r["makes"] for r in h[-10:])))
    return out

def load(player_id, season):
    df = playergamelog.PlayerGameLog(player_id=player_id, season=season, timeout=60).get_data_frames()[0]
    import pandas as pd
    return [dict(date=pd.to_datetime(r.GAME_DATE).strftime("%Y-%m-%d"), minutes=float(r.MIN), attempts=int(r.FG3A), makes=int(r.FG3M)) for r in df.itertuples() if float(r.MIN)>0]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("players", nargs="+", type=int)
    p.add_argument("--season", default="2024-25")
    a=p.parse_args()
    records=[]
    for player in a.players:
        records.extend(dict(player=player, **r) for r in evaluate(load(player,a.season)))
    if not records:
        raise ValueError("No eligible games")
    print(json.dumps(dict(n=len(records), mae={k:mean(abs(r[k]-r["actual"]) for r in records) for k in ("v2","season_avg","recent_avg")}, attempt_mae=mean(abs(r["attempts"]-r["actual_attempts"]) for r in records), records=records)))
if __name__=="__main__":
    main()
