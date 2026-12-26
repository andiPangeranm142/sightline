# SIGHTLINE Design System: Rangefinder Theatre

The console is a rangefinder scope in a dark room. The coach sights
a target: opponent, map, counter call, evidence, practice order,
printable scout card. One hero object per station, giant short type
against micro capital edge labels, one saturated signal family, and
motion that comes from the data locking on.

## Tokens by role

| Token | Value | Role |
| --- | --- | --- |
| --ink | #0a0908 | Page field, the dark room |
| --ink-2 | #12100e | Station surface |
| --ink-3 | #1a1714 | Raised surface, inputs, frames |
| --bone | #f3ede2 | Primary text, scout sheet |
| --bone-dim | #cfc4b2 | Secondary text, notes (11.0 contrast on ink-2) |
| --bone-faint | #a89a86 | Edge labels only, never body text |
| --signal | #ff4a2d | Active sight, high heat, focus ring |
| --signal-deep | #c92f16 | Primary action fill (white text, 5.4 contrast) |
| --signal-soft | #ff7a5c | Signal text on ink (7.8 contrast) |
| --estimate | #ffb199 | ESTIMATE landing zones, dashed only |
| --caution | #ffc46b | Caution gate, thin sample, medium heat |
| --pass | #8fe3b0 | Passed gate only |
| --hairline | rgba(243, 237, 226, 0.14) | Rules and borders |
| --hairline-strong | rgba(243, 237, 226, 0.32) | Frame edges, inputs |

Heat scale is one family warming up: low heat pale bone-coral,
medium heat caution amber, high heat signal red. Estimates are
always dashed pale coral and always labelled ESTIMATE. Green never
means anything except a passed evidence gate. No navy, no violet,
no blue glow, no glass blur, no gradient text.

## Typography

System stack only, so the demo runs offline with no external font:
display and body use the platform grotesque stack
(-apple-system, Segoe UI, Roboto, Helvetica Neue, Arial), measured
data uses the platform mono stack. No webfont, no CDN.

- Display: weight 900, letter-spacing -0.02em, clamp(3.2rem, 13vw,
  8.5rem) for SIGHTLINE, clamp(2rem, 6vw, 3.4rem) for station
  titles, tabular numerals for every count.
- Body: 16px base, 1.55 line height, bone on ink.
- Edge label: 11px, weight 700, letter-spacing 0.18em, uppercase,
  bone-dim or signal-soft. Units, provenance, and station numbers
  live here, at the margin.
- Mono data: n values, Wilson intervals, sector codes, evidence
  lines. Mono never carries prose.

## Spacing and layout

- 8px base unit. Station padding clamp(20px, 4vw, 44px), station
  gap clamp(28px, 6vw, 72px), content max width 1280px.
- Radius is small and mechanical: 4px controls, 10px frames, pills
  only for toggles and gate status. No soft card rounding.
- Stations are numbered 01 to 07 with a reticle tick rule. Panels
  are ink surfaces with hairline borders, not floating glass cards.
- Matchup maps face each other on desktop, stack on phone. The
  heatmap is the largest object in its station. Counter calls are
  three ranked orders with oversized rank numerals.
- The scout card is the one light object: a bone sheet on the ink
  stage, and the only thing that prints, one A4 page.

## Material

Layered ink, never flat: film grain (inline SVG noise, low
opacity), contour rings behind the hero, a fine sight grid, and a
single signal light wash from the reticle side. Map frames carry
reticle corner ticks. No spheres, no cubes, no brown, no stock
imagery.

## Components

- Topbar: ink, hairline base, crosshair mark in signal, wordmark,
  dated aggregates badge as an edge label, hamburger opening a
  full-screen numbered sighting index (aria-expanded, Escape closes,
  focus returns).
- Filters: large visual fields, 48px tall selects, bucket toggles
  as sighting chips that fill signal when active, switches with a
  signal track. Opponent and map fields lead at double width on
  desktop.
- Buttons: primary solid signal-deep with white text, ghost bone
  hairline. Minimum 44px height, visible 2px signal focus ring with
  offset on every interactive element.
- Gate: one verdict block with a giant status word, three checks as
  ruled rows. Pass, caution, and blocked differ by word and icon
  shape as well as colour.
- Practice order: numbered ruled rows, prepare in signal, fix in
  bone with a dashed rule. Alternation is readable without colour.
- Matrix: ruled table, current map row marked with a signal tick
  and bold name, gate pills with text, fits 390px without sideways
  scrolling.
- States: loading is a reticle spinner with a status line, empty is
  a dashed frame with the next action named, error is a signal
  frame with reload guidance. Live regions announce all three.

## Motion

Physical, short, and data-led: hero reticle lock settle, one sight
line sweep, heat blob bloom from the cast point, sector frame draw,
station rise on reveal, menu index stagger. Durations 160 to 600ms,
ease-out, transform and opacity only. prefers-reduced-motion turns
all of it off, including the spinner and blob bloom.

## Do and do not

Do: keep one signal family, giant short words, edge micro-labels,
sample sizes beside every claim, ESTIMATE dashed and labelled, the
dated aggregates badge visible in the topbar.

Do not: add navy or violet, glass panels, gradient text, stat card
grids, live-feed language, decorative spheres or cubes, external
fonts or scripts, or any control that does not work. Do not hide
provenance to make the stage cleaner.
