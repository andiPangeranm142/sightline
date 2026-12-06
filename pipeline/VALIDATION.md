# SIGHTLINE — Validation Report (pipeline)

Generated: 2026-12-06T09:27:07Z — run `python pipeline/aggregate.py` to regenerate.

## Coverage

- Series processed: **857**
- Games: **2168**
- Rounds: **43032**
- Events processed: **3494416**
- Ability casts seen: **1409503**
- Teams: **160**, players: **820**, maps: **13**

## Supplement join (supplement <-> events)

- Supplement records: 1516833 (1402915 with `in_grid=true`)
- Joined on `grid_event_id`: 1402915 (**100.0%** of in-grid records)
- Unmatched in-grid records: 0

## Coordinate validation

- Heatmap points outside map bounds (pre-clamp): **960** (all clamped into 0-1000; output has 0 out-of-range points by construction)
- Landing-zone points outside bounds (pre-clamp): 5415 (5390 estimated landings clamped to bounds)
- Map bounds mismatches across series: none

## Round-time buckets

- Bucket distribution: {'60s+': 369998, '0-20s': 650930, '20-40s': 192648, '40-60s': 195927}
- Casts with unknown round time: 0
- Freezetime-end events rejected (outside 20-45 s window): 9069

## Operator evidence

- Rounds with Operator evidenced by inventory snapshot: 9523
- Rounds evidenced by Operator kill only (fallback): 4410
- Total Operator kills: 8700
- Cross-game snapshots skipped (Operator-holder evidence ignored because the snapshot belonged to another game or no round was active): 2168

## Output sizes (budget 8 MB total)

- `meta.json`: 93,976 bytes
- `heatmaps.json`: 2,972,273 bytes
- `operators.json`: 2,633,985 bytes
- `anti-strat.json`: 1,135,737 bytes
- `self-scout.json`: 19,321 bytes
- `landing-zones.json`: 1,146,544 bytes
- **Total: 8,001,836 bytes (7.63 MB)**

## Sampling

- Heatmap points: 18,991 kept of 1,409,503 total (reservoir per map, cap 3000/map)
- Landing zones: 3,250 kept of 357,410 projected (reservoir per map, cap 250/map)
- Budget downsampling (halvings applied to fit 8 MB): {'heatmaps.json': 1}

## Distribution per map (casts seen)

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

- Round-time buckets use envelope `occurredAt` relative to the round-proper start (freezetime end, or round start + 30 s). GRID timestamps are occasionally delayed; buckets are approximate.
- Landing zones are ballistic ESTIMATES with nominal projectile speeds, not measured trajectories.
- Operator ownership is evidenced by inventory snapshots and pickups; kill-based rounds are a documented fallback.
