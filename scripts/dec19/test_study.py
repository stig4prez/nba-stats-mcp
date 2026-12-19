import unittest, tempfile, json
from study import fatigue, splits, Counter
from fetch import schedule, download, Path


class Tests(unittest.TestCase):
    def test_rest(self):
        f = fatigue(
            "2026-12-19",
            "2026-12-19T23:00:00Z",
            ["2026-12-18", "2026-12-16", "2026-12-14"],
            [
                dict(tip="2026-12-18T23:00:00Z", box_seconds=1800),
                dict(tip="2026-12-16T22:59:00Z", box_seconds=1200),
            ],
        )
        self.assertEqual(list(f.values()), [0, 1, 1, 1, 30, 30, 30])

    def test_shared_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / "schedule.json"
            g = dict(
                gameId="0022600085",
                gameDateTimeEst="2026-10-21",
                gameDateTimeUTC="2026-10-21T23:00:00Z",
                homeTeam=dict(teamTricode="ORL"),
                awayTeam=dict(teamTricode="ATL"),
                gameStatus=3,
            )
            p.write_text(
                json.dumps(
                    dict(
                        leagueSchedule=dict(
                            seasonYear="2026-27", gameDates=[dict(games=[g, g])]
                        )
                    )
                )
            )
            download(p, "invalid")
            self.assertEqual(len(schedule(root)), 1)

    def test_shrink(self):
        h = [
            Counter(
                dict(
                    id=1,
                    a=11,
                    poss=110,
                    roster=[1, 2],
                    lines={
                        (1, 2): Counter(a=5, poss=10),
                        (1, 3): Counter(a=6, poss=100),
                    },
                )
            )
        ]
        lines, pairs, r = splits(h)
        self.assertEqual(pairs[2][1]["shrunk100"], 10)
        self.assertTrue(6 < lines[1, 3]["shrunk100"] < 10)
