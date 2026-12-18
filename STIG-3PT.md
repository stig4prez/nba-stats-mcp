# STIG-3PT slate jobs on Render

1. Deploy this branch to one always-on Linux web instance. Mount a persistent disk at
   `/var/data`. Back up any existing database and move it to the mount while stopped
   if retaining prior slates. Render disks belong to one service.
2. Set `STIG_DB=/var/data/stig-slate.sqlite3` and
   `STIG_CACHE_PATH=/var/data/stig-nba-cache.sqlite3`. Use the installed package
   or set `PYTHONPATH=src`. Keep secrets in Render. Leave stale responses disabled.
3. Prefix the existing web start command with
   `bash scripts/with-shooting-worker.sh `. For shell expressions pass
   `bash -c 'exec ...'` as the command. Keep the existing transport, host and port.
   The wrapper starts a separate Python worker and exits if either process dies.
   Render restarts the service. A Linux file lock limits execution to one worker.
   Without the worker, requests stay queued.
4. Start with `start_stig_3pt_slate(day="YYYY-MM-DD")`. Check
   `check_stig_3pt_slate`, open `/stig/YYYY-MM-DD`, and page
   `get_stig_3pt_results(day, offset=0)` in increments of 20 through done.
   Start is idempotent even after completion. Check Render memory and disk usage
   on a full slate before rollout. Restart mid-job and verify committed rows persist.
   Retain disk backups. Job and ESPN history tables accumulate across dates.
5. Failed attempts wait 130 seconds times consecutive failures, allowing the NBA
   circuit breaker to reset. After five failures use `resume_stig_3pt_slate(day)`
   after correcting the upstream issue. Resume also skips a pending delay.
   Roll back by restoring the previous start command and release, retaining the disk.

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
