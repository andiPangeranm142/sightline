/**
 * SIGHTLINE: jsdom end-to-end smoke test (rebuilt 24 Nov 2026).
 * Serves docs/ over a local HTTP server, loads the page in jsdom with
 * real aggregates, and runs 38 assertions mirroring docs/TESTING.md §5.
 *
 * Usage: npm install   (once, in docs/tests/: installs jsdom)
 *        node smoke.js [port]   (default port 8901)
 */
"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");
const { JSDOM, VirtualConsole } = require("jsdom");

const DOCS = path.resolve(__dirname, "..");
const PORT = Number(process.argv[2] || 8901);

const MIME = {
  ".html": "text/html",
  ".css": "text/css",
  ".js": "text/javascript",
  ".json": "application/json",
};

// Expected values are derived from the aggregates on disk, never
// hardcoded: regenerating the pipeline with more series changes the
// coverage numbers, the sampled heatmap bins, and the card counts, but
// the page must still render exactly what the data says.
const META = JSON.parse(fs.readFileSync(path.join(DOCS, "data", "meta.json"), "utf8"));
const HEAT = JSON.parse(fs.readFileSync(path.join(DOCS, "data", "heatmaps.json"), "utf8"));
const ANTI = JSON.parse(fs.readFileSync(path.join(DOCS, "data", "anti-strat.json"), "utf8"));
const SCOUT = JSON.parse(fs.readFileSync(path.join(DOCS, "data", "self-scout.json"), "utf8"));
const fmt = (n) => Number(n).toLocaleString("en-US");
const SENTINELS_ID = (META.teams.find((t) => t.name === "Sentinels") || {}).id;
const C9_IDS = new Set(META.teams.filter((t) => t.name === "Cloud9" || t.name === "Cloud9 GC").map((t) => t.id));
// Filtered cast points for the default view (Sentinels / Ascent, all
// round-time buckets: the app excludes the "unknown" bucket by default).
const DEFAULT_POINTS = HEAT.filter((p) =>
  p.map === "Ascent" && p.team_id === SENTINELS_ID
  && ["0-20s", "20-40s", "40-60s", "60s+"].includes(p.round_time_bucket));
// Non-empty 20x20 bins (cell 50, last bin index 19): mirrors binPoints().
const DEFAULT_BINS = new Set(DEFAULT_POINTS.map((p) =>
  `${Math.min(19, Math.max(0, Math.floor(p.x / 50)))},${Math.min(19, Math.max(0, Math.floor(p.y / 50)))}`));

function serve() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const urlPath = decodeURIComponent(new URL(req.url, "http://x").pathname);
      const file = path.join(DOCS, urlPath === "/" ? "index.html" : urlPath);
      if (!file.startsWith(DOCS)) { res.writeHead(403); return res.end(); }
      fs.readFile(file, (err, buf) => {
        if (err) { res.writeHead(404); return res.end("not found"); }
        res.writeHead(200, { "Content-Type": MIME[path.extname(file)] || "application/octet-stream" });
        res.end(buf);
      });
    });
    server.listen(PORT, "127.0.0.1", () => resolve(server));
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const server = await serve();
  const jsErrors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => jsErrors.push(e));

  let passed = 0, failed = 0;
  const check = (name, cond, extra = "") => {
    if (cond) { passed++; console.log(`  PASS  ${name}`); }
    else { failed++; console.log(`  FAIL  ${name} ${extra}`); }
  };

  const dom = await JSDOM.fromURL(`http://127.0.0.1:${PORT}/`, {
    runScripts: "dangerously",
    resources: "usable",
    pretendToBeVisual: true,
    virtualConsole,
    beforeParse(window) {
      // jsdom has no fetch; give the page Node's fetch for data loading.
      // Node fetch cannot resolve relative URLs, so resolve them against
      // the document URL first (the app fetches "data/*.json").
      window.fetch = (input, init) => {
        const url = typeof input === "string"
          ? new URL(input, window.location.href).href
          : input;
        return fetch(url, init);
      };
    },
  });
  const { window } = dom;
  const { document } = window;
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  // Wait for the app to finish loading (max 20 s).
  const deadline = Date.now() + 20000;
  while ($("#app-main").hidden && Date.now() < deadline) await sleep(200);
  await sleep(300); // let any trailing renders settle
  if ($("#app-main").hidden) {
    console.log("  DIAG app did not initialize; error-state hidden =",
      $("#error-state").hidden, "; error-message =",
      JSON.stringify($("#error-message").textContent));
  }

  const fire = (el, type) => el.dispatchEvent(new window.Event(type, { bubbles: true }));

  // ---- 1-3: boot state -------------------------------------------------
  check("1. app loads with 0 JS errors", jsErrors.length === 0,
    jsErrors.map((e) => String(e && e.message || e)).join(" | "));
  check("2. error state hidden", $("#error-state").hidden === true);
  check("3. main visible", $("#app-main").hidden === false);

  // ---- 4-7: coverage header + badge ------------------------------------
  check(`4. coverage: ${fmt(META.series_count)} series`, $("#cov-series").textContent.trim() === fmt(META.series_count),
    `got "${$("#cov-series").textContent.trim()}"`);
  check(`5. coverage: ${fmt(META.games_count)} games`, $("#cov-games").textContent.trim() === fmt(META.games_count),
    `got "${$("#cov-games").textContent.trim()}"`);
  check(`6. coverage: ${fmt(META.rounds_count)} rounds`, $("#cov-rounds").textContent.trim() === fmt(META.rounds_count),
    `got "${$("#cov-rounds").textContent.trim()}"`);
  check("7. badge dates the GRID aggregates, no live claim", $("#data-source-badge").textContent.includes("GRID AGGREGATES - generated 6 Dec 2026"),
    `got "${$("#data-source-badge").textContent.trim()}"`);

  // ---- 8-11: filters ----------------------------------------------------
  check(`8. team filter: ${META.teams.length} teams`, $("#filter-team").options.length === META.teams.length,
    `got ${$("#filter-team").options.length}`);
  check(`9. default team Sentinels (${SENTINELS_ID})`, $("#filter-team").value === SENTINELS_ID,
    `got "${$("#filter-team").value}"`);
  check(`10. map filter: ${META.maps.length} maps`, $("#filter-map").options.length === META.maps.length,
    `got ${$("#filter-map").options.length}`);
  check("11. default map Ascent", $("#filter-map").value === "Ascent",
    `got "${$("#filter-map").value}"`);

  // ---- 12-15: heatmap (Sentinels / Ascent) ------------------------------
  const blobs = $$(".heat-blob", $("#heatmap-svg"));
  check(`12. heatmap renders ${DEFAULT_BINS.size} blobs (Sentinels/Ascent)`, blobs.length === DEFAULT_BINS.size,
    `got ${blobs.length}`);
  check(`13. evidence line shows n = ${fmt(DEFAULT_POINTS.length)} cast points`,
    $("#heatmap-evidence").textContent.includes(`n = ${fmt(DEFAULT_POINTS.length)}`),
    `got "${$("#heatmap-evidence").textContent.trim().slice(0, 80)}"`);
  check("14. top abilities listed", $("#top-abilities").children.length > 0,
    `got ${$("#top-abilities").children.length}`);
  check("15. map name label ASCENT",
    $(".map-name-label", $("#heatmap-svg")).textContent === "ASCENT",
    `got "${$(".map-name-label", $("#heatmap-svg")).textContent}"`);

  // ---- 16-18: operator profiler -----------------------------------------
  check("16. operator body visible", $("#operator-body").hidden !== true &&
    $("#operator-empty").hidden === true);
  check("17. operator profiler: 4 KPIs", $$(".kpi", $("#op-stats")).length === 4,
    `got ${$$(".kpi", $("#op-stats")).length}`);
  check("18. operator ownership bars present", $("#op-buychart").children.length > 0,
    `got ${$("#op-buychart").children.length}`);

  // ---- 19-20: anti-strat + scout card -----------------------------------
  const senAscentCards = ANTI.filter((c) => c.team_id === SENTINELS_ID && c.map === "Ascent").length;
  check(`19. anti-strat: ${senAscentCards} cards (Sentinels/Ascent)`,
    $$(".strat-card", $("#anti-strat-list")).length === senAscentCards,
    `got ${$$(".strat-card", $("#anti-strat-list")).length}`);
  check("20. scout card insights rendered", $("#scout-insights").children.length > 0,
    `got ${$("#scout-insights").children.length}`);

  // ---- 21-22: self-scout toggle -----------------------------------------
  $("#toggle-selfscout").checked = true;
  fire($("#toggle-selfscout"), "change");
  await sleep(100);
  check("21. self-scout toggle: title switches",
    $("#anti-strat-title").textContent.startsWith("Self-Scout"),
    `got "${$("#anti-strat-title").textContent}"`);
  const c9AscentCards = SCOUT.filter((c) => C9_IDS.has(c.team_id) && c.map === "Ascent").length;
  check(`22. self-scout: ${c9AscentCards} cards (C9/Ascent)`,
    $$(".strat-card", $("#anti-strat-list")).length === c9AscentCards,
    `got ${$$(".strat-card", $("#anti-strat-list")).length}`);
  $("#toggle-selfscout").checked = false;
  fire($("#toggle-selfscout"), "change");
  await sleep(100);

  // ---- 23-24: map switch to Haven ---------------------------------------
  $("#filter-map").value = "Haven";
  fire($("#filter-map"), "change");
  await sleep(100);
  check("23. map switch to Haven: label HAVEN",
    $(".map-name-label", $("#heatmap-svg")).textContent === "HAVEN",
    `got "${$(".map-name-label", $("#heatmap-svg")).textContent}"`);
  check("24. map switch to Haven: heatmap re-renders",
    $$(".heat-blob", $("#heatmap-svg")).length > 0,
    `got ${$$(".heat-blob", $("#heatmap-svg")).length}`);

  // ---- 25-26: map switch to Summit --------------------------------------
  $("#filter-map").value = "Summit";
  fire($("#filter-map"), "change");
  await sleep(100);
  check("25. map switch to Summit: label SUMMIT",
    $(".map-name-label", $("#heatmap-svg")).textContent === "SUMMIT",
    `got "${$(".map-name-label", $("#heatmap-svg")).textContent}"`);
  check("26. Summit: 7 zones", $$(".map-zone", $("#heatmap-svg")).length === 7,
    `got ${$$(".map-zone", $("#heatmap-svg")).length}`);

  // ---- 27: numbers mode (back on Ascent: Summit has 0 points) ---------
  $("#filter-map").value = "Ascent";
  fire($("#filter-map"), "change");
  await sleep(100);
  $("#heat-numbers").checked = true;
  fire($("#heat-numbers"), "change");
  await sleep(100);
  check("27. numbers mode renders cells",
    $$(".heat-cell", $("#heatmap-svg")).length > 0,
    `got ${$$(".heat-cell", $("#heatmap-svg")).length}`);

  // ---- 28-31: coach decision room (Sentinels on Ascent) -----------------
  check("28. decision room: Cloud9 vs Sentinels title",
    $("#decision-title").textContent.includes("Cloud9 vs Sentinels"),
    `got "${$("#decision-title").textContent}"`);
  check("29. decision room: three counter calls",
    $$(".counter-card").length === 3, `got ${$$(".counter-card").length}`);
  check("30. decision room: Wilson interval with numerator and denominator",
    /of \d+ rounds/.test($("#counter-calls").textContent)
      && $("#counter-calls").textContent.includes("Wilson 95% CI"),
    "missing evidence text");
  const sectorBtn = $("[data-highlight-sector]");
  if (sectorBtn) { sectorBtn.click(); await sleep(100); }
  check("31. decision room: sector highlight renders on opponent map",
    $$(".sector-highlight", $("#matchup-opp-svg")).length === 1,
    `got ${$$(".sector-highlight", $("#matchup-opp-svg")).length}`);

  // ---- 32-35: evidence readiness and practice order ---------------------
  check("32. readiness gate ready on Ascent with backed counts",
    $("#readiness-gate").textContent.includes("Ready to brief")
      && $("#readiness-gate").textContent.includes("5 of 5 cards backed"),
    `got "${$("#readiness-gate").textContent.trim().slice(0, 120)}"`);
  check("33. practice order alternates prepare and fix C9",
    $$(".practice-item--prepare").length === 3
      && $$(".practice-item--fix").length === 3
      && $("#practice-plan").textContent.includes("FIX C9"),
    `got ${$$(".practice-item").length} items`);
  check("34. map evidence matrix lists every map with a gate",
    $$("[data-readiness-map]").length === META.maps.length
      && $("#readiness-matrix").textContent.includes("Not enough evidence"),
    `got ${$$("[data-readiness-map]").length} map buttons`);
  $("[data-readiness-map='Haven']").click();
  await sleep(100);
  check("35. matrix map button loads that map everywhere",
    $("#filter-map").value === "Haven"
      && $("#readiness-context").textContent === "Haven",
    `got map "${$("#filter-map").value}"`);
  $("[data-readiness-map='Ascent']").click();
  await sleep(100);

  // ---- 36: team switch to Cloud9 ----------------------------------------
  $("#filter-team").value = "79";
  fire($("#filter-team"), "change");
  await sleep(100);
  check("36. team switch to Cloud9 updates context chip",
    $("#current-context").textContent.includes("Cloud9"),
    `got "${$("#current-context").textContent}"`);

  // ---- 37-38: final ------------------------------------------------------
  check("37. 0 JS errors after all interactions", jsErrors.length === 0,
    jsErrors.map((e) => String(e && e.message || e)).join(" | "));
  check(`38. coverage: ${fmt(META.events_processed)} events`, $("#cov-events").textContent.trim() === fmt(META.events_processed),
    `got "${$("#cov-events").textContent.trim()}"`);

  console.log(`\nResult: ${passed}/38 passed, ${failed} failed`);
  window.close();
  server.close();
  process.exit(failed ? 1 : 0);
}

main().catch((e) => { console.error("smoke test crashed:", e); process.exit(2); });
