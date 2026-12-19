from fetch import DAY, Path, schedule, sys, download

if __name__ == "__main__":
    root = Path(sys.argv[1])
    for gid, (day, tip, teams, status) in schedule(root):
        if day == DAY or status != 3:
            continue
        try:
            download(
                root / "advanced" / f"{gid}.json",
                f"https://stats.nba.com/stats/boxscoreadvancedv3?GameID={gid}&StartPeriod=0&EndPeriod=0&StartRange=0&EndRange=0&RangeType=0",
            )
        except Exception as e:
            print(gid, e, flush=True)
