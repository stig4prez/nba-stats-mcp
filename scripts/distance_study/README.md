# Independent defender-distance research

Offline only. Based on PR #20 b0ab826. Production 7dd233c and PR #20 used identical simulator inputs, 3PA, 3PM and seven probability lines for every observation. Keep grading separate from scoring. No adjustment tested here is recommended for release.

## Why forecasts stayed the same

In server.get_stig_three_point_slate both sets of four bins must reconcile for tracking volume. Exact totals equal the matched boxes by construction. On failure the model switches both windows to box logs. The season and recent volume rates and shrunk shooting percentages then come from those boxes. Style and location may still affect efficiency. The distance distribution itself has no efficiency term. A matched feed can influence the recent appearance count. The new assessment is called after stig_3pt.project and cannot change a simulated probability. scripts/audit_grades.py attaches labels to saved predictions. This study separately runs both source trees.

## Morning audit

All 112 stored season and recent split maps matched the requery. PR #20 takes the lower window. All 53 fallback rows failed recent validation.

| Primary reason | Season | Recent |
|---|---:|---:|
| Valid |21|0|
| Fewer reported games |20|20|
| More reported games |2|0|
| No recent team appearances |0|6|
| Zero box attempts |8|8|
| Tracked makes exceed box |0|7|
| Tracked misses exceed box |0|4|
| Both exceed box |0|7|
| Below 70% |2|1|

Ten season maps and 17 recent maps lack bins. Only observed shots count. A missing bin alone does not reject a player. Never clip overcounts, replace unknowns with zeros or scale partial counts to full totals. In all 20 season shortfalls the observed bin counts and GP matched the previous cutoff. Nineteen passed against that earlier log. This is consistent with delay but cannot establish publication timing. Keep the old label and cutoff together. A new 14-calendar-day sample passed for 33 players, including 16 with valid season evidence and 17 without. In total 38 have some usable current evidence. This alternative window must never be presented as last ten games.

## Paired replay

Official NBA LeagueGameLog, LeagueDashPlayerPtShot and LeagueDashPlayerShotLocations were retrieved retrospectively. Every model uses the preceding calendar day as DateTo. The explicit recent feed additionally fixes DateFrom to 13 days before DateTo and LastNGames to zero. Historical LastNGames=10 queries frequently return GP inconsistent with the preceding ten team games. A dated query does not prove the same records were published before tip. Do not treat the results as prospective validation.

Use positive-minute player appearances with at least five prior games, averaging up to ten prior minutes observations and capping at 48. Target participation selects the evaluation cohort only. The test is conditional on playing. No observed target minutes, future tracking, fitted multipliers, live injuries or fabricated rotation inputs enter the model. Style and location feeds run through the original bulk shooting path. No full historical injury or matchup snapshots were available. Each arm uses 5,000 simulations per appearance and seed 42. Production normally uses 20,000. This isolates shooting behavior under shared inputs.

The research arms retain independently valid windows at 70% or above. The prior is the model's location-weighted make probability. Shrink each bin toward it with 30 prior attempts. Average by observed attempts. Multiply the difference from the prior by 0.10 times coverage times attempts divided by attempts plus 80, separately per window. Shift both sampled zone probabilities by the resulting amount, bounded to [0,1]. Combined influence is capped at 20% because windows overlap. These are sensitivity assumptions. No distance counts are added to volume. Identical random draws hold attempts fixed.

[Scores](scores.csv) include five dates and strata defined by PR #20. Bias is predicted minus observed. Brier and ten-bin expected calibration error are averaged equally over 1+ through 7+ makes. Changed counts refer to nonzero input shifts. The combined arm shifted 1,173 inputs, changed 951 mean makes and altered at least one probability in 948 rows. Its Brier score worsened on three dates. The recent-only Brier improvement was about 0.000004 with higher aggregate calibration error. Five dates and repeated appearances of 401 players limit inference. No reliable predictive advantage is established.

## Reproduce

Use Python 3.12 with the repository dependencies, curl and separate checkouts of the two revisions. Run from the research root with absolute paths for PROD and PR20. Leave Python assertions enabled. Keep exports private. The fallback audit checks a known digest and assumes a previously authenticated export.

```sh
S=scripts/distance_study
CACHE=$(mktemp -d)
OUT=$(mktemp -d)
PYTHONPATH="$PR20/src" python "$S/capture.py" "$CACHE"
PYTHONPATH="$PR20/src" python "$S/bounded.py" "$CACHE"
PYTHONPATH="$PROD/src" python "$S/replay.py" "$CACHE" "$CACHE/prod.jsonl"
PYTHONPATH="$PR20/src" python "$S/replay.py" "$CACHE" "$CACHE/pr20.jsonl"
PYTHONPATH="$PR20/src" python "$S/study.py" "$CACHE" "$OUT"
PYTHONPATH="$PR20/src" python "$S/fallback.py" "$CACHE/2026-12-18" "$PRIVATE_MORNING_EXPORT" "$OUT"
PYTHONPATH="$PR20/src" python -m unittest discover -s "$S"
```

Use the original cached inputs for exact replication. Later NBA revisions may change either counts or eligibility. No cache files are required by the server.
