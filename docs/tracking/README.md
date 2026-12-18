# STIG-3PT tracking recovery

## December 18, 2026

The public completed shooting job supplied the 326-player baseline. [Player comparison](dec18.csv) preserves both means, attempts and seven alternate-line probabilities. The separate simulation used the saved job's IDs, statuses, minutes and supplied multipliers, with team context reconstructed from the public dashboard. All saved distance pairs matched the bulk refresh. Live feeds can be revised and the public endpoint omits some internal inputs. The comparison measures changes from the saved job, not a controlled estimate of the effect of any single component.

| Saved source | Full | Adjusted | Partial | Fallback | Unavailable |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tracking (107) | 93 | 0 | 6 | 8 | 0 |
| Box fallback (212) | 0 | 91 | 97 | 24 | 0 |
| Unavailable (7) | 0 | 0 | 0 | 0 | 7 |
| Revised | 93 | 91 | 103 | 32 | 7 |

The dashboard counts the seven unavailable rows under Fallback and shows unavailability separately. Full requires two exact positive distance samples. Adjusted requires two usable complete windows with at least one tolerated discrepancy. Partial includes observed subsets, a single usable window or validated style alone. Location and opponent adjustments are separate. Legacy records keep their original source classification.

Of 319 projections, 212 used both distance windows, 67 used one and 8 used style alone. The original 107 exact matches were a validation flag. The old engine already used style for 169 of the 212 fallback rows. Counting any matched distance or style gives 276 before and 287 after, with different eligibility criteria. Eight prior matches had no usable positive distance sample or valid style. Mean absolute change in projected makes was 0.00809. The largest absolute change was +0.15185 for OG Anunoby.

Jaden Akins, Tre Donaldson and Rocco Zikarsky had zero projected minutes. Vladislav Goldin, Arthur Kaluma and Orlando Robinson also lacked history. AK Okereke lacked verified identity. None had supported positive rotation minutes. No projections were invented.

## Method

The NBA can return explicit zero rows and omit players from individual bins. The feed does not certify missing rows as zeros. Observed partial counts must fit inside box makes and misses. Missing bins remain unknown. Require matching ID and appearance count for each window. Team game IDs define the live last-ten window for bulk jobs. Tracking provides no per-shot game IDs. Direct requests without bulk schedules use player appearances and reject mismatched counts.

The tolerance divides the largest absolute error in attempts, makes or misses by box attempts, with at least 20 attempts for discrepancies. This differs from the audit's one-shot buckets. Bin rates shrink toward the box estimate with 30 prior attempts. Confidence scales with attempts divided by attempts plus 80 and falls for incomplete or adjusted samples. Season and recent estimates share a 20% maximum weight. Style has a 15% cap scaled by coverage. Overlapping views never add to box volume. These are provisional assumptions.

## Historical validation

[Paired metrics and calibration](metrics.csv) cover December 8, 10, 12, 14 and 16. The control uses aa061b6. Both runs use previous-day NBA cutoffs and the same bulk data. Explicit 21-day recent tracking windows prevent the live rolling endpoint from truncating earlier dates. Live jobs use ten team games. The old engine uses its original last-ten appearance fallback. The candidate matches recent logs to the dated window. Eligibility requires five prior games. Minutes are the previous ten appearance average, conditional on playing. Actual makes and participation are used only for scoring. Matchups are neutral. These are retrospective feeds, not immutable pregame vintages.

Rows are paired by date and player and grouped by the candidate class at each limit. Bias is forecast minus actual. Brier and ten-bin expected calibration error (ECE) pool 1+ through 7+ equally in the aggregate rows. Per-line rows include mean forecast, observed frequency, signed gap and ECE. Limits share outcomes and are exploratory. No independent holdout or calibration fit was performed.

| Model | MAE | RMSE | Bias | Brier | ECE |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | .873628 | 1.224807 | −.020169 | .082385 | .008872 |
| Revised, exact totals only for complete bins | .872373 | 1.224506 | −.022246 | .082340 | .009112 |
| Revised, 5% | .872402 | 1.224525 | −.022196 | .082342 | .008973 |
| Revised, 10% | .872409 | 1.224529 | −.022164 | .082343 | .008974 |

Across 1,012 player-games, 5% is a provisional coverage choice for review. It retains adjusted samples with lower pooled ECE than 0% and slightly lower MAE, RMSE and Brier than 10%. Zero tolerance has the lowest errors on those three metrics. Differences are very small. Compared with the original, absolute bias and pooled ECE worsened. Adjusted-class RMSE and Brier also worsened slightly. The 1+ forecast averaged 58.37% against 55.83% observed. This does not establish improved accuracy.

## Reproduce locally

Use the locked development environment and a fresh temporary directory. Capture makes read-only public requests. Replays disable remote fetches. Run these offline simulations outside Render. The score script creates new outputs exclusively.

```bash
uv sync --frozen --extra dev
source .venv/bin/activate
work=$(mktemp -d)
git archive aa061b6 src | tar -x -C "$work"
python scripts/capture_tracking.py "$work/data"
PYTHONPATH="$work/src" python scripts/replay_tracking.py "$work/data" > "$work/control"
python scripts/replay_tracking.py "$work/data" .05 > "$work/candidates"
python scripts/replay_tracking.py "$work/data" .05 slate > "$work/slate"
python scripts/score_tracking.py slate "$work/data/base" "$work/slate" "$work/dec18.csv"
python scripts/score_tracking.py history "$work/control" "$work/candidates" "$work/metrics.csv"
```

## Release gate

Keep this change in draft. Repeat on additional held-out dates with archived pregame rotations and live-equivalent tracking windows. Review class-level error and probability calibration, especially sparse lines. Check the private restore fixture and run a staging job under Render Free limits. Local replay memory is not a production load test.

After approval, verify PR #13 remote backups and a restore to an isolated database. Keep existing worker, start command, environment and backup settings. Merge only after validation, then use the existing Render deployment workflow. Verify a new slate, job progress, coverage counts, injury toggles, alternate lines and backup completion. Do not regenerate December 18. Roll back to the previous build if needed. No database migration is required.
