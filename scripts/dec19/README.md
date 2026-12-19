> Historical PR #16 results. For the corrected terminal possession handling and updated coverage see ../coverage/README.md. Use a fresh derived directory.

# December 19 STIG-3PT research replay

This is an offline reconstruction from free NBA LiveData and NBA advanced boxes. The prior Portland cache, patches and report were unavailable. These files document a new audit. Production code, weights, dashboard, checkpoints and signed snapshots are unchanged. Render reported live revision 65bc37f, which excludes open PR #14 (e8b519b).

## Snapshot and validation

At 03:29 UTC on December 19, 2026, 190 unique regular-season games were final, representing 208 team games (POR 27, CHA 26, ORL 26, ATL 26, CHI 26, DAL 26, LAL 26, DEN 25). December 18 LAL–MIN and CHI–SAS were still live. They count for rest flags only. Their minutes are pending. This research cutoff was chosen for the audit and may postdate the saved projection inputs.

All 4,173 player appearances on both sides matched official 3PA and 3PM, with elapsed playing time within one second. The shot file contains 14,530 threes, including 31 without zone coordinates. The competitive flag uses absolute pre-shot margin at most ten. Shot and stint lineups use event time. Possessions use the terminal offensive lineup and PBP Stats count flag. Each game JSON holds these arrays in order.

- shots — team, shooter, make, zone, lineup, competitive, segment index, period, clock, action number
- poss — offense, lineup, segment index, period, clock, count flag, defense lineup
- stints — team, lineup, seconds, period, ending clock

NBA advanced counts matched 100/378 team rows exactly (mean absolute gap 1.034, range −5 to +2) and 1,117/4,155 player rows. The advanced box for 0022600388 was empty twice. Blank counts are missing. The counted and unfiltered segment totals are both supplied. Possession-derived metrics remain provisional. Portland had 294 appearances with exact shooting, 10/27 exact team possession totals and 73/294 exact player possession totals.

The compatibility adapter supplies absent identifiers and aligns possession transitions using defensive event subtypes when live action links fail. DAL game 0022600142 has a duplicated Washington exit. Correcting the second exit to Sasser resolves a six-player stint and 122 excess seconds. For 0022600193 and 0022600299 starter overrides were selected by testing candidate lineups against official minutes. Raw files remain unchanged.

## Walk-forward results

Each of 1,089 held-out player games had at least ten previous same-team appearances. Each model uses the historical server backtest formula and the repository simulator with seed 42 and 1,000 draws per fold instead of 20,000 for a bounded research run. This is a historical formula replay, with no archived daily tracking or injury inputs. Bias is forecast minus actual. Brier averages seven binary events from 1+ through 7+ makes. See metrics.csv for individual thresholds.

| Variant | 3PA MAE | RMSE | Bias | 3PM MAE | RMSE | Bias | Brier |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline |1.6104|2.1498|−.0504|.9847|1.3505|−.0049|.09336|
| Role |1.6160|2.1527|−.0410|.9858|1.3492|−.0006|.09343|
| Fatigue |1.6069|2.1505|−.0686|.9846|1.3501|−.0104|.09339|
| Both |1.6134|2.1522|−.0567|.9844|1.3479|−.0058|.09334|

Differences are small relative to simulation noise. No production change is justified. The eight clubs have 131 player-team histories, each with season and 5/10/15 appearance windows. Teammate off time is restricted to games both played. Splits below 50 possessions fall back to the player rate, otherwise add 250 prior possessions. The last rotation proxies future lineup use. Role shifts are capped at 10% after five appearances. Fatigue uses schedule gaps and prior official minutes by scheduled tip time, inclusive at 24/48/72 hours. It discounts volume by 1.5% on consecutive dates, 1% for three in four, 0.5% for four in six and 0.02% per minute above 36 in 48 hours. All adjustments are experimental. Histories reset at team changes.

The shadow scales committed means by the two factors, holding efficiency fixed. Of 115 saved rows, 108 had means and 106 had same-team history. 105 had both, including all 12 Portland rows. Missing comparisons remain blank. Zero history cannot establish zero workload.

## Reproduction

Use Python 3.12 with the local requirements file. From the repository root set PYTHONPATH=src/nba_mcp_server. In an extracted full archive the simulator is already beside the scripts. Use a new output directory. The Portland ZIP is a subset for analysis. Reproduce the full replay from the eight-team ZIP.

    python -m pip install -r scripts/dec19/requirements.txt
    python scripts/dec19/fetch.py cache
    python scripts/dec19/advanced.py cache
    python scripts/dec19/rebuild.py cache
    python scripts/dec19/detail.py cache results
    python scripts/dec19/study.py cache results baseline.json
    python -m unittest discover -s scripts/dec19
    python scripts/dec19/archive.py cache results baseline.json backup.zip

In the ZIP replace scripts/dec19 with scripts. Skip network commands for a populated archive. The baseline is a read-only JSON list of team, player, nba_id, minutes, attempts, makes, status and reason from the results endpoint. No credentials are needed for replay. Raw and derived files checkpoint one game at a time. Existing cache paths are skipped. CSV aggregates are limited to this eight-team season snapshot. The manifest lists game IDs and SHA-256 for each payload. ZIP checksums provide integrity checks only. The production backup signer was never invoked.

Across the 105 comparable shadow rows, mean changes were −0.0273 attempts and −0.0103 makes. Ranges were −0.292 to +0.692 attempts and −0.123 to +0.237 makes. The pending_minutes field flags all 35 CHI and LAL rows. The seven missing baseline means and nine missing histories overlap in six rows.
