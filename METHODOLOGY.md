# SIGHTLINE — Methodology

How SIGHTLINE turns raw GRID VALORANT data into a tactical scouting console
for coaches. Every number in this document is verified against
`pipeline/VALIDATION.md` (run 6 Dec 2026) and `docs/TESTING.md`.

> **Read the caveats first.** Section 6 lists every known limitation of the
> data and the estimates SIGHTLINE makes — including the fact that round-time
> buckets are estimated for 21.1% of rounds, 31.7% of Operator rounds are
> evidenced by kills alone, and landing zones are ballistic estimates, never
> measured positions. Nothing in this document hides those limits.

## 1. The problem

A VALORANT coach preparing for an opponent needs three answers fast:

1. **Where does this team put its utility?** (smokes, mollies, flashes,
   traps — by map, side, and round phase)
2. **Who snipes, and from where?** (Operator habits: buy timing, setup
   positions, who else on the team picks it up)
3. **What should we do about it?** (a concrete anti-strat plan, readable in
   one minute, printable for the team room)

SIGHTLINE answers all three from real pro match data, in a static web app
with no backend: every insight carries its sample size (`n = ...`), and
every estimate is labeled ESTIMATE.

## 2. Data — GRID starter dataset, 857 series (the full starter set)

SIGHTLINE is built on the official Cloud9 GRID starter dataset for this
hackathon: VALORANT event data as JSON Lines files, compressed with zstd
(one `.zst` file per series), plus a per-series ability supplement
(position, aim direction, and velocity at cast time) and meta CSVs
(teams, players, games, rosters).

### Series selection

All **857 series** in `val/series.csv` are selected — every series whose
event name starts with `VCT`, `Game Changers`, or `VALORANT Masters`
(rules in `pipeline/aggregate.py`, full list in
`pipeline/selected_series.csv`, rationale in `pipeline/SELECTION.md`):

| Event | Series |
| --- | --- |
| VCT Americas (Kickoff + Stage 1 + Stage 2, 2025) | 106 |
| Game Changers LATAM (Kickoff, Main Event, Split 1 & 2 — 2025 & 2026) | 229 |
| Game Changers NA (Kickoff, Split 1, Split 2 — 2025 & 2026) | 189 |
| Game Changers BR (Kickoff, Season Finals, Split 1 & 2 — 2025 & 2026) | 130 |
| Game Changers EMEA (Split 2 & 3 2025, Stage 1, Split 2 2026) | 75 |
| Game Changers JPN (Split 1 & 2 — 2025 & 2026) | 28 |
| Game Changers SEA (Split 1 & 2, 2025) | 24 |
| Game Changers Championship 2025 | 18 |
| Game Changers Pacific 2025 | 14 |
| Game Changers KR (Split 1 & 2 — 2025 & 2026) | 14 |
| Game Changers Oceania 2025 | 6 |
| VALORANT Masters — Masters Toronto | 24 |
| **Total** | **857** |

Rationale: SIGHTLINE is a scouting console for Cloud9 VAL and Cloud9 GC
coaches, so the dataset covers every VCT Americas opponent plus every
Game Changers region worldwide — the full GC scouting database for C9 GC —
plus the international stage. The starter set contains only VCT Americas
among VCT leagues (no VCT EMEA / Pacific / CN series exist in this
dataset); that is a property of the starter data, not a pipeline omission.
One series (2855902, Game Changers Pacific 2025) has no ability-supplement
file upstream — its events are processed, but no landing zones are
projected for it (see caveat 6.5).

### Coverage (verified, `pipeline/VALIDATION.md`)

- **857** series, **2,168** games, **43,032** rounds
- **3,494,416** events processed, **1,409,503** ability casts seen
- **160** teams, **820** players, **13** maps
- Most-played maps: Haven (283,471 casts), Lotus (231,201), Pearl
  (154,706); rarest: Summit (1,981 casts — see caveat 6.4)

### Licensing and size

The raw GRID data is licensed hackathon-only and is **never committed** to
this repo (`.gitignore` excludes `*.zst` / `*.jsonl`). The full VALORANT
starter dataset is ~160 GB uncompressed (all 857 series, per the starter
README). The repo holds only the aggregates the pipeline produces: six JSON
files totalling **8,001,836 bytes (7.63 MB)** in `docs/data/`. Raw files were
downloaded individually over HTTPS from the starter repo and verified
against the GitHub tree API — the starter repo itself was never `git clone`d
(see `pipeline/README.md`).

## 3. Pipeline — streaming aggregation

`pipeline/aggregate.py` (Python 3.12, stdlib + `zstandard` only) turns the
raw `.zst` files into the six JSON aggregates. A full run over 857 series
takes ≈65 minutes. It never decompresses a whole file to disk: every series
is streamed through a zstd decoder, event by event.

### Pass 1 — events (per series)

The pipeline tracks the active game, map, and round, and records:

- player snapshots at `game-started-round` (agent from `character`,
  Operator inventory, positions),
- cast points at `player-used-ability`,
- Operator kills at `player-killed-player`,
- Operator pickups at `player-pickedUp-item` (id `operator`).

Per-round signals (casts, placement cells, Operator holder) are flushed when
the next round starts. All coordinates are normalized to **0–1000** from
`map.bounds` in the data itself (`(x - min.x) / (max.x - min.x) * 1000`,
clamped). Map names are Title Case (`corrode` → `Corrode`). Team/player IDs
are GRID string IDs (Cloud9 = `"79"`, Cloud9 GC = `"3429"`).

### Pass 2 — ability supplement (per series)

Supplement records are joined to `player-used-ability` events on
`grid_event_id` (only records with `in_grid=true`). For throwable abilities,
the supplement's position + aim + velocity feed a ballistic projection that
produces the landing-zone estimates (Section 5.5).

### Aggregation

- **Anti-strat / self-scout cards** from per-round counters (Section 5.3).
- **Operator profiles** from ownership evidence (Section 5.2), keyed per
  (team, player, map) — a player who changed teams gets one profile per
  team (171 players in this dataset appear on more than one team).
- **Heatmaps / landing zones** via per-map reservoir sampling (cap
  3,000/map for heatmaps, 250/map for landing zones, seed 42), plus
  systematic downsampling if the total would exceed the 8 MB budget.
  The heatmap reservoir was halved once (37,982 → 18,991 points) to fit.
  Stored totals: 18,991 of 1,409,503 cast points; 3,250 of 357,410 projected
  landing zones. The reservoir is uniform random, so the per-team/ability
  distribution in the sample follows the original distribution; total vs.
  stored counts are recorded in `meta.json.heatmap_sampling`.

### Validation (from `pipeline/VALIDATION.md`, run 6 Dec 2026)

- Supplement join: **1,402,915 of 1,402,915 in-grid records joined
  (100.0%)**, 0 unmatched.
- Coordinates: 960 heatmap points fell outside map bounds pre-clamp (all
  clamped into 0–1000; output has 0 out-of-range points by construction).
  No map-bounds mismatches across series.
- Round-time buckets: distribution `0-20s`: 650,930 · `20-40s`: 192,648 ·
  `40-60s`: 195,927 · `60s+`: 369,998 · unknown: 0.
- Operator evidence: 9,523 rounds from inventory snapshots, 4,410 rounds
  from kill fallback, 8,700 total Operator kills. Cross-game snapshots
  skipped: 2,168 (one per game — the game-start snapshot arrives before
  the first round, so Operator-holder evidence from another game's
  snapshot is ignored rather than attributed to the previous round).
- Output budget: 7.63 MB total, under the 8 MB cap.

## 4. Frontend — static, no backend

`docs/` is a static HTML/CSS/vanilla-JS app (no build step, no framework,
no CDN dependencies), served from GitHub Pages. It loads only the six small
aggregate JSON files, with automatic per-file fallback to mock data
(`docs/data/mock/*.json`) if a real file is missing — the header badge shows
`DATA: LIVE — GRID aggregates` when real data is loaded. Maps are original
schematic SVG drawings (zone-based), not Riot assets. All user-facing text
is English.

## 5. How each feature works

### 5.1 Utility heatmaps — 20×20 client-side binning

The heatmap panel shows ability cast points for the selected team + map,
filtered by player, agent, ability, side (attack/defense), and round-time
bucket. Binning happens **in the browser**: points are grouped into a 20×20
grid over the 0–1000 coordinate space (cell size 50), and each non-empty
cell is rendered either as a radial-gradient blob whose radius and opacity
scale with the cell's count relative to the densest cell (gradient mode),
or as a shaded cell with its exact count printed inside (hard-numbers
mode). Individual cast dots are drawn on top. An evidence line under the
map states exactly how many points are shown and how many exist for the
team+map before the active filters, and a top-5 ability breakdown lists the
most-cast agent–ability pairs with `n` and share. The map behind the
heatmap is an original schematic (per-map zones; a generic 2-site fallback
for maps without a bespoke drawing).

### 5.2 Operator profiler — sniper fingerprint

For each player on the selected team, the profiler shows, per map:

- **KPIs**: rounds with Operator (with the denominator — rounds played on
  that map for that team), Operator kills, kills per Operator round,
  unique observed setup positions.
- **Setup map**: every distinct observed position from which the player
  held the Operator, split by attack/defense side. Near-identical
  positions are spread deterministically (golden-angle spiral) so each
  marker stays visible; a dashed leader line + small dot mark the true
  position of any displaced marker.
- **Observed Operator ownership by round number**: a bar chart (rounds
  1–24) where each bar is the share of games in which the player held the
  Operator on that round number on that map. The metric is observed
  ownership from inventory snapshots, pickups, and kill fallback — not a
  record of purchases.
- **Handoffs**: the same round/kill counts for every teammate who also held
  the Operator, so a coach sees whether the sniper role is one player's job
  or shared across the team.

Ownership evidence comes from inventory snapshots at round start/end plus
pickups; kills are a documented fallback (caveat 6.2). Profiles are keyed
per (team, player, map): switching teams never shows another team's
profile, and a player with no Operator data on the selected map gets an
explicit empty state, not a zero-filled profile. Three teams have no
Operator profile at all in this dataset (ECHO Aura, Revitalize GC,
ROSO GC).

### 5.3 Anti-strat cards — rule-based, not LLM

Each card names one opponent tendency on one map, with its sample size
(`n` of an explicit denominator of rounds), its frequency, and a concrete
response. Every card carries `numerator` and `denominator` fields, so `n`
is never presented as the sample size on its own. Cards are generated
from per-round counters by **rule templates, not an LLM**:

- Ability frequency is measured against rounds in which the team actually
  played that agent (not all rounds), and must beat the global baseline for
  that (agent, ability) pair by **≥ 0.15**, so routine abilities (Astra
  placing a star every round) never become "tendencies". Abilities with a
  baseline above 0.90 are excluded entirely.
- Cast sectors use a neutral grid reference (A1–E5) because the data
  carries no site names. The sector marks where the caster stood when
  casting, not where the utility lands — cards say "casts concentrated in
  sector", never "placements".
- Minimum sample: **n = 5 rounds**; maximum **5 cards per team+map**.
- Total: 3,801 anti-strat cards across all team+map combinations (of which
  946 are cast-sector cards).

### 5.4 C9 self-scout mode

The same analysis, applied to Cloud9 itself. Toggling self-scout switches
the card panel to Cloud9 (`79`) + Cloud9 GC (`3429`) only, retitles it
"Self-Scout — C9's Most Readable Tendencies", and replaces each RESPONSE
with a VARIATION TIP — the patterns opponents can most easily read, and
how to vary them. 65 self-scout cards in total.

### 5.5 Landing zones — ballistic estimates

For throwable abilities with a ballistic arc, the pipeline projects an
estimated landing point from the supplement's cast position, aim direction,
and player velocity, using a nominal projectile speed per ability class,
gravity 800 u/s², and flat ground 150 units below the throw point. The
frontend draws a dashed line from cast point to estimated landing, a zone
circle, and an `ESTIMATE <confidence>` label (top 4 by confidence, with
collision avoidance so labels never stack). Every zone carries a tooltip
with the ability and its confidence, and the panel states plainly that
these are estimates, not measured positions. Map-based smokes, walls,
drones, straight/moving projectiles, and teleports are NOT modelled (full
list in `pipeline/landing.py`). See caveat 6.3.

### 5.6 Scout card — one-page export

The scout card distills the current opponent+map into the top 3 insights
(the first 3 anti-strat cards, filled from Operator profiles if fewer than
3 cards exist), each with its evidence (`n`, frequency). A Print / Save PDF
button exports it via the browser's print flow. Landing zones are
deliberately excluded from the card — estimates do not belong on a
one-page handout without their confidence context.

## 6. Honest caveats and limitations

These are not footnotes — they are part of the methodology, and the app
surfaces the same warnings in its UI.

### 6.1 Round-time buckets are estimated (21.1% of rounds)

GRID provides no reliable per-event round time (`gameClock` jumps and is
sometimes negative), so buckets (`0-20s` / `20-40s` / `40-60s` / `60s+`)
are computed from envelope `occurredAt` relative to the round-proper start
— the end of freezetime when that event looks sane (20–45 seconds after the
round started), otherwise round start + 30 seconds. **9,069 freezetime-end
events (21.1% of 43,032 rounds) were rejected as outside the 20–45 s
window and fell back to the +30 s estimate.** `occurredAt` is also sometimes
delayed (observed: a round-1 freezetime-end in series 2841238 delayed 131
seconds), so a small fraction of points may land in the wrong bucket.
Casts during the buy phase count as `0-20s`.

### 6.2 Operator ownership: 31.7% of rounds rest on kill evidence alone

Primary evidence is inventory snapshots at round start/end plus pickups.
When no snapshot exists, an Operator kill is used as fallback evidence
that the player held the weapon that round. **4,410 of 13,933 Operator
rounds (31.7%) are evidenced by a kill only.** Those rounds are real —
a kill with the Operator proves possession — but the fallback cannot see
rounds where a player held the Operator and got no kill, so Operator
presence is, if anything, *under*counted in the fallback cases.

### 6.3 Landing zones are ballistic ESTIMATES (confidence ≤ 0.75)

GRID does not publish per-ability projectile speeds, so the projection uses
nominal speeds per ability class plus the assumptions in Section 5.5.
Confidence is therefore **capped at 0.75** (highest confidence observed in
the data: exactly 0.75), every item carries a `method` label explaining the
assumptions, and the UI always renders the word ESTIMATE next to the
confidence. 5,415 projected points fell outside map bounds pre-clamp (5,390
estimated landings clamped). Treat landing zones as "where this throw
probably goes", never as measured positions.

### 6.4 Map "Summit" is rare — empty states are correct

Summit appears in only 1,981 casts (vs. 283,471 on Haven), and only 991
points are stored for it. Some teams have no cast points there at all —
**Sentinels, the app's default team, have 0 cast points on Summit**. The
empty state the app shows for Sentinels/Summit is correct behaviour, not a
bug: the data genuinely has nothing there.

### 6.5 Sampling and other limits

- Only a per-map reservoir sample of cast points is stored (18,991 of
  1,409,503) to keep the app fast and under the 8 MB budget. Counts shown in
  the UI are counts *within the stored sample*, and the evidence line says
  so.
- **One series has no ability supplement upstream.** Series 2855902 (Game
  Changers Pacific 2025) has no supplement file in the starter repo and an
  empty `ability_supplement` field in `series.csv`; its events are
  processed normally, but no landing zones are projected for it.
- **Agent `unknown`**: the agent comes from the `character` field in
  full-state snapshots; if a cast happens before the first full-state
  snapshot in a game (rare), the agent is recorded as `unknown`.
- **Team/player names** come from events, filled from `meta/*.csv` when
  absent. Team names in events sometimes carry a `(2)` suffix (GRID's
  marker for the second team in a series); names from the meta CSVs
  (without suffix) take precedence when available.
- Anti-strat responses are rule templates, not a language model — they
  cover common patterns well and novel ones not at all.
- The Print / Save PDF flow is wired to `window.print()` and has not been
  exercised end-to-end in a real browser print dialog.

## 7. Testing

- **jsdom end-to-end smoke test: 30/30 assertions passed** (6 Dec 2026):
  app loads with 0 JS errors, real coverage header (857 / 2,168 / 43,032),
  LIVE badge, team/map filters (160 teams, 13 maps), heatmap render with
  evidence line (20 blobs, n = 22 cast points for Sentinels/Ascent),
  Operator profiler KPIs + observed-ownership bars, 5 anti-strat cards
  for Sentinels/Ascent, self-scout toggle (9 cards for C9/Ascent),
  map switching incl. the Summit empty state, numbers mode, 0 JS errors
  after all interactions. Full list in `docs/TESTING.md`. The smoke test
  derives its expected coverage numbers from `meta.json`, so it stays
  valid when the aggregates are regenerated.
- **Pipeline tests: 12/12 passed** (6 Dec 2026, incl. 7 new tests for the
  team-scoped Operator profiles, cross-game snapshot validation, card
  numerator/denominator, and the 857-series selection) plus **frontend
  tests: 8/8 passed** (incl. team-switch stale-profile, landing-zone
  overlay, and new/old schema wording tests).
- **Playwright visual verification: 14/14 checks passed** (6 Dec 2026):
  hero wordmark + live stats (857 / 2,168 / 43,032 / 3,494,416), LIVE
  badge, zero horizontal overflow at desktop 1280px and mobile 390px,
  ESTIMATE labels visible, no non-English UI text, 13 maps in filter,
  all 13 maps render (label + zones), Bind teleporter link, Summit's
  7 zones, mobile hero stats wrap, zero console errors, zero page errors.
- `node --check` on all JS files, `python3 -m json.tool` on all 12 JSON
  files (6 real + 6 mock), HTTP 200 smoke test on every asset.

## 8. Reproducing the aggregates

```bash
# Raw data lives OUTSIDE the repo (hackathon-only license).
export STL_DATA_DIR=~/workspace/cloud9/data/raw
python pipeline/aggregate.py
# Output: docs/data/{meta,heatmaps,operators,anti-strat,self-scout,landing-zones}.json
#         + pipeline/VALIDATION.md (regenerated validation numbers)
```

Download instructions for the raw files (individual HTTPS, verified
against the GitHub tree API — never `git clone`) are in
`pipeline/README.md`.
