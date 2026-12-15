"""Historical collector. Inject provider callbacks; no live credentials stored."""
import sqlite3
import json
from datetime import datetime, timezone
from stig_v2_tracking import join_game

def collect(path, player, games, teammates, fetch_tracking, fetch_box, cutoff):
    """games: iterable of verified game_id, game_date, available_at, team.
    fetch_tracking(player,date,kind) returns one tracking row for that date.
    fetch_box(game_id,team) returns team box rows.
    available_at must be a verified historical availability timestamp.
    """
    if cutoff.utcoffset() is None: raise ValueError("Timezone required")
    results, errors = [], []
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS tracking (cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        for g in games:
            try:
                at=g["available_at"]
                if at.utcoffset() is None: raise ValueError("Timezone required")
                if at>=cutoff: continue
                key=json.dumps([player,g["game_id"],g["game_date"],g["team"],sorted(set(teammates)),at.isoformat()])
                hit=db.execute("SELECT payload FROM tracking WHERE cache_key=?",(key,)).fetchone()
                if hit:
                    row=json.loads(hit[0])
                    row["available_at"]=datetime.fromisoformat(row["available_at"])
                else:
                    r=fetch_tracking(player,g["game_date"],"rebound")
                    a=fetch_tracking(player,g["game_date"],"passing")
                    box=fetch_box(g["game_id"],g["team"])
                    row=join_game(g["game_id"],g["game_date"],player,box,r,a,teammates,at)
                    payload=dict(row,available_at=at.isoformat())
                    db.execute("INSERT OR REPLACE INTO tracking VALUES (?,?)",(key,json.dumps(payload)))
                    db.commit()
                results.append(row)
            except Exception as e:
                errors.append({"game_id":g.get("game_id"),"error":str(e)})
    return {"rows":results,"errors":errors,"complete":not errors}
