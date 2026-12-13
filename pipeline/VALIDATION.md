# SIGHTLINE — Validation Report (pipeline)

Generated: 2026-12-06T12:57:19Z — run `python pipeline/aggregate.py` to regenerate.

## Coverage

- Series processed: **857**
- Games: **2168**
- Rounds: **43032**
- Events processed: **3494416**
- Ability casts seen: **1409503** (1,409,503 with a position, 0 without a position, 0 with no map context)
- Teams: **160**, players: **820**, maps: **13**

## Input integrity

- Series failed (missing/corrupt input): none
- Series with no ability-supplement file upstream: ['2855902']
- Envelope sequence-number gaps (envelopes missing mid-file): 2 (of 3,356,168 envelopes checked)
- Points skipped for invalid coordinates/bounds (null/NaN/degenerate): 0
- Supplement records skipped for invalid numeric components: 0
- Supplement records skipped for quality=gap_exceeded: 514

## Casts without positions (finding #7)

- Casts with no coordinates in the event (map context ok): 0
- Casts with no map context at cast time: 0
- Without a position, by ability: none
- These casts are still counted in the tendency counters and the supplement join; only the heatmap point and the placement cell require coordinates.

## Excluded from ability rates (finding #8)

- Casts excluded (unknown round-start agent): 0
- Casts excluded (unknown side): 0
- Casts excluded in total (unique casts): 0
- The numerator and the denominator are measured on the same population (round-start agent, attack/defense side); excluded casts never enter a rate.

## Supplement join (supplement <-> events)

- Supplement records: 1516833 (1402915 with `in_grid=true`)
- Joined on `grid_event_id`: 1402915 (**100.0%** of in-grid records)
- Unmatched in-grid records: 0
- Skipped after join (invalid numerics): 0
- Skipped after join (quality=gap_exceeded): 514

## Coordinate validation

- Heatmap points outside map bounds (pre-clamp): **960** (all clamped into 0-1000; output has 0 out-of-range points by construction)
- Landing-zone points outside bounds (pre-clamp): 5415 (5390 estimated landings clamped to bounds)
- Map bounds mismatches across series: none
- Points skipped for invalid coordinates/bounds: 0

## Round-time buckets

- Bucket distribution: {'60s+': 205257, '0-20s': 737423, '20-40s': 241493, '40-60s': 225330}
- Casts with unknown round time: 0
- Freezetime-end events rejected (outside 20-45 s window): 9069
- Rounds whose proper start came from a sane freezetime-end event: 33,825 of 43,032 (78.6% — the rest fell back to round start + 30 s under the old method)
- Buckets timed from the live game clock: 1,343,935; from the occurredAt fallback: 65,568 (clock unusable: zero=50,635, missing=0, invalid=0, phase unknown=14,933)

## Operator evidence

- Rounds with Operator evidenced by inventory snapshot: 11577
- Rounds evidenced by Operator damage only: 2544 (9,412 Operator-damage events)
- Rounds evidenced by Operator kill only (fallback): 1
- Total Operator kills: 8700
- Cross-game snapshots skipped (Operator-holder evidence ignored because the snapshot belonged to another game or no round was active): 2168

## Output sizes (budget 8 MB total)

- `meta.json`: 95,201 bytes
- `heatmaps.json`: 2,974,699 bytes
- `operators.json`: 2,650,138 bytes
- `anti-strat.json`: 1,133,752 bytes
- `self-scout.json`: 19,273 bytes
- `landing-zones.json`: 1,146,704 bytes
- **Total: 8,019,767 bytes (7.65 MB)** as generated. One note string in `meta.json` was later shortened by 3 bytes, so the shipped `meta.json` is 95,198 bytes and the shipped total is 8,019,764 bytes.

## Sampling

- Heatmap points: 18,990 kept of 1,409,503 total (reservoir per map, cap 3000/map)
- Landing zones: 3,250 kept of 357,410 projected (reservoir per map, cap 250/map)
- Budget downsampling (halvings applied to fit 8 MB): {'heatmaps.json': 1} (deterministic random subsampling, seed 42)

## Distribution per map (casts with a position)

- Haven: 283,471 casts
- Lotus: 231,201 casts
- Pearl: 154,706 casts
- Split: 151,099 casts
- Ascent: 124,515 casts
- Sunset: 98,772 casts
- Bind: 84,924 casts
- Icebox: 68,167 casts
- Fracture: 60,795 casts
- Corrode: 57,396 casts
- Breeze: 50,003 casts
- Abyss: 42,473 casts
- Summit: 1,981 casts

## Caveats (see pipeline/README.md for detail)

- Round-time buckets use the live seriesState game clock when usable (countdown from 100, 30 in buy phase, 45 after plant) and fall back to envelope `occurredAt` relative to the round-proper start (freezetime end, or round start + 30 s). GRID timestamps are occasionally delayed; fallback buckets are approximate.
- Landing zones are ballistic ESTIMATES with nominal projectile speeds, not measured trajectories. Confidence is an uncalibrated score from distance to the nearest bracketing frame, the gap between the frames, and the record quality — capped at 0.75.
- Operator ownership is evidenced by inventory snapshots and pickups, then by Operator damage, then by Operator kills as a documented fallback.
