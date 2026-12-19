"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const docs = path.join(__dirname, "..");
const app = fs.readFileSync(path.join(docs, "js/app.js"), "utf8");
const maps = fs.readFileSync(path.join(docs, "js/maps.js"), "utf8");
const decision = fs.readFileSync(path.join(docs, "js/decision.js"), "utf8");

function element() {
  const classes = new Set();
  return {
    hidden: false, value: "", checked: false, innerHTML: "", textContent: "",
    dataset: {}, attributes: {}, listeners: {},
    classList: {
      add: (name) => classes.add(name),
      toggle: (name, on) => on ? classes.add(name) : classes.delete(name),
      contains: (name) => classes.has(name),
    },
    setAttribute(name, value) { this.attributes[name] = String(value); },
    addEventListener(name, callback) { this.listeners[name] = callback; },
  };
}

function setup() {
  const elements = new Map();
  const buckets = ["0-20s", "20-40s", "40-60s", "60s+"].map((bucket) => {
    const btn = element();
    btn.dataset.bucket = bucket;
    btn.classList.add("active");
    return btn;
  });
  const document = {
    body: element(),
    addEventListener() {},
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, element());
      return elements.get(selector);
    },
    querySelectorAll(selector) { return selector === ".bucket-toggle" ? buckets : []; },
  };
  const context = vm.createContext({ document, window: { print() {} }, console });
  vm.runInContext(maps + "\n" + decision + "\n" + app, context);
  return { context, document, buckets };
}

test("fatal initialization leaves the main content hidden", async () => {
  const { context, document } = setup();
  context.loadAllData = async () => ({ datasets: {}, sources: {}, errors: [] });
  await vm.runInContext("init()", context);
  assert.equal(document.querySelector("#loading-state").hidden, true);
  assert.equal(document.querySelector("#app-main").hidden, true);
  assert.equal(document.querySelector("#error-state").hidden, false);
});

test("round time buttons expose their state after click and reset", () => {
  const { context, buckets } = setup();
  const html = fs.readFileSync(path.join(docs, "index.html"), "utf8");
  assert.equal((html.match(/class="bucket-toggle active"[^>]*aria-pressed="true"/g) || []).length, 4);
  vm.runInContext("renderAll = () => {}; wireEvents()", context);
  buckets[0].listeners.click();
  assert.equal(buckets[0].classList.contains("active"), false);
  assert.equal(buckets[0].attributes["aria-pressed"], "false");
  buckets[0].listeners.click();
  assert.equal(buckets[0].attributes["aria-pressed"], "true");
  buckets[0].listeners.click();
  vm.runInContext("resetFilters()", context);
  for (const btn of buckets) {
    assert.equal(btn.classList.contains("active"), true);
    assert.equal(btn.attributes["aria-pressed"], "true");
  }
});

test("dynamic names are escaped in generated markup", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'team'; state.map = '<map>';
    state.datasets = {
      meta: { teams: [{ id: 'team', name: '<team>' }], players: [] },
      operators: [], 'anti-strat': []
    };
    renderAntiStrat(); renderScoutCard();
  `, context);
  assert.match(document.querySelector("#anti-strat-list").innerHTML, /&lt;team&gt;/);
  assert.match(document.querySelector("#scout-insights").innerHTML, /&lt;team&gt;.*&lt;map&gt;/);
  assert.match(vm.runInContext("renderMapBase('<map>', 'hm')", context), /&lt;MAP&gt;/);
  vm.runInContext(`
    state.datasets.operators = [{ team_id: 'team', player_id: 'p', player_name: '<player>',
      maps: { '<map>': { setup_positions: [], rounds_with_operator: 1, operator_kills: 0 } } }];
    renderOperator();
  `, context);
  assert.match(document.querySelector("#op-handoff").innerHTML, /&lt;player&gt;.*&lt;team&gt;/);
});

test("switching teams clears a stale Operator profile and resolves within the active team", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'teamA'; state.map = 'Ascent';
    state.datasets = {
      meta: { teams: [
        { id: 'teamA', name: 'Team A' },
        { id: 'teamB', name: 'Team B' },
        { id: 'teamC', name: 'Team C' },
      ], players: [] },
      operators: [
        { team_id: 'teamA', player_id: 'p1', player_name: 'Op One',
          maps: { Ascent: { rounds_with_operator: 10, operator_kills: 5, rounds_played: 40,
            observed_ownership_by_round: { '1': 0.5 },
            setup_positions: [{ x: 100, y: 100, side: 'defense' }] } } },
        // Same player_id on another team: the lookup must resolve within
        // the active team, never across teams.
        { team_id: 'teamB', player_id: 'p1', player_name: 'Op One B',
          maps: { Ascent: { rounds_with_operator: 7, operator_kills: 3, rounds_played: 20,
            observed_ownership_by_round: { '1': 0.25 },
            setup_positions: [{ x: 200, y: 200, side: 'attack' }] } } },
      ],
      'anti-strat': [],
    };
    renderOperator();
  `, context);
  assert.equal(document.querySelector("#operator-empty").hidden, true);
  assert.equal(document.querySelector("#operator-body").hidden, false);
  assert.match(document.querySelector("#op-buychart-note").textContent,
    /held the Operator in 10 of 40 rounds played/);

  // Switch to Team B (same player_id, different profile): Team B's
  // profile must be shown, not Team A's.
  vm.runInContext(`
    state.teamId = 'teamB';
    syncOperatorPlayer();
    renderOperator();
  `, context);
  assert.equal(document.querySelector("#operator-empty").hidden, true);
  assert.match(document.querySelector("#op-buychart-note").textContent, /Op One B/);
  assert.match(document.querySelector("#op-buychart-note").textContent,
    /held the Operator in 7 of 20 rounds played/);

  // Switch to Team C (no Operator profiles): no stale profile survives.
  vm.runInContext(`
    state.teamId = 'teamC';
    syncOperatorPlayer();
    renderOperator();
  `, context);
  assert.equal(vm.runInContext("state.operatorPlayerId", context), null);
  assert.equal(document.querySelector("#operator-empty").hidden, false);
  assert.equal(document.querySelector("#operator-body").hidden, true);
  assert.match(document.querySelector("#operator-empty").textContent, /Team C/);
  assert.match(document.querySelector("#operator-player").innerHTML, /No Operator profile/);
});

test("empty-cast overlay stays hidden while landing zones are visible", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'team'; state.map = 'Ascent'; state.showLanding = true;
    state.datasets = {
      meta: { teams: [{ id: 'team', name: 'Team' }], players: [] },
      heatmaps: [],
      'landing-zones': [{ map: 'Ascent', team_id: 'team', ability: 'flash-drive',
        cast_x: 100, cast_y: 100, est_x: 200, est_y: 200, confidence: 0.61 }],
      operators: [], 'anti-strat': [],
    };
    renderHeatmap();
  `, context);
  assert.equal(document.querySelector("#heatmap-empty").hidden, true);
  // With landing zones off and still zero cast points, the overlay returns.
  vm.runInContext("state.showLanding = false; renderHeatmap();", context);
  assert.equal(document.querySelector("#heatmap-empty").hidden, false);
  const html = fs.readFileSync(path.join(docs, "index.html"), "utf8");
  assert.match(html, /Landing-zone estimates follow team and map only\. They are not filtered by player, agent, ability, side, or round time\./);
});

test("new schema keys render observed-ownership wording and numerator/denominator evidence", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'team'; state.map = 'Ascent';
    state.datasets = {
      meta: { teams: [{ id: 'team', name: 'Team' }], players: [] },
      operators: [{ team_id: 'team', player_id: 'p1', player_name: 'Op One',
        maps: { Ascent: { rounds_with_operator: 10, operator_kills: 5, rounds_played: 40,
          observed_ownership_by_round: { '1': 0.5, '2': 0.25 },
          setup_positions: [
            { x: 100, y: 100, side: 'defense' },
            { x: 200, y: 200, side: 'attack' },
            { x: 300, y: 300, side: 'defense' },
          ] } } }],
      'anti-strat': [{ team_id: 'team', map: 'Ascent', tendency: 'T',
        n: 29, numerator: 29, denominator: 32, frequency: 0.906, response: 'R' }],
      'self-scout': [],
    };
    renderOperator(); renderAntiStrat(); renderScoutCard();
  `, context);
  const note = document.querySelector("#op-buychart-note").textContent;
  assert.match(note, /Observed Operator ownership by round number/);
  assert.match(note, /held the Operator in 10 of 40 rounds played/);
  assert.doesNotMatch(note, /buy-rate/);
  const chart = document.querySelector("#op-buychart").innerHTML;
  assert.match(chart, /Round 1: 50% observed ownership/);
  assert.match(chart, /Round 2: 25% observed ownership/);
  assert.match(document.querySelector("#op-stats").innerHTML, /unique observed setup positions/);
  assert.match(document.querySelector("#anti-strat-list").innerHTML,
    /n = 29 of 32 rounds · 91%/);
  const scout = document.querySelector("#scout-insights").innerHTML;
  assert.match(scout, /n=29 of 32/);
  assert.match(scout, /held the Operator for 10 of 40 rounds \(5 kills\), setups observed in 3 positions \(2 defense, 1 attack\)/);
  assert.match(scout, /n=10 of 40/);
});

test("old schema keys fall back to observed-ownership wording and old evidence format", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'team'; state.map = 'Ascent';
    state.datasets = {
      meta: { teams: [{ id: 'team', name: 'Team' }], players: [] },
      operators: [{ team_id: 'team', player_id: 'p1', player_name: 'Op One',
        maps: { Ascent: { rounds_with_operator: 10, operator_kills: 5,
          buy_rate_by_round: { '1': 0.5 },
          setup_positions: [
            { x: 100, y: 100, side: 'defense' },
            { x: 200, y: 200, side: 'attack' },
            { x: 300, y: 300, side: 'defense' },
          ] } } }],
      'anti-strat': [{ team_id: 'team', map: 'Ascent', tendency: 'T',
        n: 29, frequency: 0.906, response: 'R' }],
      'self-scout': [],
    };
    renderOperator(); renderAntiStrat(); renderScoutCard();
  `, context);
  const note = document.querySelector("#op-buychart-note").textContent;
  assert.match(note, /Observed Operator ownership by round number/);
  assert.match(note, /held the Operator in 10 rounds/);
  assert.doesNotMatch(note, /of 40 rounds played/);
  assert.match(document.querySelector("#op-buychart").innerHTML,
    /Round 1: 50% observed ownership/);
  assert.match(document.querySelector("#anti-strat-list").innerHTML,
    /n = 29 rounds · frequency 91%/);
  const scout = document.querySelector("#scout-insights").innerHTML;
  assert.match(scout, /carried the Operator for 10 rounds \(5 kills\), setups observed in 3 positions \(2 defense, 1 attack\)/);
  assert.match(scout, /n=10/);
  assert.doesNotMatch(scout, /n=10 of/);
});

test("heatmap text alternative lists heat areas and landing zones and updates with filters", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'team'; state.map = 'Ascent'; state.showLanding = true;
    state.datasets = {
      meta: { teams: [{ id: 'team', name: 'Team' }], players: [] },
      heatmaps: [
        { map: 'Ascent', team_id: 'team', player_id: 'p1', agent: 'Sova', ability: 'recon-bolt', side: 'attack', round_time_bucket: '0-20s', x: 100, y: 100 },
        { map: 'Ascent', team_id: 'team', player_id: 'p1', agent: 'Sova', ability: 'recon-bolt', side: 'attack', round_time_bucket: '0-20s', x: 120, y: 110 },
        { map: 'Ascent', team_id: 'team', player_id: 'p2', agent: 'Sova', ability: 'shock-dart', side: 'defense', round_time_bucket: '20-40s', x: 800, y: 800 },
      ],
      'landing-zones': [
        { map: 'Ascent', team_id: 'team', ability: 'recon-bolt', cast_x: 100, cast_y: 100, est_x: 200, est_y: 200, confidence: 0.71 },
        { map: 'Ascent', team_id: 'team', ability: 'shock-dart', cast_x: 500, cast_y: 500, est_x: 935, est_y: 250, confidence: 0.62 },
      ],
      operators: [], 'anti-strat': [],
    };
    renderHeatmap();
  `, context);
  const alt = document.querySelector("#map-text-alt").innerHTML;
  assert.match(alt, /n = 3/);
  assert.match(alt, /Top heat areas/);
  assert.match(alt, /\(125, 125\)/); // binned centre of the two p1 points
  assert.match(alt, /Top landing zones/);
  assert.match(alt, /recon-bolt/);
  assert.match(alt, /ESTIMATE 71%/);
  assert.match(alt, /\(100, 100\) → \(200, 200\)/);
  assert.match(alt, /ESTIMATE 62%/);
  // The right-edge zone (est_x 935) must have its on-map label clamped
  // inside the 0–1000 viewport instead of overflowing it.
  assert.match(document.querySelector("#heatmap-svg").innerHTML,
    /<text x="922"[^>]*class="lz-label"[^>]*>ESTIMATE 62%<\/text>/);

  // Narrowing the player filter re-renders the table: the heat areas
  // follow the filter, while the zones (team + map only) stay put.
  vm.runInContext(`
    state.playerId = 'p2';
    renderHeatmap();
  `, context);
  const alt2 = document.querySelector("#map-text-alt").innerHTML;
  assert.notEqual(alt2, alt);
  assert.match(alt2, /n = 1/);
  assert.match(alt2, /\(825, 825\)/);
  assert.match(alt2, /ESTIMATE 71%/);

  // With landing zones off, the table says so instead of going silent.
  vm.runInContext(`
    state.playerId = 'all'; state.showLanding = false;
    renderHeatmap();
  `, context);
  assert.match(document.querySelector("#map-text-alt").innerHTML, /landing zones hidden \(toggle off\)/);

  const html = fs.readFileSync(path.join(docs, "index.html"), "utf8");
  assert.match(html, /id="map-text-alt"/);
  assert.match(html, /Map data as text/);
});

test("live regions announce loading, loaded, and error status", async () => {
  const { context, document } = setup();
  const names = ["meta", "heatmaps", "operators", "anti-strat", "self-scout", "landing-zones"];
  const datasets = Object.fromEntries(names.map((name) => [name,
    JSON.parse(fs.readFileSync(path.join(docs, "data", name + ".json"), "utf8")),
  ]));
  context.loadAllData = async () => ({ datasets, sources: { meta: "real" }, errors: [] });
  await vm.runInContext("init()", context);
  const series = Number(datasets.meta.series_count).toLocaleString("en-US");
  assert.match(document.querySelector("#status-live").textContent,
    new RegExp(`Scouting data loaded: ${series.replace(/,/g, ",")} series`));
  assert.equal(document.querySelector("#error-live").textContent, "");

  // Fatal load failure goes to the assertive region.
  const failed = setup();
  failed.context.loadAllData = async () => ({ datasets: {}, sources: {}, errors: [] });
  await vm.runInContext("init()", failed.context);
  assert.match(failed.document.querySelector("#error-live").textContent,
    /Error: scouting data could not be loaded\. Core data \(meta \/ heatmaps\) could not be loaded\./);
  assert.equal(failed.document.querySelector("#error-state").hidden, false);

  const html = fs.readFileSync(path.join(docs, "index.html"), "utf8");
  assert.match(html, /id="status-live"[^>]*role="status"[^>]*aria-live="polite"/);
  assert.match(html, /id="error-live"[^>]*role="alert"[^>]*aria-live="assertive"/);
});

test("Operator markers differ by shape as well as colour", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'team'; state.map = 'Ascent';
    state.datasets = {
      meta: { teams: [{ id: 'team', name: 'Team' }], players: [] },
      operators: [{ team_id: 'team', player_id: 'p1', player_name: 'Op One',
        maps: { Ascent: { rounds_with_operator: 10, operator_kills: 5, rounds_played: 40,
          observed_ownership_by_round: { '1': 0.5 },
          setup_positions: [
            { x: 100, y: 100, side: 'defense' },
            { x: 200, y: 200, side: 'attack' },
          ] } } }],
      'anti-strat': [], 'self-scout': [],
    };
    renderOperator();
  `, context);
  const svg = document.querySelector("#operator-svg").innerHTML;
  assert.match(svg, /data-marker-shape="circle"/);
  assert.match(svg, /data-marker-shape="diamond"/);
  assert.match(svg, /<polygon points="200,182 218,200 200,218 182,200" \/>/);
  assert.match(svg, /<circle cx="100" cy="100" r="16" \/>/);
  assert.match(svg, /<title>Operator setup, defense side<\/title>/);
  assert.match(svg, /<title>Operator setup, attack side<\/title>/);

  const html = fs.readFileSync(path.join(docs, "index.html"), "utf8");
  assert.match(html, /Defense setups \(circle\)/);
  assert.match(html, /Attack setups \(diamond\)/);
  const css = fs.readFileSync(path.join(docs, "css/style.css"), "utf8");
  assert.match(css, /\.op-setup--attack polygon/);
  assert.match(css, /\.legend-dot--atk \{[^}]*transform: rotate\(45deg\)/);
});

test("successful initialization and filter interactions render real aggregates", async () => {
  const { context, document, buckets } = setup();
  const names = ["meta", "heatmaps", "operators", "anti-strat", "self-scout", "landing-zones"];
  const datasets = Object.fromEntries(names.map((name) => [name,
    JSON.parse(fs.readFileSync(path.join(docs, "data", name + ".json"), "utf8")),
  ]));
  context.loadAllData = async () => ({ datasets, sources: { meta: "real" }, errors: [] });
  await vm.runInContext("init()", context);
  assert.equal(document.querySelector("#app-main").hidden, false);
  assert.equal(document.querySelector("#loading-state").hidden, true);
  assert.match(document.querySelector("#heatmap-svg").innerHTML, /map-name-label/);
  assert.match(document.querySelector("#heatmap-evidence").innerHTML, /n = /);
  buckets[0].listeners.click();
  assert.equal(buckets[0].attributes["aria-pressed"], "false");
  document.querySelector("#btn-reset").listeners.click();
  assert.equal(buckets[0].attributes["aria-pressed"], "true");
});
test("reset restores team, map, and both toggles to defaults", async () => {
  const { context, document } = setup();
  const names = ["meta", "heatmaps", "operators", "anti-strat", "self-scout", "landing-zones"];
  const datasets = Object.fromEntries(names.map((name) => [name,
    JSON.parse(fs.readFileSync(path.join(docs, "data", name + ".json"), "utf8")),
  ]));
  context.loadAllData = async () => ({ datasets, sources: { meta: "real" }, errors: [] });
  await vm.runInContext("init()", context);
  // Move away from the defaults every way the UI allows.
  vm.runInContext(`
    state.teamId = '79'; state.map = 'Haven';
    state.showLanding = false; state.selfScout = true;
    document.body.classList.toggle('self-scout-mode', true);
    resetFilters();
  `, context);
  assert.equal(vm.runInContext("state.teamId", context), "1079");
  assert.equal(vm.runInContext("state.map", context), "Ascent");
  assert.equal(vm.runInContext("state.showLanding", context), true);
  assert.equal(vm.runInContext("state.selfScout", context), false);
  assert.equal(document.querySelector("#filter-team").value, "1079");
  assert.equal(document.querySelector("#filter-map").value, "Ascent");
  assert.equal(document.querySelector("#toggle-landing").checked, true);
  assert.equal(document.querySelector("#toggle-selfscout").checked, false);
  assert.equal(document.body.classList.contains("self-scout-mode"), false);
  assert.equal(document.querySelector("#current-context").textContent, "Sentinels · Ascent");
});


test("Wilson interval brackets the frequency and rejects bad counts", () => {
  const { wilsonInterval } = require("../js/decision.js");
  const ci = wilsonInterval(34, 48);
  assert.ok(ci.low < 34 / 48 && ci.high > 34 / 48);
  assert.ok(ci.low > 0.55 && ci.low < 0.58, `low=${ci.low}`);
  assert.equal(wilsonInterval(5, 0), null);
  assert.equal(wilsonInterval(6, 5), null);
  const perfect = wilsonInterval(19, 19);
  assert.ok(perfect.high <= 1 && perfect.low > 0.8);
});

test("counter calls rank by Wilson lower bound and demote thin samples", () => {
  const { rankCounterCalls } = require("../js/decision.js");
  const cards = [
    { tendency: "Thin perfect", numerator: 5, denominator: 5, response: "r" },
    { tendency: "Strong backed", numerator: 34, denominator: 48, response: "r" },
    { tendency: "Sector play casts concentrated in sector B2 (44% of uses)", numerator: 33, denominator: 108, response: "r" },
    { tendency: "Broken", numerator: 9, denominator: 4, response: "r" },
  ];
  const calls = rankCounterCalls(cards, 3);
  assert.equal(calls.length, 3);
  assert.equal(calls[0].card.tendency, "Strong backed");
  assert.equal(calls[1].sector, "B2");
  assert.equal(calls[2].thin, true);
});

test("sector deltas use each sample as its own denominator", () => {
  const { sectorDeltas, sectorOf } = require("../js/decision.js");
  assert.equal(sectorOf(0, 0), "A1");
  assert.equal(sectorOf(999, 999), "E5");
  const deltas = sectorDeltas(
    [{ x: 10, y: 10 }, { x: 20, y: 20 }, { x: 900, y: 900 }],
    [{ x: 900, y: 900 }, { x: 910, y: 910 }, { x: 920, y: 920 }, { x: 10, y: 10 }],
  );
  const e5 = deltas.find((d) => d.sector === "E5");
  assert.equal(e5.nA, 1); assert.equal(e5.totalA, 3);
  assert.equal(e5.nB, 3); assert.equal(e5.totalB, 4);
  assert.ok(Math.abs(e5.delta - (0.75 - 1 / 3)) < 1e-9);
  assert.equal(deltas[0].sector, "E5");
});

test("decision room renders matchup, deltas, and three ordered calls", () => {
  const { context, document } = setup();
  vm.runInContext(`
    state.teamId = 'opp'; state.map = 'Ascent'; state.side = 'all';
    state.buckets = new Set(BUCKETS);
    state.datasets = {
      meta: { teams: [{ id: 'c9', name: 'Cloud9' }, { id: 'opp', name: 'Sentinels' }], players: [] },
      heatmaps: [
        { map: 'Ascent', team_id: 'c9', side: 'attack', round_time_bucket: '0-20s', x: 100, y: 100 },
        { map: 'Ascent', team_id: 'opp', side: 'attack', round_time_bucket: '0-20s', x: 300, y: 300 },
        { map: 'Ascent', team_id: 'opp', side: 'defense', round_time_bucket: '20-40s', x: 320, y: 310 },
      ],
      operators: [
        { team_id: 'c9', player_name: 'OXY', maps: { Ascent: { rounds_with_operator: 12, rounds_played: 59, operator_kills: 9, setup_positions: [{}] } } },
        { team_id: 'opp', player_name: 'zekken', maps: { Ascent: { rounds_with_operator: 9, rounds_played: 108, operator_kills: 8, setup_positions: [{}, {}] } } },
      ],
      'anti-strat': [
        { team_id: 'opp', map: 'Ascent', tendency: 'Omen uses Shrouded Step in 71% of attack rounds', numerator: 34, denominator: 48, frequency: 0.708, response: 'Vary tempo.' },
        { team_id: 'opp', map: 'Ascent', tendency: 'Razorvine casts concentrated in sector B2 (44% of uses)', numerator: 33, denominator: 108, frequency: 0.306, response: 'Pre-aim the sector.' },
        { team_id: 'opp', map: 'Ascent', tendency: 'Deadlock uses Gravnet in 100% of rounds', numerator: 19, denominator: 19, frequency: 1, response: 'Vary routes.' },
      ],
    };
    renderDecisionRoom();
  `, context);
  assert.match(document.querySelector("#decision-title").textContent, /Cloud9 vs Sentinels/);
  assert.match(document.querySelector("#matchup-c9-evidence").innerHTML, /n = 1/);
  assert.match(document.querySelector("#matchup-opp-evidence").innerHTML, /n = 2/);
  assert.match(document.querySelector("#matchup-c9-operator").innerHTML, /OXY.*12 of 59/);
  assert.match(document.querySelector("#sector-deltas").innerHTML, /B2/);
  const calls = document.querySelector("#counter-calls").innerHTML;
  assert.equal((calls.match(/CALL \d/g) || []).length, 3);
  assert.match(calls, /n = 34 of 48 rounds · 71% · nominal Wilson 95% CI/);
  assert.match(calls, /data-highlight-sector="B2"/);
  assert.match(calls, /ESTIMATE/);
  // Highlight state renders the sector box on the opponent map.
  vm.runInContext("state.highlightSector = 'B2'; renderDecisionRoom();", context);
  assert.match(document.querySelector("#matchup-opp-svg").innerHTML, /sector-highlight/);
});


test("ranking fills slots, keeps thin last, and empty samples give no delta", () => {
  const { rankCounterCalls, sectorDeltas, wilsonInterval } = require("../js/decision.js");
  const sector = (name, n, d) => ({
    tendency: `${name} casts concentrated in sector B2 (50% of uses)`,
    numerator: n, denominator: d, response: "r",
  });
  const many = rankCounterCalls([
    { tendency: "Ability", numerator: 20, denominator: 25, response: "r" },
    sector("One", 10, 40), sector("Two", 9, 40), sector("Three", 8, 40),
  ], 3);
  assert.equal(many.length, 3);
  const thinMix = rankCounterCalls([
    { tendency: "Thin", numerator: 5, denominator: 5, response: "r" },
    { tendency: "Backed", numerator: 20, denominator: 30, response: "r" },
    sector("Spatial", 33, 108),
  ], 3);
  assert.equal(thinMix[2].thin, true);
  assert.deepEqual(sectorDeltas([], [{ x: 10, y: 10 }]), []);
  assert.deepEqual(sectorDeltas([{ x: 10, y: 10 }], []), []);
  assert.equal(wilsonInterval(1.5, 10), null);
  assert.equal(wilsonInterval(5, 10, -1), null);
  assert.equal(wilsonInterval(5, 10, NaN), null);
});
