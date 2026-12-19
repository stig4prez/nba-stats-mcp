import unittest

from study import dg, metrics, shift, simulate, stig_3pt, validate


class Study(unittest.TestCase):
    def setUp(self):
        self.log = dict(
            GAME_ID="a", TEAM_ID=2, PLAYER_ID=1, GAME_DATE="2026-12-15", FG3A=20, FG3M=10
        )
        self.bulk = dict(logs={"1": [self.log]})

    def grade(self, a, m):
        groups = {dg.BINS[2]: dict(PLAYER_ID=1, GP=1, FG3A=a, FG3M=m)}
        result = validate(self.bulk, "1", groups)
        return result["label"], shift(result, groups, 0.35)

    def test_absent_bins(self):
        self.assertEqual(self.grade(20, 10)[0], dg.FULL)
        self.assertEqual(self.grade(19, 9)[0], dg.ADJUSTED)
        self.assertEqual(self.grade(14, 7)[0], dg.PARTIAL)
        self.assertGreater(self.grade(19, 9)[1], 0)
        self.assertEqual(self.grade(13, 7)[1], 0)

    def test_conflicts(self):
        for pair in [(20, 11), (20, 9), (21, 10), (0, 0)]:
            self.assertEqual(self.grade(*pair), (dg.FALLBACK, 0))

    def test_delayed(self):
        self.assertEqual(self.grade(19, 9)[0], dg.ADJUSTED)
        self.bulk["logs"]["1"].append(dict(self.log, GAME_ID="b", GAME_DATE="2026-12-16"))
        self.assertEqual(self.grade(19, 9), (dg.FALLBACK, 0))

    def test_fixed_attempts(self):
        k = dict(
            minutes=28, attempts_per_minute=0.2, corner_share=0.35, corner_pct=0.4, above_pct=0.34
        )
        baseline = stig_3pt.project(**k, simulations=5000)
        self.assertEqual(simulate(k, 0), baseline)
        adjusted = simulate(k, 0.01)
        self.assertEqual(adjusted["attempts"], baseline["attempts"])
        self.assertGreater(adjusted["makes"], baseline["makes"])
        self.assertNotEqual(adjusted["probabilities"], baseline["probabilities"])

    def test_metrics(self):
        row = dict(a=3, m=1, ya=3, ym=1, **{f"{k}+": int(k == 1) for k in range(1, 8)})
        self.assertEqual(metrics([row])["ece"], 0)
        self.assertEqual(metrics([row])["brier"], 0)
