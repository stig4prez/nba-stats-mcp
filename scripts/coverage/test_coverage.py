import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from availability import parse, scenarios
from backtest import mix, rotation
from rebuild import offensive_end
from restore import pack, restore, sha256


class Review(unittest.TestCase):
    def test_final_marker(self):
        real = SimpleNamespace(offense_team_id=1)
        self.assertIs(offensive_end([real, SimpleNamespace(offense_team_id=0)], {1, 2}), real)
        with self.assertRaises(ValueError):
            offensive_end([], {1, 2})

    def test_availability(self):
        self.assertEqual(scenarios("Out", 32), (None, 0))
        self.assertEqual(scenarios("Questionable", 22), (22, 0))
        self.assertEqual(scenarios("unsubmitted", None), (None, None))
        with self.assertRaises(ValueError):
            parse("Injury Report: 12/18/26 10:30 PM\n12/19/2026   POR@CHA")

    def test_splits(self):
        data = {0: dict(GP=10, FG3A=2, FG3M=1)}
        self.assertEqual(mix(data, [2, 1, 10], 2)[0], "exact")
        self.assertEqual(mix(data, [2, 1, 11], 2)[0], "invalid")
        self.assertEqual(mix(data, [3, 1, 10], 2)[0], "discrepant")

    def test_absence(self):
        self.assertEqual(rotation([{1: 30}, {}]), {1: 15})

    def test_restore(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folder = root / "input"
            folder.mkdir()
            (folder / "data").write_text("one")
            z = root / "b.zip"
            pack(z, {"cache": folder})
            dest = root / "new"
            digest = sha256(z.read_bytes()).hexdigest()
            with self.assertRaises(ValueError):
                restore(z, dest, "bad")
            self.assertEqual(restore(z, dest, digest), 1)
            self.assertEqual((dest / "cache/data").read_text(), "one")
            with self.assertRaises(FileExistsError):
                restore(z, dest, digest)
