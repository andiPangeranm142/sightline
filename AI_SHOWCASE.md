# AI Showcase: How JetBrains tools were used on SIGHTLINE

*Status as of 30 December 2026. This document describes what actually happened, no more, no less.*

## What SIGHTLINE is

SIGHTLINE is a VALORANT tactical scouting console built for the Cloud9 x
JetBrains "Sky's The Limit" Hackathon 2026 (Category 1). It turns the full
857-series GRID starter set into a Coach Decision Room with three ordered
counter calls, opponent utility heatmaps, Operator sniper profiles, and
one-click anti-strat plans.

## Who built what (honest split)

| Work | Done by |
| --- | --- |
| App design, data pipeline (`pipeline/`), frontend (`docs/`), tests, demo deployment | A Muse coding agent (the author's AI assistant, "forza") |
| Project rules for the AI tools (`.junie/guidelines.md`) | Written for Junie before the build, committed 23 Nov 2026 |
| Junie CLI setup, auth, and BYOK model profile | Set up and verified working 23 Nov 2026 (see below) |
| Junie reviews of the pipeline and frontend | **Completed 24 Nov 2026** on JetBrains built-in models (AI Ultimate claimed; the 23 Nov OpenRouter quota block is gone). Reports in `.junie/reviews/` (16 pipeline + 8 frontend findings); fixes applied and aggregates regenerated. **Follow-up 6 Dec 2026:** the open High findings were fixed: Operator profiles keyed per team (a player on several teams gets one profile per team), cross-game snapshot validation, explicit numerator/denominator on every card, honest Operator labels (observed ownership, not "buy-rate"), and aggregates regenerated over the full 857-series starter set. Tests green after the regeneration (pipeline 12/12, frontend 8/8, jsdom 30/30, Playwright 14/14). **Follow-up 8 Dec 2026:** a full-reset bug was fixed (Reset now restores team, map, and both toggles to defaults), user-facing copy was humanized, and tests are green again (pipeline 58 of 58 plus 8 subtests, frontend 12 of 12, jsdom 30 of 30, Playwright 14 of 14 local, 35 of 35 live). |
| Junie review of the Coach Decision Room | Junie reviewed the Coach Decision Room on 19 Dec 2026, review-only, and reported 12 findings (3 High, 8 Medium, 1 Low) in `.junie/reviews/decision-2026-12-19.md`. The material findings were fixed and tested: empty samples no longer produce fabricated sector differences, denominator populations are named beside every call, the sector headline counts rounds with the cast rather than individual uses, thin calls stay last, remaining call slots fill from the ranked list, filter scope is stated on the panel, legacy cards without denominators stay visible without invented intervals, sector highlight clears on matchup change, both matchup maps carry text sector summaries and share one intensity scale, intervals are labelled nominal and unadjusted, and sample sizes carry explicit `n =` labels. Junie did not build the feature, and JetBrains Air was not used. |
| Junie implementation of the evidence quality gate guard | **Completed 30 Dec 2026.** Problem: malformed evidence counts could make the gate read caution instead of failing closed. Task: harden `evidenceGate` without changing thresholds or data. Findings: NaN, negative, fractional, missing, unsafe, and backed-greater-than-total counts were not normalized consistently. Diff: Junie updated `docs/js/decision.js` to validate safe nonnegative integer counts, reject inconsistent backed/total pairs, and return `not-enough` for invalid evidence; regression tests in `docs/tests/frontend.test.js` cover every field, missing input, backed greater than total, and valid threshold boundaries. Tests: frontend 22 of 22 passed. Shipped result: invalid evidence now fails closed while valid ready, caution, and not-enough behavior is unchanged. JetBrains Air was not used. |
| Junie review of the Evidence Readiness and Practice Order | Junie reviewed the readiness gate, practice order, and map evidence matrix on 25 Dec 2026, review-only, and reported 6 findings (2 High, 3 Medium, 1 Low) in `.junie/reviews/readiness-2026-12-25.md`. The material findings were fixed and tested: the sector conditional percentage with its unshipped denominator is no longer displayed, practice checks count the same subject and eligible rounds as their baseline with counter execution counted separately, unrankable cards stay in totals and thin-only evidence is labelled as such, the gate states its whole-map basis and heuristic pass marks and marks itself provisional on mock or missing aggregates, printed insights carry nominal and thin-sample warnings, and matrix map cells are row headers with a screen-reader announcement. Junie did not build the feature, and JetBrains Air was not used. |
| JetBrains Air repository indexing | **Blocked in this VM**: `jbcontext` 0.9.22 is installed and the browser OAuth authorization succeeded (23 Nov 2026), but the CLI login fails: jbcontext's HTTP client cannot CONNECT through this VM's egress proxy (its own log: "Failed to parse CONNECT response: unexpected EOF"), and no direct egress exists. The `--token` manual-auth path is unverified. Air is a nice-to-have; the JetBrains tool requirement is met by Junie. |

**Junie did not build this app as a whole.** The app was built by the Muse
agent; Junie's role is reviewer and narrow-scope implementer for the
evidence quality gate guard above. Air's intended role was repository indexing
for semantic search, but it could not be run in this environment. Both are
documented here as they actually stand.

## Junie CLI: what works and what doesn't (yet)

- **Junie CLI 26.11.2** is installed and authenticates successfully with a
  `JUNIE_API_KEY` generated at junie.jetbrains.com/cli (the key itself is
  never committed; it lives outside the repo).
- **Built-in JetBrains models work now (resolved 24 Nov 2026):** the
  hackathon codes arrived by email 24 Nov 2026 00:31 WIB and were claimed
  the same day: All Products Pack + AI Ultimate, each 2 months of access,
  valid through 22 Jan 2027 (per the license certificates; the Licenses
  page shows the next billing date as 23 Jan 2027). The earlier
  `403 NO_LICENSE` block is gone; a test task on the default (built-in)
  model completed successfully 24 Nov 2026 01:16 WIB.
- **Fallback path, BYOK custom model:** Junie can run on a custom model profile
  (`.junie/models/openrouter-nemotron.json`, committed in this repo) that
  routes Junie to the free tier of OpenRouter (`nvidia/nemotron-3-ultra-550b-a55b:free`)
  over the OpenAI Chat Completions format. The profile references the API key
  only as `${OPENROUTER_API_KEY}`. No secret is stored in the repo. This was
  the working path on 23 Nov 2026; since the AI Ultimate claim it is the
  fallback, with built-in models primary.
- **Verified 23 Nov 2026:** Junie authenticated, listed and opened project
  files, and completed a real task end-to-end on this BYOK path. The sandbox
  also needed the egress proxy's CA imported into Junie's bundled JVM
  truststore before the model service was reachable at all.
- **Verified 24 Nov 2026:** built-in models work: Junie authenticated and
  completed a small task end-to-end on the default model with no license
  error (codes claimed, AI Ultimate valid through 22 Jan 2027).
- **Known limits of the BYOK path:** the shared OpenRouter free tier allows
  50 requests/day across all free models, so long Junie sessions must be
  scheduled early in the day, before other work consumes the quota.

## Evidence in this repo

- `.junie/guidelines.md`: project rules Junie follows (GRID data handling,
  honesty labels, no fabricated claims).
- `.junie/models/openrouter-nemotron.json`: the working BYOK model profile.
- `.junie/reviews/`: Junie's review reports (pipeline + frontend,
  completed 24 Nov 2026 on built-in models, plus the Coach Decision Room
  review on 19 Dec 2026 with 12 findings and the Evidence Readiness
  review on 25 Dec 2026 with 6 findings, all material ones fixed and
  tested; see `.junie/reviews/decision-2026-12-19.md` and
  `.junie/reviews/readiness-2026-12-25.md`).

## Reproducing the Junie setup

```bash
# 1. Install Junie CLI, generate a key at junie.jetbrains.com/cli,
#    and export it (never commit it):
export JUNIE_API_KEY="..."
export OPENROUTER_API_KEY="..."

# 2. Run Junie on its built-in models (primary since 24 Nov 2026):
junie "Your task here"

# 3. Fallback if built-in models fail: the committed BYOK profile:
junie --model custom:openrouter-nemotron "Your task here"
```
