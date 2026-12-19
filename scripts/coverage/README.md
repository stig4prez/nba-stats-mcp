# December 19 coverage audit

This review is stacked on PR #16. It runs offline and changes the research reconstruction only. Keep original checkpoints separate because the derived segment format changed. No model registration, scheduled worker, dashboard, backup configuration or production projection changes are included. The matching defender-distance port is in PR #17.

## What changed

The two final boxes and play-by-play files for 0022600393 and 0022600395 bring the snapshot to 192 games and 4,214 player appearances. All reconstructed three-point attempts and makes agree with the official boxes. Player time agrees within one second. There are 14,669 shot records. Brooklyn–Orlando now has advanced counts. Advanced stats for the two new games still returned empty team objects. These four team counts remain blank.

The original 190-game comparison excludes the two unavailable team rows for 0022600388. Signed error means reconstructed minus NBA. Percentage discrepancy is mean absolute error divided by each corresponding official count before averaging.

| Sample | Exact | MAE | Mean absolute % | Bias | Max absolute |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original nonmatches | 0/278 | 1.4065 | 1.4183% | −1.2842 | 5 |
| Original all | 100/378 | 1.0344 | 1.0431% | −0.9444 | 5 |
| Revised same rows | 320/378 | 0.1693 | 0.1707% | +0.1429 | 3 |

Of 278 misses, 263 were low and 15 high. Denver in 0022600110 had 113 versus 118, the largest miss at 4.24%. Two mechanisms explain most of the gap.

1. PBP Stats excludes short, scoreless possessions. Of the 216 excluded segments on mismatched rows, 213 ended at zero on the clock. None included free throws. Counting all segments alone restored 94 of 278 exactly, while losing six original matches.
2. The live feed appends a teamless game event. Indexing by that marker dropped a terminal offensive segment in all 189 comparable games. The final valid offensive ID and lineup recover it. Three omitted segments included free throws, and all three corresponding rows now agree. There were no cross-period or invalid terminal lineups in the original counted set.

Together the changes resolve 237 of 278 misses and introduce 17 new ones. The remaining 58 disagreements include 53 overcounts. Official possession boundaries are unavailable from aggregate boxes. Free throws are not established as the root cause of the residuals. The same rows informed the correction, so this is a reconciliation exercise. After adding Brooklyn–Orlando, 322/380 team and 1,600/4,173 player possession counts match. Individual attribution at substitutions remains uncertain. Retain shadow status. The revised poss array stores the inclusive flag at index 5 and the original final event's PBP count flag at index 7.

## Chronological research

The baseline uses the PR #16 simulator and previous same-team appearances only. The corrected replay produced 1,109 qualifying player games. A major absence means a teammate averaged at least 25 minutes over games −10 through −3 and did not appear in the target. This is a retrospective scoring subgroup. Target participation never enters the forecast. The rotation signal uses a prior average of at least 20 and a drop of at least ten minutes over the last two games, counting missed games as zero. It can miss sudden first absences. On/off contrasts require 50 offensive possessions on each side in shared games and shrink toward the player's own rate with 250 prior possessions. Multiply the relative off-minus-on difference by the observed minutes drop divided by 48, average eligible contrasts and cap the volume change at 10%. Both means use the same volume factor.

| Subgroup | Player games | 3PA MAE control → candidate | 3PM MAE control → candidate |
| --- | ---: | ---: | ---: |
| Major absence | 391 | 1.61260 → 1.62146 | 1.04933 → 1.05560 |
| Rotation change | 655 | 1.59920 → 1.60542 | 1.00506 → 1.01015 |
| Both | 316 | 1.63280 → 1.64376 | 1.06623 → 1.07398 |
| Dribble count | 470 | 1.67911 → 1.67878 | 1.02598 → 1.02794 |
| Touch time | 470 | 1.67911 → 1.67828 | 1.02598 → 1.02811 |
| Shot clock | 441 | 1.65854 → 1.66145 | 0.99909 → 1.00062 |

Each split alone predicts baseline residuals from shares of prior threes by category, using centered ridge regression with penalty 10. Fit on completed earlier blocks only. NBA DateTo landmarks were November 23, November 30, December 7 and December 14. The first block trains the initial fit. Score December 1–18 on matched rows only. These are retrospective queries without historical publication vintages. Require matching GP and exact totals for both 3PA and 3PM. An omitted bin contributes zero three-point attempts only when observed bins exhaust the box totals. Exclude players with no attempts. Compare each variant to its paired baseline. All 95% paired game-cluster bootstrap intervals for MAE differences crossed zero (2,000 resamples, seed 19). Repeated players and correlated dates limit inference. No production change is supported.

The December 17 cuts matched 115/119 for dribbles, 114/119 for touch time and 109/119 for shot clock. Through December 18 the counts fell to 81/120, 80/120 and 79/120. GP mismatches affected the same 36 players on CHA, ORL, CHI and LAL, consistent with delayed tracking publication. Never combine the newer box denominator with older tracked numerators.

## Availability and recovery

The [NBA injury report](https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-18_10_30PM.pdf) issued at 10:30 PM Eastern on December 18 was retrieved at 03:34:59 UTC December 19. The availability audit uses a 03:37 UTC cutoff. All 26 listed names resolved to numeric IDs using unique team and normalized names from the roster or NBA feeds. One explicit name-order alias requires Portland ID 1642905. Duplicate and ambiguous identities must be reviewed. Only eight listed players belong to the saved 115. Four clubs had not submitted (63 rows), and 44 players were unlisted on submitted teams. Neither group is confirmed active. Three positive saved rotations are listed Out. Four players were questionable and one available. Minutes scenarios retain saved playing minutes conditional on playing and use zero for a confirmed or conditional absence. No inferred probabilities or redistribution. The CSV preserves the saved means. Use a new report before any live decision.

The private audit maps every missing flag exposed by the saved results to an observed cause or a conservative interpretation and a free recovery source. Upstream failures absent from the snapshot cannot be identified. Seven rows lack supported positive rotation minutes, including five without NBA history and one without a verified ID. Of 108 forecasts, 108 lack supplied fatigue, 86 lack verified role and 85 lack fully matched distance tracking. Partial information may still have contributed. No new input is written back.

## Reproduction and deployment gates

Use Python 3.12, the PR #16 pbpstats pin, NumPy 2.3.5 and Poppler pdftotext. Set PYTHONPATH to scripts/dec19 and src/nba_mcp_server. Start from a disposable copy of the original verified research ZIP. Run scripts/coverage/possessions.py with the original extracted root and an empty output folder. Copy its cache without derived files to a new folder. Run finish.py and check_boxes.py with the new folder. Then run the PR #16 rebuild, detail and study scripts there. The original signed envelopes stay read-only.

Run feeds.py with a new feed folder and the official PDF URL. Run availability.py with the private signed snapshot path, PDF path, ISO cutoff and output folder. It checks the payload hash and uses the snapshot as read-only input. It does not authenticate HMACs or restore production. Run backtest.py with the revised cache, revised results, feed folder and output folder. Run diagnostics.py with feed folder, revised results and output folder. Offline ZIP restoration uses restore.py with ZIP path, new destination and expected SHA-256 from the separately stored checksum file. Run unittest discovery in scripts/coverage and scripts/dec19.

Review the aggregate outputs and the separate PR #17 startup safeguards. Require an authenticated staging restore, signature checks, endpoint failure tests and unchanged saved means before seeking any deployment approval. Keep all research commands outside the serving process. No rollout, merge or production weighting change is proposed.

## December 19 dashboard inputs

Only the detailed shooting view reads the packaged snapshot. The collector runs off Render with Python 3.10+, curl, pdftotext and Eastern time zone data. Choose the latest pre-tip PDF on the [NBA report index](https://official.nba.com/nba-injury-report-2026-27-season/). For example, from the repository root run

```sh
cache=$(mktemp -d)
python scripts/coverage/dec19_inputs.py "$cache" https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-18_11_30PM.pdf "$cache/candidate.txt"
diff -u src/nba_mcp_server/dec19_inputs.json "$cache/candidate.txt"
```

Use a fresh cache for a new issue. Confirm all eight club headings, every status and the PDF timestamp visually before replacing the packaged JSON in a reviewed change. Never commit the raw cache. This is a dated snapshot with no automatic refresh. Entries in sources contain UTC collection time and SHA-256 of each response.

Game logs contain 410 regular season games through December 18, including all 12 that day. Samples use positive recorded minutes across all teams, ordered newest first. Each sample stores appearances, 3PA and 3PM. Each tracking bin stores 3PA and 3PM in the displayed label order. Missing bins contribute zero only when the observed groups exhaust both box totals and all games-played counts agree. Omitted families were unavailable or failed reconciliation. No possession or tracking multiplier is applied.

The 11.30 pm ET report matched 26 official roster entries. Among the 115 saved rows, 113 match a current team and NBA ID and 109 have game samples. Exact season partitions cover 62 dribble, 61 touch, 59 shot clock and 37 defender-distance rows. Pending and unlisted statuses convey no clearance. The out scenario shows zero minutes without changing the saved rotation or redistributing minutes. Review the next reports for Charlotte, Chicago, Los Angeles Lakers and Orlando before using these inputs.

After an authorized release check the existing dashboard and detailed shooting response for the report issue time and the original player count. Verify the signed recovery digest and worker status. If the overlay fails, revert this update to eb07772. There is no database migration or backup rewrite.
