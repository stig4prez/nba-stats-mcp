# Defender-distance grading

Production 7dd233c requires all four bins and exact appearance, 3PA and 3PM totals in both windows for its tracking source. The prior dashboard also used shooting style to distinguish tracking from partial. On December 19 the first failing checks were season totals (36), recent totals (1), incomplete player bins (25), appearance count (19) and unavailable feed (6). PR #14 experimented with discrepancy tolerances and a new efficiency blend. PR #17 retained diagnostic recovery. These grades leave the scoring formula, style adjustment and volume source intact.

## Decision rule

For each window, divide observed defender-distance attempts by official box attempts. Require matching numeric player ID, appearance count and distinct box games. Check nonnegative integer counts and require observed makes and misses each to fit in the box. Do not infer counts for absent bins. A subset of bins can exhaust the box. A zero denominator, excess shot, unverified window or changed saved bin fails closed. Team game dates define recent appearances using the PR #17 helper. The API supplies aggregate splits without individual shot IDs. Agreement cannot establish per-shot identity.

The lower of the two independently assessed windows governs the badge. Use exact integer comparisons at 100%, 90% and 70%. A failed window forces fallback while preserving its counterpart. Missing projections are unavailable. A badge describes evidence available for review. Box fallback may still be the actual scoring source. Saved model gaps describe the original scoring path.

New bulk jobs store their grades with the model. For existing December 19 results the detailed response cross-checks the saved bins against packaged public NBA data through December 18. Other ungraded dates lack independent evidence and display fallback with an explanation. No read modifies saved data. The packaged reference contains only public NBA IDs, box totals, observed splits and validation errors.

## Frozen replay

Use the official LeagueGameLog through December 18 and the four LeagueDashPlayerPtShot distance bins at LastNGames 0 and 10 through each of December 17 and 18. The cache follows scripts/coverage/feeds.py. Put league.json in the December 18 cache. With the package installed, use previously verified private morning exports and an empty private output directory.

```sh
python scripts/audit_grades.py "$DEC18_CACHE" "$DEC17_CACHE" "$DEC19_EXPORT" "$DEC18_EXPORT" "$OUTPUT"
```

The script checks payload SHA-256 and schema. It cannot authenticate a signature. Do not commit private exports or player comparisons. Grades are applied to copies and every other field must remain equal. The 119 morning rows yielded 33 full, 19 adjusted, 7 partial, 53 fallback and 7 unavailable. Of 87 prior fallbacks, 9 became full, 19 adjusted and 7 partial. One formerly partial row had no attempts in either window. All 112 projected means and probability vectors were unchanged.

[Paired scores](metrics.csv) use the December 18 morning slate and only outcomes matched on player ID and normalized team with positive reported minutes. Of 326 records, 249 had a projection and matching appearance. Both columns use the same revised strata. Bias is forecast minus actual. Brier and ten-bin equal-width expected calibration error are calculated separately for each 1+ through 7+ makes event and averaged equally. The two sets of metrics agree by design. This is a one-slate regression check with retrospective feed validation. It provides no evidence of a predictive gain. Only five matched observations are partial.

Rollback by reverting this change. No schema migration or re-signing is needed.
