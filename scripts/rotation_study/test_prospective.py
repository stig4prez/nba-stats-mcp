import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from grade_dec19 import actual, grade, load_forecasts


class LockedStudy(unittest.TestCase):
    def test_immutable(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "input"
            path.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                load_forecasts(path)

    def test_nonfinal(self):
        with self.assertRaises(ValueError):
            actual(dict(gameId="0022600396", gameStatus=2), "0022600396")

    def test_pairing(self):
        p = dict(
            id="1", nba_id="2", player="P", team="POR", game="0022600396", shadow={}, production={}
        )

        def result(box):
            return grade([p], {p["game"]: box})[0]["result"]

        self.assertEqual(result({}), "unmatched")
        self.assertEqual(result({("POR", "2"): None}), "DNP or zero minutes")
        self.assertEqual(result({("POR", "2"): (24, 0, 0)}), "graded")
        del p["shadow"]
        self.assertEqual(result({}), "no projection")
