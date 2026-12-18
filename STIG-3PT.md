# STIG-3PT slate jobs on Render

1. Keep the existing free Linux web service, build command and secure MCP start command unchanged.
   The console entry point starts the worker on the server event loop. No wrapper or separate service is needed.
2. Use the default local SQLite database or set STIG_DB to a writable file. Free Render instances
   sleep when idle and can lose local files on spin-down, restart or deploy. Resume requires the
   same database. Requeue missing dates after waking the service and export important results.
3. Check logs for Starting STIG worker and a heartbeat every 30 seconds. The status tool returns
   worker.heartbeat (Unix seconds) and worker.queue counts by state. If stale for over 90 seconds
   while awake, check lock and database errors. The lock owner resumes interrupted running jobs.
   Slate, history, identity and individual player awaits time out after 15 minutes each.
4. Start with `start_stig_3pt_slate(day="YYYY-MM-DD")`. Check
   `check_stig_3pt_slate`, open `/stig/YYYY-MM-DD`, and page
   `get_stig_3pt_results(day, offset=0)` in increments of 20 through done.
   Start is idempotent even after completion. Check Render memory and disk usage
   on a full slate before rollout. Check committed rows through the results tool.
   Job and ESPN history tables accumulate across dates.
5. Failed attempts wait 130 seconds times consecutive failures, allowing the NBA
   circuit breaker to reset. After five failures use `resume_stig_3pt_slate(day)`
   after correcting the upstream issue. Resume also skips a pending delay.
   Roll back by restoring the previous release.

## Coverage

Uses existing regular-season sources, prior-day cutoff, ESPN roster, rotation
and opponent factors, and NBA identity matching. Current rosters and injuries
are not point-in-time archives. Questionable players are conditional on playing.
The job freezes baseline rotations and identities, then reloads historical inputs
on recovery. Missing history for the entire slate or a team can prevent preparation.
Rows without verified identity, history or positive minutes are flagged.
Optional tracking gaps use the existing labeled fallback. The shooting simulation
is uncalibrated. ESPN calibration remains scoped to the fallback dashboard.
The live job panel is independent of interactive scenario edits.

Optional `STIG_FACTORS` points to an operator-reviewed JSON file loaded before
the first checkpoint. Use only verified pregame factors. Keys are date and NBA ID.
A source is required. Missing factors are reported in the projection.

```json
{"YYYY-MM-DD":{"NBA_ID":{"source":"reviewed report reference","pace_multiplier":1.02,"role_multiplier":0.95}}}
```

## Offline verification

```sh
PYTHONPATH=src python -m pytest -o addopts= tests/test_shooting_jobs.py tests/test_full_slate.py -q
```

## Reruns and diagnostics

Use `start_stig_3pt_slate(day, force_refresh=True)` to archive a completed snapshot
and all committed rows in one transaction and queue a new calculation. Active jobs
are left alone. Normal upstream cache TTLs still apply. Pass an ID from
`check_stig_3pt_slate(day)["archived_runs"]` to
`get_stig_3pt_results(day, offset=0, archived_run=...)` to page through saved rows.
Export before deploying on ephemeral storage. A deploy can erase the old database
before this code ever sees it.

The source describes volume. A tracking match requires both windows to agree with
positive-minute log appearances on attempts and makes. NBA does not supply game
IDs for these aggregates. Sparse player bins stay missing even when observed
totals reconcile. Absence of an entire feed group prevents a match. Catch and
pull-up counts can drive the existing style blend independently if both have
matching GP and their combined makes and misses fit inside season totals.
Inspect model.adjustments, model.factors, model.reason and model.missing_adjustments.
The live shooting table and archived interactive baseline are separate.

Conditional minutes use recent appearances without discounting uncertain players
again for missed games. The worker stores balanced single-absence rotations,
with scenario_minutes keyed by excluded ESPN ID. Only the baseline is simulated.
Pace uses the teams' average NBA pace relative to the player's team's own pace.
Defense retains ESPN matchup volume and NBA opponent zone efficiency. Role uses
the existing absence proxy for the highest-weight unavailable teammate where
supported. Reviewed STIG_FACTORS entries may also include fatigue_multiplier
for volume. No fatigue coefficient is inferred from rest alone.

## December 18 verification

Local replay of the worker with ESPN and NBA data through December 17, 2026.
The initial run used normal delays. A second run skipped sleeps during validation
and verified all 326 archived rows were identical to the first run. Results below
use the second run with stricter null-zone handling. Both runs finished without
execution failures. All 48 baseline and single-absence rotations totaled 240.

| Input | Rows |
|---|---:|
| Candidates / simulated / unavailable | 326 / 319 / 7 |
| Matched distance totals / box volume | 147 / 172 |
| Both windows matched with all four bins | 107 |
| Style blend / player and opponent zones | 257 / 291 |
| All four bins in both, matched totals, style and zones | 88 |
| Pace / defense volume / role / sourced fatigue | 319 / 319 / 88 / 0 |
| Unlisted injury status among simulated players | 292 |

322 NBA roster matches, two latest-team log matches (Wesley and Lovering),
one name and DOB match (Orlando Robinson, team unconfirmed), one unresolved
(AK Okereke). All 325 populated IDs were unique. No claim of full coverage.

| Player | MIN | 3PA | 3PM | P(2+) |
|---|---:|---:|---:|---:|
| Curry (conditional) | 24 | 8.29 | 4.00 | 88.83% |
| Brunson | 38 | 7.38 | 2.60 | 71.55% |
| Podziemski | 30 | 5.52 | 2.19 | 62.74% |
| Miller | 36 | 11.39 | 3.15 | 80.01% |
| McCain | 32 | 7.15 | 2.47 | 69.16% |

All five used box volume with style, zones, pace and defense. Run
`get_stig_three_point_backtest(["201939","1628973","1641764","1641706","1642272"],"2026-27","2026-12-17")`
for the core-only exercise. After ten prior appearances, 36 player-games fit
the pooled isotonic curve. The 28 from December 1 onward scored 0.10670 raw
versus 0.10898 calibrated Brier across 1+ to 7+. Retain raw probabilities.
This does not validate historical rotations or tracking against archived pregame feeds.

Render sampled peak before rollout was 255.6 MiB of 512 MiB on December 18.
Local standalone worker peaks were 171.7 and 173.0 MiB. Check the combined
service under actual MCP traffic after rollout before treating headroom as verified.
