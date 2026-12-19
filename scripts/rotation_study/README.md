# STIG-3PT rotation and tracking research

Keep all alternatives offline. The only dependency on production code is read-only use of the PR #20 shooting path and independent distance validation. No PR #21 scoring code is used.

## Evaluation

Each of 12 arms has the same 2,544 player-games, 422 players and 123 games on 12 dates between November 23 and December 18, 2026. Scores are conditional on positive recorded minutes, known game-day team and at least five prior appearances. Target participation determines the evaluation cohort. Outcomes, actual target minutes and actual target starting status never set features. All arms use the same end of preceding calendar day. Some dates overlap earlier research, so this is an exploratory chronological replay, not a fresh confirmatory holdout.

The NBA inputs are retrospective. DateTo constrains results but cannot reconstruct the historical publication time, corrections or game-day roster knowledge. LastNGames may disagree with a historical team's true window. The synchronization experiment uses season observations only. Official prior starters come from final NBA live boxes. Previous participation proxies cannot distinguish an injury from a trade, assignment, suspension or coach decision. No reliable timestamped historical injury reports, pregame starting lineups, saved rotation edits or complete historical matchup snapshots were available for all dates. No claim of live injury prediction is supported.

The control uses the PR #20 shooting engine with the last ten appearance mean, capped at 48 minutes, available shooting style and location and neutral unsupplied factors. It is a common historical proxy for the shooting workflow. The actual live balanced rotation is not reconstructed. replay.py records the inputs to project using a short diagnostic run. For scoring all arms including the control use common draws for 2,048 minute, gamma rate and beta efficiency samples per player-game. We integrate over Poisson attempts and thinned Poisson makes conditional on these draws. This measures the same distribution without depending on the production simulator's specific random sequence.

## Independent changes

- **sync_efficiency** uses the latest eligible independently validated season snapshot among the sampled cutoffs, up to seven days old. Require at least 70% coverage, valid makes and misses and unchanged historical box rows. A 10% efficiency sensitivity shrinks the observed difference with 80 prior attempts. No allocation of unobserved shots.
- **sync_volume** tests rolling volume back to that cutoff. **box_bridge** instead includes newer official attempts and minutes exactly once. Only nine records had validated older evidence and only five changed the synchronized rate. Fresh box volume reproduced the control.
- **delay_old_volume** and **delay_plus_boxes** impose a one-snapshot lag where possible. Hold the prior tracking component fixed across both arms. Compare stale box volume with the updated rate. Never label newer attempts by distance. This stress test affects 1,571 observations. The appropriate paired comparison is against the delayed control, not evidence that production currently discards box volume.
- **recent_minutes** weights the last three and ten appearance averages equally. **rotation** gives 25% weight to the last five team games including missed games as zero minutes.
- **teammate** selects a teammate averaging at least 20 minutes over up to 15 team games, prioritizing those missing both recent games. Compare prior 3PA/min in games with and without participation. Require two games each way, shrink with 200 prior minutes and use half the conditional deviation. Both hypothetical rates are exported. Of 746 changed forecasts, 478 use the presumed-out case. This is game participation, not shared court time.
- **recent_role** uses three same-team appearances shrunk with 160 prior minutes. **starts** predicts status from the majority of up to three prior starts and tests conditional rate and a 30% minutes blend with two observations in each state. **back_to_back** reduces minutes by prior-day minutes divided by 30, capped at 1.5.

## Results and uncertainty

[Scores](scores.csv) use a for attempts and m for makes. Bias is forecast minus actual. Brier and ten-bin expected calibration error average the seven 1+ to 7+ makes events equally. [Intervals](intervals.csv) give paired candidate minus control differences and percentile 95% intervals from 5,000 paired resamples of entire target dates, including recalculation of RMSE and calibration in each draw. [Date scores](dates.csv) expose consistency. Negative error changes favor the candidate. Signed bias needs comparison to zero. Twelve clusters, repeated players, overlapping histories and multiple comparisons limit inference. Intervals do not incorporate source revisions or selection uncertainty.

Minutes MAE improved by 0.106 minutes for recent_minutes, with lower 3PA MAE on 10 dates. The 3PA MAE difference was −0.01096 (−0.01801 to −0.00458). The 3PM MAE and Brier intervals included zero and aggregate calibration error rose. Bridging the simulated delay lowered 3PA MAE by 0.00750 (0.00272 to 0.01239 lower) against stale volume. Preserve the existing use of current box volume. Do not promote an experimental coefficient. A prospective test should freeze reports and inputs at publication, evaluate scratches separately, and use independent later games.

## Reproduction

Use the project environment with NumPy available, Python 3.12 and curl. Keep assertions enabled. Set CACHE to the unpacked input directory for exact replay or an empty directory to fetch updated public data. Skip capture for the supplied cache. Data collection and inference run sequentially. Use a fresh output path for replay.

```sh
export PYTHONPATH="$PWD/src"
S=scripts/rotation_study
OUT=$(mktemp -d)
python "$S/capture.py" "$CACHE"
python "$S/replay.py" "$CACHE" "$CACHE/params.jsonl"
python "$S/evaluate.py" "$CACHE" "$OUT/paired.csv"
OPENBLAS_NUM_THREADS=1 python "$S/score.py" "$OUT"
python -m unittest discover -s "$S"
```

## December 19 prospective minutes comparison

The frozen private file was completed at 2026-12-19 13:44:18 UTC before the first scheduled tip at 23:00 UTC. SHA-256 is `cc82402676dfb5e69360cee54c45b7cf05da1d0ad5201232d6bf4a3f846de014`. Keep this commitment fixed regardless of later availability updates.

The morning signed export supplied 119 records. The shadow comparison uses its original supported 112 production minutes, 3PA, 3PM and seven probability lines. Require exact replay of each original with the same 20,000 simulations and seed before varying minutes. The alternative averages the last three and last ten positive-minute appearance means with equal weight, using available appearances if fewer, capped at 48. It is an individual conditional forecast without team rotation redistribution. Never overwrite the active slate. Local digest comparison is distinct from independent HMAC authentication.

Primary endpoint is paired minutes MAE. Also report 3PA and 3PM MAE, RMSE, forecast-minus-actual bias, mean Brier and ten-bin ECE over 1+ through 7+. Wait for all four official final boxes. Exclude DNP, missing identity and unavailable forecasts from both arms and report exclusions. Do not change weights after one slate.

With the locked forecasts.json in a private folder, use the project Python environment with NumPy and curl. Run `python scripts/rotation_study/grade_dec19.py "$PRIVATE_FOLDER"`. The grader checks the exact commitment, team identities, game IDs and final statuses. Do not regenerate predictions for grading.
