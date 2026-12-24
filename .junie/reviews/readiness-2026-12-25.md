# Junie review: Evidence Readiness and Practice Order, 25 Dec 2026

Junie CLI ran review-only on the readiness feature (`evidenceGate`,
`backedCount`, `cardFamily`, and `practicePlan` in
`docs/js/decision.js`; `renderReadiness`, `matchupEvidence`, the scout
gate line, and the matrix click handler in `docs/js/app.js`; the
readiness panel in `docs/index.html`; the readiness CSS; and the new
frontend and smoke tests). It edited no files. It reported 2 High,
3 Medium, and 1 Low finding, and ran the frontend tests (20 passed)
and the jsdom smoke test (38 passed) itself.

Findings and what changed in response:

1. High: the sector headline percentage used a conditional denominator
   (share among rounds with the cast) beside evidence counts over all
   team rounds, and the gate floor judged the team-rounds denominator.
   The conditional denominator is not shipped, so the conditional
   percentage is no longer displayed anywhere; headlines name the
   sector, evidence lines state the real numerator and denominator,
   and the methodology states the backed basis for sector cards.
2. High: practice checks compared unlike measures. The prepare check
   counted tendency plus counter execution against a tendency-only
   baseline, sector checks omitted the ability, and ability checks
   claimed a usual timing the aggregates do not measure. Checks now
   count the same subject in the same eligible-round population as
   the baseline, parsed from the card, and count counter execution
   separately with a note that the shipped data does not measure it.
   The timing claim is gone. A scripted pass over all 3,869 shipped
   cards confirms every tendency parses to a named subject.
3. Medium: missing evidence read as zero. Unrankable cards were
   excluded from totals, and zero backed cards read as no evidence
   even when thin cards exist. Totals now include unrankable cards,
   the check label reads THIN ONLY when recorded cards exist but none
   is backed, the scout line says no ranked pattern, and the gate
   marks itself provisional when a needed aggregate is mock or
   missing.
4. Medium: gate scope and interpretation. Heat points are whole-map
   counts while the displayed comparison follows the side and
   round-time filters, and the pass marks are heuristics. The panel
   and the gate now state the whole-map basis and that pass marks are
   briefing heuristics, not measured precision. "Most readable" became
   "top-ranked self-scout pattern", because opponent readability was
   not measured.
5. Medium: export and accessibility. Printed scout insights now carry
   the nominal interval label and thin-sample warnings, matrix map
   cells are row headers, and loading a map from the matrix announces
   the map and its gate verdict to screen readers.
6. Low: test gaps. The frontend tests now cover unrankable totals,
   separate counter-execution counting, eligible-round populations,
   the removed conditional percentage, and matrix row headers.
   Real-browser checks at desktop 1280px and mobile 390px cover
   overflow, console errors, the matrix interaction, and one-page
   print output; they also caught and fixed a pre-existing overflow
   on maps with many Operator rounds.
