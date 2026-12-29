/**
 * SIGHTLINE: scouting console application logic.
 * Vanilla JS, no dependencies. All insight claims render with their
 * sample size (n) and frequency, evidence-first, no insight without proof.
 */
"use strict";

/* ------------------------------------------------------------------ */
/* State                                                               */
/* ------------------------------------------------------------------ */

const state = {
  datasets: null,
  sources: {},
  // filters (teamId resolved from loaded data in resolveDefaults())
  teamId: null,
  map: "Ascent",
  playerId: "all",
  agent: "all",
  ability: "all",
  side: "all",
  buckets: new Set(["0-20s", "20-40s", "40-60s", "60s+"]),
  heatMode: "gradient", // "gradient" | "numbers"
  showLanding: true,
  selfScout: false,
  operatorPlayerId: null, // resolved to first Operator profile on render
  highlightSector: null, // sector highlighted from a counter call
};

const BUCKETS = ["0-20s", "20-40s", "40-60s", "60s+"];

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function pct(f) { return Math.round(f * 100) + "%"; }

/**
 * Tendency headline for display. Sector cards carry a conditional
 * share in their stored text (share among rounds with the cast),
 * while the shipped numerator and denominator count all team rounds.
 * The conditional denominator is not shipped, so the conditional
 * percentage is not shown; the evidence line states the real counts.
 */
function cleanTendency(tendency) {
  return String(tendency || "").replace(/ \(\d+% of uses\)$/, "");
}

function teamName(id) {
  const t = (state.datasets.meta.teams || []).find((x) => x.id === id);
  return t ? t.name : id;
}

function playerName(id) {
  const p = (state.datasets.meta.players || []).find((x) => x.id === id);
  return p ? p.name : id;
}

function fmtNum(n) { return Number(n).toLocaleString("en-US"); }

/** "2026-11-22T23:32:20Z" -> "22 Nov 2026, 23:32 UTC" (same instant). */
const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function fmtDate(iso) {
  const d = new Date(iso);
  if (!iso || Number.isNaN(d.getTime())) return iso || "n/a";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getUTCDate()} ${MONTHS_SHORT[d.getUTCMonth()]} ${d.getUTCFullYear()}, `
    + `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}

/* ------------------------------------------------------------------ */
/* Boot                                                                */
/* ------------------------------------------------------------------ */

document.addEventListener("DOMContentLoaded", init);

async function init() {
  showLoading(true);
  announceStatus("Loading scouting aggregates…");
  try {
    const { datasets, sources, errors } = await loadAllData();
    state.datasets = datasets;
    state.sources = sources;
    if (!datasets.meta || !datasets.heatmaps) {
      throw new Error("Core data (meta / heatmaps) could not be loaded.");
    }
    resolveDefaults();
    if (errors.length) renderDataErrors(errors);
    buildFilterOptions();
    wireEvents();
    renderAll();
    showLoading(false);
    renderSourceBadge();
    announceStatus(`Scouting data loaded: ${fmtNum(datasets.meta.series_count)} series, `
      + `${fmtNum(datasets.meta.games_count)} games, ${fmtNum(datasets.meta.rounds_count)} rounds.`);
  } catch (e) {
    $("#loading-state").hidden = true;
    $("#app-main").hidden = true;
    renderFatalError(e.message);
    announceStatus("Error: scouting data could not be loaded. " + e.message, true);
  }
}

/**
 * Announce a status change to screen readers. Loading/loaded updates go
 * to the polite region; errors go to the assertive region so they are
 * read out immediately.
 */
function announceStatus(message, assertive) {
  const el = $(assertive ? "#error-live" : "#status-live");
  if (el) el.textContent = message;
}

/**
 * Resolve filter defaults from the loaded data (never hardcode team ids:
 * real GRID ids differ from mock ids). Prefers Sentinels as the default
 * opponent for the demo narrative; falls back to the first team.
 */
function resolveDefaults() {
  const meta = state.datasets.meta;
  const teams = meta.teams || [];
  const sen = teams.find((t) => t.name === "Sentinels");
  if (!teams.some((t) => t.id === state.teamId)) {
    state.teamId = sen ? sen.id : (teams[0] && teams[0].id);
  }
  if (!meta.maps.some((m) => m.name === state.map)) {
    state.map = meta.maps[0].name;
  }
}

/** Team ids for Cloud9 + Cloud9 GC, derived from meta by name. */
function c9TeamIds() {
  return new Set((state.datasets.meta.teams || [])
    .filter((t) => t.name === "Cloud9" || t.name === "Cloud9 GC")
    .map((t) => t.id));
}

function showLoading(on) {
  $("#loading-state").hidden = !on;
  $("#app-main").hidden = on;
}

function renderFatalError(msg) {
  const el = $("#error-state");
  el.hidden = false;
  $("#error-message").textContent = msg;
}

function renderDataErrors(errors) {
  const el = $("#data-errors");
  el.hidden = false;
  el.innerHTML = "<strong>Some data failed to load:</strong> "
    + errors.map((e) => esc(e.file) + ".json").join(", ")
    + ". Affected panels show an empty state.";
  announceStatus("Warning: some data failed to load ("
    + errors.map((e) => e.file + ".json").join(", ")
    + "). Affected panels show an empty state.");
}

function renderSourceBadge() {
  const anyMock = Object.values(state.sources).includes("mock");
  const badge = $("#data-source-badge");
  if (anyMock) {
    badge.textContent = "DATA: MOCK (pipeline aggregates not available yet)";
    badge.classList.add("badge--mock");
  } else {
    const generated = state.datasets.meta && state.datasets.meta.generated_at;
    const day = generated ? new Date(generated) : null;
    const stamp = day && !Number.isNaN(day.getTime())
      ? day.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
      : null;
    badge.textContent = stamp
      ? `DATA: GRID AGGREGATES - generated ${stamp}, not a live feed`
      : "DATA: GRID AGGREGATES - shipped snapshot, not a live feed";
    badge.classList.add("badge--live");
  }
}

/* ------------------------------------------------------------------ */
/* Filters                                                             */
/* ------------------------------------------------------------------ */

function buildFilterOptions() {
  const meta = state.datasets.meta;

  // Team select (opponent teams + C9 for self-scout context)
  const teamSel = $("#filter-team");
  teamSel.innerHTML = meta.teams.map((t) =>
    `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join("");
  teamSel.value = state.teamId;

  // Map select
  const mapSel = $("#filter-map");
  mapSel.innerHTML = meta.maps.map((m) =>
    `<option value="${esc(m.name)}">${esc(m.name)}</option>`).join("");
  mapSel.value = state.map;

  rebuildPlayerOptions();
  rebuildAbilityOptions();
  renderCoverage();
}

function rebuildPlayerOptions() {
  const meta = state.datasets.meta;
  const players = meta.players.filter((p) => p.team_id === state.teamId);
  const sel = $("#filter-player");
  sel.innerHTML = `<option value="all">All players</option>` + players.map((p) =>
    `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  if (!players.some((p) => p.id === state.playerId)) state.playerId = "all";
  sel.value = state.playerId;
}

function rebuildAbilityOptions() {
  const pts = state.datasets.heatmaps;
  const agents = [...new Set(pts.map((p) => p.agent))].sort();
  const abilities = [...new Set(pts.map((p) => p.ability))].sort();
  const agentSel = $("#filter-agent");
  agentSel.innerHTML = `<option value="all">All agents</option>` + agents.map((a) =>
    `<option value="${esc(a)}">${esc(a)}</option>`).join("");
  agentSel.value = state.agent;
  const abSel = $("#filter-ability");
  abSel.innerHTML = `<option value="all">All abilities</option>` + abilities.map((a) =>
    `<option value="${esc(a)}">${esc(a)}</option>`).join("");
  abSel.value = state.ability;
}

function wireEvents() {
  $("#filter-team").addEventListener("change", (e) => {
    state.teamId = e.target.value;
    state.highlightSector = null;
    rebuildPlayerOptions();
    syncOperatorPlayer();
    renderAll();
  });
  $("#filter-map").addEventListener("change", (e) => {
    state.map = e.target.value;
    state.highlightSector = null;
    renderAll();
  });
  $("#filter-player").addEventListener("change", (e) => { state.playerId = e.target.value; renderAll(); });
  $("#filter-agent").addEventListener("change", (e) => { state.agent = e.target.value; renderAll(); });
  $("#filter-ability").addEventListener("change", (e) => { state.ability = e.target.value; renderAll(); });
  $("#filter-side").addEventListener("change", (e) => { state.side = e.target.value; renderAll(); });

  $$(".bucket-toggle").forEach((btn) => {
    btn.addEventListener("click", () => {
      const b = btn.dataset.bucket;
      if (state.buckets.has(b)) state.buckets.delete(b); else state.buckets.add(b);
      btn.classList.toggle("active", state.buckets.has(b));
      btn.setAttribute("aria-pressed", String(state.buckets.has(b)));
      renderAll();
    });
  });

  $$("input[name='heat-mode']").forEach((r) => {
    r.addEventListener("change", () => { state.heatMode = r.value; renderHeatmap(); });
  });

  $("#toggle-landing").addEventListener("change", (e) => {
    state.showLanding = e.target.checked;
    renderHeatmap();
  });

  $("#toggle-selfscout").addEventListener("change", (e) => {
    state.selfScout = e.target.checked;
    document.body.classList.toggle("self-scout-mode", state.selfScout);
    renderAntiStrat();
    renderScoutCard();
  });

  $("#operator-player").addEventListener("change", (e) => {
    state.operatorPlayerId = e.target.value;
    renderOperator();
  });

  $("#counter-calls").addEventListener("click", (e) => {
    const sectorBtn = e.target.closest("[data-highlight-sector]");
    if (sectorBtn) {
      const sector = sectorBtn.dataset.highlightSector;
      state.highlightSector = state.highlightSector === sector ? null : sector;
      renderDecisionRoom();
      const next = $(`[data-highlight-sector="${sector}"]`);
      if (next) next.focus();
      return;
    }
    const evidenceBtn = e.target.closest("[data-evidence-toggle]");
    if (evidenceBtn) {
      const drawer = document.getElementById(evidenceBtn.dataset.evidenceToggle);
      if (drawer) {
        drawer.hidden = !drawer.hidden;
        evidenceBtn.setAttribute("aria-expanded", String(!drawer.hidden));
      }
    }
  });
  $("#readiness-matrix").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-readiness-map]");
    if (!btn) return;
    state.map = btn.dataset.readinessMap;
    state.highlightSector = null;
    $("#filter-map").value = state.map;
    renderAll();
    announceStatus(`Map loaded: ${state.map}. Evidence gate: ${GATE_OVERALL_LABEL[matchupEvidence(state.map).gate.overall]}.`);
    const next = $(`[data-readiness-map="${state.map}"]`);
    if (next) next.focus();
  });
  $("#btn-print").addEventListener("click", () => window.print());
  $("#btn-reset").addEventListener("click", resetFilters);
}

function resetFilters() {
  // Restore the same defaults resolveDefaults() picks at boot: Sentinels
  // (or the first team) on Ascent, all players/agents/abilities, both
  // sides, all round-time buckets, gradient heatmap, landing zones on,
  // self-scout off. Previously only the player/agent/ability/side/bucket
  // state was reset, so Reset left the team, map, and both toggles wherever
  // the user had put them.
  const meta = state.datasets && state.datasets.meta;
  if (meta) {
    const teams = meta.teams || [];
    const sen = teams.find((t) => t.name === "Sentinels");
    state.teamId = sen ? sen.id : (teams[0] && teams[0].id);
    state.map = (meta.maps || []).some((m) => m.name === "Ascent")
      ? "Ascent" : ((meta.maps || [])[0] || {}).name || state.map;
  }
  state.playerId = "all"; state.agent = "all"; state.ability = "all";
  state.side = "all"; state.buckets = new Set(BUCKETS);
  state.heatMode = "gradient";
  state.showLanding = true;
  state.selfScout = false;
  state.highlightSector = null;
  document.body.classList.toggle("self-scout-mode", false);
  if (meta) {
    $("#filter-team").value = state.teamId;
    $("#filter-map").value = state.map;
    rebuildPlayerOptions();
    syncOperatorPlayer();
  }
  $("#filter-player").value = "all";
  $("#filter-agent").value = "all";
  $("#filter-ability").value = "all";
  $("#filter-side").value = "all";
  $$(".bucket-toggle").forEach((b) => {
    b.classList.add("active");
    b.setAttribute("aria-pressed", "true");
  });
  $("#heat-gradient").checked = true;
  $("#toggle-landing").checked = true;
  $("#toggle-selfscout").checked = false;
  renderAll();
}

function syncOperatorPlayer() {
  const ops = (state.datasets.operators || []).filter((o) => o.team_id === state.teamId);
  if (!ops.length) {
    // No Operator profile on the new team: drop the previous team's
    // selection instead of letting it survive into the new context.
    state.operatorPlayerId = null;
    return;
  }
  if (!ops.some((o) => o.player_id === state.operatorPlayerId)) {
    state.operatorPlayerId = ops[0].player_id;
  }
}

/* ------------------------------------------------------------------ */
/* Coverage header                                                     */
/* ------------------------------------------------------------------ */

function renderCoverage() {
  const m = state.datasets.meta;
  $("#cov-series").textContent = fmtNum(m.series_count);
  $("#cov-games").textContent = fmtNum(m.games_count);
  $("#cov-rounds").textContent = fmtNum(m.rounds_count);
  $("#cov-events").textContent = fmtNum(m.events_processed);
  $("#meta-generated").textContent = "Aggregates: " + fmtDate(m.generated_at);
}

/* ------------------------------------------------------------------ */
/* Heatmap                                                             */
/* ------------------------------------------------------------------ */

function filteredPoints() {
  return state.datasets.heatmaps.filter((p) =>
    p.map === state.map
    && p.team_id === state.teamId
    && (state.playerId === "all" || p.player_id === state.playerId)
    && (state.agent === "all" || p.agent === state.agent)
    && (state.ability === "all" || p.ability === state.ability)
    && (state.side === "all" || p.side === state.side)
    && state.buckets.has(p.round_time_bucket));
}

/** Bin points into a 20x20 grid; returns [{cx, cy, n}] for non-empty cells. */
function binPoints(points, cellSize) {
  // The grid spans 0-1000, so the last valid bin index is
  // (1000 / cellSize) - 1: a point at exactly 1000 belongs in the last
  // cell, not in a phantom cell centred at 1025, off the map.
  const lastBin = Math.floor(1000 / cellSize) - 1;
  const bins = new Map();
  for (const p of points) {
    const bx = Math.min(lastBin, Math.max(0, Math.floor(p.x / cellSize)));
    const by = Math.min(lastBin, Math.max(0, Math.floor(p.y / cellSize)));
    const key = bx + "," + by;
    bins.set(key, (bins.get(key) || 0) + 1);
  }
  return Array.from(bins.entries()).map(([key, n]) => {
    const [bx, by] = key.split(",").map(Number);
    return { cx: bx * cellSize + cellSize / 2, cy: by * cellSize + cellSize / 2, n };
  });
}

function renderHeatmap() {
  const svg = $("#heatmap-svg");
  const points = filteredPoints();
  // Landing zones follow team + map only (not the cast-point filters), so
  // the "no cast points" overlay must not cover the map while zones are
  // visible, so hide it whenever zones exist for this team+map.
  const zones = state.showLanding
    ? (state.datasets["landing-zones"] || []).filter((z) =>
      z.map === state.map && z.team_id === state.teamId)
    : [];
  const empty = $("#heatmap-empty");
  empty.hidden = points.length > 0 || zones.length > 0;

  let markup = renderMapBase(state.map, "hm");

  if (points.length) {
    const CELL = 50; // 20x20 grid over 0-1000
    const bins = binPoints(points, CELL);
    const maxN = Math.max.apply(null, bins.map((b) => b.n));
    if (state.heatMode === "gradient") {
      // Radial-gradient blobs (soft falloff) + staggered entrance.
      // Radius is slightly larger than before because the gradient fades
      // to transparent at the edge; intensity encoding (t, alpha) is
      // unchanged, as are the low/mid/high thresholds.
      bins.forEach((b, i) => {
        const t = b.n / maxN; // 0..1 intensity
        const r = 30 + t * 54;
        const alpha = 0.18 + t * 0.62;
        const tier = t > 0.66 ? "high" : t > 0.33 ? "mid" : "low";
        const delay = Math.min(i * 14, 500);
        markup += `<circle cx="${b.cx}" cy="${b.cy}" r="${r}" fill="url(#hm-heat-${tier})" fill-opacity="${alpha.toFixed(2)}" class="heat-blob" style="animation-delay:${delay}ms" />`;
      });
    } else {
      // Hard numbers: cell counts as labels
      bins.forEach((b, i) => {
        const t = b.n / maxN;
        const alpha = 0.15 + t * 0.55;
        const delay = Math.min(i * 14, 500);
        markup += `<rect x="${b.cx - CELL / 2}" y="${b.cy - CELL / 2}" width="${CELL}" height="${CELL}" fill="#ff7a5c" fill-opacity="${alpha.toFixed(2)}" class="heat-cell" style="animation-delay:${delay}ms" />`;
        markup += `<text x="${b.cx}" y="${b.cy + 5}" class="heat-count" text-anchor="middle" style="animation-delay:${delay}ms">${b.n}</text>`;
      });
    }
    // Individual cast dots (subtle, always on top)
    for (const p of points) {
      markup += `<circle cx="${p.x}" cy="${p.y}" r="3.5" class="cast-dot" />`;
    }
  }

  // Landing zones (estimates, always labelled as such). On-map text
  // labels are capped at the top 4 by confidence and skipped when their
  // box would overlap an already-placed label, so ESTIMATE labels never
  // pile into unreadable stacks. Every zone still renders its circle +
  // dashed line, and a <title> tooltip carries the ability + ESTIMATE
  // confidence on hover.
  $("#legend-lz").hidden = !state.showLanding;
  $("#landing-zone-note").hidden = !state.showLanding;
  if (state.showLanding) {
    const MAX_LABELS = 4;
    const HALF_W = 88, TOP = 22, BOTTOM = 20; // label box around est point
    // On-map labels are centre-anchored text: clamp the label x so the
    // text never runs past the map edge (e.g. an ESTIMATE label at
    // est_x ~936 on Haven was clipped by the SVG viewport).
    const LABEL_HALF_W = 78; // approx. half the rendered "ESTIMATE 100%"
    const clampLabelX = (x) => Math.min(1000 - LABEL_HALF_W, Math.max(LABEL_HALF_W, x));
    const placed = [];
    const labeled = new Set();
    const byConfidence = zones.slice().sort((a, b) => b.confidence - a.confidence);
    for (const z of byConfidence) {
      if (labeled.size >= MAX_LABELS) break;
      const labelY = Math.max(22, z.est_y - 42);
      const labelX = clampLabelX(z.est_x);
      const box = {
        x0: labelX - HALF_W, x1: labelX + HALF_W,
        y0: labelY - TOP, y1: z.est_y + BOTTOM,
      };
      const collides = placed.some((p) =>
        box.x0 < p.x1 && box.x1 > p.x0 && box.y0 < p.y1 && box.y1 > p.y0);
      if (!collides) { placed.push(box); labeled.add(z); }
    }
    for (const z of zones) {
      const labelY = Math.max(22, z.est_y - 42);
      const labelX = clampLabelX(z.est_x);
      markup += `<g class="lz"><title>${esc(z.ability)}: ESTIMATE ${pct(z.confidence)} (estimate, not a measured position)</title>`;
      markup += `<line x1="${z.cast_x}" y1="${z.cast_y}" x2="${z.est_x}" y2="${z.est_y}" class="lz-line" />`;
      markup += `<circle cx="${z.cast_x}" cy="${z.cast_y}" r="7" class="lz-cast" />`;
      markup += `<circle cx="${z.est_x}" cy="${z.est_y}" r="34" class="lz-zone" />`;
      if (labeled.has(z)) {
        markup += `<text x="${labelX}" y="${labelY}" class="lz-label" text-anchor="middle">ESTIMATE ${pct(z.confidence)}</text>`;
        markup += `<text x="${labelX}" y="${z.est_y + 4}" class="lz-label-sub" text-anchor="middle">${esc(z.ability)}</text>`;
      }
      markup += `</g>`;
    }
  }

  svg.innerHTML = markup;

  // Evidence line
  const totalForMap = state.datasets.heatmaps.filter((p) =>
    p.map === state.map && p.team_id === state.teamId).length;
  $("#heatmap-evidence").innerHTML = points.length
    ? `<strong>n = ${fmtNum(points.length)}</strong> cast points shown out of ${fmtNum(totalForMap)} points for ${esc(teamName(state.teamId))} on ${esc(state.map)} (active filters).`
    : `No cast points for these filters. Loosen the filters or pick another map/team.`;

  // Top-ability breakdown (evidence table)
  renderTopAbilities(points);

  // Text alternative for the map (screen readers + no-graphics reading)
  renderMapTextAlternative(points, zones);
}

/**
 * Text alternative for the heatmap and landing zones: the top heat cells
 * (grid centre + cast count + share) and the top landing zones (ability,
 * ESTIMATE confidence as text, cast → estimated-landing coordinates).
 * Rebuilt on every heatmap render, so it always matches the active
 * filters. Coordinates are the 0-1000 map grid.
 */
function renderMapTextAlternative(points, zones) {
  const el = $("#map-text-alt");
  if (!el) return;
  const total = points.length;
  const team = esc(teamName(state.teamId));
  const map = esc(state.map);
  let html = `<p class="text-alt-summary"><strong>n = ${fmtNum(total)}</strong> cast points shown `
    + `for ${team} on ${map} (active filters)`;
  if (state.showLanding) {
    html += ` · <strong>${fmtNum(zones.length)}</strong> landing zones estimated.`;
  } else {
    html += ` · landing zones hidden (toggle off).`;
  }
  html += `</p>`;

  if (!total && !zones.length) {
    html += `<p class="muted">No cast points or landing zones for these filters. `
      + `loosen the filters or pick another map/team.</p>`;
    el.innerHTML = html;
    return;
  }

  if (total) {
    const bins = binPoints(points, 50).sort((a, b) => b.n - a.n).slice(0, 5);
    html += `<table class="text-alt-table"><caption>Top heat areas (active filters)</caption>`
      + `<thead><tr><th scope="col">Area (map grid centre)</th>`
      + `<th scope="col">Cast points</th><th scope="col">Share</th></tr></thead><tbody>`
      + bins.map((b) =>
        `<tr><td>(${Math.round(b.cx)}, ${Math.round(b.cy)})</td>`
        + `<td>${fmtNum(b.n)}</td><td>${pct(b.n / total)}</td></tr>`).join("")
      + `</tbody></table>`;
  }

  if (zones.length) {
    const topZones = zones.slice().sort((a, b) => b.confidence - a.confidence).slice(0, 5);
    html += `<table class="text-alt-table"><caption>Top landing zones (estimates, not measured positions)</caption>`
      + `<thead><tr><th scope="col">Ability</th><th scope="col">Confidence</th>`
      + `<th scope="col">Cast point → estimated landing</th></tr></thead><tbody>`
      + topZones.map((z) =>
        `<tr><td>${esc(z.ability)}</td><td>ESTIMATE ${pct(z.confidence)}</td>`
        + `<td>(${Math.round(z.cast_x)}, ${Math.round(z.cast_y)}) → (${Math.round(z.est_x)}, ${Math.round(z.est_y)})</td></tr>`).join("")
      + `</tbody></table>`;
    if (zones.length > 5) {
      html += `<p class="muted small">Showing the top 5 of ${fmtNum(zones.length)} estimated zones for ${team} on ${map}.</p>`;
    }
  } else if (state.showLanding) {
    html += `<p class="muted">No landing zones estimated for ${team} on ${map}.</p>`;
  }

  el.innerHTML = html;
}

function renderTopAbilities(points) {
  const counts = new Map();
  for (const p of points) {
    const k = p.agent + " - " + p.ability;
    counts.set(k, (counts.get(k) || 0) + 1);
  }
  const rows = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]).slice(0, 5);
  const el = $("#top-abilities");
  if (!rows.length) {
    el.innerHTML = `<p class="muted">No data for these filters.</p>`;
    return;
  }
  const total = points.length;
  el.innerHTML = rows.map(([label, n], i) =>
    `<div class="stat-row"><span class="stat-rank">${i + 1}</span><span>${esc(label)}</span>`
    + `<span class="stat-bar"><i style="width:${Math.round((n / total) * 100)}%"></i></span>`
    + `<span class="stat-n">n=${n} · ${pct(n / total)}</span></div>`).join("");
}


/* ------------------------------------------------------------------ */
/* Coach Decision Room                                                 */
/* ------------------------------------------------------------------ */

function cloud9Team() {
  const teams = state.datasets.meta.teams || [];
  return teams.find((t) => t.name === "Cloud9") || null;
}

function matchupPoints(teamId) {
  return state.datasets.heatmaps.filter((p) =>
    p.map === state.map
    && p.team_id === teamId
    && (state.side === "all" || p.side === state.side)
    && state.buckets.has(p.round_time_bucket));
}

function matchupHeatMarkup(points, uid, highlightSector, sharedMaxN) {
  let markup = renderMapBase(state.map, uid);
  if (points.length) {
    const bins = binPoints(points, 50);
    const maxN = sharedMaxN || Math.max.apply(null, bins.map((b) => b.n));
    for (const b of bins) {
      const t = b.n / maxN;
      const tier = t > 0.66 ? "high" : t > 0.33 ? "mid" : "low";
      markup += `<circle cx="${b.cx}" cy="${b.cy}" r="${30 + t * 54}" fill="url(#${uid}-heat-${tier})" fill-opacity="${(0.18 + t * 0.62).toFixed(2)}" class="heat-blob" />`;
    }
    for (const p of points) {
      markup += `<circle cx="${p.x}" cy="${p.y}" r="3.5" class="cast-dot" />`;
    }
  }
  if (highlightSector) {
    const col = "ABCDE".indexOf(highlightSector[0]);
    const row = Number(highlightSector[1]) - 1;
    markup += `<rect x="${col * 200}" y="${row * 200}" width="200" height="200" class="sector-highlight" />`
      + `<text x="${col * 200 + 100}" y="${row * 200 + 52}" class="sector-highlight-label" text-anchor="middle">${esc(highlightSector)}</text>`;
  }
  return markup;
}

function operatorHolderLine(teamId, teamLabel) {
  const holder = topOperatorHolder(state.datasets.operators || [], teamId, state.map);
  if (!holder) {
    return `No Operator holder recorded for ${esc(teamLabel)} on ${esc(state.map)} (n=0).`;
  }
  const rounds = holder.roundsPlayed != null
    ? `${fmtNum(holder.roundsWithOperator)} of ${fmtNum(holder.roundsPlayed)} rounds`
    : `${fmtNum(holder.roundsWithOperator)} rounds`;
  return `Operator holder: <strong>${esc(holder.playerName)}</strong>, held it in ${rounds}`
    + `${holder.roundsPlayed != null ? ` (n = ${fmtNum(holder.roundsPlayed)} rounds played)` : ""}, `
    + `${fmtNum(holder.operatorKills)} Operator kills, ${fmtNum(holder.setups)} observed setup positions. `
    + `Operator evidence covers the map, not the side filter.`;
}

function renderDecisionRoom() {
  const c9 = cloud9Team();
  const opponentName = teamName(state.teamId);
  const sideLabel = state.side === "all" ? "Attack + Defense"
    : state.side === "attack" ? "Attack" : "Defense";
  $("#decision-title").textContent =
    `Coach Decision Room: Cloud9 vs ${opponentName} · ${state.map}`;
  $("#decision-context").textContent = `${state.map} · ${sideLabel}`;

  const mirror = $("#decision-mirror");
  const isMirror = !c9 || c9.id === state.teamId;
  mirror.hidden = !isMirror;
  if (isMirror) {
    mirror.textContent = c9
      ? "Cloud9 is selected as the opponent, so this is a mirror view. Pick another opponent team to compare two different rosters."
      : "No Cloud9 team record is present in this dataset, so the matchup side is empty.";
  }

  const c9Points = c9 ? matchupPoints(c9.id) : [];
  const oppPoints = matchupPoints(state.teamId);
  $("#matchup-c9-label").textContent = `Cloud9 · ${state.map} · ${sideLabel}`;
  $("#matchup-opp-label").textContent = `${opponentName} · ${state.map} · ${sideLabel}`;
  const sharedMaxN = Math.max(1,
    ...binPoints(c9Points, 50).map((b) => b.n),
    ...binPoints(oppPoints, 50).map((b) => b.n));
  $("#matchup-c9-svg").innerHTML = matchupHeatMarkup(c9Points, "mu-c9", null, sharedMaxN);
  $("#matchup-opp-svg").innerHTML =
    matchupHeatMarkup(oppPoints, "mu-opp", state.highlightSector, sharedMaxN);
  $("#matchup-c9-evidence").innerHTML = c9Points.length
    ? `<strong>n = ${fmtNum(c9Points.length)}</strong> sampled cast points shown for Cloud9.`
    : "No sampled cast points for Cloud9 with these filters (n=0).";
  $("#matchup-opp-evidence").innerHTML = oppPoints.length
    ? `<strong>n = ${fmtNum(oppPoints.length)}</strong> sampled cast points shown for ${esc(opponentName)}.`
    : `No sampled cast points for ${esc(opponentName)} with these filters (n=0).`;
  const topSectors = (points) => {
    const counts = new Map();
    for (const pt of points) counts.set(sectorOf(pt.x, pt.y), (counts.get(sectorOf(pt.x, pt.y)) || 0) + 1);
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]).slice(0, 3)
      .map(([sector, n]) => `${sector}: ${fmtNum(n)} of ${fmtNum(points.length)}`).join(", ");
  };
  if (c9Points.length) {
    $("#matchup-c9-evidence").innerHTML += ` Top sectors: ${esc(topSectors(c9Points))}.`;
  }
  if (oppPoints.length) {
    $("#matchup-opp-evidence").innerHTML += ` Top sectors: ${esc(topSectors(oppPoints))}.`
      + (state.highlightSector ? ` Sector ${esc(state.highlightSector)} is highlighted.` : "");
  }
  $("#matchup-c9-operator").innerHTML = c9 ? operatorHolderLine(c9.id, "Cloud9") : "";
  $("#matchup-opp-operator").innerHTML = operatorHolderLine(state.teamId, opponentName);

  const deltas = sectorDeltas(c9Points, oppPoints).slice(0, 5);
  $("#sector-deltas").innerHTML = deltas.length
    ? `<table class="delta-table"><caption>Sector share difference, ${esc(opponentName)} minus Cloud9</caption>`
      + `<thead><tr><th scope="col">Sector</th><th scope="col">Cloud9</th>`
      + `<th scope="col">${esc(opponentName)}</th><th scope="col">Difference</th></tr></thead><tbody>`
      + deltas.map((d) => `<tr><td><strong>${esc(d.sector)}</strong></td>`
        + `<td>${fmtNum(d.nA)} of ${fmtNum(d.totalA)} · ${pct(d.shareA)}</td>`
        + `<td>${fmtNum(d.nB)} of ${fmtNum(d.totalB)} · ${pct(d.shareB)}</td>`
        + `<td>${d.delta >= 0 ? "+" : ""}${Math.round(d.delta * 100)} pts</td></tr>`).join("")
      + `</tbody></table>`
    : `<p class="muted">No sector difference can be computed because at least one sample is empty.</p>`;

  const cards = (state.datasets["anti-strat"] || []).filter((c) =>
    c.team_id === state.teamId && c.map === state.map);
  const calls = rankCounterCalls(cards, 3);
  const list = $("#counter-calls");
  if (!calls.length) {
    list.innerHTML = `<div class="empty-card">No counter calls for ${esc(opponentName)} on ${esc(state.map)} yet. `
      + (cards.length
        ? `Cards exist for this matchup, but none carries an explicit numerator and denominator, so no interval is invented for them.`
        : `No tendency cards are recorded for this matchup in the shipped aggregates.`)
      + ` Try another map.</div>`;
    return;
  }
  list.innerHTML = calls.map((call, i) => {
    const c = call.card;
    const drawerId = `counter-evidence-${i + 1}`;
    const sectorBtn = call.sector
      ? `<button type="button" class="btn btn-ghost" data-highlight-sector="${esc(call.sector)}" `
        + `aria-pressed="${state.highlightSector === call.sector}">`
        + `${state.highlightSector === call.sector ? "Clear" : "Highlight"} sector ${esc(call.sector)}</button>`
      : "";
    return `<article class="counter-card${call.thin ? " counter-card--thin" : ""}">
      <span class="counter-rank">CALL ${i + 1}</span>
      <h4>${esc(cleanTendency(c.tendency))}</h4>
      ${call.thin ? `<span class="thin-badge">THIN SAMPLE</span>` : ""}
      <p class="counter-evidence">n = ${fmtNum(call.numerator)} of ${fmtNum(call.denominator)} rounds · ${pct(call.frequency)}`
      + ` · nominal Wilson 95% CI ${pct(call.ciLow)} to ${pct(call.ciHigh)}</p>
      <p class="strat-response"><span class="resp-label">COUNTER CALL</span> ${esc(counterCallText(c))}</p>
      <div class="counter-actions">${sectorBtn}
        <button type="button" class="btn btn-ghost" data-evidence-toggle="${drawerId}" aria-expanded="false" aria-controls="${drawerId}" aria-label="Evidence for call ${i + 1}">Evidence</button>
      </div>
      <div id="${drawerId}" class="evidence-drawer" hidden>
        <p><strong>Filter:</strong> ${esc(opponentName)} on ${esc(state.map)}. The card population is the shipped round population for this tendency; the side and round-time filters shape the two heatmaps above.</p>
        <p><strong>Evidence:</strong> n = ${fmtNum(call.numerator)} of ${fmtNum(call.denominator)} rounds, ${pct(call.frequency)}, nominal Wilson 95% CI ${pct(call.ciLow)} to ${pct(call.ciHigh)}. Ranking uses the lower bound, and denominators under ${COUNTER_CALL_SAMPLE_FLOOR} rounds are demoted as thin. The interval is nominal and unadjusted: cards were selected from these same rounds, and rounds inside one game are not independent, so treat the interval as a ranking aid, not a guarantee.</p>
        <p><strong>Denominator:</strong> ${call.sector
          ? "all team rounds on this map. The share among rounds with this cast is not shipped, so it is not shown; the counts above are the evidence."
          : "rounds in which the named agent was played, on the side named in the headline when one is named. It is not all team rounds."}</p>
        ${call.sector ? `<p><strong>Sector ${esc(call.sector)}:</strong> where the caster stood on the neutral A1 to E5 grid, not where the utility lands.</p>` : ""}
        <p><strong>Estimate boundary:</strong> landing zones stay labelled ESTIMATE in the heatmap panel and are not part of this call. This is a frequency pattern from past rounds, not proof the counter changes the next round.</p>
      </div>
    </article>`;
  }).join("");
}


/* ------------------------------------------------------------------ */
/* Evidence Readiness and Practice Order                               */
/* ------------------------------------------------------------------ */

/**
 * Map-level evidence counts for the current matchup. Card counts use
 * the shipped anti-strat and Cloud9 self-scout aggregates; cast points
 * are the stored reservoir sample for the whole map, both sides and
 * all round-time buckets, so every matrix row uses the same basis.
 */
function matchupEvidence(mapName) {
  const c9 = cloud9Team();
  const opponentCards = (state.datasets["anti-strat"] || []).filter((c) =>
    c.team_id === state.teamId && c.map === mapName);
  const cloud9Cards = c9 ? (state.datasets["self-scout"] || []).filter((c) =>
    c.team_id === c9.id && c.map === mapName) : [];
  const opponent = backedCount(opponentCards);
  const cloud9 = backedCount(cloud9Cards);
  const points = state.datasets.heatmaps || [];
  const opponentPoints = points.filter((pt) =>
    pt.map === mapName && pt.team_id === state.teamId).length;
  const cloud9Points = c9 ? points.filter((pt) =>
    pt.map === mapName && pt.team_id === c9.id).length : 0;
  const gate = evidenceGate({
    opponentBacked: opponent.backed, opponentTotal: opponent.total,
    cloud9Backed: cloud9.backed, cloud9Total: cloud9.total,
    opponentPoints, cloud9Points,
  });
  return { opponentCards, cloud9Cards, opponent, cloud9, opponentPoints, cloud9Points, gate };
}

const GATE_OVERALL_LABEL = {
  "ready": "Ready to brief",
  "caution": "Brief with caution",
  "not-enough": "Not enough evidence",
};
const GATE_STATUS_LABEL = { pass: "PASS", caution: "CAUTION", blocked: "NO EVIDENCE" };

function renderReadiness() {
  const opponentName = teamName(state.teamId);
  $("#readiness-title").textContent =
    `Evidence Readiness and Practice Order: Cloud9 vs ${opponentName} · ${state.map}`;
  $("#readiness-context").textContent = state.map;
  const ev = matchupEvidence(state.map);
  const checkText = {
    opponent: [`Opponent counter calls`,
      `${fmtNum(ev.opponent.backed)} of ${fmtNum(ev.opponent.total)} cards backed (pass at ${GATE_THRESHOLDS.opponentBackedMin})`],
    cloud9: [`Cloud9 self-scout patterns`,
      `${fmtNum(ev.cloud9.backed)} of ${fmtNum(ev.cloud9.total)} self-scout cards backed (pass at ${GATE_THRESHOLDS.cloud9BackedMin})`],
    heat: [`Stored cast points`,
      `Cloud9 n = ${fmtNum(ev.cloud9Points)}, ${opponentName} n = ${fmtNum(ev.opponentPoints)} (pass at ${GATE_THRESHOLDS.heatPointsMin} each)`],
  };
  $("#readiness-gate").innerHTML =
    `<div class="gate-overall gate-overall--${ev.gate.overall}">
       <span class="gate-overall-label">Evidence gate</span>
       <strong>${GATE_OVERALL_LABEL[ev.gate.overall]}</strong>
       <span class="muted small">Whole-map sample adequacy for ${esc(state.map)} only. Pass marks are briefing heuristics, not measured precision. No coach validation yet.${["anti-strat", "self-scout", "heatmaps"].some((name) => state.sources[name] !== "real") ? " Partial evidence: a needed aggregate is mock or missing, so this gate is provisional." : ""}</span>
     </div>`
    + ev.gate.checks.map((check) => {
      const [label, detail] = checkText[check.key];
      const statusLabel = check.status === "blocked" && check.total > 0
        ? "THIN ONLY" : GATE_STATUS_LABEL[check.status];
      return `<div class="gate-check gate-check--${check.status}">
        <span class="gate-status">${statusLabel}</span>
        <strong>${esc(label)}</strong>
        <span class="muted small">${esc(detail)}</span>
      </div>`;
    }).join("");

  const plan = practicePlan(
    rankCounterCalls(ev.opponentCards, 3),
    rankCounterCalls(ev.cloud9Cards, 3),
  );
  $("#practice-plan").innerHTML = plan.length
    ? plan.map((item, i) => {
      const call = item.call;
      const tendency = cleanTendency(call.card.tendency);
      return `<li class="practice-item practice-item--${item.kind}">
        <span class="practice-step">${i + 1}</span>
        <div>
          <p class="practice-head"><span class="practice-kind">${item.kind === "prepare" ? "PREPARE" : "FIX C9"}</span>
            <strong>${esc(tendency)}</strong>${call.thin ? ` <span class="thin-badge">THIN SAMPLE</span>` : ""}</p>
          <p class="counter-evidence">n = ${fmtNum(call.numerator)} of ${fmtNum(call.denominator)} rounds · ${pct(call.frequency)}`
            + ` · nominal Wilson 95% CI ${pct(call.ciLow)} to ${pct(call.ciHigh)}</p>
          <p><span class="resp-label">DRILL</span> ${esc(item.drill)}</p>
          <p class="muted"><span class="resp-label">CHECK</span> ${esc(item.check)}</p>
        </div>
      </li>`;
    }).join("")
    : `<li class="empty-card">No practice items for this matchup yet. The gate above names the missing evidence.</li>`;

  const maps = (state.datasets.meta.maps || []).map((m) => m.name);
  $("#readiness-matrix").innerHTML =
    `<table class="delta-table matrix-table"><caption>Evidence by map, Cloud9 vs ${esc(opponentName)}</caption>`
    + `<thead><tr><th scope="col">Map</th><th scope="col">${esc(opponentName)} backed</th>`
    + `<th scope="col">Cloud9 backed</th><th scope="col">Stored points C9 / opponent</th>`
    + `<th scope="col">Gate</th></tr></thead><tbody>`
    + maps.map((mapName) => {
      const row = matchupEvidence(mapName);
      const current = mapName === state.map;
      return `<tr${current ? ` class="matrix-current"` : ""}>
        <th scope="row"><button type="button" class="btn btn-ghost matrix-map" data-readiness-map="${esc(mapName)}"`
        + `${current ? ` aria-current="true"` : ""}>${esc(mapName)}</button></th>
        <td>${fmtNum(row.opponent.backed)} of ${fmtNum(row.opponent.total)}</td>
        <td>${fmtNum(row.cloud9.backed)} of ${fmtNum(row.cloud9.total)}</td>
        <td>${fmtNum(row.cloud9Points)} / ${fmtNum(row.opponentPoints)}</td>
        <td><span class="gate-pill gate-pill--${row.gate.overall}">${GATE_OVERALL_LABEL[row.gate.overall]}</span></td>
      </tr>`;
    }).join("")
    + `</tbody></table>`;
}

/* ------------------------------------------------------------------ */
/* Operator Profiler                                                   */
/* ------------------------------------------------------------------ */

/**
 * Deterministic declutter for setup markers: when two setups are closer
 * than MIN_SEP, the later one is nudged out along a golden-angle spiral
 * from its true position (same input always yields the same layout).
 * Returns positions with display coords (dx, dy) alongside the true (x, y).
 */
function spreadSetups(positions) {
  const MIN_SEP = 42;
  const placed = [];
  for (const s of positions) {
    let x = s.x, y = s.y;
    let angle = 0.7, radius = MIN_SEP;
    let tries = 0;
    // Clamp each candidate BEFORE testing it, so the final position
    // always honours MIN_SEP (clamping after the loop could re-collide).
    const clamp = (v) => Math.min(975, Math.max(25, v));
    const collides = () => placed.some((p) => Math.hypot(x - p.dx, y - p.dy) < MIN_SEP);
    while (collides() && tries < 24) {
      angle += 2.39996; // golden angle, spreads neighbours evenly
      radius += 7;
      x = clamp(s.x + Math.cos(angle) * radius);
      y = clamp(s.y + Math.sin(angle) * radius);
      tries++;
    }
    placed.push({ ...s, dx: clamp(x), dy: clamp(y) });
  }
  return placed;
}

function renderOperator() {
  const ops = state.datasets.operators || [];
  const sel = $("#operator-player");
  const teamOps = ops.filter((o) => o.team_id === state.teamId);
  sel.innerHTML = teamOps.length
    ? teamOps.map((o) => `<option value="${esc(o.player_id)}">${esc(o.player_name)}</option>`).join("")
    : `<option value="">No Operator profile</option>`;
  if (!teamOps.length) {
    state.operatorPlayerId = null;
  } else if (!teamOps.some((o) => o.player_id === state.operatorPlayerId)) {
    state.operatorPlayerId = teamOps[0].player_id;
  }
  sel.value = state.operatorPlayerId || "";

  // Resolve the displayed profile ONLY from the active team's profiles:
  // the same player_id may exist on more than one team, so a lookup
  // across all teams can surface the previous team's profile.
  const prof = teamOps.find((o) => o.player_id === state.operatorPlayerId);
  const empty = $("#operator-empty");
  const body = $("#operator-body");
  if (!prof || !prof.maps[state.map]) {
    empty.hidden = false;
    body.hidden = true;
    empty.textContent = prof
      ? `${prof.player_name} has no Operator profile on ${state.map} (n=0).`
      : `No Operator profile for ${teamName(state.teamId)} in this dataset.`;
    return;
  }
  empty.hidden = true;
  body.hidden = false;
  const m = prof.maps[state.map];

  // Setup map (defense setups + attack setups). Near-identical
  // positions are spread out so each marker is visible; a dashed leader
  // line + small dot mark the true position of any displaced marker.
  let markup = renderMapBase(state.map, "op");
  for (const s of spreadSetups(m.setup_positions)) {
    const displaced = Math.hypot(s.dx - s.x, s.dy - s.y) > 1;
    if (displaced) {
      markup += `<line x1="${s.x}" y1="${s.y}" x2="${s.dx}" y2="${s.dy}" class="op-spread-line" />`;
      markup += `<circle cx="${s.x}" cy="${s.y}" r="4" class="op-true-dot" />`;
    }
    // Markers differ by SHAPE as well as colour, so side is readable
    // without colour: defense = circle, attack = diamond. The
    // data-marker-shape attribute (and <title>) carry the same
    // information as text for assistive tech and tests.
    const shape = s.side === "attack" ? "diamond" : "circle";
    const glyph = shape === "diamond"
      ? `<polygon points="${s.dx},${s.dy - 18} ${s.dx + 18},${s.dy} ${s.dx},${s.dy + 18} ${s.dx - 18},${s.dy}" />`
      : `<circle cx="${s.dx}" cy="${s.dy}" r="16" />`;
    markup += `<g class="op-setup op-setup--${s.side}" data-marker-shape="${shape}">`
      + `<title>Operator setup, ${s.side} side</title>`
      + glyph
      + `<text x="${s.dx}" y="${s.dy + 4}" text-anchor="middle">OP</text></g>`;
  }
  $("#operator-svg").innerHTML = markup;

  // Summary stats
  const kpr = m.rounds_with_operator ? (m.operator_kills / m.rounds_with_operator) : 0;
  $("#op-stats").innerHTML =
    `<div class="kpi"><span class="kpi-num">${fmtNum(m.rounds_with_operator)}</span><span class="kpi-label">rounds with Operator</span></div>`
    + `<div class="kpi"><span class="kpi-num">${fmtNum(m.operator_kills)}</span><span class="kpi-label">Operator kills</span></div>`
    + `<div class="kpi"><span class="kpi-num">${kpr.toFixed(2)}</span><span class="kpi-label">kills / OP round</span></div>`
    + `<div class="kpi"><span class="kpi-num">${m.setup_positions.length}</span><span class="kpi-label">unique observed setup positions</span></div>`;

  // Observed-ownership bar chart (rounds 1-24). The per-round values are
  // the share of games the player held the Operator, observed ownership,
  // not a purchase ("buy") rate. New key observed_ownership_by_round,
  // falling back to the old buy_rate_by_round until data is regenerated.
  const rates = m.observed_ownership_by_round || m.buy_rate_by_round || {};
  const bars = Object.keys(rates).sort((a, b) => Number(a) - Number(b)).map((r) => {
    const v = rates[r];
    return `<div class="bar-col" title="Round ${r}: ${pct(v)} observed ownership">`
      + `<div class="bar" style="height:${Math.round(v * 100)}%"></div>`
      + `<span class="bar-x">${r}</span></div>`;
  }).join("");
  $("#op-buychart").innerHTML = bars;
  $("#op-buychart-note").textContent = m.rounds_played
    ? `Observed Operator ownership by round number: ${prof.player_name}, ${state.map} (held the Operator in ${m.rounds_with_operator} of ${m.rounds_played} rounds played).`
    : `Observed Operator ownership by round number: ${prof.player_name}, ${state.map} (held the Operator in ${m.rounds_with_operator} rounds).`;

  // Handoff: Operator ownership across teammates
  const mates = teamOps.filter((o) => o.player_id !== prof.player_id);
  const handoffEl = $("#op-handoff");
  if (!mates.length) {
    handoffEl.innerHTML = `<p class="muted">${esc(prof.player_name)} is the only Operator holder for ${esc(teamName(state.teamId))} in this dataset.</p>`;
  } else {
    handoffEl.innerHTML = mates.map((o) => {
      const om = o.maps[state.map];
      const rounds = om ? om.rounds_with_operator : 0;
      return `<div class="stat-row"><span>${esc(o.player_name)}</span>`
        + `<span class="stat-n">${fmtNum(rounds)} OP rounds · ${om ? fmtNum(om.operator_kills) : 0} kills</span></div>`;
    }).join("");
  }
}

/* ------------------------------------------------------------------ */
/* Anti-Strat Cards + Self-Scout                                       */
/* ------------------------------------------------------------------ */

function renderAntiStrat() {
  const list = $("#anti-strat-list");
  const title = $("#anti-strat-title");
  const note = $("#anti-strat-note");

  let cards;
  if (state.selfScout) {
    title.textContent = "Self-Scout: C9's Most Readable Tendencies";
    const c9 = c9TeamIds();
    cards = (state.datasets["self-scout"] || []).filter((c) =>
      c9.has(c.team_id) && c.map === state.map);
    note.textContent = "C9's most readable patterns, with variation suggestions.";
  } else {
    title.textContent = `Anti-Strat: vs ${teamName(state.teamId)} · ${state.map}`;
    cards = (state.datasets["anti-strat"] || []).filter((c) =>
      c.team_id === state.teamId && c.map === state.map);
    note.textContent = "Rule-based responses from aggregate data (not LLM).";
  }

  if (!cards.length) {
    list.innerHTML = `<div class="empty-card">No ${state.selfScout ? "self-scout" : "anti-strat"} cards `
      + `for ${state.selfScout ? "Cloud9" : esc(teamName(state.teamId))} on ${esc(state.map)} yet. `
      + `Try another map.</div>`;
    return;
  }
  list.innerHTML = cards.map((c) => {
    const evidence = (c.numerator != null && c.denominator != null)
      ? `n = ${fmtNum(c.numerator)} of ${fmtNum(c.denominator)} rounds · ${pct(c.frequency)}`
      : `n = ${fmtNum(c.n)} rounds · frequency ${pct(c.frequency)}`;
    return `
    <article class="strat-card">
      <div class="strat-card-head">
        <h3>${esc(cleanTendency(c.tendency))}</h3>
        <span class="freq-badge">${pct(c.frequency)}</span>
      </div>
      <p class="strat-evidence">${evidence} · ${esc(c.map)}</p>
      <p class="strat-response"><span class="resp-label">${state.selfScout ? "VARIATION TIP" : "RESPONSE"}</span> ${esc(counterCallText(c))}</p>
    </article>`;
  }).join("");
}

/* ------------------------------------------------------------------ */
/* Scout Card (print-friendly export)                                  */
/* ------------------------------------------------------------------ */

/** Top 3 insights for the current opponent+map, each with evidence. */
function topInsights() {
  const insights = [];
  const cards = (state.datasets["anti-strat"] || []).filter((c) =>
    c.team_id === state.teamId && c.map === state.map);
  for (const call of rankCounterCalls(cards, 3)) {
    insights.push({
      text: cleanTendency(call.card.tendency) + ": " + counterCallText(call.card),
      n: call.numerator,
      freq: call.frequency,
      denominator: call.denominator,
      ci: `nominal Wilson 95% CI ${pct(call.ciLow)} to ${pct(call.ciHigh)}${call.thin ? ", thin sample" : ""}`,
    });
  }
  if (!insights.length) {
    // Legacy or mock cards without explicit denominators stay visible as
    // unranked evidence. No interval is invented for them.
    for (const c of cards.slice(0, 3)) {
      insights.push({
        text: cleanTendency(c.tendency) + ": " + counterCallText(c),
        n: c.n, freq: c.frequency, denominator: null, ci: null,
      });
    }
  }
  // Fill from operator profile if fewer than 3 cards
  if (insights.length < 3) {
    const ops = (state.datasets.operators || []).filter((o) => o.team_id === state.teamId);
    for (const o of ops) {
      const m = o.maps[state.map];
      if (!m) continue;
      const def = m.setup_positions.filter((s) => s.side === "defense").length;
      const atk = m.setup_positions.filter((s) => s.side === "attack").length;
      const total = m.setup_positions.length;
      const text = m.rounds_played
        ? `${o.player_name} held the Operator for ${m.rounds_with_operator} of ${m.rounds_played} rounds `
          + `(${m.operator_kills} kills), setups observed in ${total} positions (${def} defense, ${atk} attack).`
        : `${o.player_name} carried the Operator for ${m.rounds_with_operator} rounds `
          + `(${m.operator_kills} kills), setups observed in ${total} positions (${def} defense, ${atk} attack).`;
      insights.push({
        text,
        n: m.rounds_with_operator, freq: null,
        denominator: (m.rounds_played != null ? m.rounds_played : null),
      });
      if (insights.length >= 3) break;
    }
  }
  return insights.slice(0, 3);
}

function renderScoutCard() {
  const insights = topInsights();
  const el = $("#scout-insights");
  if (!insights.length) {
    el.innerHTML = `<li class="muted">No insights for ${esc(teamName(state.teamId))} on ${esc(state.map)} yet. Pick another opponent/map.</li>`;
  } else {
    el.innerHTML = insights.map((ins, i) =>
      `<li><span class="insight-num">${i + 1}</span><span>${esc(ins.text)} `
      + `<em class="evidence">n=${fmtNum(ins.n)}${ins.denominator ? " of " + fmtNum(ins.denominator) : ""}${ins.freq !== null && ins.freq !== undefined ? " · " + pct(ins.freq) : ""}${ins.ci ? " · " + ins.ci : ""}</em></span></li>`).join("");
  }
  const ev = matchupEvidence(state.map);
  const topFix = rankCounterCalls(ev.cloud9Cards, 3)[0];
  $("#scout-gate").textContent =
    `Evidence gate: ${GATE_OVERALL_LABEL[ev.gate.overall]} on ${state.map} `
    + `(opponent ${ev.opponent.backed} of ${ev.opponent.total} cards backed, `
    + `Cloud9 ${ev.cloud9.backed} of ${ev.cloud9.total} self-scout cards backed, `
    + `stored points Cloud9 n=${ev.cloud9Points}, opponent n=${ev.opponentPoints}).`
    + (topFix
      ? ` Top-ranked Cloud9 self-scout pattern: ${cleanTendency(topFix.card.tendency)} `
        + `(n=${topFix.numerator} of ${topFix.denominator}${topFix.thin ? ", thin sample" : ""}).`
      : " No ranked Cloud9 self-scout pattern is recorded on this map.");
  $("#scout-title").textContent =
    `SCOUT CARD: vs ${teamName(state.teamId)} · ${state.map}`;
  const m = state.datasets.meta;
  $("#scout-meta").textContent =
    `Source: ${m.series_count} series · ${m.games_count} games · ${m.rounds_count} rounds of GRID data `
    + `· aggregates ${m.generated_at ? fmtDate(m.generated_at) : ""} · SIGHTLINE / Cloud9 x JetBrains Hackathon 2026`;
}

/* ------------------------------------------------------------------ */
/* Render all                                                          */
/* ------------------------------------------------------------------ */

function renderAll() {
  renderCoverage();
  renderDecisionRoom();
  renderReadiness();
  renderHeatmap();
  renderOperator();
  renderAntiStrat();
  renderScoutCard();
  $("#current-context").textContent =
    `${teamName(state.teamId)} · ${state.map}`;
}

// Decision Room links jump instantly so the heading lands in view without a long smooth scroll.
document.querySelectorAll('a[href="#decision"]').forEach((a)=>a.addEventListener("click",(e)=>{e.preventDefault();document.querySelector("#decision")?.scrollIntoView({behavior:"auto",block:"start"});history.replaceState(null,"","#decision");}));
