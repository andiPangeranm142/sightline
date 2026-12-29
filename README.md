# SIGHTLINE

**VALORANT tactical scouting console for coaches: a Cloud9 matchup decision room with three ordered counter calls, an evidence readiness gate with a practice order, opponent utility heatmaps, Operator profiling, and one-click anti-strat plans, built on professional match data.**

Built for [Cloud9 x JetBrains: Sky's The Limit Hackathon 2026](https://cloud9.devpost.com/), Category 1 (VALORANT Tactical Scouting, Utility Placement & Operator Profiler).

## Working demo

Open the live application: https://andipangeranm142.github.io/sightline/

No account, API key, installation, or build step is required.

## Run it locally

```bash
git clone https://github.com/andiPangeranm142/sightline.git
cd sightline
python3 -m http.server 8000 --directory docs
```

Then open http://127.0.0.1:8000/ in a browser.

The application is plain HTML, CSS, and JavaScript. The JSON aggregates it needs are already included in `docs/data/`, so the local demo works without the raw GRID dataset and without external services.

## What is included

- Coach Decision Room: Cloud9 against the selected opponent on the same map and side, with two cast-point heatmaps, the largest sector differences, the Operator holder on each side, and three counter calls in order. Each call shows its numerator, denominator, frequency, and Wilson 95% confidence interval. Thin samples are demoted, and the strongest cast-sector call highlights its sector on the opponent map. An evidence drawer states the filter, the ranking rule, and the estimate boundary for every call.
- Evidence Readiness and Practice Order: a sample-adequacy gate for the matchup on each map (backed opponent cards, backed Cloud9 self-scout cards, stored cast points on each side, with the pass marks stated beside the counts), an ordered practice session that alternates preparing for the opponent pattern with fixing the top-ranked Cloud9 self-scout pattern, and a map evidence matrix for all 13 maps. Each practice item carries its numerator, denominator, Wilson interval, a drill, and a countable check for the next scrim block. The gate judges evidence only, never map strength or win chance.
- Utility cast heatmaps by team, map, player, agent, ability, side, and round-time bucket, with sample sizes shown next to every insight.
- Ballistic landing-zone estimates, clearly labelled as estimates rather than measured landing positions.
- Operator profiles with observed ownership, setup positions, kills, and round context.
- Anti-strat cards with explicit numerators, denominators, and evidence.
- Cloud9 self-scout mode and a printable one-page scout card that carries the evidence gate verdict and the top-ranked Cloud9 self-scout pattern.
- Rangefinder Theatre interface: a hero reticle, numbered stations, and a hamburger sighting index on phone and desktop. The topbar badge dates the data on screen: GRID aggregates generated 6 Dec 2026, not a live feed. Counter call plans name the exact ability pattern, for example Deadlock Gravnet, Omen Shrouded Step on attack rounds, and Razorvine casts from sector B2.
- Outside operator evidence: maskur ramadhan passed the desktop flow and, on a physical phone, the hamburger sighting index check. That phone check covered the top of the screen and the menu only (https://maskurramadhan.github.io/sealedbureau-evidence-maskur-ramadhan/cloud9-mobile/). It is outside operator evidence, not a coach validation and not an adopter claim.
- The complete static application in `docs/`, including its CSS, JavaScript, map geometry, and derived JSON aggregates.
- The Python aggregation pipeline in `pipeline/`, plus methodology, validation notes, tooling evidence, and tests.

The shipped aggregates cover 857 professional series, 2,168 games, 43,032 rounds, 160 teams, 820 players, and 13 maps.

## Tests

Frontend unit tests need Node.js only:

```bash
cd docs/tests
npm test
```

The browser smoke test uses jsdom:

```bash
cd docs/tests
npm install
npm run smoke
```

Pipeline tests need Python 3.12 and `zstandard`:

```bash
python3 -m pip install zstandard
python3 -m unittest discover -s pipeline/tests -v
```

Current recorded checks: frontend tests 22 of 22, jsdom smoke test 38 of 38, and pipeline tests 58 of 58 plus 8 subtests. See [`docs/TESTING.md`](docs/TESTING.md) for the recorded checks and [`pipeline/VALIDATION.md`](pipeline/VALIDATION.md) for aggregate validation.

## Rebuilding the aggregates

Rebuilding is optional because the finished aggregates are included. The raw GRID data is licensed for the hackathon and is never committed to this repository. Judges with access to the hackathon dataset can follow [`pipeline/README.md`](pipeline/README.md), which documents the expected data layout, environment variable, full command, checkpoints, output schema, and exit codes.

## Methodology and tooling

- [`METHODOLOGY.md`](METHODOLOGY.md) explains the data, calculations, estimates, validation, and limitations.
- [`TOOLING.md`](TOOLING.md) documents the JetBrains tooling used.
- [`AI_SHOWCASE.md`](AI_SHOWCASE.md) contains the AI-powered workflow story and review evidence.

## Data

Built on GRID esports data from the hackathon starter set, covering VCT Americas, Masters, Championship, and Game Changers matches from 2025 to 2026. Only aggregates derived from that data are kept in `docs/data/`.

## License

MIT. See [`LICENSE`](LICENSE).
## Start here

Choose **Opponent team** and **Map**, open the **Coach Decision Room**, then check **Evidence Readiness** before using the **Practice Order**. The demo repeats these three steps at the top and explains sample size, intervals, and ESTIMATE in plain English.
