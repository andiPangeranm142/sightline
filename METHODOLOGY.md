# SIGHTLINE: Methodology

How SIGHTLINE turns raw GRID VALORANT data into a tactical scouting console
for coaches. Every number in this document is verified against
`pipeline/VALIDATION.md` (run 6 Dec 2026) and `docs/TESTING.md`.

> **Read the caveats first.** Section 6 lists every known limitation of the
> data and the estimates SIGHTLINE makes, including the fact that round-time
> buckets fall back to an `occurredAt` estimate for 4.65% of casts, 1 of
> 14,122 Operator rounds rests on kill evidence alone, and landing zones
> are ballistic estimates, never measured positions. Nothing in this
> document hides those limits.

## 1. The problem

A VALORANT coach preparing for an opponent needs three answers fast:

1. **Where does this team put its utility?** (smokes, mollies, flashes,
   traps, by map, side, and round phase)
2. **Who snipes, and from where?** (Operator habits: buy timing, setup
   positions, who else on the team picks it up)
3. **What should we do about it?** (a concrete anti-strat plan, readable in
   one minute, printable for the team room)

SIGHTLINE answers all three from real pro match data, in a static web app
with no backend: every insight carries its sample size (`n = ...`), and
every estimate is labeled ESTIMATE.

## 2. Data: GRID starter dataset, 857 series (the full starter set)

SIGHTLINE is built on the official Cloud9 GRID starter dataset for this
hackathon: VALORANT event data as JSON Lines files, compressed with zstd
(one `.zst` file per series), plus a per-series ability supplement
(position, aim direction, and velocity at cast time) and meta CSVs
(teams, players, games, rosters).

### Series selection

All **857 series** in `val/series.csv` are selected: every series whose
event name starts with `VCT`, `Game Changers`, or `VALORANT Masters`
(rules in `pipeline/aggregate.py`, full list in
`pipeline/selected_series.csv`, rationale in `pipeline/SELECTION.md`):

| Event | Series |
| --- | --- |
| VCT Americas (Kickoff + Stage 1 + Stage 2, 2025) | 106 |
| Game Changers LATAM (Kickoff, Main Event, Split 1 & 2, 2025-2026) | 229 |
| Game Changers NA (Kickoff, Split 1, Split 2, 2025-2026) | 189 |
| Game Changers BR (Kickoff, Season Finals, Split 1 & 2, 2025-2026) | 130 |
| Game Changers EMEA (Split 2 & 3 2025, Stage 1, Split 2 2026) | 75 |
| Game Changers JPN (Split 1 & 2, 2025-2026) | 28 |
| Game Changers SEA (Split 1 & 2, 2025) | 24 |
| Game Changers Championship 2025 | 18 |
| Game Changers Pacific 2025 | 14 |
| Game Changers KR (Split 1 & 2, 2025-2026) | 14 |
| Game Changers Oceania 2025 | 6 |
| VALORANT Masters, Masters Toronto | 24 |
| **Total** | **857** |

Rationale: SIGHTLINE is a scouting console for Cloud9 VAL and Cloud9 GC
coaches, so the dataset covers every VCT Americas opponent plus every
Game Changers region worldwide, the full GC scouting database for C9 GC,
plus the international stage. The starter set contains only VCT Americas
among VCT leagues (no VCT EMEA / Pacific / CN series exist in this
dataset); that is a property of the starter data, not a pipeline omission.
One series (2855902, Game Changers Pacific 2025) has no ability-supplement
file upstream; its events are processed, but no landing zones are
projected for it (see caveat 6.5).

### Coverage (verified, `pipeline/VALIDATION.md`)

- **857** series, **2,168** games, **43,032** rounds
- **3,494,416** events processed, **1,409,503** ability casts seen
  (1,409,503 with a position, 0 without a position, 0 with no map context)
- **160** teams, **820** players, **13** maps
- Most-played maps: Haven (283,471 casts), Lotus (231,201), Pearl
  (154,706); rarest: Summit (1,981 casts, see caveat 6.4)

### Licensing and size

The raw GRID data is licensed hackathon-only and is **never committed** to
this repo (`.gitignore` excludes `*.zst` / `*.jsonl`). The full VALORANT
starter dataset is ~160 GB uncompressed (all 857 series, per the starter
README). The repo holds only the aggregates the pipeline produces: six JSON
files totalling **8,019,764 bytes (7.65 MB)** in `docs/data/`, 19,764 bytes
over the 8,000,000-byte soft threshold, still under the 8,388,608-byte
(8 MiB) hard budget enforced by the pipeline. Raw files were downloaded
individually over HTTPS from the starter repo and verified against the
GitHub tree API. The starter repo itself was never `git clone`d
(see `pipeline/README.md`).

## 3. Pipeline: streaming aggregation

`pipeline/aggregate.py` (Python 3.12, stdlib + `zstandard` only) turns the
raw `.zst` files into the six JSON aggregates. A full run over 857 series
takes about 69 minutes. It never decompresses a whole file to disk: every series
is streamed through a zstd decoder, event by event.

### Pass 1: events (per series)

The pipeline tracks the active game, map, and round, and records:

- player snapshots at `game-started-round` (agent from `character`,
  Operator inventory, positions),
- cast points at `player-used-ability`,
- Operator kills at `player-killed-player`,
- Operator pickups at `player-pickedUp-item` (id `operator`).

Per-round signals (casts, placement cells, Operator holder) are flushed when
the next round starts. All coordinates are normalized to **0-1000** from
`map.bounds` in the data itself (`(x - min.x) / (max.x - min.x) * 1000`,
clamped). Map names are Title Case (`corrode` → `Corrode`). Team/player IDs
are GRID string IDs (Cloud9 = `"79"`, Cloud9 GC = `"3429"`).

### Pass 2: ability supplement (per series)

Supplement records are joined to `player-used-ability` events on
`grid_event_id` (only records with `in_grid=true`). For throwable abilities,
the supplement's position + aim + velocity feed a ballistic projection that
produces the landing-zone estimates (Section 5.5).

### Aggregation

- **Anti-strat / self-scout cards** from per-round counters (Section 5.3).
- **Operator profiles** from ownership evidence (Section 5.2), keyed per
  (team, player, map): a player who changed teams gets one profile per
  team.
- **Heatmaps / landing zones** via per-map reservoir sampling (cap
  3,000/map for heatmaps, 250/map for landing zones, seed 42), plus
  deterministic random subsampling (seed 42) if the total would exceed
  the 8 MB budget: a random sample of half the points, re-sorted into
  canonical order, instead of the old every-second-item stride. The
  heatmap sample was halved once (37,981 → 18,990 points) to fit.
  Stored totals: 18,990 of 1,409,503 cast points; 3,250 of 357,410 projected
  landing zones. The reservoir is uniform random, so the per-team/ability
  distribution in the sample follows the original distribution; total vs.
  stored counts are recorded in `meta.json.heatmap_sampling`.

### Validation (from `pipeline/VALIDATION.md`, run 6 Dec 2026)

- Supplement join: **1,402,915 of 1,402,915 in-grid records joined
  (100.0%)**, 0 unmatched.
- Coordinates: 960 heatmap points fell outside map bounds pre-clamp (all
  clamped into 0-1000; output has 0 out-of-range points by construction).
  No map-bounds mismatches across series. 0 points skipped for invalid
  coordinates/bounds; 0 supplement records skipped for invalid numerics;
  514 supplement records skipped for quality=`gap_exceeded`.
- Input integrity: 0 series failed (all 857 processed); 2 envelope
  sequence-number gaps in 3,356,168 envelopes checked (0.00006%,
  counted, not fatal); series 2855902 has no supplement file upstream.
- Round-time buckets: distribution `0-20s`: 737,423 · `20-40s`: 241,493 ·
  `40-60s`: 225,330 · `60s+`: 205,257 · unknown: 0. Buckets are timed
  from the live seriesState game clock for 1,343,935 casts (95.35%) and
  from the `occurredAt` fallback for 65,568 (4.65%).
- Operator evidence: 11,577 rounds from inventory snapshots, 2,544 rounds
  from Operator-damage evidence only, 1 round from kill fallback,
  8,700 total Operator kills. Cross-game snapshots skipped: 2,168 (one
  per game: the game-start snapshot arrives before the first round, so
  Operator-holder evidence from another game's snapshot is ignored rather
  than attributed to the previous round).
- Ability rates: numerator and denominator are measured on the same
  population (round-start agent, attack/defense side); 0 casts excluded
  for unknown agent or unknown side, and no card frequency exceeds 1.0.
- Casts without positions: 0 casts lack coordinates and 0 lack map
  context in this dataset; the non-spatial counters exist and are
  reported in `meta.json`, but the phenomenon does not occur here.
- Output budget: 7.65 MB total (8,019,764 bytes), under the 8,388,608-byte
  hard budget and 19,764 bytes over the 8,000,000-byte soft threshold.

## 4. Frontend: static, no backend

`docs/` is a static HTML/CSS/vanilla-JS app (no build step, no framework,
no CDN dependencies), served from GitHub Pages. It loads only the six small
aggregate JSON files, with automatic per-file fallback to mock data
(`docs/data/mock/*.json`) if a real file is missing. The header badge shows
`DATA: GRID AGGREGATES - generated 6 Dec 2026, not a live feed` when real data is loaded (the date comes from `meta.json` `generated_at`). Maps are original
schematic SVG drawings (zone-based), not Riot assets. All user-facing text
is English.

### Accessibility

The demo is accessible without relying on the graphics alone. The heatmap
and landing-zone map are accompanied by a text alternative ("Map data as
text") that lists the top heat areas (map-grid centre, cast-point count,
share) and the top landing zones (ability, ESTIMATE confidence as text, and
cast-point to estimated-landing coordinates), rebuilt whenever the filters
change so the text always matches the map. A polite live region announces
loading and loaded status, while load errors are announced assertively, and
Operator setup markers differ by shape as well as colour: defense setups
are circles and attack setups are diamonds, with the same distinction in
the legend. The Print / Save PDF scout-card flow was verified end to end
in a real browser: the printed output is a single A4 page containing all
three insights with their sample sizes (n = X of Y) and the footer source
line, with nothing clipped or blank, whether or not the browser prints
backgrounds.

## 5. How each feature works

### 5.1 Utility heatmaps: 20×20 client-side binning

The heatmap panel shows ability cast points for the selected team + map,
filtered by player, agent, ability, side (attack/defense), and round-time
bucket. Binning happens **in the browser**: points are grouped into a 20×20
grid over the 0-1000 coordinate space (cell size 50), and each non-empty
cell is rendered either as a radial-gradient blob whose radius and opacity
scale with the cell's count relative to the densest cell (gradient mode),
or as a shaded cell with its exact count printed inside (hard-numbers
mode). Individual cast dots are drawn on top. An evidence line under the
map states exactly how many points are shown and how many exist for the
team+map before the active filters, and a top-5 ability breakdown lists the
most-cast agent-ability pairs with `n` and share. The map behind the
heatmap is an original schematic (per-map zones; a generic 2-site fallback
for maps without a bespoke drawing).

### 5.2 Operator profiler: sniper fingerprint

For each player on the selected team, the profiler shows, per map:

- **KPIs**: rounds with Operator (with the denominator, rounds played on
  that map for that team), Operator kills, kills per Operator round,
  unique observed setup positions.
- **Setup map**: every distinct observed position from which the player
  held the Operator, split by attack/defense side. Near-identical
  positions are spread deterministically (golden-angle spiral) so each
  marker stays visible; a dashed leader line + small dot mark the true
  position of any displaced marker.
- **Observed Operator ownership by round number**: a bar chart (rounds
  1-24) where each bar is the share of games in which the player held the
  Operator on that round number on that map. The metric is observed
  ownership from inventory snapshots, pickups, and kill fallback, not a
  record of purchases.
- **Handoffs**: the same round/kill counts for every teammate who also held
  the Operator, so a coach sees whether the sniper role is one player's job
  or shared across the team.

Ownership evidence comes from inventory snapshots at round start/end plus
pickups; kills are a documented fallback (caveat 6.2). Profiles are keyed
per (team, player, map): switching teams never shows another team's
profile, and a player with no Operator data on the selected map gets an
explicit empty state, not a zero-filled profile. Two teams have no
Operator profile at all in this dataset (Revitalize GC and ROSO GC).

### 5.3 Anti-strat cards: rule-based, not LLM

Each card names one opponent tendency on one map, with its sample size
(`n` of an explicit denominator of rounds), its frequency, and a concrete
response. Every card carries `numerator` and `denominator` fields, so `n`
is never presented as the sample size on its own. Cards are generated
from per-round counters by **rule templates, not an LLM**:

- Ability frequency is measured against rounds in which the team actually
  played that agent (not all rounds), and must beat the global baseline for
  that (agent, ability) pair by **≥ 0.15**, so routine abilities (Astra
  placing a star every round) never become "tendencies". Abilities with a
  baseline above 0.90 are excluded entirely. Numerator and denominator are
  measured on the same population (round-start agent, attack/defense
  side): casts whose agent or side is unknown at round start are excluded
  from both, so a frequency can never exceed 1.0. In this dataset 0 casts
  were excluded and no card exceeds 1.0.
- Cast sectors use a neutral grid reference (A1-E5) because the data
  carries no site names. The sector marks where the caster stood when
  casting, not where the utility lands. Cards say "casts concentrated in
  sector", never "placements".
- Minimum sample: **n = 5 rounds**; maximum **5 cards per team+map**.
- Total: 3,804 anti-strat cards across all team+map combinations (of which
  946 are cast-sector cards).

### 5.4 C9 self-scout mode

The same analysis, applied to Cloud9 itself. Toggling self-scout switches
the card panel to Cloud9 (`79`) + Cloud9 GC (`3429`) only, retitles it
"Self-Scout: C9's Most Readable Tendencies", and replaces each RESPONSE
with a VARIATION TIP: the patterns opponents can most easily read, and
how to vary them. 65 self-scout cards in total.

### 5.5 Landing zones: ballistic estimates

For throwable abilities with a ballistic arc, the pipeline projects an
estimated landing point from the supplement's cast position, aim direction,
and player velocity, using a nominal projectile speed per ability class,
gravity 800 u/s², and flat ground 150 units below the throw point. The
frontend draws a dashed line from cast point to estimated landing, a zone
circle, and an `ESTIMATE <confidence>` label (top 4 by confidence, with
collision avoidance so labels never stack). Every zone carries a tooltip
with the ability and its confidence, and the panel states plainly that
these are estimates, not measured positions. Confidence is an
**uncalibrated** score (capped at 0.75) from the distance to the nearest
bracketing frame, the gap between the frames, and the record quality (see
caveat 6.3). Map-based smokes, walls, drones, straight/moving projectiles,
and teleports are NOT modelled (full list in `pipeline/landing.py`).

### 5.6 Coach Decision Room: matchup and ordered counter calls

The decision room puts Cloud9 and the selected opponent on the same map
and side. It reuses the shipped aggregates only, so the aggregate total
stays 8,019,764 bytes, under the 8,388,608-byte hard budget:

- Two cast-point heatmaps, one per team, filtered by map, side, and
  round-time bucket. The points are the stored reservoir sample, and each
  side states its shown sample size. On the default view (Sentinels,
  Ascent, both sides) that is n = 16 sampled points for Cloud9 and
  n = 28 for Sentinels, so the maps show where sampled casts fell, not a
  complete cast census.
- The largest sector differences on the neutral 5 by 5 grid (A1 to E5).
  Each share uses that team's own shown sample as its denominator, and
  the table prints both numerators and denominators, because a share
  difference on n = 16 is weaker evidence than the same difference on a
  larger sample.
- The Operator holder on each side: the player with the most rounds
  holding the Operator on that map, with rounds played, Operator kills,
  and observed setup positions.
- Three counter calls in order, ranked by the Wilson 95% lower bound of
  each tendency frequency. A card whose denominator is under 15 rounds
  is demoted below every card that clears that floor and labelled thin,
  so a perfect frequency on five rounds cannot outrank a slightly lower
  frequency backed by many more rounds. Card families measure against
  different round populations (agent rounds, all team rounds, side
  rounds), so when a cast-sector card exists the third call is the
  strongest sector card: the coach always gets one spatial call, and
  selecting it highlights that sector on the opponent heatmap. The sector
  marks where the caster stood, not where the utility lands.
- Every call carries an evidence drawer: the exact team and map filter,
  numerator, denominator, frequency, Wilson 95% interval, the ranking
  rule, and the estimate boundary. Landing zones stay labelled ESTIMATE
  in the heatmap panel and are not part of a counter call. A call is a
  frequency pattern from past rounds, not proof that the counter changes
  the next round, and no coach or analyst has validated the calls yet.

### 5.7 Evidence readiness gate and practice order

The readiness panel answers a question the counter calls alone cannot:
is the evidence behind this matchup on this map thick enough to brief
from, and what should the next practice session work on first? It is
computed in the browser from the same shipped aggregates, with no new
data file.

- **Gate.** Three sample-adequacy checks, each printed with its counts
  and its pass mark. A card is backed when its denominator is at least
  15 rounds, the same floor the counter-call ranking uses. Pass marks:
  3 backed opponent cards (enough for three calls), 2 backed Cloud9
  self-scout cards (enough to name readable patterns), and 15 stored
  cast points on each side for the map (enough for the sector
  comparison to mean anything). The verdict is Ready to brief when all
  three pass, Brief with caution when any check is thin, and Not
  enough evidence when no opponent card is backed. On the default view
  (Sentinels, Ascent) the gate reads Ready to brief: 5 of 5 opponent
  cards backed, 4 of 4 Cloud9 self-scout cards backed, and stored
  points n = 16 for Cloud9 and n = 28 for Sentinels. The same matchup
  on Pearl reads Not enough evidence (0 of 0 opponent cards), and on
  Split it reads Brief with caution because Cloud9 has n = 1 stored
  cast point there. The gate judges sample adequacy only. It is not a
  map strength rating, a veto recommendation, or a win probability,
  and the panel says so.
- **Practice order.** The three opponent counter calls and the three
  most readable Cloud9 patterns on the map, ranked by the same Wilson
  lower-bound rule, interleaved into one session: prepare for the
  opponent pattern, then fix the Cloud9 pattern. Fix drills are rule
  templates by card family: cast from a second sector or delay the
  cast, rotate the Operator holder or first angle, or hold and delay
  the named ability. Every item carries a countable check for the next
  scrim block, compared against the shipped numerator and denominator.
  The check sets no target and predicts no result; it turns each
  tendency into something a coach can count after practice.
- **Map evidence matrix.** Backed cards out of total cards and stored
  cast points for all 13 maps in the matchup, each row with its gate
  verdict, and selecting a row loads that map everywhere. A weak row
  means thin evidence, not a weak map. Cloud9 rows use the Cloud9
  roster only, not Cloud9 GC, because the decision room briefs the
  Cloud9 roster; the self-scout card panel still covers both.
- **Scout card.** The printed card now carries the gate verdict with
  its counts and the top-ranked Cloud9 self-scout pattern with its numerator
  and denominator, so the handout states its own evidence limits.

The pass marks are stated briefing heuristics, not fitted values or
measured precision. Counts cover the whole map, all sides and
round-time buckets; the filtered heatmap comparison above can be
thinner, and its shown sample sizes state that separately. Sector
cards are judged backed on their team-rounds denominator; the
conditional share among rounds with the cast is not shipped, so the
app does not display it, and the headline percentage that used to
mix the two denominators is gone. No coach or analyst has
validated the gate, the drills, or the checks yet, and a pattern with
a high frequency is still a past frequency, not proof that varying it
changes the next round.


### 5.8 Scout card: one-page export

The scout card distills the current opponent+map into the three ordered
counter calls from the decision room (filled from Operator profiles if
fewer than 3 cards exist), each with its evidence (numerator, denominator,
frequency, and Wilson 95% interval), plus the evidence gate verdict and
the top-ranked Cloud9 self-scout pattern from Section 5.7. A Print / Save PDF
button exports it via the browser's print flow. Landing zones are
deliberately excluded from the card: estimates do not belong on a
one-page handout without their confidence context.

## 6. Honest caveats and limitations

These are not footnotes. They are part of the methodology, and the app
surfaces the same warnings in its UI.

### 6.1 Round-time buckets are timed from the live game clock (4.65% fallback)

GRID provides no reliable per-event round time (`gameClock` jumps and is
sometimes negative), so buckets (`0-20s` / `20-40s` / `40-60s` / `60s+`)
are timed from the **live seriesState game clock** on each cast event when
usable: the clock is a countdown from 100 in the round, 30 in the buy
phase, and 45 after the spike is planted, so elapsed time is derived from
the countdown and the phase (tracked from `game-set-gameClock` events).
**1,343,935 of 1,409,503 casts (95.35%) are timed from the clock; 65,568
(4.65%) fall back to envelope `occurredAt` relative to the round-proper
start** (the end of freezetime when that event looks sane (20-45 seconds
after the round started), otherwise round start + 30 seconds. The fallback
triggers when the clock reads 0 (stale, 50,635 casts) or the phase is
unknown (14,933 casts); the clock was never missing or invalid in this
dataset. Before this change, buckets were estimated from `occurredAt` for
every cast, and 9,069 freezetime-end events (21.1% of 43,032 rounds) were
rejected as outside the 20-45 s window: the clock method corrects the
systematic error that caused: the old distribution put 369,998 casts in
`60s+` (many of them actually cast in the first 20 seconds of rounds whose
freezetime-end arrived minutes late), the new distribution puts 205,257
there and 737,423 in `0-20s`. `occurredAt` is also sometimes delayed
(observed: a round-1 freezetime-end in series 2841238 delayed 131
seconds), so a small fraction of fallback-bucket points may land in the
wrong bucket. Casts during the buy phase count as `0-20s`.

### 6.2 Operator ownership: 1 round in 14,122 rests on kill evidence alone

Primary evidence is inventory snapshots at round start/end plus pickups.
A second tier comes from `player-damaged-player` events: Operator damage
dealt in a round proves the player held the weapon that round, even with
no kill. Only when neither snapshot nor damage exists is an Operator kill
used as fallback evidence. **11,577 of 14,122 Operator rounds (82.0%) are
evidenced by an inventory snapshot, 2,544 (18.0%) by Operator damage only,
and 1 round (0.007%) by a kill only**, down from 4,410 of 13,933 rounds
(31.7%) on kill evidence alone before the damage tier, and 189 Operator
rounds are newly visible that the old method missed entirely. The fallback
cannot see rounds where a player held the Operator and got no kill and
dealt no damage, so Operator presence is, if anything, *under*counted in
the fallback cases.

### 6.3 Landing zones are ballistic ESTIMATES (confidence ≤ 0.75)

GRID does not publish per-ability projectile speeds, so the projection uses
nominal speeds per ability class plus the assumptions in Section 5.5.
Confidence is therefore **uncalibrated** and **capped at 0.75**: it starts
at 0.35 and adds up to 0.25 from how close the cast is to the nearest
bracketing supplement frame (equidistant from either frame scores the
same; the old position-based weight did not), up to 0.10 for a clean
record, and 0.05 when a frame after the cast exists; wide frame gaps
reduce the distance term. In this dataset the mean confidence is 0.624
(median 0.63, 90th percentile 0.73) and 127 of 3,250 stored zones sit at
the 0.75 cap. Every item carries a `method` label explaining the
assumptions, and the UI always renders the word ESTIMATE next to the
confidence. 5,415 projected points fell outside map bounds pre-clamp (5,390
estimated landings clamped). Treat landing zones as "where this throw
probably goes", never as measured positions.

### 6.4 Map "Summit" is rare: empty states are correct

Summit appears in only 1,981 casts (vs. 283,471 on Haven), and only 974
points are stored for it. Some teams have no cast points there at all.
**Sentinels, the app's default team, have 0 cast points on Summit**. The
empty state the app shows for Sentinels/Summit is correct behaviour, not a
bug: the data genuinely has nothing there.

### 6.5 Sampling and other limits

- Only a per-map reservoir sample of cast points is stored (18,990 of
  1,409,503) to keep the app fast and under the 8 MB budget. Counts shown in
  the UI are counts *within the stored sample*, and the evidence line says
  so. When the total would exceed the budget, the sample is halved by
  deterministic random subsampling (seed 42), not by taking every second
  item: 8,390 of the 18,990 stored points are also in the previous
  release's sample, the rest differ by design.
- **Input integrity**: every input file is validated before it is trusted:
  truncated zstd frames, truncated final records, malformed JSON, NaN /
  Infinity, and non-object records all fail the series explicitly (the run
  exits non-zero and names the file). 331 of 857 series files omit the
  trailing newline on their last record; those records are complete JSON
  in complete frames, so they are accepted, not rejected. 2 envelope
  sequence-number gaps were found in 3,356,168 envelopes (0.00006%).
  A run that fails any series keeps its checkpoint so it can be resumed
  after the inputs are fixed.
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
- Anti-strat responses are rule templates, not a language model. They
  cover common patterns well and novel ones not at all.
- The Print / Save PDF flow was verified end to end in a real browser
  (6 Dec 2026): the printed output is a single A4 page with all three
  insights, their sample sizes, and the footer source line.

## 7. Testing

- **jsdom end-to-end smoke test: 30/30 assertions passed** (6 Dec 2026,
  re-run against the regenerated aggregates): app loads with 0 JS errors,
  real coverage header (857 / 2,168 / 43,032), dated aggregates badge, team/map
  filters (160 teams, 13 maps), heatmap render with evidence line
  (24 blobs, n = 28 cast points for Sentinels/Ascent), Operator profiler
  KPIs + observed-ownership bars, 5 anti-strat cards for Sentinels/Ascent,
  self-scout toggle (9 cards for C9/Ascent), map switching incl. the Summit
  empty state, numbers mode, 0 JS errors after all interactions. Full list
  in `docs/TESTING.md`. The smoke test derives its expected coverage
  numbers from `meta.json`, so it stays valid when the aggregates are
  regenerated.
- **Pipeline tests: 58/58 passed, plus 8 subtests** (6 Dec 2026, after the
  Phase 2 changes: recalibrated landing-zone confidence, unified
  rate populations, deterministic random subsampling, input-integrity
  validation, non-spatial cast counters, live-clock round-time buckets,
  Operator damage evidence, checkpoint/resume) plus **frontend tests:
  12/12 passed** (incl. team-switch stale-profile, landing-zone overlay,
  new/old schema wording, accessibility, and full-reset tests). The frontend (12/12),
  Playwright (14/14), and jsdom smoke (30/30) numbers were all re-run
  against the regenerated aggregates.
- **Playwright visual verification: 14/14 checks passed** (6 Dec 2026,
  re-run against the regenerated aggregates):
  hero wordmark + coverage stats (857 / 2,168 / 43,032 / 3,494,416), dated aggregates
  badge, zero horizontal overflow at desktop 1280px and mobile 390px,
  ESTIMATE labels visible, no non-English UI text, 13 maps in filter,
  all 13 maps render (label + zones), Bind teleporter link, Summit's
  7 zones, mobile hero stats wrap, zero console errors, zero page errors.
- Decision room checks (19 Dec 2026): frontend tests 17 of 17, including
  Wilson interval bounds, thin-sample demotion, sector-slot ranking,
  sector delta denominators, and a rendered matchup with three ordered
  calls; jsdom smoke 34 of 34, including the decision title, three calls,
  interval evidence, and sector highlight; browser checks at desktop
  1280px and mobile 390px with zero console or page errors and zero
  horizontal overflow; the printed scout card is one A4 page.
- Readiness checks (25 Dec 2026): frontend tests 20 of 20, including
  gate thresholds, unrankable cards kept in totals, and practice checks
  counted on the same eligible rounds as their baseline; jsdom smoke
  38 of 38, including the ready gate with backed counts, six alternating
  practice items, the 13-map matrix, and loading a map from the matrix;
  Junie review-only pass with 6 findings, material ones fixed (see
  `.junie/reviews/readiness-2026-12-25.md`); browser checks at desktop
  1280px and mobile 390px with zero console errors and zero horizontal
  overflow on Ascent and Pearl; the printed scout card is one A4 page.
- Rangefinder Theatre checks (27 Dec 2026): frontend tests 21 of 21,
  jsdom smoke test 38 of 38, pipeline tests 58 of 58 plus 8 subtests,
  re-run fresh. Browser capture of the live demo at desktop 1600px and
  phone 390px: hero reticle and dated aggregates badge (generated
  6 Dec 2026, not a live feed), ability specific counter calls (Gravnet
  19 of 19, Shrouded Step 34 of 48 attack rounds, Razorvine sector B2
  33 of 108, nominal Wilson intervals), Ascent gate 5 of 5 and 4 of 4
  backed with stored points n = 16 and n = 28, Pearl from the 13-map
  matrix at Not enough evidence, ESTIMATE landing zone legend, Operator
  profiler, scout card, and the hamburger sighting index opening
  stations 01 to 07, with zero console or page errors and zero
  horizontal overflow at both widths.
- Current checks (30 Dec 2026, after the Junie evidence-gate guard):
  frontend tests 22 of 22, jsdom smoke test 38 of 38, pipeline tests
  58 of 58 plus 8 subtests. The dated counts above are the historical
  record for their dates; these are the current counts.
- Outside operator evidence: maskur ramadhan passed the Start here guide on desktop and physical phone, with eight labelled evidence images (https://maskurramadhan.github.io/sealedbureau-evidence-maskur-ramadhan/cloud9-panduan-20261230/). It is outside operator evidence, not a coach validation and not an adopter claim.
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
against the GitHub tree API, never `git clone`) are in
`pipeline/README.md`.
