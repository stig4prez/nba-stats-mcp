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
