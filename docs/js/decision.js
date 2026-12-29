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

/** Card family: spatial cast sector, Operator presence, or ability use. */
function cardFamily(card) {
  if (sectorFromTendency(card && card.tendency)) return "sector";
  if (/^Operator in\b/.test(String((card && card.tendency) || ""))) return "operator";
  return "ability";
}

/**
 * How many cards clear the sample floor, out of how many are recorded.
 * Cards without a usable numerator and denominator stay in the total
 * as unrankable, so recorded evidence never reads as no evidence.
 */
function backedCount(cards) {
  const list = cards || [];
  const rankable = list.filter((c) => c && wilsonInterval(c.numerator, c.denominator));
  const backed = rankable.filter((c) => c.denominator >= COUNTER_CALL_SAMPLE_FLOOR).length;
  return {
    total: list.length, backed,
    thin: rankable.length - backed,
    unrankable: list.length - rankable.length,
  };
}

/**
 * Evidence gate for one matchup on one map. It checks sample adequacy
 * only: enough backed opponent cards to brief three calls, enough
 * backed Cloud9 self-scout cards to name readable patterns, and enough
 * stored cast points on both sides for the sector comparison. It is
 * not a win probability, a map strength rating, or a veto call. The
 * thresholds are stated in the UI next to the counts they judge.
 */
const GATE_THRESHOLDS = {
  opponentBackedMin: 3,
  cloud9BackedMin: 2,
  heatPointsMin: 15,
};

function evidenceGate(input) {
  input = input || {};
  const gate = GATE_THRESHOLDS;
  const validCount = (value) => Number.isSafeInteger(value) && value >= 0;
  const count = (value) => validCount(value) && value !== 0 ? value : 0;
  // An inconsistent pair cannot establish how many cards are backed.
  const cardCounts = (backed, total) => {
    const valid = validCount(backed) && validCount(total) && backed <= total;
    return { valid, backed: valid ? count(backed) : 0, total: count(total) };
  };
  const opponent = cardCounts(input.opponentBacked, input.opponentTotal);
  const cloud9 = cardCounts(input.cloud9Backed, input.cloud9Total);
  const pointsValid = validCount(input.opponentPoints) && validCount(input.cloud9Points);
  const opponentPoints = count(input.opponentPoints);
  const cloud9Points = count(input.cloud9Points);
  const heat = Math.min(opponentPoints, cloud9Points);
  const status = (value, passMin) =>
    value >= passMin ? "pass" : value >= 1 ? "caution" : "blocked";
  const checks = [
    { key: "opponent", status: status(opponent.backed, gate.opponentBackedMin),
      value: opponent.backed, total: opponent.total, passMin: gate.opponentBackedMin },
    { key: "cloud9", status: status(cloud9.backed, gate.cloud9BackedMin),
      value: cloud9.backed, total: cloud9.total, passMin: gate.cloud9BackedMin },
    { key: "heat", status: status(heat, gate.heatPointsMin),
      value: heat, opponentPoints, cloud9Points,
      passMin: gate.heatPointsMin },
  ];
  const overall = !opponent.valid || !cloud9.valid || !pointsValid || opponent.backed === 0 ? "not-enough"
    : checks.every((c) => c.status === "pass") ? "ready" : "caution";
  return { checks, overall };
}

/**
 * Counter text naming the exact pattern it answers. The shipped
 * response is a rule template shared by many cards, so on its own two
 * different calls can read identically. Prefixing the agent, ability,
 * side, or sector from the card itself keeps each call specific to the
 * tendency and counts shown beside it, without inventing a new tactic.
 */
function counterCallText(card) {
  const tendency = String((card && card.tendency) || "");
  const response = String((card && card.response) || "").trim();
  const sector = sectorFromTendency(tendency);
  let subject = null;
  if (sector) {
    const m = /^(.+?) casts concentrated in sector/.exec(tendency);
    subject = m ? `${m[1]} casts from sector ${sector}` : `casts from sector ${sector}`;
  } else if (/^Operator in\b/.test(tendency)) {
    subject = "the Operator pattern in this headline";
  } else {
    const m = /^(.+?) uses (.+?) in \d+% of (attack |defense )?rounds/.exec(tendency);
    if (m) subject = `${m[1]} ${m[2]}${m[3] ? ` on ${m[3].trim()} rounds` : ""}`;
  }
  if (!subject) return response;
  if (/^Vary tempo\b/i.test(response)) {
    const ability = (subject.match(/^\S+ (.+?)(?: on (?:attack|defense) rounds)?$/) || [])[1] || subject;
    let plan;
    if (/gravnet|trap|wire|alarm|turret|barrier|wall|smoke|dark cover/i.test(ability)) {
      plan = `call ${ability} before first contact, keep spacing so one cast cannot catch the whole entry, and hold utility to clear or break it instead of walking in on the same timing`;
    } else if (/shrouded step|updraft|dash|tailwind|gatecrash|teleport|satchel|blast pack|drift/i.test(ability)) {
      plan = `clear close off-angles before committing, expect the reposition after ${ability}, and change the entry route so the new angle is not pre-aimed`;
    } else if (/drone|recon|haunt|prowler|seeker|flash|blind/i.test(ability)) {
      plan = `bait or break ${ability} before the execute, then move while that information is stale instead of entering on the first timing`;
    } else {
      plan = `assign one player to call ${ability} timing, change the entry timing around it, and do not repeat the same route two rounds in a row`;
    }
    return `Against ${subject}: ${plan}.`;
  }
  return `Against ${subject}: ${response.charAt(0).toLowerCase()}${response.slice(1)}`;
}

/**
 * Ordered practice session from the two ranked lists: prepare for the
 * opponent pattern, then fix the Cloud9 pattern an opponent can read,
 * alternating so one session covers both sides of the matchup. Each
 * item carries a drill and a countable check for the next scrim block.
 * The check compares new counts with the shipped numerator and
 * denominator; it sets no target and predicts no result.
 */
function practicePlan(opponentCalls, cloud9Calls) {
  const items = [];
  const longest = Math.max((opponentCalls || []).length, (cloud9Calls || []).length);
  for (let i = 0; i < longest; i++) {
    if (opponentCalls && opponentCalls[i]) items.push(practiceItem("prepare", opponentCalls[i]));
    if (cloud9Calls && cloud9Calls[i]) items.push(practiceItem("fix", cloud9Calls[i]));
  }
  return items;
}

function practiceItem(kind, call) {
  const card = call.card;
  const family = cardFamily(card);
  const tendency = String(card.tendency || "");
  const counts = `${call.numerator} of ${call.denominator} rounds`;
  // Subject and eligible-round population, parsed from the card itself
  // so the practice check counts the same rounds as the baseline.
  let subject;
  let population;
  if (family === "sector") {
    const m = /^(.+?) casts concentrated in sector/.exec(tendency);
    subject = m ? `a ${m[1]} cast from sector ${call.sector}` : `a cast from sector ${call.sector}`;
    population = "all team rounds on this map";
  } else if (family === "operator") {
    subject = "the Operator";
    population = "defense rounds";
  } else {
    const m = /^(.+?) uses (.+?) in \d+% of (attack |defense )?rounds/.exec(tendency);
    subject = m ? `${m[1]} ${m[2]}` : "this ability";
    population = m && m[3] ? `${m[3].trim()} rounds with ${m[1]} played`
      : "rounds with the named agent played";
  }
  let drill;
  let check;
  if (kind === "prepare") {
    drill = counterCallText(card);
    check = `Count ${population} where ${subject} appeared, and compare with ${counts} here. `
      + "Separately count those rounds where the counter was set before contact; "
      + "the shipped data does not measure counter execution.";
  } else if (family === "sector") {
    drill = `Cast from a second sector, or delay the cast, so the thrower angle in sector ${call.sector} is not pre-aimed every round.`;
    check = `Count ${population} with ${subject}, against rounds without one, in the next scrim block. Compare with ${counts} here.`;
  } else if (family === "operator") {
    drill = "Rotate the Operator holder or the first angle, so the defense setup is not read from the buy alone.";
    check = `Count ${population} with the Operator, and who held it, in the next scrim block. Compare with ${counts} here.`;
  } else {
    drill = `Vary whether ${subject} is used, and pair it with a second look when it is, so opponents cannot plan around it every round.`;
    check = `Count ${population} where ${subject} was used, against rounds where it was not, in the next scrim block. Compare with ${counts} here.`;
  }
  return { kind, call, family, drill, check };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    wilsonInterval, sectorOf, sectorFromTendency, rankCounterCalls,
    sectorDeltas, topOperatorHolder, COUNTER_CALL_SAMPLE_FLOOR,
    cardFamily, backedCount, evidenceGate, GATE_THRESHOLDS, practicePlan,
    counterCallText,
  };
}
