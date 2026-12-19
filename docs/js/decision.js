/**
 * SIGHTLINE Coach Decision Room: pure decision helpers.
 * No DOM access here, so the same code runs in the browser and in
 * Node tests. Every helper keeps numerator and denominator visible:
 * a frequency without its sample size never becomes a counter call.
 */
"use strict";

/** Wilson score interval for a binomial proportion (default 95%). */
function wilsonInterval(numerator, denominator, z) {
  const zz = z == null ? 1.96 : z;
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator)
      || !Number.isFinite(zz) || zz < 0
      || denominator <= 0 || numerator < 0 || numerator > denominator) {
    return null;
  }
  const p = numerator / denominator;
  const z2 = zz * zz;
  const denom = 1 + z2 / denominator;
  const centre = (p + z2 / (2 * denominator)) / denom;
  const half = (zz * Math.sqrt((p * (1 - p) + z2 / (4 * denominator)) / denominator)) / denom;
  return {
    p,
    low: Math.max(0, centre - half),
    high: Math.min(1, centre + half),
  };
}

/** Sector label (A1-E5) for a point on the 0-1000 map grid. */
function sectorOf(x, y) {
  const col = Math.min(4, Math.max(0, Math.floor(x / 200)));
  const row = Math.min(4, Math.max(0, Math.floor(y / 200)));
  return "ABCDE"[col] + (row + 1);
}

/** Sector named in a cast-sector tendency, or null for other cards. */
function sectorFromTendency(tendency) {
  const m = /\bsector ([A-E][1-5])\b/.exec(String(tendency || ""));
  return m ? m[1] : null;
}

/**
 * Rank anti-strat cards into ordered counter calls.
 * Ranking rule, stated on the page: cards with a denominator of at
 * least 15 rounds rank first, ordered by the Wilson 95% lower bound
 * of their frequency, so a high frequency on a thin sample cannot
 * outrank a slightly lower frequency backed by many more rounds.
 * Cards below that sample floor are demoted, never promoted, and are
 * labelled thin. Ties break on the larger denominator, then tendency
 * text, so the order is deterministic. Card families measure against
 * different round populations, so when a cast-sector card exists the
 * third call is the strongest sector card: the coach always gets one
 * spatial call that can be highlighted on the map, instead of three
 * ability frequencies whose denominators are not comparable.
 */
const COUNTER_CALL_SAMPLE_FLOOR = 15;

function rankCounterCalls(cards, limit) {
  const ranked = (cards || [])
    .filter((c) => c && wilsonInterval(c.numerator, c.denominator))
    .map((c) => {
      const ci = wilsonInterval(c.numerator, c.denominator);
      return {
        card: c,
        numerator: c.numerator,
        denominator: c.denominator,
        frequency: ci.p,
        ciLow: ci.low,
        ciHigh: ci.high,
        thin: c.denominator < COUNTER_CALL_SAMPLE_FLOOR,
        sector: sectorFromTendency(c.tendency),
      };
    })
    .sort((a, b) =>
      (a.thin === b.thin ? 0 : a.thin ? 1 : -1)
      || (b.ciLow - a.ciLow)
      || (b.denominator - a.denominator)
      || String(a.card.tendency).localeCompare(String(b.card.tendency)));
  if (limit == null || limit < 3) {
    return limit == null ? ranked : ranked.slice(0, limit);
  }
  const sectorCalls = ranked.filter((c) => c.sector);
  if (!sectorCalls.length) return ranked.slice(0, limit);
  const picked = ranked.filter((c) => !c.sector).slice(0, limit - 1);
  picked.push(sectorCalls[0]);
  // Fill any remaining slot from the ranked list, so a matchup with
  // several sector cards still shows three calls.
  for (const call of ranked) {
    if (picked.length >= limit) break;
    if (!picked.includes(call)) picked.push(call);
  }
  // A thin call never sits ahead of a backed call in the final order.
  return picked
    .map((call, index) => ({ call, index }))
    .sort((a, b) => (a.call.thin === b.call.thin ? a.index - b.index
      : a.call.thin ? 1 : -1))
    .map((x) => x.call);
}

/**
 * Per-sector share difference between two cast-point samples.
 * Shares use each team's own shown sample as the denominator, because
 * the stored points are a reservoir sample, not every cast. Returns
 * sectors sorted by absolute share difference, largest first.
 */
function sectorDeltas(pointsA, pointsB) {
  // A share with an empty sample is undefined, not zero: no comparison
  // is reported when either side has no shown points.
  if (!(pointsA || []).length || !(pointsB || []).length) return [];
  const count = (points) => {
    const m = new Map();
    for (const p of points || []) {
      const s = sectorOf(p.x, p.y);
      m.set(s, (m.get(s) || 0) + 1);
    }
    return m;
  };
  const a = count(pointsA);
  const b = count(pointsB);
  const totalA = (pointsA || []).length;
  const totalB = (pointsB || []).length;
  const sectors = new Set([...a.keys(), ...b.keys()]);
  return Array.from(sectors).map((sector) => {
    const nA = a.get(sector) || 0;
    const nB = b.get(sector) || 0;
    const shareA = totalA ? nA / totalA : 0;
    const shareB = totalB ? nB / totalB : 0;
    return { sector, nA, totalA, shareA, nB, totalB, shareB, delta: shareB - shareA };
  }).sort((x, y) => Math.abs(y.delta) - Math.abs(x.delta)
    || x.sector.localeCompare(y.sector));
}

/** Top Operator holder for a team on a map, by rounds with Operator. */
function topOperatorHolder(operators, teamId, map) {
  const rows = (operators || [])
    .filter((o) => o.team_id === teamId && o.maps && o.maps[map])
    .map((o) => ({
      playerName: o.player_name,
      roundsWithOperator: o.maps[map].rounds_with_operator,
      roundsPlayed: o.maps[map].rounds_played != null ? o.maps[map].rounds_played : null,
      operatorKills: o.maps[map].operator_kills,
      setups: (o.maps[map].setup_positions || []).length,
    }))
    .sort((a, b) => b.roundsWithOperator - a.roundsWithOperator
      || String(a.playerName).localeCompare(String(b.playerName)));
  return rows.length ? rows[0] : null;
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    wilsonInterval, sectorOf, sectorFromTendency, rankCounterCalls,
    sectorDeltas, topOperatorHolder, COUNTER_CALL_SAMPLE_FLOOR,
  };
}
