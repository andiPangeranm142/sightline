# SIGHTLINE — aggregation pipeline

Python pipeline that turns raw GRID VALORANT data (streaming `.zst`,
never fully decompressed) into small JSON aggregates in `docs/data/`
loaded by the static frontend. Stdlib + `zstandard` only.

## Running

```bash
# From repo root. Raw data lives outside the repo (hackathon-only license).
export STL_DATA_DIR=~/workspace/cloud9/data/raw   # default: ../data/raw
python pipeline/aggregate.py [--limit N] [--heatmap-cap N] [--landing-cap N] \
  [--checkpoint PATH] [--resume PATH] [--validation-md PATH] [--budget BYTES]
```

- `--limit N`: process only the first N series (for testing). A limit is a
  progress cap only: it is NOT stored in the checkpoint config, so a
  resumed run stays correct when the limit grows.
- `--checkpoint PATH`: write a resume checkpoint every 25 series (and
  keep it if the run fails, so it can be resumed after the inputs are
  fixed). Removed automatically on a fully successful run.
- `--resume PATH`: resume from a checkpoint (same `--checkpoint` path
  keeps checkpointing). Resume validates data dir / caps / budget
  against the stored config and refuses to continue on mismatch; failed
  series are retried.
- `--validation-md PATH`: where to write the validation report
  (default `<repo>/pipeline/VALIDATION.md`).
- `--budget BYTES`: hard output budget (default 8,388,608 = 8 MiB). If
  the total would exceed it after downsampling, the run errors out
  before writing anything.
- Output: `docs/data/{meta,heatmaps,operators,anti-strat,self-scout,landing-zones}.json`
  + `pipeline/VALIDATION.md` (validation numbers from the latest run).
- Full run (857 series): ≈69 minutes on this VM.
- Exit codes: 0 success; 1 one or more series failed (partial outputs
  written, failures listed in `VALIDATION.md` and
  `meta.json.input_integrity`); 2 missing input file or checkpoint
  config mismatch (nothing written).

## Getting the raw data (DO NOT git clone the starter repo)

Cloning the GRID starter repo is blocked (git hook/filter execution risk).
Download individual files over HTTPS and verify sizes against the GitHub
tree API:

```bash
BASE=https://raw.githubusercontent.com/cloud9esports/stl-hackathon-2026-grid-starter/main
curl -o $STL_DATA_DIR/val/series.csv $BASE/val/series.csv
curl -o $STL_DATA_DIR/val/events_<id>_grid.jsonl.zst $BASE/val/events_<id>_grid.jsonl.zst
curl -o $STL_DATA_DIR/supplement/<id>.jsonl.zst $BASE/val-ability-supplements/<id>.jsonl.zst
curl -o $STL_DATA_DIR/meta/teams.csv $BASE/meta/teams.csv   # + players/games/rosters
```

Selected series list: `pipeline/selected_series.csv` + rationale in
`pipeline/SELECTION.md` (all 857 series: VCT Americas + every Game
Changers region + Championship + Masters Toronto). **Raw data is NEVER committed**
(`.gitignore` excludes `*.zst`/`*.jsonl`); only JSON aggregates may
enter the repo.

## Output schema (contract with the frontend)

All coordinates are normalized to **0–1000** from `map.bounds` in the data
(`(x - min.x) / (max.x - min.x) * 1000`, clamped). Map names are Title Case
(`corrode` → `Corrode`). Team/player IDs are **GRID string IDs**
(e.g. Cloud9 = `"79"`, Cloud9 GC = `"3429"`). Total `docs/data/` ≤ 8,388,608
bytes (8 MiB hard budget); the shipped aggregates total 8,019,764 bytes
(7.65 MB), 19,764 bytes over the 8,000,000-byte soft threshold.

| File | Contents |
|---|---|
| `meta.json` | `{generated_at, series_count, games_count, rounds_count, events_processed, teams: [{id, name}], players: [{id, name, team_id}], maps: [{name, bounds}], series_ids, heatmap_sampling, casts: {seen, with_position, without_position, no_map_context, without_position_by_ability}, excluded_from_ability_rates: {unknown_agent, unknown_side, total}, round_time_buckets: {method, clock_used, fallback_occurredAt, clock_unusable_zero/missing/invalid/phase_unknown, rounds_with_freezetime_end, rounds_total}, operator_evidence: {rounds_from_inventory, rounds_from_damage_only, rounds_from_kill_only, operator_damage_events}, input_integrity: {series_failed, failures, series_missing_supplement, envelope_sequence_gaps, envelopes_checked, invalid_coord_points, supplement_invalid_records, supplement_gap_exceeded}, ...}` |
| `heatmaps.json` | Array of cast points `{map, team_id, player_id, agent, ability, side, x, y, round_time_bucket}`. `side`: `attack`/`defense`. Buckets: `0-20s`/`20-40s`/`40-60s`/`60s+`/`unknown`, timed from the live seriesState game clock when usable, `occurredAt` fallback otherwise (see caveats). |
| `operators.json` | Array with one profile per (team, player) `{player_id, player_name, team_id, maps: {map: {rounds_played, rounds_with_operator, operator_kills, observed_ownership_by_round: {round_number: rate}, setup_positions: [{x, y, side}]}}}` — a player who changed teams gets one profile per team. |
| `anti-strat.json` | Array `{team_id, map, tendency, n, numerator, denominator, frequency, response}` — responses from rule templates, not an LLM. Numerator and denominator are measured on the same population (round-start agent, attack/defense side), so `frequency` never exceeds 1.0. |
| `self-scout.json` | Same format, Cloud9 (`79`) + Cloud9 GC (`3429`) only. |
| `landing-zones.json` | Array `{map, team_id, player_id, ability, cast_x, cast_y, est_x, est_y, confidence, method}` — **ESTIMATES** (see caveats). Confidence is an uncalibrated score (cap 0.75) from distance to the nearest bracketing frame, the gap between the frames, and the record quality. |

## How it works

1. **Selection** — `select_series()` filters `val/series.csv` (see
   `SELECTION.md`).
2. **Events pass (per series)** — streaming `.zst`: track the active
   game/map/round, player snapshots at `game-started-round` (agent from
   `character`, Operator inventory, positions), cast points at
   `player-used-ability`, Operator kills at `player-killed-player`,
   pickups at `player-pickedUp-item`. Per-round signals (casts,
   placement cells, Operator holder) are flushed when the next round
   starts.
3. **Supplement pass (per series)** — join `grid_event_id` →
   `player-used-ability` (only records with `in_grid=true`); for
   throwable abilities, ballistic projection → `landing-zones.json`.
4. **Aggregation** — anti-strat/self-scout cards from per-round counters;
   Operator profiles from ownership evidence; heatmaps/landing zones via
   per-map reservoir sampling (cap 3000/250, seed 42) + deterministic
   random subsampling (seed 42) if the total exceeds the 8 MB budget.
5. **Validation** — numbers written to `VALIDATION.md`.

## Data caveats (honest — read before using the aggregates)

1. **Round-time buckets are timed from the live game clock, with an
   `occurredAt` fallback.** GRID provides no reliable per-event round
   time (`gameClock` jumps and is sometimes negative), so buckets are
   timed from the live seriesState game clock on each cast event when
   usable (countdown from 100 in the round, 30 in the buy phase, 45
   after plant; phase tracked from `game-set-gameClock` events).
   1,343,935 of 1,409,503 casts (95.35%) use the clock; 65,568 (4.65%)
   fall back to envelope `occurredAt` relative to the proper round
   start (end of freezetime when that event looks sane — 20–45 seconds
   after the round started — otherwise round start + 30 seconds).
   Casts during the buy phase count as `0-20s`. `occurredAt` is
   sometimes delayed (observed: freezetime-end of round 1 in series
   2841238 delayed 131 seconds), so a small fraction of fallback-bucket
   points may land in the wrong bucket.
2. **Landing zones are ESTIMATES.** Model: nominal projectile speed per
   ability class + player velocity + gravity 800 u/s², flat ground 150
   units below the throw point. GRID does not publish per-ability
   projectile speeds, so confidence is an uncalibrated score capped at
   ≤ 0.75: base 0.35 + up to 0.25 from distance to the nearest
   bracketing frame (equidistant from either frame scores the same) +
   0.10 for a clean record + 0.05 when a frame after the cast exists,
   with wide frame gaps reducing the distance term. Every item carries
   a `method` label explaining these assumptions. Only throwable
   abilities with a ballistic arc are modelled (list in `landing.py`);
   map-based smokes, walls, drones, straight/moving projectiles, and
   teleports are NOT included. Records with `quality=gap_exceeded` and
   flights that do not reach the assumed ground within four seconds are
   omitted from new projections.
3. **Operator ownership from evidence, not assumption.** Primary sources:
   inventory snapshots at `game-started-round`/`game-ended-round` +
   `player-pickedUp-item` (id `operator`). Second tier: Operator damage
   in `player-damaged-player` events. Operator kills are the last
   fallback when no snapshot or damage exists (evidence-tier counts are
   recorded in `VALIDATION.md` and `meta.json.operator_evidence`:
   11,577 inventory / 2,544 damage-only / 1 kill-only rounds in the
   6 Dec 2026 run).
   `observed_ownership_by_round[round_number]`
   = share of games in which the player held the Operator on that round
   number on that map — it measures observed ownership, not purchases.
   `rounds_played` is the denominator for `rounds_with_operator` (rounds
   the player played for that team on that map). Setup positions are
   reservoir-sampled observations, deduplicated by (x, y, side) within the
   sampled set. A player who changed teams gets one profile per team, each
   with that team's own rounds; snapshots from another game are ignored
   and counted in `VALIDATION.md` as skipped cross-game snapshots.
4. **Anti-strat cards: ability frequency is measured against rounds in
   which the team played that agent** (not all rounds), and must beat the
   global baseline for the (agent, ability) pair by ≥ 0.15 — so routine
   abilities (Astra placing a star every round) do not become
   "tendencies". Abilities with baseline > 0.90 are excluded. Numerator
   and denominator are measured on the same population (round-start
   agent, attack/defense side): casts with an unknown round-start agent
   or unknown side are excluded from both and counted in
   `meta.json.excluded_from_ability_rates` (0 in the 6 Dec 2026 run), so
   no frequency can exceed 1.0. Cast sectors use a neutral grid
   reference (A1–E5), because the data carries no site names. Minimum
   n = 5 rounds; maximum 5 cards per team+map.
5. **Heatmap sampling.** All cast points are counted, but only a
   per-map reservoir sample is stored (cap 3000/map) to keep the total
   ≤ 8 MB. Total vs stored counts are recorded in
   `meta.json.heatmap_sampling`. The reservoir is uniform random (seed 42)
   — the per-team/ability distribution in the sample follows the original
   distribution. If the total would still exceed the budget, the sample
   is halved by deterministic random subsampling (seed 42: a random
   sample of half the points, re-sorted into canonical order), not by
   taking every second item.
6. **Agent `unknown`.** Agent comes from the `character` field in
   full-state snapshots; if a cast happens before the first full-state
   snapshot in a game (rare), the agent is recorded as `unknown`.
7. **Team/player names** come from events; when absent from events, they
   are filled in from `meta/*.csv`. Team names in events sometimes carry a
   `(2)` suffix (GRID's marker for the second team in a series) — names
   from the meta CSVs (without suffix) take precedence when available.
8. **Input integrity.** Every input file is validated before it is
   trusted: the stream must end exactly at a zstd frame boundary
   (`decompressobj.eof`), a final record must parse as complete JSON,
   malformed JSON names the file and line, NaN/Infinity are rejected,
   and non-object records are rejected. A missing events file fails
   the whole run up front (exit 2, nothing written); a corrupt file
   fails its series only (exit 1, partial outputs written, failures
   listed in `VALIDATION.md` and `meta.json.input_integrity`). 331 of
   857 series files omit the trailing newline on their last record;
   those records are complete JSON in complete frames, so they are
   accepted. Envelope sequence-number gaps are counted (2 in
   3,356,168 envelopes in the 6 Dec 2026 run), not fatal.
9. **Casts without positions are counted, not invented.** Every
   `player-used-ability` event increments `casts_seen`, whether or not
   it carries coordinates or map context; `meta.json.casts` reports
   seen / with position / without position / no map context (and
   without-position counts per ability). In the 6 Dec 2026 run all
   1,409,503 casts carry a position. Position-less casts still enter
   the tendency counters and the supplement join; only the heatmap
   point and the placement cell require coordinates.
