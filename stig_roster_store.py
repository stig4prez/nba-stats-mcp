"""Roster-first STIG snapshot storage. No external dependencies."""
import json
import sqlite3

def save_snapshot(path, date, team, roster, projections, markets=(), mkb=()):
    """Inputs must carry numeric player_id; absent data stays null."""
    def index(rows):
        return {int(r["player_id"]): r for r in rows}
    roster, projections, markets, mkb = map(index, (roster, projections, markets, mkb))
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS stig_players (
            date TEXT, team TEXT, player_id INTEGER, payload TEXT,
            PRIMARY KEY(date, team, player_id))""")
        for pid in roster.keys() | projections.keys() | markets.keys() | mkb.keys():
            row = dict(player_id=pid, roster=roster.get(pid),
                       stig=projections.get(pid), market=markets.get(pid),
                       mkb=mkb.get(pid))
            db.execute("INSERT OR REPLACE INTO stig_players VALUES (?, ?, ?, ?)",
                       (date, team, pid, json.dumps(row)))
        return dict(roster_count=len(roster),
                    missing_projections=sorted(roster.keys()-projections.keys()),
                    unmatched_projections=sorted(projections.keys()-roster.keys()))

def load_snapshot(path, date):
    with sqlite3.connect(path) as db:
        return [dict(team=team, **json.loads(payload)) for team, payload in
                db.execute("SELECT team,payload FROM stig_players WHERE date=? ORDER BY team,player_id", (date,))]
