"""Cross-check every official player and export shot and possession detail."""
import json, sys
from pathlib import Path
from collections import Counter
from fetch import schedule, DAY
from rebuild import write, seconds


def detail(root, out):
    shots, counts = [], []
    for gid, (day, tip, teams, status) in schedule(root):
        if day >= DAY or status != 3:
            continue
        game = json.loads((root / f'derived/{gid}.json').read_text())
        box = json.loads((root / f'game_details/live_{gid}.json').read_text())['game']
        adv = json.loads((root / f'advanced/{gid}.json').read_text())['boxScoreAdvanced']
        for side in ('awayTeam', 'homeTeam'):
            team = box[side]
            tid = team['teamId']
            players = {p['id']: p for p in game['players'] if p['tid'] == tid}
            for p in team['players']:
                s = p['statistics']
                if seconds(s['minutes']) > 0 and p['personId'] not in players:
                    raise ValueError((gid, p['personId']))
            for stat, key in [('threePointersAttempted','a'),('threePointersMade','m')]:
                if sum(x[key] for x in players.values()) != team['statistics'][stat]:
                    raise ValueError((gid, stat))
            possessions = [x for x in game['poss'] if x[0] == tid]
            if any(len(x[1])!=5 or len(x[6])!=5 for x in possessions):
                raise ValueError((gid,'lineup'))
            official = (adv[side]['statistics'] or {}).get('possessions')
            n = sum(x[5] for x in possessions)
            counts.append(dict(game=gid,team=team['teamTricode'],segments=len(possessions),
                               counted=n,official=official,delta=n-official if official else None))
            for t,i,m,zone,ids,close,num,period,clock,event in game['shots']:
                if t==tid:
                    shots.append(dict(game=gid,team=team['teamTricode'],player=i,
                                      made=m,zone=zone,lineup=' '.join(map(str,ids)),
                                      competitive=close,segment=num,period=period,clock=clock,event=event))
    write(out/'shots.csv',shots)
    write(out/'counts.csv',counts)


if __name__ == '__main__':
    detail(Path(sys.argv[1]),Path(sys.argv[2]))
