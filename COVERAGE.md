# STIG · December 18, 2026

[Dashboard](https://nba-stats-mcp-1.onrender.com/stig/2026-12-18) · [425-player audit](audit.csv) · [Engine results and scenarios](src/nba_mcp_server/dec18.json) · [Historical predictions and outcomes](validation.json)

## Pregame coverage

All 12 games and 24 teams are included. The snapshot uses 380 completed ESPN boxes, NBA regular-season stats through December 17 as available that evening, and the [December 17 NBA injury report at 7:15 p.m. ET](https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-17_07_15PM.pdf). Later games and injury updates can change the inputs.

Of 425 distinct ESPN IDs, 421 matched a unique normalized name on the same NBA team roster. Blake Wesley and Lawson Lovering matched same-team NBA game logs. Orlando Robinson matched NBA bio 1631115 by name and birth date, with Chicago membership unconfirmed. AK Okereke (ESPN 5114350) had no verified NBA match. No NBA ID was reused. Accents, punctuation and a trailing Jr. are normalized. Two name/team joins have conflicting source birth dates, Cameron Carr and Zach Edey. Both IDs also appear on the corresponding team in NBA tracking. The audit records the join method.

All 125 official player statuses matched, including Christopher Cenac Jr. listed as Chris Cenac Jr. by ESPN. ESPN supplies the other 300 roster statuses. The final counts are 99 out, 16 questionable, 4 doubtful, 3 probable, 1 day-to-day, 3 available and 299 unlisted. Unlisted means no reported status. The official report is a dated snapshot. A new ESPN run alone does not update this PDF.

The 24 teams have 67 total team configurations, including all subsets of the 24 uncertain players within each team. All start IN, including doubtful players. Each configuration allocates exactly 240 integer minutes, with individual caps of 48 and zero for excluded players. Recent playing time is weighted by appearance frequency. The default rotation has 318 positive-minute players. Model inputs for zero-minute players use a 24-minute reference for diagnostics only. No reference minutes count toward rotations.

## Projection provenance

| Category | STIG tracking | STIG game-log volume fallback | ESPN rate fallback | Missing |
|---|---:|---:|---:|---:|
| REB | 365 | 0 | 31 | 29 |
| AST | 346 | 0 | 50 | 29 |
| Made threes | 118 | 278 | 0 | 29 |

These are player coverage counts before zeroing unavailable players. Among the 318 default positive-minute players, 313 have tracked rebounds, 299 tracked assists and 107 cross-checked threes. The other 5 rebound and 19 assist rows use ESPN rates. The other 211 three-point rows use STIG's game-log fallback. The 29 players with no usable history retain nulls.

The runner calls both original engines with numeric NBA IDs. Rebound chances and potential assists are split into season and recent opportunity rates and conversions. Opponent allowances are shrunk toward the sample mean with ten games of prior weight and capped at ±20%. Missing or invalid tracking triggers an explicit ESPN season/recent per-minute fallback with its own historical bias correction. This adjustment applies only to the fallback.

For threes, NBA league logs and player shot locations supply the engine's minutes, shot totals and zones. 396 players have attempt projections, 349 have reconciled zones, 323 have both shooting styles available, and 272 have all four defender bins in both windows. Only 118 passed all distance, game-count and shot-total checks. The 278 failures comprise 148 shot-total mismatches, 124 incomplete distance splits and 6 game-count mismatches. Failed distance splits are diagnostic only. Even matched totals do not prove identical tracking game IDs. Zone pairs in the audit are attempts followed by makes. Role and pace default to neutral where missing.

The dashboard marks fallback values with an asterisk. Player details show missing inputs. Manual minutes redistribute teammates' minutes, and toggling availability clears that team's edits. Scenario and edited means scale with minutes. Original 20,000-draw STIG probabilities apply at reference minutes for 1+ through 7+ made threes. Other lines use Poisson tails. Fair decimal odds are reciprocal probabilities without margin. These estimates remain provisional.

## Historical validation

The replay uses 2026 regular-season NBA logs. For each target, input game dates stop the preceding day. NBA recent tracking uses an explicit 21-day range ending at that cutoff to avoid a moving last-N window. Minutes are estimated from the last ten prior appearances. The target box determines scoring eligibility and outcomes only. Players need five prior appearances. This tests the engines conditional on playing with neutral matchup factors. It does not measure historical injury prediction, rotation accuracy, ESPN fallback accuracy or the exact live last-ten tracking window.

December 8, 10 and 12 form the fitting period. December 14 and 16 are held out. The replay produced 2,951 category observations across 1,012 eligible appearances. Missing engine predictions are excluded by category. The experimental correction multiplies each prediction by the fitting-period ratio of actual to predicted totals, adding 100 to both. Bias is predicted minus actual. MAE is mean absolute error. All metrics below use only held-out outcomes.

| Engine path | Fit | Held out | Bias | MAE | Correction | Corrected MAE |
|---|---:|---:|---:|---:|---:|---:|
| REB tracking | 473 | 509 | +0.422 | 1.877 | 0.930 | 1.804 |
| AST tracking | 464 | 493 | +0.032 | 1.383 | 0.951 | 1.361 |
| 3PT tracking | 191 | 201 | −0.029 | 0.816 | 0.969 | 0.812 |
| 3PT game-log fallback | 298 | 322 | −0.011 | 0.864 | 1.040 | 0.872 |

| Line | Mean predicted probability | Observed rate | Brier score |
|---|---:|---:|---:|
| REB 5+ | 38.1% | 32.0% | 0.148 |
| AST 4+ | 26.7% | 26.4% | 0.125 |
| 3PT 2+ tracking | 28.1% | 30.3% | 0.159 |
| 3PT 2+ game-log fallback | 35.5% | 37.9% | 0.170 |

The rebound line overpredicted by 6.1 percentage points. The experimental correction worsened game-log three-point MAE. Two held-out dates provide limited evidence, so the dashboard keeps original means and labels probabilities uncalibrated. No holdout-derived correction is deployed.

## Reproduction

Run `python scripts/audit_slate.py` to rebuild the CSV from the packaged snapshot. Run `python scripts/score_slate.py` to rescore the saved predictions. `python scripts/validate_slate.py` rebuilds the historical file from NBA feeds and can reflect later data corrections. Run `pytest` for server, identity, tracking, cutoff, checkpoint and rotation checks. Runtime SQLite checkpoints require persistent storage to survive Render instance replacement. The packaged December snapshot survives replacement.
