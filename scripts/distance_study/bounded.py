"""Separate recent evidence, using an explicit interval instead of LastNGames."""

import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from capture import DATES


def start(day):
    return (date.fromisoformat(day) - timedelta(days=13)).strftime("%m/%d/%Y")


def collect(folder):
    for f in folder.glob("*.url"):
        url = urlsplit(f.read_text())
        if (
            url.scheme != "https"
            or url.netloc != "stats.nba.com"
            or url.path != "/stats/leaguedashplayerptshot"
        ):
            continue
        q = dict(parse_qsl(url.query, keep_blank_values=True))
        if q.get("LastNGames") != "10":
            continue
        q.update(DateFrom=start(folder.name), LastNGames=0)
        path = f.with_suffix(".bounded")
        if not path.exists():
            raw = subprocess.check_output(
                [
                    "curl",
                    "-fsS",
                    "--retry",
                    "2",
                    "--max-time",
                    "20",
                    "-A",
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "-e",
                    "https://www.nba.com/",
                    url._replace(query=urlencode(sorted(q.items()))).geturl(),
                ]
            )
            assert json.loads(raw)["parameters"]["DateFrom"] == q["DateFrom"]
            path.write_bytes(raw)


if __name__ == "__main__":
    for d in DATES:
        collect(Path(sys.argv[1]) / d)
