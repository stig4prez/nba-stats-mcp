import csv, json, hashlib, sys, zipfile, io
from pathlib import Path
from fetch import schedule, DAY


def build(root, out, baseline, target, por=False):
    games = {
        gid: teams
        for gid, (day, tip, teams, status) in schedule(root)
        if day < DAY and status == 3 and (not por or "POR" in teams)
    }
    hashes = {}
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as z:

        def add(name, data):
            hashes[name] = hashlib.sha256(data).hexdigest()
            z.writestr(name, data)

        add("cache/schedule.json", (root / "schedule.json").read_bytes())
        for gid in games:
            for key in ["pbp/live_", "game_details/live_", "advanced/", "derived/"]:
                path = key + gid + ".json"
                add("cache/" + path, (root / path).read_bytes())
        for folder in ["overrides", "check"]:
            if por and folder == "check":
                continue
            for file in (root / folder).glob("*.json"):
                add("cache/" + folder + "/" + file.name, file.read_bytes())
        for file in Path(__file__).parent.iterdir():
            if file.is_file() and file.name != "stig_3pt.py":
                add("scripts/" + file.name, file.read_bytes())
        import stig_3pt

        add("scripts/stig_3pt.py", Path(stig_3pt.__file__).read_bytes())
        add(
            "baseline.json",
            json.dumps(
                [
                    x
                    for x in json.loads(baseline.read_text())
                    if not por or x["team"] == "POR"
                ]
            ).encode(),
        )
        for file in out.glob("*.csv"):
            if por and file.stem == "metrics":
                continue
            with file.open() as f:
                rows = csv.DictReader(f)
                buf = io.StringIO()
                w = csv.DictWriter(buf, fieldnames=rows.fieldnames)
                w.writeheader()
                for row in rows:
                    if not por or (
                        row["game"] in games
                        if file.stem in ("validation", "appearances", "counts", "shots")
                        else row["team"] == "POR"
                    ):
                        w.writerow(row)
                add("results/" + file.name, buf.getvalue().encode())
        z.writestr(
            "manifest.json",
            json.dumps(
                dict(
                    games=games,
                    sha256=hashes,
                    origin="new reconstruction, original cache unavailable",
                ),
                indent=2,
            ),
        )
    with zipfile.ZipFile(target) as z:
        for name, digest in json.loads(z.read("manifest.json"))["sha256"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != digest:
                raise ValueError(name)
    print(
        target, len(games), len(hashes), hashlib.sha256(target.read_bytes()).hexdigest()
    )


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:5]), por="--por" in sys.argv)
