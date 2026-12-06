# Series selection — SIGHTLINE pipeline

Full-starter coverage: **all 857 series** in `val/series.csv` are selected.
Every row of `series.csv` has an event name starting with one of
`VCT`, `Game Changers`, or `VALORANT Masters` (verified from the CSV:
0 non-matching rows), so the selection rule in `aggregate.py`
(`EVENT_PREFIXES`) admits the entire starter set.

## What the starter set contains

The starter dataset contains **only VCT Americas** among VCT leagues —
there is no VCT EMEA, VCT Pacific, or VCT CN data in this dataset at all.
That is a property of the starter data, not a pipeline omission: the
selection cannot include leagues that do not exist upstream.

Game Changers coverage is global — every GC region present in the
starter set is included:

- Game Changers BR (130), EMEA (75), JPN (28), KR (14), LATAM (229),
  NA (189), Oceania (6), Pacific (14), SEA (24)
- Game Changers Championship (18)
- VALORANT Masters — Masters Toronto (24)
- VCT Americas (106)

Total selected: **857 series**.

## Rationale

SIGHTLINE is a scouting console for C9 VAL + C9 GC coaches:

- Every VCT Americas series covers every opponent C9 VAL faces in its
  own league, plus the international stage (Masters Toronto).
- Every Game Changers region turns SIGHTLINE into a global GC scouting
  database for C9 GC — opponents from BR, EMEA, JPN, KR, LATAM, NA,
  Oceania, Pacific, and SEA, plus the Game Changers Championship.

## Honest limitation

No VCT league other than Americas exists in the starter data, so
SIGHTLINE cannot scout VCT EMEA / Pacific / CN opponents from this
dataset. Any future VCT coverage beyond Americas would require a
different data source, not a selection change.

## Known upstream gap

Series **2855902** (Game Changers Pacific - 2025, Knockouts,
FENNEL HOTELAVA vs REIGNITE Lily) has an empty `ability_supplement`
field in `series.csv` and **no supplement file exists upstream**
(`val-ability-supplements/2855902.jsonl.zst` returns 404, and it is
absent from the repo tree). Its events file exists and is verified.
The pipeline must tolerate a missing ability supplement for this one
series; it is an upstream data gap, not a download failure.

## Per event

- Game Changers BR - Kickoff 2025: 14
- Game Changers BR - Kickoff 2026: 14
- Game Changers BR - Season Finals 2025: 14
- Game Changers BR - Split 1 2025: 22
- Game Changers BR - Split 1 2026: 22
- Game Changers BR - Split 2 2025: 22
- Game Changers BR - Split 2 2026: 22
- Game Changers Championship - 2025: 18
- Game Changers EMEA - Split 2 2025: 8
- Game Changers EMEA - Split 2 2026: 51
- Game Changers EMEA - Split 3 2025: 8
- Game Changers EMEA - Stage 1 2026: 8
- Game Changers JPN - Split 1 2025: 3
- Game Changers JPN - Split 1 2026: 6
- Game Changers JPN - Split 2 2025: 13
- Game Changers JPN - Split 2 2026: 6
- Game Changers KR - Split 1 2025: 1
- Game Changers KR - Split 1 2026: 6
- Game Changers KR - Split 2 2025: 1
- Game Changers KR - Split 2 2026: 6
- Game Changers LATAM - Kickoff 2026: 2
- Game Changers LATAM - Main Event 2025: 17
- Game Changers LATAM - Split 1 2025: 63
- Game Changers LATAM - Split 1 2026: 42
- Game Changers LATAM - Split 2 2025: 63
- Game Changers LATAM - Split 2 2026: 42
- Game Changers NA - Kickoff 2026: 14
- Game Changers NA - Split 1 2025: 48
- Game Changers NA - Split 1 2026: 59
- Game Changers NA - Split 2 2025: 59
- Game Changers NA - Split 2 2026: 9
- Game Changers Oceania - 2025: 6
- Game Changers Pacific - 2025: 14
- Game Changers SEA - Split 1 2025: 10
- Game Changers SEA - Split 2 2025: 14
- VALORANT Masters - Masters Toronto: 24
- VCT Americas - Kickoff 2025: 22
- VCT Americas - Stage 1 2025: 42
- VCT Americas - Stage 2 2025: 42

## Full list

See `selected_series.csv` (same columns and order as `series.csv`:
series_id, event, stage, scheduled_start, teams, file,
ability_supplement).
Events + ability supplement files for these series were downloaded via
individual HTTPS from the starter repo (NOT git clone — see README.md),
verified byte-for-byte against the GitHub tree API (see
`$STL_DATA_DIR/download-manifest-2026-12-06.json`), and stored outside
the repo (`$STL_DATA_DIR`), NEVER committed.
