# SIGHTLINE: Testing Notes

## Running locally

```bash
cd docs/
python3 -m http.server 8000
# open http://127.0.0.1:8000/
```

No build step, no CDN dependencies: all files self-contained.
Data is read from `data/*.json` (pipeline aggregates) with automatic
per-file fallback to `data/mock/*.json`. Flag `USE_MOCK` in `js/data.js`
(`false` = try real data first; `true` = always mock).

## Test results: 23 Nov 2026 (~06:00 WIB, frontend worker)

### 1. JavaScript syntax: `node --check` ✅
- `js/maps.js`: OK
- `js/data.js`: OK
- `js/app.js`: OK

### 2. Mock JSON validation: `python3 -m json.tool` ✅
- `data/mock/meta.json`: OK (3 teams, 15 players, 2 maps)
- `data/mock/heatmaps.json`: OK (304 cast points)
- `data/mock/operators.json`: OK (2 player profiles)
- `data/mock/anti-strat.json`: OK (4 cards)
- `data/mock/self-scout.json`: OK (2 cards)
- `data/mock/landing-zones.json`: OK (3 estimated zones)

### 3. HTTP smoke test: `python3 -m http.server` + curl ✅
All assets returned HTTP 200:
- `/`, `/index.html`, `/css/style.css`
- `/js/maps.js`, `/js/data.js`, `/js/app.js`
- `/data/mock/meta.json`, `/data/mock/heatmaps.json`,
  `/data/mock/operators.json`, `/data/mock/anti-strat.json`,
  `/data/mock/self-scout.json`, `/data/mock/landing-zones.json`
- `/data/meta.json` returned 404 as expected (pipeline aggregates did
  not exist yet): the loader's mock fallback handled the case.

## Test results: 23 Nov 2026 (~06:50 WIB, integration)

### 4. Syntax + JSON re-check after integration ✅
- `node --check` on all 3 JS files: OK
- All 12 JSON files under `docs/data/` (6 real + 6 mock): valid
- Repo-wide Indonesian-language scan: clean (all user-facing text is
  English; 1,707 cards translated, 0 markers left)

### 5. jsdom end-to-end smoke test: 30/30 assertions ✅
Script: `docs/tests/smoke.js` (committed 24 Nov 2026; previously only at
`/tmp/jsdom-test/smoke.js`). Run `npm install` once in `docs/tests/`,
then `node smoke.js` (jsdom 31, page served over HTTP, real aggregates
loaded). Expected values are derived from `docs/data/meta.json` at run
time, so the test stays valid when the aggregates are regenerated. Covered
(last verified 6 Dec 2026, 857-series aggregates):
- App loads with 0 JS errors; error state hidden; main visible
- Coverage header from real meta: 857 series / 2,168 games / 43,032 rounds
- Badge: `DATA: GRID AGGREGATES - generated 6 Dec 2026, not a live feed`
- Team filter: 160 teams, default Sentinels (id `1079`); map filter:
  13 maps, default Ascent
- Heatmap renders (20 blobs/cells for Sentinels/Ascent); evidence line
  shows `n = 22 cast points`; top abilities listed; map name label `ASCENT`
- Operator profiler: body visible, 4 KPIs, observed-ownership bars
- Anti-strat: 5 cards for Sentinels/Ascent; scout card insights rendered
- Self-scout toggle: title switches, 9 cards for C9/Ascent
- Map switch to Haven: label + heatmap re-render
- Map switch to Summit: generic 2-site fallback (label `SUMMIT`, 7 zones)
- Numbers mode renders cells; team switch to Cloud9 updates the context chip
- 0 JS errors after all interactions

Known data quirk (not a bug): Sentinels have **0 cast points on Summit**
(991 total points on that map): the empty state is correct behaviour
there. The numbers-mode assertion runs on Ascent for this reason.

### 5b. Re-run after 24 Nov 2026 aggregate regeneration: 30/30 ✅
After the Junie-review fixes (cast-sector card labels, heatmap binning
cap, non-ballistic landing zones removed) and a full pipeline
regeneration (152,876 projections, 3,250 stored zones, 0 non-ballistic),
the committed smoke test re-ran **30/30** with no assertion changes:
Sentinels/Ascent has no boundary points, so its 33 blobs are unchanged;
card counts (5/10) and coverage (337/848/17,435/1,421,082) are unchanged.
The binning fix itself was verified separately on C9 GC/Summit (the
team/map with the most boundary points, 54): 153 → 146 blobs, all
centres/cells/labels inside 0 to 1000, 0 JS errors
(one-off script, not committed: `/tmp/jsdom-test/check-binning.js`).

### 5c. Re-run after 6 Dec 2026 regeneration (857 series + review fixes): 30/30 ✅
After the Junie-review High findings were fixed (team-scoped Operator
profiles, cross-game snapshot validation, explicit card
numerator/denominator, honest Operator labels) and the aggregates were
regenerated over the full 857-series starter set (2,168 games, 43,032
rounds, 3,494,416 events, 1,409,503 casts, 160 teams, 820 players),
the smoke test re-ran **30/30** with its expectations derived from the
new `meta.json` (no hardcoded coverage numbers anymore): Sentinels/Ascent
now shows 20 blobs and `n = 22` cast points (the per-map reservoir is
shared across all teams, so the expanded dataset changes the sample);
5 anti-strat cards for Sentinels/Ascent and 9 self-scout cards for
C9/Ascent. Playwright `verify-upgrade.js` re-ran **14/14** on the same
data (hero stats 857 / 2,168 / 43,032 / 3,494,416). Pipeline tests
**12/12** (7 new) and frontend tests **8/8** (4 new) also green.

## Verified in a real browser (23 Nov 2026)
- **Visual appearance** (SVG heatmap rendering, responsive layout,
  design quality): Playwright suite `~/workspace/cloud9/visual-qa/verify-upgrade.js`
 : **14/14 checks passed** (hero + stats from data, ESTIMATE labels,
  all 13 maps render, zero horizontal overflow at 1280px and 390px,
  zero console/page errors). Re-run 24 Nov 2026 after the aggregate
  regeneration + binning fix: **14/14 again**.
- **GitHub Pages live**: Pages build `built`; the live URL serves the app
  with real data (dated aggregates badge, hero stats 857/2,168/43,032/3,494,416).

## Test results: 6 Dec 2026 (~17:00 WIB, frontend worker: Phase 2 items 6 + 7)

### 6. Demo accessibility (Junie frontend findings #5, #6) ✅
- **Text alternative for the heatmap + landing zones** (`#map-text-alt`,
  in the heatmap aside under "Map data as text"): a summary line
  (`n = X` cast points, `Y` landing zones estimated) plus two tables,
  "Top heat areas" (grid centre, cast points, share; top 5 bins of the
  same 50-unit binning the graphic uses) and "Top landing zones"
  (ability, ESTIMATE confidence as text, cast point → estimated landing
  coordinates; top 5 by confidence). Rebuilt on every `renderHeatmap()`,
  so it always matches the active filters; zones follow team + map only,
  heat areas follow all filters; with landing zones toggled off the
  section says so instead of going silent.
- **Live regions** (`#status-live`, `role="status"` / `aria-live="polite"`;
  `#error-live`, `role="alert"` / `aria-live="assertive"`, both
  visually hidden): `init()` announces "Loading scouting aggregates…",
  then "Scouting data loaded: 857 series, 2,168 games, 43,032 rounds."
  on success; fatal load failures announce "Error: scouting data could
  not be loaded. …" assertively; partial per-file failures announce a
  warning politely.
- **Operator markers differ by shape as well as colour**: defense setups
  stay circles, attack setups are now diamonds (`<polygon>`), each
  carrying `data-marker-shape="circle|diamond"` and a
  `<title>Operator setup: defense|attack side</title>`; the legend
  mirrors the shapes ("Defense setups (circle)" / "Attack setups
  (diamond)", diamond swatch via `rotate(45deg)`).
- **Haven ESTIMATE-label clipping fixed** (pre-existing nit):
  on-map ESTIMATE labels are centre-anchored text, so a zone at
  est_x ≈ 936 had its label running past the SVG edge. Label x is now
  clamped to [78, 922] (same clamp for the ability sub-label and the
  collision box). Verified live on Haven: "ESTIMATE 62%" renders at
  x=922 with its right edge 10px inside the SVG; the left-edge
  "ESTIMATE 67%" (est_x 14.1) is clamped to x=78 and fully visible too.
- **Frontend tests 11/11** (`node --test frontend.test.js`, 3 new):
  text table lists heat areas + zones and updates when the player
  filter narrows (n = 3 → n = 1; zones unchanged) and when landing
  zones are toggled off; right-edge label x clamped to 922; live region
  announces loaded status (series count derived from `meta.json`) and
  fatal errors assertively; markers carry `data-marker-shape`,
  `<polygon>` for attack, and `<title>` per side.

### 7. Print / Save PDF scout-card flow: verified end to end ✅
One-off Playwright script `/tmp/sightline-print/verify-print.js`
(local server over `docs/`, Chromium headless): the Print button calls
`window.print()` (stubbed + clicked, confirmed); with print media
emulated, hero / filters / heatmap / operator / anti-strat panels are
all `display: none` and only the scout panel shows; `page.pdf`
(A4, 14mm margins) rendered **1 page** in both variants,
`printBackground: true` and `false` (the browser default).
- **PDF content (both variants, confirmed by `pdftotext` + visual
  inspection at 300 dpi)**: header "SIGHTLINE: SCOUT CARD: vs
  Sentinels · Ascent", all 3 insights complete with evidence
  (`n=34 of 48 · 71%`, `n=33 of 108 · 31%`, `n=19 of 19 · 100%`),
  footer source line ("Source: 857 series · 2168 games · 43032 rounds
  of GRID data · aggregates 6 Dec 2026, 09:27 UTC · SIGHTLINE /
  Cloud9 x JetBrains Hackathon 2026"). Nothing clipped or blank, no
  page-break splits (each insight has `break-inside: avoid`), 0 console
  / page errors.
- **Print CSS fix made before this verification** (`@media print`):
  the numbered badges were white text on a gradient, so with
  backgrounds off (browser default) the numerals vanished. In print
  they are now dark numerals in a dark ring (transparent background,
  `2px solid #101828`), readable with or without background printing,
  verified identical in both PDF variants. Also added `@page { size: A4;
  margin: 14mm; }`, hid the scout panel-head in print, and let the
  evidence tag wrap (`white-space: normal`) so a long `n = X of Y`
  line can never push past the page edge.
- **Script pitfall found during verification**: `page.pdf()` honours
  the emulated media type: calling `emulateMedia({ media: 'screen' })`
  before `page.pdf()` makes the PDF render with the screen stylesheet
  (the whole 6-page app). The first run produced exactly that (6 pages:
  hero, filters, heatmap, …); the script now generates the PDFs while
  still emulating print media, and the second run produced the clean
  1-page card. Reproduce with:
  `node /tmp/sightline-print/verify-print.js http://127.0.0.1:8901/ /tmp/sightline-print`
  (serve `docs/` first, e.g. `python3 -m http.server 8901`).

### 5d. Re-run after Phase 2 items 6 + 7 (6 Dec 2026, same 857-series data) ✅
- Frontend tests **11/11** (3 new accessibility tests, §6 above)
- jsdom smoke test **30/30**, no assertion changes
- Playwright `verify-upgrade.js` **14/14** (desktop 1280 + mobile 390,
  hero stats 857 / 2,168 / 43,032 / 3,494,416, zero console/page errors)
- Indonesian-language scan over `docs/` (excluding `data/`): 0 markers
  (only false positives: English "per" in "per file" / "per-round" /
  "per-section")

### 5e. Re-run after Phase 2 pipeline regeneration (6 Dec 2026, new aggregates) ✅
- Pipeline tests **58/58, plus 8 subtests** (venv pytest)
- Frontend tests **11/11**, re-run against the regenerated data
- jsdom smoke test **30/30**, no assertion changes (evidence line now
  24 blobs, n = 28 cast points for Sentinels/Ascent: derived from
  `meta.json`, not hardcoded)
- Playwright `verify-upgrade.js` **14/14**, re-run locally against the
  regenerated data (desktop 1280 + mobile 390, hero stats
  857 / 2,168 / 43,032 / 3,494,416, zero console/page errors;
  ESTIMATE labels now 69% / 72% / 72% after the confidence recalibration)
- Data integrity on the regenerated aggregates: 0 non-ballistic
  landing-zone points, 0 out-of-range heatmap points (18,990 checked),
  `VALIDATION.md` byte counts match the actual files exactly,
  Indonesian-marker grep over `docs/` (excluding `data/`): 0

### Coach Decision Room checks (19 Dec 2026)

- Frontend tests **17/17**: Wilson interval bounds and bad-count rejection,
  counter call ranking by Wilson lower bound with thin-sample demotion and
  the sector slot, sector delta denominators, and a rendered Cloud9 versus
  Sentinels matchup with three ordered calls and sector highlight state.
- jsdom smoke test **34/34**: the earlier 30 checks plus decision title,
  three counter calls, Wilson interval evidence with numerator and
  denominator, and sector highlight rendering on the opponent map.
- Pipeline tests **58/58** plus 8 subtests. No aggregate changed: the six
  shipped JSON files still total 8,019,764 bytes, under the 8,388,608-byte
  hard budget, and no raw GRID data is in the repo.
- Browser checks at desktop 1280px and mobile 390px: decision title
  "Coach Decision Room: Cloud9 vs Sentinels · Ascent", calls Deadlock
  Gravnet 19 of 19 (Wilson 95% CI 83% to 100%), Omen Shrouded Step 34 of
  48 (57% to 82%), Razorvine sector B2 33 of 108 (23% to 40%); sample
  sizes n = 16 for Cloud9 and n = 28 for Sentinels; Operator holders OXY
  (12 of 59 rounds) and zekken (9 of 108 rounds); evidence drawer opens;
  sector highlight renders and focus returns to its button; side filter
  and Summit empty state behave; zero console or page errors; zero
  horizontal overflow at both widths.
- Print: the scout card PDF is one A4 page with the three counter calls
  and their Wilson intervals.
- Contrast on the panel background: primary text 15.44, muted 7.85,
  accent 8.97, thin-sample label 11.02, counter-call label 9.80. All
  above 4.5.

### Evidence Readiness and Practice Order checks (25 Dec 2026)

- Frontend tests **20/20**: the decision room tests plus gate
  thresholds and verdicts, backed counts with unrankable cards kept in
  the total, practice order alternating prepare and fix with
  eligible-round populations and separate counter-execution counting,
  and a rendered readiness panel with gate, practice items, matrix row
  headers, and the scout gate line.
- jsdom smoke test **38/38**: the earlier 34 checks plus the ready gate
  with backed counts on Ascent, six alternating practice items, the
  13-map evidence matrix with a not-enough-evidence row, and loading
  Haven from a matrix button.
- Pipeline tests **58/58** plus 8 subtests. No aggregate changed: the
  six shipped JSON files still total 8,019,764 bytes.
- Junie review-only pass on the feature: 6 findings (2 High, 3 Medium,
  1 Low), material findings fixed; see
  `.junie/reviews/readiness-2026-12-25.md`. Junie ran the frontend
  tests (20 passed) and smoke test (38 passed) itself.
- Browser checks at desktop 1280px and mobile 390px (headless
  Chromium): gate reads Ready to brief on Ascent (5 of 5 opponent
  cards backed, 4 of 4 Cloud9 cards backed, stored points n = 16 and
  n = 28), six practice items, 13 matrix rows, selecting Pearl from
  the matrix loads Pearl with a Not enough evidence gate and three
  fix items, zero console errors, zero horizontal overflow at both
  widths on Ascent and Pearl. The Pearl check caught a pre-existing
  overflow from the Operator ownership chart on maps with many rounds;
  fixed with shrinkable bar columns and a minmax grid column.
- Print: the scout card PDF is one A4 page, now with the gate verdict
  and the top-ranked Cloud9 self-scout pattern.

### Rangefinder Theatre checks (27 Dec 2026)

- Frontend tests **22/22**, jsdom smoke test **38/38**, pipeline tests
  **58/58 plus 8 subtests**, all re-run fresh on the shipped code.
- Live demo capture at desktop 1600px and phone 390px (headless
  Chromium): hero reticle with the dated badge "DATA: GRID AGGREGATES -
  generated 6 Dec 2026, not a live feed"; ability specific counter calls
  Deadlock Gravnet 19 of 19, Omen Shrouded Step 34 of 48 attack rounds,
  Razorvine sector B2 33 of 108, each with its nominal Wilson interval;
  Ascent evidence gate Ready to brief with 5 of 5 opponent cards and
  4 of 4 Cloud9 self-scout cards backed and stored points n = 16 and
  n = 28 against a pass mark of 15 each; Practice Order alternating
  prepare and fix with counts, Wilson interval, drill, and countable
  check; Pearl selected from the 13-map matrix loads the Not enough
  evidence gate; heatmap landing zones labelled ESTIMATE; Operator
  profiler and one-page scout card render; the phone hamburger opens
  the full-screen sighting index, stations 01 to 07. Zero console or
  page errors and zero horizontal overflow at both widths.
- Outside operator evidence: maskur ramadhan passed the desktop flow and, on a physical phone, the hamburger sighting index check. That phone check covered the top of the screen and the menu only (https://maskurramadhan.github.io/sealedbureau-evidence-maskur-ramadhan/cloud9-mobile/). It is outside operator evidence, not a coach validation and not an adopter claim.
