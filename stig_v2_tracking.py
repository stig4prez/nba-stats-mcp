"""Join single-game tracking to explicit teammate participation.
No inference of injury from DNP; absence means did not participate.
Caller supplies verified game date and historical availability timestamp.
"""
import re
from datetime import date

def minutes(value):
    m=re.fullmatch(r"PT(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?",value)
    if not m or not any(m.groups()): raise ValueError("Invalid box minutes")
    return int(m[1] or 0)+float(m[2] or 0)/60

def join_game(game_id, game_date, player, team_rows, rebound, passing, tracked_teammates, available_at):
    if available_at.utcoffset() is None or available_at.date()<date.fromisoformat(game_date):
        raise ValueError("Invalid availability timestamp")
    for r in (rebound,passing):
        if r["GP"]!=1 or r["PLAYER_NAME"]!=player:
            raise ValueError("Expected single-game tracking for player")
    if rebound["PLAYER_ID"]!=passing["PLAYER_ID"] or abs(rebound["MIN"]-passing["MIN"])>0.1:
        raise ValueError("Tracking mismatch")
    by_name={r["name"]:r for r in team_rows}
    if len(by_name)!=len(team_rows): raise ValueError("Duplicate names")
    box=by_name[player]
    if box["reb"]!=rebound["REB"] or box["ast"]!=passing["AST"] or abs(minutes(box["minutes"])-rebound["MIN"])>1:
        raise ValueError("Box score mismatch")
    unknown=sorted(set(tracked_teammates)-by_name.keys())
    absent=sorted(t for t in set(tracked_teammates) if t in by_name and minutes(by_name[t]["minutes"])==0)
    return {"game_id":game_id,"game_date":game_date,"available_at":available_at,
            "absent":None if unknown else absent,"unknown":unknown,
            "absence_type":"nonparticipation_not_confirmed_injury",
            "minutes":rebound["MIN"],"reb_chances":rebound["REB_CHANCES"],
            "potential_ast":passing["POTENTIAL_AST"],"reb":box["reb"],"ast":box["ast"]}
