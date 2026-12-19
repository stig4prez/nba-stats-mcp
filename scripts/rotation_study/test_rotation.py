import unittest

import numpy as np
from evaluate import features, predict, prepare, split_rate
from score import metrics, stats

from nba_mcp_server.distance_grade import BINS


class Regression(unittest.TestCase):
    def setUp(self):
        self.h = [
            dict(
                TEAM_ID=2,
                PLAYER_ID=1,
                GAME_ID=str(i),
                GAME_DATE=f"2026-12-0{i}",
                MIN=25,
                FG3A=i,
                FG3M=1,
            )
            for i in range(5, 0, -1)
        ]
        self.kw = dict(
            minutes=25,
            attempts_per_minute=0.12,
            corner_share=0.2,
            corner_pct=0.32,
            above_pct=0.36,
            role_multiplier=1,
            pace_multiplier=1,
            defense_multiplier=1,
        )
        self.q = dict(pid="1", kwargs=self.kw, day="2026-12-05", y=[4, 1, 30, 2, "6"])
        self.bulk = dict(
            logs={"1": self.h},
            feeds={"season": {"1": {BINS[0]: dict(PLAYER_ID=1, GP=5, FG3A=15, FG3M=5)}}},
        )
        self.starts = {str(i): ["1"] for i in range(1, 6)}

    def test_cutoff(self):
        with self.assertRaises(AssertionError):
            prepare(self.bulk, "2026-12-03", {})

    def test_rotation_prior_only(self):
        latest = {}
        games = prepare(self.bulk, self.q["day"], latest)[2]
        x = features(self.q, self.h, games, self.starts, latest, {})
        y = features(
            dict(self.q, y=[10, 8, 42, 2, "6"]),
            self.h,
            games,
            dict(self.starts, **{"6": []}),
            latest,
            {},
        )
        self.assertEqual(x, y)
        self.assertEqual(x[0]["back_to_back"][0], 25 - 25 / 30)

    def test_delay(self):
        latest = {}
        games = prepare(self.bulk, self.q["day"], latest)[2]
        old = {
            "1": (
                "2026-12-04",
                dict(attempts=10, makes=4),
                0.1,
                {x["GAME_ID"]: (x["FG3A"], 1, 25) for x in self.h[1:]},
            )
        }
        models, info = features(self.q, self.h, games, self.starts, latest, old)
        self.assertEqual(info["lag_age"], 1)
        self.assertEqual(models["delay_old_volume"][2], models["delay_plus_boxes"][2])
        self.assertAlmostEqual(models["delay_plus_boxes"][1], 15 / 125)
        old["1"][3]["1"] = (99, 1, 25)
        self.assertIsNone(features(self.q, self.h, games, self.starts, latest, old)[1]["lag_age"])

    def test_small_split(self):
        self.assertEqual(split_rate(self.h, lambda x: x["FG3A"] == 1, True, 0.1), 0.1)

    def test_paired(self):
        a = dict(predict(self.kw, {"a": (25, 0.12, 0), "b": (25, 0.12, 0)}, 42))
        self.assertEqual(a["a"], a["b"])
        self.assertTrue(all(a["a"][f"p{k}"] >= a["a"][f"p{k + 1}"] for k in range(1, 7)))

    def test_calibration(self):
        row = dict(
            minutes=20,
            actual_minutes=20,
            a=3,
            ya=3,
            m=2,
            ym=2,
            **{f"p{i}": int(i <= 2) for i in range(1, 8)},
        )
        self.assertTrue(np.all(metrics(stats([row])[None, :]) == 0))
