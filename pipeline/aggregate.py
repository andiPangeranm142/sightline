"""SIGHTLINE aggregation pipeline: GRID VALORANT events -> docs/data/*.json.

Reads selected series from the GRID starter dataset (streaming `.zst`,
never decompressed to disk) and writes the small aggregate JSON files the
static frontend loads from ``docs/data/``:

* ``meta.json`` — coverage, teams, players, maps (+bounds).
* ``heatmaps.json`` — ability-cast points, normalised 0-1000.
* ``operators.json`` — per-player Operator profiles.
* ``anti-strat.json`` — rule-template anti-strat cards per team+map.
* ``self-scout.json`` — same analysis for Cloud9 / Cloud9 GC only.
* ``landing-zones.json`` — ESTIMATED landing zones for thrown abilities.

Usage (from the repo root)::

    STL_DATA_DIR=~/workspace/cloud9/data/raw \\
        python pipeline/aggregate.py [--limit N] [--heatmap-cap N]

Only stdlib + ``zstandard`` are used. See ``pipeline/README.md`` for the
schema contract and the data caveats.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pickle
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any

try:  # `python -m pipeline.aggregate` from the repo root
    from pipeline.gridio import (
        InputIntegrityError,
        bounds_valid,
        coords_finite,
        data_dir,
        display_map_name,
        load_meta_players,
        load_meta_teams,
        load_series_csv,
        normalise_side,
        normalise_xy,
        now_iso,
        parse_iso,
        round_time_bucket,
        stream_jsonl_zst,
    )
    from pipeline.landing import (
        METHOD as LANDING_METHOD,
        confidence_for,
        is_throwable,
        project_landing,
    )
except ImportError:  # `python pipeline/aggregate.py` from the repo root
    from gridio import (  # type: ignore[no-redef]
        InputIntegrityError,
        bounds_valid,
        coords_finite,
        data_dir,
        display_map_name,
        load_meta_players,
        load_meta_teams,
        load_series_csv,
        normalise_side,
        normalise_xy,
        now_iso,
        parse_iso,
        round_time_bucket,
        stream_jsonl_zst,
    )
    from landing import (  # type: ignore[no-redef]
        METHOD as LANDING_METHOD,
        confidence_for,
        is_throwable,
        project_landing,
    )

# ---------------------------------------------------------------------------
# Selection & constants
# ---------------------------------------------------------------------------

# Event-name prefixes selected from val/series.csv (see SELECTION.md).
# Broad prefixes: every row of the 857-row series.csv starts with one of
# these ("VCT Americas", all "Game Changers" regions, "VALORANT Masters").
EVENT_PREFIXES = (
    "VCT",
    "Game Changers",
    "VALORANT Masters",
)

# GRID team ids (meta/teams.csv, title=val).
CLOUD9_TEAM_ID = "79"
CLOUD9_GC_TEAM_ID = "3429"
SELF_SCOUT_TEAMS = {CLOUD9_TEAM_ID, CLOUD9_GC_TEAM_ID}

# Output budget: total size of docs/data/*.json (frontend contract).
TOTAL_BUDGET_BYTES = 8 * 1024 * 1024

# Reservoir caps (per map) before budget-driven downsampling.
HEATMAP_PER_MAP_CAP = 3000
LANDING_PER_MAP_CAP = 250
SETUP_POSITIONS_CAP = 40

# Fixed seed for the deterministic random downsampling in enforce_budget
# (Junie finding #9: systematic stride sampling is not uniform random).
# The same seed + the same sorted input always yields the same sample.
DOWNSAMPLE_SEED = 42

# Anti-strat thresholds.
MIN_ROUNDS_TENDENCY = 5
MIN_FREQ_ABILITY = 0.40
MIN_FREQ_OPERATOR = 0.30
MIN_FREQ_CELL = 0.15
MIN_CELL_SHARE = 0.40
MAX_CARDS_PER_TEAM_MAP = 5

# Buy phase is 30 s; a freezetime-end event is only trusted when it lands
# 20-45 s after the round start (GRID `occurredAt` is occasionally delayed
# by minutes — observed in the spike series, round 1).
FREEZETIME_MIN_S = 20.0
FREEZETIME_MAX_S = 45.0
BUY_PHASE_S = 30.0

# Abilities whose placement is scoutable (traps / deployables).
PLACEABLE_KEYWORDS = (
    "trip", "turret", "alarmbot", "alarm-bot", "trap", "sensor",
    "barrier-mesh", "razorvine", "trademark", "cyber-cage", "spycam",
)


def is_placeable(ability_id: str) -> bool:
    """True for deployable/trap abilities whose cast spot is scoutable."""
    return any(k in ability_id for k in PLACEABLE_KEYWORDS)


# --- Rule-template responses for anti-strat cards (no LLM) ---------------

RESPONSE_TEMPLATES = {
    "placeable": (
        "Clear with utility/drone before executing; don't walk up blind "
        "into this trap zone."
    ),
    # Cast-sector cards (type 2): the sector marks where the caster stood
    # when casting, NOT where the utility lands — so the response targets
    # the thrower's angle, never a "trap zone".
    "cast-sector": (
        "Expect the cast from this sector — pre-aim the thrower's angle "
        "and clear it before executing."
    ),
    "recon": (
        "Destroy or bait recon before executing; vary execute timing "
        "so enemy info goes stale."
    ),
    "smoke": (
        "Prepare counter-smoke/flash for the execute; don't commit blind "
        "into smoke."
    ),
    "molly": (
        "Avoid post-plant and default corners in the molly zone; clear "
        "with utility from a safe distance."
    ),
    "flash": (
        "Avoid repeated peeks from the same angle; have a turn-away and "
        "a trade ready."
    ),
    "operator": (
        "Smoke the Operator angle and peek in pairs; save a flash for "
        "the second re-peek."
    ),
    "default": (
        "Vary tempo and routes; don't repeat the same pattern two rounds "
        "in a row."
    ),
}


def ability_category(ability_id: str) -> str:
    """Coarse category of an ability id, for response templates."""
    a = ability_id.lower()
    if is_placeable(a):
        return "placeable"
    if any(k in a for k in ("dart", "bolt", "prowler", "haunt", "drone",
                            "zero-point", "trailblazer", "seekers",
                            "guiding-light", "spycam")):
        return "recon"
    if any(k in a for k in ("smoke", "cover", "cloud", "screen", "nebula",
                            "cascade", "cove", "fast-lane", "high-tide", "wall")):
        return "smoke"
    if any(k in a for k in ("bite", "shell", "frag", "molly", "incendiary",
                            "paint", "nanoswarm", "mosh", "aftershock")):
        return "molly"
    if any(k in a for k in ("flash", "paranoia", "blindside", "curveball",
                            "dizzy", "guidelight", "arc-rose")):
        return "flash"
    return "default"


# Canonical display names for abilities whose ids lose punctuation.
ABILITY_DISPLAY = {
    "frag-ment": "FRAG/MENT",
    "flash-drive": "FLASH/DRIVE",
    "zero-point": "ZERO/POINT",
}


def pretty_ability(ability_id: str) -> str:
    """'toxic-screen' -> 'Toxic Screen' (display only)."""
    if ability_id.lower() in ABILITY_DISPLAY:
        return ABILITY_DISPLAY[ability_id.lower()]
    return ability_id.replace("-", " ").replace("_", " ").title()


def pretty_agent(agent: str) -> str:
    """'kay/o' -> 'KAY/O', 'cypher' -> 'Cypher' (display only)."""
    if agent.lower() == "kay/o":
        return "KAY/O"
    return agent[:1].upper() + agent[1:]


def sector_label(nx: float, ny: float) -> str:
    """5x5 grid reference (A1-E5) for a normalised point.

    Columns A-E run west->east, rows 1-5 run north->south in bounds space.
    A neutral grid reference is used because the data carries no site names.
    """
    col = min(4, max(0, int(nx // 200)))
    row = min(4, max(0, int(ny // 200)))
    return f"{'ABCDE'[col]}{row + 1}"


# ---------------------------------------------------------------------------
# Reservoir sampling (single-pass, unbiased, deterministic seed)
# ---------------------------------------------------------------------------


class Reservoir:
    """Fixed-capacity uniform reservoir (Algorithm R)."""

    def __init__(self, cap: int, seed: int = 42) -> None:
        self.cap = cap
        self.items: list[Any] = []
        self.seen = 0
        self.rng = random.Random(seed)

    def add(self, item: Any) -> None:
        """Offer one item to the reservoir."""
        self.seen += 1
        if len(self.items) < self.cap:
            self.items.append(item)
        else:
            j = self.rng.randrange(self.seen)
            if j < self.cap:
                self.items[j] = item


class ReservoirMap(dict):
    """dict that auto-creates a Reservoir(cap) for missing keys.

    A named class (not ``defaultdict(lambda: ...)``) so the Aggregator
    stays picklable for --checkpoint/--resume.
    """

    def __init__(self, cap: int, seed: int = 42) -> None:
        super().__init__()
        self.cap = cap
        self.seed = seed

    def __missing__(self, key: Any) -> Reservoir:
        res = Reservoir(self.cap, self.seed)
        self[key] = res
        return res


# ---------------------------------------------------------------------------
# Series selection
# ---------------------------------------------------------------------------


def select_series(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """All series whose event matches one of EVENT_PREFIXES."""
    return [r for r in rows if r["event"].startswith(EVENT_PREFIXES)]


# ---------------------------------------------------------------------------
# Aggregator
# ---------------------------------------------------------------------------


class Aggregator:
    """Holds every aggregate across all processed series."""

    def __init__(self, heatmap_cap: int, landing_cap: int) -> None:
        self.heatmap_cap = heatmap_cap
        self.landing_cap = landing_cap

        # Coverage counters.
        self.series_processed = 0
        self.series_failed: list[str] = []
        self.games_seen: set[str] = set()
        self.rounds_count = 0
        self.events_processed = 0
        self.casts_total = 0  # casts WITH a position (heatmap points)
        # Casts without positions (finding #7): every player-used-ability
        # event is counted here, whether or not it has coordinates, so no
        # cast vanishes from the totals. casts_seen = casts_total +
        # casts_no_position + casts_no_map_context.
        self.casts_seen = 0
        self.casts_no_position = 0  # map context ok, no coordinates
        self.casts_no_map_context = 0  # no active round/map at cast time
        self.casts_no_position_by_ability: Counter = Counter()
        # Casts excluded from the ability-rate numerators (finding #8):
        # the numerator must use the same population as the denominator
        # (round-start agent, attack/defense side). A cast can fail both
        # checks; casts_excluded_total counts unique casts.
        self.casts_excluded_unknown_agent = 0
        self.casts_excluded_unknown_side = 0
        self.casts_excluded_total = 0
        # Points/records skipped for invalid coordinates or bounds
        # (finding #15): counted, never stored at the (500, 500) fallback.
        self.invalid_coord_points = 0

        # Meta registries.
        self.teams: dict[str, str] = {}          # team_id -> name
        self.players: dict[str, dict[str, str]] = {}  # player_id -> {name, team_id}
        self.maps: dict[str, dict[str, Any]] = {}     # display name -> bounds
        self.map_bounds_mismatch = Counter()

        # Heatmaps: reservoir per map + totals for the sampling note.
        self.heatmap_points: ReservoirMap = ReservoirMap(self.heatmap_cap)
        self.heatmap_total = 0
        self.heatmap_by_map_total: Counter = Counter()
        self.oob_points = 0  # cast points outside map bounds (pre-clamp)

        # Landing zones: reservoir per map.
        self.landing_zones: ReservoirMap = ReservoirMap(self.landing_cap)
        self.landing_total = 0
        self.landing_oob = 0
        self.landing_clamped = 0

        # Supplement join stats.
        self.suppl_total = 0
        self.suppl_in_grid = 0
        self.suppl_joined = 0
        self.suppl_missed = 0
        # Supplement records skipped for invalid numeric components
        # (null/NaN/non-finite position, view, or velocity) or for
        # quality=gap_exceeded (GRID warns the interpolation may cross
        # rounds). Both are counted, not silently dropped.
        self.suppl_invalid = 0
        self.suppl_gap_exceeded = 0
        # Series with no ability-supplement file upstream (their events
        # are still processed; no landing zones are projected for them).
        self.series_missing_supplement: list[str] = []
        # Series that failed processing (missing/corrupt input): the run
        # exits non-zero and lists them; a resume retries them.
        self.series_failures: dict[str, str] = {}  # series_id -> problem
        # Envelope sequence-number gaps (envelopes carry a contiguous
        # per-series sequenceNumber starting at 1): a gap means envelopes
        # are missing mid-file. Counted and reported, not fatal.
        self.env_seq_gaps = 0
        self.env_seq_checked = 0

        # Round denominators.
        self.rounds_team_map: Counter = Counter()       # (team, map) -> rounds
        self.rounds_team_map_side: Counter = Counter()  # (team, map, side) -> rounds
        # (team, player, map, round_no): rounds the player played for that
        # team on that map — the denominator for Operator ownership rates.
        self.rounds_player: Counter = Counter()

        # Ability tendencies: rounds with >=1 cast.
        self.cast_rounds: Counter = Counter()      # (team, map, agent, ability, side)
        self.cell_rounds: Counter = Counter()      # (team, map, ability, cell)
        self.ability_rounds: Counter = Counter()  # (team, map, ability) overall
        # Agent-usage denominators for the global baseline (see
        # generate_cards): rounds a team played an agent on a map+side.
        self.agent_rounds: Counter = Counter()  # (team, map, agent, side)

        # Operator evidence. Counters are keyed by (team_id, player_id,
        # map) — the team as observed at the time of the evidence — so a
        # player who changes teams gets one profile per team (review
        # finding #2). The meta registry below keeps the latest team
        # only; per-team identity lives in these counters.
        self.op_rounds: Counter = Counter()        # (team, player, map) -> rounds w/ Op
        self.op_rounds_by_no: Counter = Counter()  # (team, player, map, round_no)
        self.op_kills: Counter = Counter()         # (team, player, map) -> kills
        self.op_team_rounds: Counter = Counter()   # (team, map, side) -> rounds
        self.op_setup: ReservoirMap = ReservoirMap(SETUP_POSITIONS_CAP)
        self.op_rounds_from_kill_only = 0  # rounds evidenced by kills alone
        self.op_rounds_from_damage_only = 0  # rounds evidenced by Op damage
        self.op_damage_events = 0  # player-damaged-player w/ Op source
        self.op_rounds_from_inventory = 0
        # Snapshots whose Operator-holder evidence was skipped because
        # the snapshot belonged to a different game than the active
        # round, or no round was active (cross-game leak guard).
        self.snapshots_skipped = 0

        # Round-time bucket stats (for validation).
        self.bucket_counts: Counter = Counter()
        self.bucket_unknown = 0
        self.ft_end_rejected = 0  # freezetime-end events outside the sane window
        # How each round's proper start was determined (item 8): rounds
        # with a sane freezetime-end event vs rounds that fell back to
        # round start + 30 s. The old "estimated" share is
        # 1 - rounds_ft_ok / rounds_count.
        self.rounds_ft_ok = 0
        # How each positioned cast's bucket was determined (item 8):
        # from the live seriesState game clock (accurate) vs the
        # occurredAt fallback (estimated). The clock is unusable when it
        # reads 0 (stale, before the clock starts), is missing, is out of
        # range, or when the clock phase cannot be determined.
        self.bucket_clock_used = 0
        self.bucket_clock_zero = 0
        self.bucket_clock_missing = 0
        self.bucket_clock_invalid = 0
        self.bucket_clock_phase_unknown = 0
        self.bucket_fallback = 0

    # -- meta ------------------------------------------------------------

    def register_team(self, team_id: str, name: str) -> None:
        """Record a team name (first non-empty name wins)."""
        if team_id and name and team_id not in self.teams:
            self.teams[team_id] = name

    def register_player(self, player_id: str, name: str, team_id: str) -> None:
        """Record a player (name + latest team).

        The meta registry deliberately keeps only the latest team: it is
        a name lookup, not evidence. Per-team identity is preserved in
        the Operator counters, which are keyed by (team_id, player_id,
        map) with the team as observed at the time of the evidence.
        """
        if not player_id:
            return
        cur = self.players.get(player_id)
        if cur is None:
            self.players[player_id] = {"name": name or player_id,
                                       "team_id": team_id or ""}
        else:
            if name:
                cur["name"] = name
            if team_id:
                cur["team_id"] = team_id

    def register_map(self, raw_name: str, bounds: dict[str, Any] | None) -> str:
        """Record a map + its bounds; returns the display name."""
        name = display_map_name(raw_name)
        if bounds and name not in self.maps:
            self.maps[name] = {
                "name": name,
                "bounds": {
                    "min": {"x": bounds["min"]["x"], "y": bounds["min"]["y"]},
                    "max": {"x": bounds["max"]["x"], "y": bounds["max"]["y"]},
                },
            }
        elif bounds and name in self.maps:
            if self.maps[name]["bounds"] != {
                "min": {"x": bounds["min"]["x"], "y": bounds["min"]["y"]},
                "max": {"x": bounds["max"]["x"], "y": bounds["max"]["y"]},
            }:
                self.map_bounds_mismatch[name] += 1
        return name


# ---------------------------------------------------------------------------
# Per-series processing
# ---------------------------------------------------------------------------


class SeriesProcessor:
    """Processes one series: events file first, then its supplement file."""

    def __init__(self, agg: Aggregator, raw_dir: str) -> None:
        self.agg = agg
        self.raw_dir = raw_dir
        # Per-series context for the supplement join:
        # event_id -> {map, bounds, team_id, player_id, side, agent, ability}
        self.ability_events: dict[str, dict[str, Any]] = {}
        # game_id -> {player_id -> agent} (agents change between maps).
        self.game_agents: dict[str, dict[str, str]] = defaultdict(dict)
        # game_id -> map display name.
        self.game_maps: dict[str, str] = {}

        # Current-round state (reset on game-started-round).
        self.game_id: str | None = None
        self.map_name: str | None = None
        self.bounds: dict[str, Any] | None = None
        self.round_no: int | None = None
        self.round_start: Any = None  # datetime
        self.round_proper_start: Any = None  # datetime (after buy phase)
        self.round_key: tuple[str, int] | None = None
        # Round-start agent per player (finding #8): the denominator for
        # ability rates uses the `character` at round start, so the
        # numerator must use the same snapshot — never an agent learned
        # from a later snapshot.
        self.round_agents: dict[str, str] = {}
        # Live game-clock state for round-time buckets (item 8): the last
        # clock value set by a game-set-gameClock event (30 = buy phase,
        # 100 = live round, 45 = after the spike is planted), the clock
        # value at plant time, and whether this round's proper start came
        # from a sane freezetime-end event.
        self.clock_phase: int | None = None
        self.plant_clock: float | None = None
        self.round_ft_ok = False
        # Last envelope sequenceNumber seen in this series' events file
        # (envelopes are numbered contiguously from 1 per series).
        self._last_seq: int | None = None
        # Per-round accumulators, flushed when the next round starts.
        self.round_casts: set[tuple[str, str, str, str, str]] = set()
        self.round_cells: set[tuple[str, str, str, str]] = set()
        self.round_ability: set[tuple[str, str, str]] = set()
        self.round_op_holders: dict[str, tuple[str, str, str]] = {}  # player_id -> (team_id, side, evidence source)
        self.round_op_teams: set[tuple[str, str]] = set()  # (team, side)

    # -- round lifecycle -------------------------------------------------

    def _flush_round(self) -> None:
        """Commit the finished round's per-round sets to global counters."""
        agg = self.agg
        for key in self.round_casts:
            agg.cast_rounds[key] += 1
        for key in self.round_cells:
            agg.cell_rounds[key] += 1
        for key in self.round_ability:
            agg.ability_rounds[key] += 1
        if self.round_key is not None and self.map_name:
            _, rno = self.round_key
            for player_id, (team_id, _side, _source) in (
                    self.round_op_holders.items()):
                agg.op_rounds[(team_id, player_id, self.map_name)] += 1
                agg.op_rounds_by_no[
                    (team_id, player_id, self.map_name, rno)] += 1
            for team_id, side in self.round_op_teams:
                agg.op_team_rounds[(team_id, self.map_name, side)] += 1
        self.round_casts.clear()
        self.round_cells.clear()
        self.round_ability.clear()
        self.round_op_holders.clear()
        self.round_op_teams.clear()

    def _start_round(self, game_id: str, round_no: int, occurred: Any,
                     state: dict[str, Any]) -> None:
        """Begin a new round: flush the old one, snapshot the new one."""
        self._flush_round()
        # A round-start without map info must not inherit the previous
        # game's map/bounds: clear them first, then apply the new round's
        # map info below (only when it actually carries a map name).
        self.map_name = None
        self.bounds = None
        agg = self.agg
        self.game_id = game_id
        self.round_no = round_no
        self.round_key = (game_id, round_no)
        self.round_start = occurred
        # Default: buy phase lasts 30 s; corrected if a sane freezetime-end
        # event arrives (see _end_freezetime).
        self.round_proper_start = (
            occurred + timedelta(seconds=BUY_PHASE_S) if occurred else None)
        agg.rounds_count += 1
        agg.games_seen.add(game_id)
        map_info = state.get("map") or {}
        if map_info.get("name"):
            self.map_name = agg.register_map(map_info["name"],
                                             map_info.get("bounds"))
            self.game_maps[game_id] = self.map_name
            self.bounds = map_info.get("bounds")
        # Round-start agent snapshot (finding #8): the ability-rate
        # denominator counts rounds by this character, so casts in this
        # round are attributed to it too.
        self.round_agents = {}
        self.clock_phase = None
        self.plant_clock = None
        self.round_ft_ok = False
        for team in state.get("teams", []):
            team_id = str(team.get("id", ""))
            side = normalise_side(team.get("side"))
            agg.register_team(team_id, team.get("name", ""))
            if self.map_name:
                agg.rounds_team_map[(team_id, self.map_name)] += 1
                agg.rounds_team_map_side[(team_id, self.map_name, side)] += 1
            for player in team.get("players", []):
                player_id = str(player.get("id", ""))
                agg.register_player(player_id, player.get("name", ""), team_id)
                char = player.get("character") or {}
                if char.get("name"):
                    self.game_agents[game_id][player_id] = char["name"]
                    self.round_agents[player_id] = char["name"]
                    if self.map_name:
                        agg.agent_rounds[
                            (team_id, self.map_name, char["name"], side)] += 1
                if self.map_name:
                    agg.rounds_player[
                        (team_id, player_id, self.map_name, round_no)] += 1
                items = (player.get("inventory") or {}).get("items", [])
                if any(it.get("id") == "operator" for it in items):
                    self._mark_operator_holder(player_id, team_id, side,
                                               source="inventory")
                    pos = player.get("position") or {}
                    if ("x" in pos and "y" in pos and self.bounds
                            and self.map_name):
                        if (coords_finite(pos["x"], pos["y"])
                                and bounds_valid(self.bounds)):
                            nx, ny, _ = normalise_xy(pos["x"], pos["y"],
                                                     self.bounds)
                            agg.op_setup[
                                (team_id, player_id, self.map_name)].add(
                                {"x": nx, "y": ny, "side": side})
                        else:
                            agg.invalid_coord_points += 1

    def _end_freezetime(self, occurred: Any) -> None:
        """Correct the round-proper start when the event timing is sane."""
        if occurred is None or self.round_start is None:
            return
        delta = (occurred - self.round_start).total_seconds()
        if FREEZETIME_MIN_S <= delta <= FREEZETIME_MAX_S:
            self.round_proper_start = occurred
            if not self.round_ft_ok:
                self.round_ft_ok = True
                self.agg.rounds_ft_ok += 1
        else:
            self.agg.ft_end_rejected += 1

    # Evidence tiers for Operator possession, strongest first. A round is
    # counted under its STRONGEST evidence only: a kill-only round that
    # later gains a snapshot (or damage) is upgraded, never double-counted.
    _OP_EVIDENCE_RANK = {"inventory": 0, "damage": 1, "kill": 2}

    def _mark_operator_holder(self, player_id: str, team_id: str, side: str,
                              source: str = "inventory",
                              from_inventory: bool | None = None) -> None:
        """Record that a player held an Operator this round.

        The holder is stored with the team as observed here, so the
        flush attributes the round to that team, not to the player's
        latest team in the meta registry. ``source`` is one of
        "inventory" (round-start/end snapshot or pickup), "damage"
        (Operator damage dealt this round), or "kill" (Operator kill
        this round). ``from_inventory`` is kept as a deprecated alias.
        """
        if from_inventory is not None:
            source = "inventory" if from_inventory else "kill"
        agg = self.agg
        prev = self.round_op_holders.get(player_id)
        if prev is None:
            self.round_op_holders[player_id] = (team_id, side, source)
            self._count_op_evidence(source, +1)
        elif (self._OP_EVIDENCE_RANK[source]
                < self._OP_EVIDENCE_RANK[prev[2]]):
            # Stronger evidence arrived later in the round (e.g. an
            # Operator kill followed by a round-end inventory snapshot):
            # upgrade the round to the stronger tier.
            self._count_op_evidence(prev[2], -1)
            self._count_op_evidence(source, +1)
            self.round_op_holders[player_id] = (team_id, side, source)
        if team_id:
            self.round_op_teams.add((team_id, side))

    def _count_op_evidence(self, source: str, delta: int) -> None:
        """Adjust the per-tier Operator-round counters by ``delta``."""
        if source == "inventory":
            self.agg.op_rounds_from_inventory += delta
        elif source == "damage":
            self.agg.op_rounds_from_damage_only += delta
        else:  # "kill"
            self.agg.op_rounds_from_kill_only += delta

    def _round_elapsed(self, occurred: Any) -> float | None:
        """Seconds since the round proper started (None if unknown)."""
        if occurred is None or self.round_proper_start is None:
            return None
        return max(0.0, (occurred - self.round_proper_start).total_seconds())

    def _game_clock(self, ev: dict[str, Any]) -> float | None:
        """Live round clock (seconds remaining) from the event's seriesState.

        The seriesState snapshot carries the game's countdown clock for
        the current game (matched by game id; a single-game entry is
        used as a fallback). Returns None when the event carries no clock
        for this game. The clock is 0 while it has not started yet.
        """
        games = (ev.get("seriesState") or {}).get("games") or []
        clock: Any = None
        for game in games:
            if str(game.get("id", "")) == (self.game_id or ""):
                clock = (game.get("clock") or {}).get("currentSeconds")
                break
        if clock is None and len(games) == 1:
            clock = (games[0].get("clock") or {}).get("currentSeconds")
        if isinstance(clock, (int, float)):
            return float(clock)
        return None

    def _cast_elapsed(self, ev: dict[str, Any],
                      occurred: Any) -> tuple[float | None, str]:
        """Seconds since the round proper started for one cast.

        Primary source: the live seriesState game clock (item 8). The
        clock counts down from 100 during the live round, from 30 during
        the buy phase, and from 45 after the spike is planted; the
        current phase comes from the game-set-gameClock events seen so
        far in stream order (immune to occurredAt delays). A clock value
        above 45 can only be the live-round countdown, so it is trusted
        even when the phase tracker missed the 100-set event. Fallback:
        the envelope occurredAt relative to the round-proper start (the
        old method — an estimate whenever occurredAt is delayed).

        Returns (elapsed, method) with method "clock" or "fallback";
        elapsed is None only when neither source can time the cast.
        Counters record exactly why the clock could not be used.
        """
        agg = self.agg
        clock = self._game_clock(ev)
        if clock is None:
            agg.bucket_clock_missing += 1
        elif not math.isfinite(clock):
            agg.bucket_clock_invalid += 1
        elif clock == 0:
            # Stale clock: the game clock has not started yet (seen on
            # casts emitted before the first clock-set event).
            agg.bucket_clock_zero += 1
        elif not 0.0 < clock <= 100.0:
            agg.bucket_clock_invalid += 1
        else:
            elapsed: float | None = None
            if clock > 45.0:
                elapsed = 100.0 - clock  # live round, whatever the phase
            elif self.clock_phase == 30:
                elapsed = 0.0  # buy phase counts as 0-20s
            elif self.clock_phase == 100:
                elapsed = 100.0 - clock
            elif self.clock_phase == 45 and self.plant_clock is not None:
                elapsed = ((100.0 - self.plant_clock) + (45.0 - clock))
            if elapsed is not None:
                agg.bucket_clock_used += 1
                return elapsed, "clock"
            agg.bucket_clock_phase_unknown += 1
        fallback = self._round_elapsed(occurred)
        if fallback is not None:
            agg.bucket_fallback += 1
        return fallback, "fallback"

    # -- events pass -----------------------------------------------------

    def process_events(self, path: str) -> None:
        """Stream one series' events file and update the aggregates."""
        agg = self.agg
        self._last_seq = None
        for env in stream_jsonl_zst(path):
            # Envelope sequence numbers are contiguous from 1 per series;
            # a gap means envelopes are missing mid-file.
            seq = env.get("sequenceNumber")
            if isinstance(seq, int):
                agg.env_seq_checked += 1
                if self._last_seq is not None and seq != self._last_seq + 1:
                    agg.env_seq_gaps += 1
                self._last_seq = seq
            occurred = parse_iso(env.get("occurredAt"))
            for ev in env.get("events", []):
                agg.events_processed += 1
                etype = ev.get("type")
                actor = ev.get("actor") or {}
                state = actor.get("state") or {}

                if etype == "game-started-round":
                    segments = (actor.get("stateDelta") or {}).get("segments", [])
                    rno = None
                    for seg in segments:
                        if seg.get("type") == "round":
                            rno = seg.get("sequenceNumber")
                    if rno is None:
                        m = re.search(r"round-(\d+)", str(actor.get("id", "")))
                        rno = int(m.group(1)) if m else (
                            (self.round_no or 0) + 1)
                    self._start_round(str(actor.get("id", "")), int(rno),
                                      occurred, state)
                elif etype == "round-ended-freezetime":
                    self._end_freezetime(occurred)
                elif etype == "game-set-gameClock":
                    # Live round-clock phase for bucket timing (item 8):
                    # 30 = buy phase, 100 = live round, 45 = post-plant.
                    # Stream order (not occurredAt) defines the phase.
                    clk = (state.get("clock") or {}).get("currentSeconds")
                    if isinstance(clk, (int, float)):
                        self.clock_phase = int(clk)
                elif etype in ("player-completed-plantBomb",
                               "team-completed-plantBomb"):
                    # The spike is planted: the clock is set to 45 and
                    # counts down from there. Remember the clock value at
                    # plant time so post-plant casts can be timed.
                    self.clock_phase = 45
                    planted_at = self._game_clock(ev)
                    if planted_at is not None and math.isfinite(planted_at):
                        self.plant_clock = planted_at
                elif etype in ("game-ended-round", "game-started-gameClock"):
                    # End-of-round / game-start snapshots: agent mapping +
                    # Operator inventory evidence (no setup positions here —
                    # those come from round-start snapshots only).
                    # The actor of these events is the game itself; prefer
                    # its id over the (possibly stale) current game id.
                    # Verified against real data (series 2833629): the
                    # round actor id IS the game UUID, so the snapshot
                    # actor id compares directly with self.game_id — no
                    # prefix stripping needed.
                    gid = (str(actor.get("id", ""))
                           if actor.get("type") == "game"
                           else (self.game_id or str(actor.get("id", ""))))
                    if (etype == "game-started-gameClock" and gid
                            and gid != self.game_id):
                        # A snapshot for a new game arrived before its
                        # first round-start (observed: the envelope right
                        # before the new game's first round). Close the
                        # previous round and drop all stale round context
                        # so nothing from the old game can leak into it.
                        self._flush_round()
                        self.round_key = None
                        self.round_no = None
                        self.map_name = None
                        self.bounds = None
                        self.round_start = None
                        self.round_proper_start = None
                        self.round_agents = {}
                        self.clock_phase = None
                        self.plant_clock = None
                        self.round_ft_ok = False
                        self.game_id = gid
                    # Operator-holder evidence only counts for the round
                    # that is actually active: the snapshot must belong
                    # to the current game AND a round must be open. For
                    # game-ended-round the snapshot must also name the
                    # current round (a late snapshot for an already
                    # flushed round must not land in the next round).
                    # Anything else is a cross-game leak: skip the holder
                    # marking (team/player/agent mapping is still
                    # registered — game_agents is keyed per game) and
                    # count the skipped snapshot.
                    round_matches = True
                    if etype == "game-ended-round":
                        for seg in (actor.get("stateDelta") or {}).get(
                                "segments", []):
                            if (seg.get("type") == "round"
                                    and seg.get("sequenceNumber") is not None):
                                round_matches = (
                                    int(seg["sequenceNumber"])
                                    == (self.round_no or -1))
                    holder_ok = (gid == self.game_id
                                 and self.round_key is not None
                                 and round_matches)
                    if not holder_ok:
                        agg.snapshots_skipped += 1
                    for team in state.get("teams", []):
                        team_id = str(team.get("id", ""))
                        side = normalise_side(team.get("side"))
                        agg.register_team(team_id, team.get("name", ""))
                        for player in team.get("players", []):
                            player_id = str(player.get("id", ""))
                            agg.register_player(player_id,
                                                player.get("name", ""), team_id)
                            char = player.get("character") or {}
                            if char.get("name"):
                                self.game_agents[gid][player_id] = char["name"]
                            items = (player.get("inventory") or {}).get(
                                "items", [])
                            if (holder_ok and any(
                                    it.get("id") == "operator"
                                    for it in items)):
                                self._mark_operator_holder(
                                    player_id, team_id, side,
                                    from_inventory=True)
                elif etype == "player-used-ability":
                    self._handle_ability_cast(ev, occurred)
                elif etype == "player-damaged-player":
                    self._handle_damage(ev)
                elif etype == "player-pickedUp-item":
                    target = ev.get("target") or {}
                    if target.get("id") == "operator":
                        player_id = str(actor.get("id", ""))
                        team_id = str(state.get("teamId", ""))
                        self._mark_operator_holder(
                            player_id, team_id,
                            normalise_side(state.get("side")),
                            from_inventory=True)
                elif etype == "player-killed-player":
                    self._handle_kill(ev)
        self._flush_round()

    def _handle_ability_cast(self, ev: dict[str, Any], occurred: Any) -> None:
        """Record one ability cast: heatmap point + tendency signal + join.

        Finding #7: a cast is counted even when it has no coordinates —
        only the spatial outputs (heatmap point, placement cell) require
        a position. Finding #8: the tendency counters use the round-start
        agent and the attack/defense side only — the same population the
        denominators measure. Casts outside that population are counted
        as excluded, never forced into a rate.
        """
        agg = self.agg
        agg.casts_seen += 1
        actor = ev.get("actor") or {}
        state = actor.get("state") or {}
        game_state = state.get("game") or {}
        player_id = str(actor.get("id", ""))
        team_id = str(state.get("teamId", ""))
        side = normalise_side(state.get("side"))
        ability = str((ev.get("target") or {}).get("id", ""))
        # Round-start agent first (the denominator's population); fall
        # back to the latest snapshot mapping only for the heatmap label.
        agent = self.round_agents.get(player_id)
        agent_known = agent is not None
        if not agent_known:
            agent = (self.game_agents.get(self.game_id or "", {})
                     .get(player_id, "unknown"))
        agg.register_player(player_id, state.get("name", ""), team_id)
        if self.map_name is None or self.bounds is None:
            agg.casts_no_map_context += 1
            return  # no map context yet (should not happen after round 1)
        pos = game_state.get("position") or {}
        has_pos = ("x" in pos and "y" in pos
                   and coords_finite(pos["x"], pos["y"])
                   and bounds_valid(self.bounds))
        if not has_pos:
            agg.casts_no_position += 1
            agg.casts_no_position_by_ability[ability] += 1
            if ("x" in pos and "y" in pos
                    and not (coords_finite(pos["x"], pos["y"])
                             and bounds_valid(self.bounds))):
                agg.invalid_coord_points += 1
        else:
            nx, ny, in_bounds = normalise_xy(pos["x"], pos["y"], self.bounds)
            if not in_bounds:
                agg.oob_points += 1
            elapsed, _method = self._cast_elapsed(ev, occurred)
            bucket = round_time_bucket(elapsed)
            agg.bucket_counts[bucket] += 1
            if bucket == "unknown":
                agg.bucket_unknown += 1
            agg.casts_total += 1
            agg.heatmap_total += 1
            agg.heatmap_by_map_total[self.map_name] += 1
            agg.heatmap_points[self.map_name].add({
                "map": self.map_name,
                "team_id": team_id,
                "player_id": player_id,
                "agent": agent,
                "ability": ability,
                "side": side,
                "x": nx,
                "y": ny,
                "round_time_bucket": bucket,
            })
            # Per-round tendency signals.
            if is_placeable(ability):
                self.round_cells.add(
                    (team_id, self.map_name, ability, sector_label(nx, ny)))
        # Non-spatial tendency signals: the cast counts towards ability
        # frequency even without coordinates — but only on the
        # denominator's population (finding #8). Anything outside it is
        # counted as excluded, not silently folded into a rate.
        excluded = False
        if not agent_known:
            agg.casts_excluded_unknown_agent += 1
            excluded = True
        if side not in ("attack", "defense"):
            agg.casts_excluded_unknown_side += 1
            excluded = True
        if excluded:
            agg.casts_excluded_total += 1
        else:
            self.round_casts.add(
                (team_id, self.map_name, agent, ability, side))
            self.round_ability.add((team_id, self.map_name, ability))
        # Context for the supplement join (finding #7): the supplement
        # carries its own position, view, and velocity, so a cast without
        # coordinates in the event can still project a landing zone.
        self.ability_events[ev.get("id", "")] = {
            "map": self.map_name,
            "bounds": self.bounds,
            "team_id": team_id,
            "player_id": player_id,
            "side": side,
            "agent": agent,
            "ability": ability,
        }

    def _handle_damage(self, ev: dict[str, Any]) -> None:
        """Record Operator damage as possession evidence (item 8).

        A player-damaged-player event whose round delta lists the
        Operator as a damage source proves the actor held the Operator
        this round — including rounds with Operator damage but no kill,
        which the kill fallback cannot see. Tier: below inventory
        snapshots, above kills (see _mark_operator_holder).
        """
        agg = self.agg
        if self.map_name is None:
            return
        actor = ev.get("actor") or {}
        state = actor.get("state") or {}
        delta = (actor.get("stateDelta") or {}).get("round") or {}
        sources = delta.get("damageDealtSources") or []
        if not any(((src.get("source") or {}).get("name") or "").lower()
                   == "operator" for src in sources):
            return
        player_id = str(actor.get("id", ""))
        team_id = str(state.get("teamId", ""))
        side = normalise_side(state.get("side"))
        agg.op_damage_events += 1
        self._mark_operator_holder(player_id, team_id, side,
                                   source="damage")

    def _handle_kill(self, ev: dict[str, Any]) -> None:
        """Record Operator kills (and kill-based ownership fallback)."""
        agg = self.agg
        if self.map_name is None:
            return
        actor = ev.get("actor") or {}
        state = actor.get("state") or {}
        delta = (actor.get("stateDelta") or {}).get("round") or {}
        op_kills = (delta.get("weaponKills") or {}).get("operator", 0)
        if not op_kills:
            return
        player_id = str(actor.get("id", ""))
        team_id = str(state.get("teamId", ""))
        side = normalise_side(state.get("side"))
        agg.op_kills[(team_id, player_id, self.map_name)] += int(op_kills)
        # Fallback ownership evidence: a kill proves the player held the
        # weapon this round even when no inventory snapshot caught it.
        self._mark_operator_holder(player_id, team_id, side,
                                   from_inventory=False)

    # -- supplement pass -------------------------------------------------

    def process_supplement(self, path: str) -> None:
        """Stream one series' ability supplement; join + project landings."""
        agg = self.agg
        for rec in stream_jsonl_zst(path):
            agg.suppl_total += 1
            if not rec.get("in_grid"):
                continue
            agg.suppl_in_grid += 1
            ctx = self.ability_events.get(rec.get("grid_event_id") or "")
            if ctx is None:
                agg.suppl_missed += 1
                continue
            agg.suppl_joined += 1
            ability = ctx["ability"]
            if not is_throwable(ability):
                continue
            if rec.get("quality") == "gap_exceeded":
                # GRID warns that interpolated frames may cross rounds.
                agg.suppl_gap_exceeded += 1
                continue
            interp = rec.get("interpolated") or rec.get("frame_before") or {}
            pos = interp.get("position") or {}
            view = interp.get("view") or {}
            vel = interp.get("velocity") or {}
            # All nine components must be present finite numbers (finding
            # #15): null/NaN components used to fail in float() or silently
            # become zero. Invalid records are counted, not projected.
            def _vec3_ok(v: Any) -> bool:
                return (isinstance(v, dict) and all(
                    isinstance(v.get(k), (int, float))
                    and math.isfinite(v[k]) for k in ("x", "y", "z")))

            if not all(_vec3_ok(v) for v in (pos, view, vel)):
                agg.suppl_invalid += 1
                continue
            if not bounds_valid(ctx["bounds"]):
                agg.suppl_invalid += 1
                continue
            est = project_landing(pos, view, vel, ability)
            if est is None:
                continue
            bounds = ctx["bounds"]
            cast_x, cast_y, cast_ok = normalise_xy(pos["x"], pos["y"], bounds)
            est_x, est_y, est_ok = normalise_xy(est[0], est[1], bounds)
            if not (cast_ok and est_ok):
                agg.landing_oob += 1
            if not est_ok:
                agg.landing_clamped += 1
            agg.landing_total += 1
            agg.landing_zones[ctx["map"]].add({
                "map": ctx["map"],
                "team_id": ctx["team_id"],
                "player_id": ctx["player_id"],
                "ability": ability,
                "cast_x": cast_x,
                "cast_y": cast_y,
                "est_x": est_x,
                "est_y": est_y,
                "confidence": confidence_for(rec),
                "method": LANDING_METHOD,
            })

    # -- driver ----------------------------------------------------------

    def process_series(self, series_id: str) -> bool:
        """Process one series' events + supplement files. Returns success.

        A missing events file is a hard failure (finding #10): it raises
        ``FileNotFoundError`` naming the file instead of returning False
        and letting the run silently produce partial aggregates. A missing
        supplement file is not fatal — one series (2855902) has none
        upstream — but it is recorded per series for the validation
        report. Corrupt input raises ``InputIntegrityError`` (also fatal
        for the series; the driver records it and exits non-zero).
        """
        events_path = os.path.join(self.raw_dir, "val",
                                   f"events_{series_id}_grid.jsonl.zst")
        suppl_path = os.path.join(self.raw_dir, "supplement",
                                  f"{series_id}.jsonl.zst")
        if not os.path.exists(events_path):
            raise FileNotFoundError(
                f"required events file missing for series {series_id}: "
                f"{events_path}")
        self.process_events(events_path)
        if os.path.exists(suppl_path):
            self.process_supplement(suppl_path)
        elif series_id not in self.agg.series_missing_supplement:
            self.agg.series_missing_supplement.append(series_id)
        return True


# ---------------------------------------------------------------------------
# Output builders
# ---------------------------------------------------------------------------


def build_meta(agg: Aggregator, series_ids: list[str],
               heatmap_kept: int) -> dict[str, Any]:
    """meta.json: coverage + registries + sampling disclosure."""
    teams = [{"id": tid, "name": name}
             for tid, name in sorted(agg.teams.items(), key=lambda kv: kv[1])]
    players = [{"id": pid, "name": info["name"], "team_id": info["team_id"]}
               for pid, info in sorted(agg.players.items(),
                                       key=lambda kv: kv[1]["name"].lower())]
    maps = [agg.maps[name] for name in sorted(agg.maps)]
    return {
        "generated_at": now_iso(),
        "series_count": agg.series_processed,
        "games_count": len(agg.games_seen),
        "rounds_count": agg.rounds_count,
        "events_processed": agg.events_processed,
        "teams": teams,
        "players": players,
        "maps": maps,
        # Extra (documented) fields — the frontend ignores unknown keys.
        "series_ids": series_ids,
        "casts": {
            "seen": agg.casts_seen,
            "with_position": agg.casts_total,
            "without_position": agg.casts_no_position,
            "no_map_context": agg.casts_no_map_context,
            "without_position_by_ability": dict(
                sorted(agg.casts_no_position_by_ability.items(),
                       key=lambda kv: (-kv[1], kv[0]))),
        },
        "excluded_from_ability_rates": {
            # Casts outside the denominator's population (round-start
            # agent, attack/defense side). A cast can fail both checks;
            # "total" counts unique casts. See METHODOLOGY.md §5.3.
            "unknown_agent": agg.casts_excluded_unknown_agent,
            "unknown_side": agg.casts_excluded_unknown_side,
            "total": agg.casts_excluded_total,
        },
        "round_time_buckets": {
            "method": ("live seriesState game clock when usable "
                       "(countdown from 100, 30 in buy phase, 45 after "
                       "plant); envelope occurredAt relative to the "
                       "round-proper start as fallback"),
            "clock_used": agg.bucket_clock_used,
            "fallback_occurredAt": agg.bucket_fallback,
            "clock_unusable_zero": agg.bucket_clock_zero,
            "clock_unusable_missing": agg.bucket_clock_missing,
            "clock_unusable_invalid": agg.bucket_clock_invalid,
            "clock_unusable_phase_unknown": agg.bucket_clock_phase_unknown,
            "rounds_with_freezetime_end": agg.rounds_ft_ok,
            "rounds_total": agg.rounds_count,
        },
        "operator_evidence": {
            "rounds_from_inventory": agg.op_rounds_from_inventory,
            "rounds_from_damage_only": agg.op_rounds_from_damage_only,
            "rounds_from_kill_only": agg.op_rounds_from_kill_only,
            "operator_damage_events": agg.op_damage_events,
        },
        "input_integrity": {
            "series_failed": agg.series_failed,
            "failures": agg.series_failures,
            "series_missing_supplement": agg.series_missing_supplement,
            "envelope_sequence_gaps": agg.env_seq_gaps,
            "envelopes_checked": agg.env_seq_checked,
            "invalid_coord_points": agg.invalid_coord_points,
            "supplement_invalid_records": agg.suppl_invalid,
            "supplement_gap_exceeded": agg.suppl_gap_exceeded,
        },
        "heatmap_sampling": {
            "points_total": agg.heatmap_total,
            "points_kept": heatmap_kept,
            "method": ("reservoir sampling per map (cap "
                       f"{agg.heatmap_cap}/map, seed 42); deterministic "
                       "random subsampling (seed 42) applied only if the "
                       "8 MB total budget would otherwise be exceeded"),
            "per_map_cap": agg.heatmap_cap,
        },
        "landing_zones_note": (
            "landing-zones.json contains ballistic-projection ESTIMATES, not "
            "measured landing positions — see pipeline/README.md"
        ),
        "operator_evidence_note": (
            "rounds_with_operator from inventory snapshots (game-started-round "
            "/ game-ended-round) + player-pickedUp-item; Operator kills used "
            "as fallback evidence when no snapshot exists"
        ),
    }


def build_heatmaps(agg: Aggregator) -> list[dict[str, Any]]:
    """All sampled heatmap points, sorted for stable output."""
    points: list[dict[str, Any]] = []
    for name in sorted(agg.heatmap_points):
        points.extend(agg.heatmap_points[name].items)
    points.sort(key=lambda p: (p["map"], p["team_id"], p["player_id"],
                               p["ability"], p["x"], p["y"]))
    return points


def build_landing_zones(agg: Aggregator) -> list[dict[str, Any]]:
    """All sampled landing-zone estimates, sorted for stable output."""
    zones: list[dict[str, Any]] = []
    for name in sorted(agg.landing_zones):
        zones.extend(agg.landing_zones[name].items)
    zones.sort(key=lambda z: (z["map"], z["team_id"], z["ability"],
                              z["cast_x"], z["cast_y"]))
    return zones


def build_operators(agg: Aggregator) -> list[dict[str, Any]]:
    """Per-(team, player) Operator profiles (only players with Op evidence).

    A player who changed teams gets one profile per team, each with that
    team's own rounds — historical evidence is never attributed to the
    player's latest team. ``observed_ownership_by_round`` is the share of
    games in which the player held the Operator on that round number on
    that map (observed ownership, not purchases); ``rounds_played`` is
    the denominator for ``rounds_with_operator``. Setup positions are
    deduplicated by (x, y, side) within the sampled set.
    """

    def rounds_played(team_id: str, player_id: str,
                      map_name: str) -> int:
        """Rounds the player played for that team on that map."""
        return sum(played for (t, p, m, _r), played
                   in agg.rounds_player.items()
                   if t == team_id and p == player_id and m == map_name)

    def ownership_by_round(team_id: str, player_id: str,
                           map_name: str) -> dict[str, float]:
        """Per-round-number observed-ownership share for (team, player, map)."""
        rates: dict[str, float] = {}
        for (t, p, m, rno), played in agg.rounds_player.items():
            if t != team_id or p != player_id or m != map_name:
                continue
            with_op = agg.op_rounds_by_no.get((t, p, m, rno), 0)
            rates[str(rno)] = round(with_op / played, 3) if played else 0.0
        return dict(sorted(rates.items(), key=lambda kv: int(kv[0])))

    def deduped_setups(team_id: str, player_id: str,
                       map_name: str) -> list[dict[str, Any]]:
        """Setup positions with duplicate (x, y, side) observations removed."""
        seen: set[tuple[Any, Any, str]] = set()
        out: list[dict[str, Any]] = []
        for pos in agg.op_setup.get(
                (team_id, player_id, map_name), Reservoir(0)).items:
            key = (pos["x"], pos["y"], pos["side"])
            if key not in seen:
                seen.add(key)
                out.append(pos)
        return out

    def map_entry(team_id: str, player_id: str, map_name: str,
                  rounds_with_op: int, kills: int) -> dict[str, Any]:
        return {
            "rounds_played": rounds_played(team_id, player_id, map_name),
            "rounds_with_operator": rounds_with_op,
            "operator_kills": kills,
            "observed_ownership_by_round": ownership_by_round(
                team_id, player_id, map_name),
            "setup_positions": deduped_setups(team_id, player_id, map_name),
        }

    profiles: dict[tuple[str, str], dict[str, Any]] = {}
    for (team_id, player_id, map_name), rounds in agg.op_rounds.items():
        prof = profiles.setdefault((team_id, player_id), {
            "player_id": player_id,
            "player_name": agg.players.get(player_id, {}).get("name", player_id),
            "team_id": team_id,
            "maps": {},
        })
        prof["maps"][map_name] = map_entry(
            team_id, player_id, map_name, rounds,
            agg.op_kills.get((team_id, player_id, map_name), 0))
    # Players with Operator kills but no inventory-snapshot round (their
    # rounds are still counted via the kill fallback, so they are already
    # in op_rounds; this is only a safety net for kills without a round).
    for (team_id, player_id, map_name), kills in agg.op_kills.items():
        prof = profiles.setdefault((team_id, player_id), {
            "player_id": player_id,
            "player_name": agg.players.get(player_id, {}).get(
                "name", player_id),
            "team_id": team_id,
            "maps": {},
        })
        if map_name not in prof["maps"]:
            prof["maps"][map_name] = map_entry(
                team_id, player_id, map_name,
                agg.op_rounds.get((team_id, player_id, map_name), 0), kills)
    out = sorted(profiles.values(),
                 key=lambda p: (-sum(m["rounds_with_operator"]
                                     for m in p["maps"].values()),
                                p["player_name"].lower()))
    return out


def _side_word(side: str) -> str:
    return {"attack": "attack", "defense": "defense"}.get(side, side)


def generate_cards(agg: Aggregator,
                   team_filter: set[str] | None) -> list[dict[str, Any]]:
    """Rule-template tendency cards per (team, map).

    Three tendency families, all with n >= MIN_ROUNDS_TENDENCY rounds:
    (1) agent+ability usage rate, (2) placeable-ability sector clustering,
    (3) team Operator usage per side. Top MAX_CARDS_PER_TEAM_MAP cards per
    (team, map), ranked by n then frequency.
    """
    # Group cast-rounds by (team, map, agent, ability) with side detail.
    by_combo: dict[tuple[str, str, str, str], dict[str, int]] = defaultdict(
        lambda: {"n": 0, "attack": 0, "defense": 0})
    for (team, map_name, agent, ability, side), n in agg.cast_rounds.items():
        key = (team, map_name, agent, ability)
        by_combo[key]["n"] += n
        if side in ("attack", "defense"):
            by_combo[key][side] += n

    # Global baseline per (agent, ability): how often the ability is used
    # in rounds where the agent is played, across ALL teams+maps. A team
    # tendency must beat this baseline by a clear margin — otherwise
    # routine abilities (Astra placing stars, Vyse raising her wall) would
    # flood the cards at ~100% for every team. Abilities with a baseline
    # above 0.90 are ubiquitous mechanics, not tendencies.
    baseline_cast: Counter = Counter()
    for (_t, _m, agent, ability, _s), n in agg.cast_rounds.items():
        baseline_cast[(agent, ability)] += n
    baseline_agent: Counter = Counter()
    for (team, map_name, agent, side), n in agg.agent_rounds.items():
        baseline_agent[agent] += n

    def baseline(agent: str, ability: str) -> float:
        denom = baseline_agent.get(agent, 0)
        return baseline_cast.get((agent, ability), 0) / denom if denom else 0.0

    cards_by_tm: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    def add(team: str, map_name: str, tendency: str, numerator: int,
            denominator: int, response: str) -> None:
        """Append one card with an explicit numerator/denominator.

        ``n`` is the numerator (positive rounds), NOT the sample size;
        ``frequency`` is numerator / denominator, rounded to 3 decimals.
        """
        cards_by_tm[(team, map_name)].append({
            "team_id": team,
            "map": map_name,
            "tendency": tendency,
            "n": numerator,
            "numerator": numerator,
            "denominator": denominator,
            "frequency": round(numerator / denominator, 3) if denominator else 0.0,
            "response": response,
        })

    for (team, map_name), rounds_total in agg.rounds_team_map.items():
        if team_filter is not None and team not in team_filter:
            continue
        if rounds_total < MIN_ROUNDS_TENDENCY:
            continue
        # (1) Ability usage tendencies. Frequency is measured against the
        # rounds the team actually played that agent (not all rounds), and
        # must beat the global baseline for the (agent, ability) pair.
        for (t, m, agent, ability), counts in by_combo.items():
            if t != team or m != map_name:
                continue
            base = baseline(agent, ability)
            if base > 0.90:
                continue  # ubiquitous mechanic, not a tendency
            n = counts["n"]
            if n < MIN_ROUNDS_TENDENCY:
                continue
            agent_rounds = sum(
                agg.agent_rounds.get((team, map_name, agent, s), 0)
                for s in ("attack", "defense"))
            if not agent_rounds:
                continue
            freq = n / agent_rounds
            threshold = max(MIN_FREQ_ABILITY, base + 0.15)
            # Prefer a side-specific variant when it clearly dominates.
            best_side, best_freq, best_n = None, 0.0, 0
            best_side_agent_rounds = 0
            for side in ("attack", "defense"):
                side_agent_rounds = agg.agent_rounds.get(
                    (team, map_name, agent, side), 0)
                if (side_agent_rounds
                        and counts[side] >= MIN_ROUNDS_TENDENCY):
                    f = counts[side] / side_agent_rounds
                    if f > best_freq:
                        best_side, best_freq = side, f
                        best_n = counts[side]
                        best_side_agent_rounds = side_agent_rounds
            if (best_side is not None and best_freq >= threshold
                    and best_freq >= freq + 0.15):
                add(team, map_name,
                    f"{pretty_agent(agent)} uses {pretty_ability(ability)} "
                    f"in {round(best_freq * 100)}% of {_side_word(best_side)} rounds",
                    best_n, best_side_agent_rounds,
                    RESPONSE_TEMPLATES[ability_category(ability)])
            elif freq >= threshold:
                add(team, map_name,
                    f"{pretty_agent(agent)} uses {pretty_ability(ability)} "
                    f"in {round(freq * 100)}% of rounds",
                    n, agent_rounds,
                    RESPONSE_TEMPLATES[ability_category(ability)])
        # (2) Cast-sector clustering — the sector is where the caster
        # stood when casting (cell_rounds keys on the actor's position),
        # NOT where the utility lands, so the label says "casts".
        for (t, m, ability, cell), n_cell in agg.cell_rounds.items():
            if t != team or m != map_name:
                continue
            if n_cell < MIN_ROUNDS_TENDENCY:
                continue
            n_ability = agg.ability_rounds.get((team, map_name, ability), 0)
            share = n_cell / n_ability if n_ability else 0.0
            freq = n_cell / rounds_total
            if freq >= MIN_FREQ_CELL and share >= MIN_CELL_SHARE:
                add(team, map_name,
                    f"{pretty_ability(ability)} casts concentrated in "
                    f"sector {cell} ({round(share * 100)}% of uses)",
                    n_cell, rounds_total,
                    RESPONSE_TEMPLATES["cast-sector"])
        # (3) Team Operator usage per side.
        for side in ("attack", "defense"):
            side_rounds = agg.rounds_team_map_side.get(
                (team, map_name, side), 0)
            n_op = agg.op_team_rounds.get((team, map_name, side), 0)
            if (side_rounds and n_op >= MIN_ROUNDS_TENDENCY
                    and n_op / side_rounds >= MIN_FREQ_OPERATOR):
                add(team, map_name,
                    f"Operator in {round(n_op / side_rounds * 100)}% of "
                    f"{_side_word(side)} rounds",
                    n_op, side_rounds,
                    RESPONSE_TEMPLATES["operator"])

    cards: list[dict[str, Any]] = []
    for (team, map_name), tm_cards in cards_by_tm.items():
        tm_cards.sort(key=lambda c: (-c["n"], -c["frequency"], c["tendency"]))
        cards.extend(tm_cards[:MAX_CARDS_PER_TEAM_MAP])
    cards.sort(key=lambda c: (c["team_id"], c["map"], -c["n"]))
    return cards


# ---------------------------------------------------------------------------
# Budget enforcement
# ---------------------------------------------------------------------------


def json_size(obj: Any, compact: bool) -> int:
    """Byte size of an object as it will be written."""
    if compact:
        return len(json.dumps(obj, separators=(",", ":"),
                              ensure_ascii=False).encode("utf-8"))
    return len(json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8"))


def enforce_budget(outputs: dict[str, tuple[Any, bool]],
                   budget: int) -> tuple[dict[str, int], dict[str, int]]:
    """Downsample heatmaps/landing zones until the total fits the budget.

    ``outputs`` maps filename -> (object, compact?). Heatmaps are
    downsampled first (they dominate the size), then landing zones.
    Downsampling is a DETERMINISTIC RANDOM subsample (``random.Random``
    with fixed seed ``DOWNSAMPLE_SEED``), not the old systematic stride
    over the sorted list — taking every second sorted item is not a
    uniform random sample (finding #9). Returns (final per-file sizes
    in bytes, halvings applied per file).
    """
    def total() -> int:
        return sum(json_size(obj, comp) for obj, comp in outputs.values())

    strides: dict[str, int] = {}
    while total() > budget:
        # Prefer shrinking the largest downsampleable file.
        cands = [f for f in ("heatmaps.json", "landing-zones.json")
                 if f in outputs and len(outputs[f][0]) > 100]
        if not cands:
            break
        target = max(cands, key=lambda f: json_size(*outputs[f]))
        strides[target] = strides.get(target, 0) + 1
        obj, comp = outputs[target]
        # Deterministic random halving: same seed + same input list
        # always yields the same sample. The input list is sorted, so
        # the sample is reproducible across runs; re-sort the sampled
        # items (canonical JSON order) so the file stays ordered.
        rng = random.Random(DOWNSAMPLE_SEED)
        keep = len(obj) // 2
        sampled = rng.sample(obj, keep)
        sampled.sort(key=lambda item: json.dumps(item, sort_keys=True))
        outputs[target] = (sampled, comp)
    return ({f: json_size(obj, comp) for f, (obj, comp) in outputs.items()},
            strides)


# ---------------------------------------------------------------------------
# Validation report
# ---------------------------------------------------------------------------


def write_validation_md(path: str, agg: Aggregator,
                        sizes: dict[str, int],
                        heatmap_kept: int, landing_kept: int,
                        halvings: dict[str, int] | None = None) -> None:
    """Write pipeline/VALIDATION.md with the run's validation numbers."""
    join_rate = (agg.suppl_joined / agg.suppl_in_grid
                 if agg.suppl_in_grid else 0.0)
    total_bytes = sum(sizes.values())
    lines = [
        "# SIGHTLINE — Validation Report (pipeline)",
        "",
        f"Generated: {now_iso()} — run `python pipeline/aggregate.py` to regenerate.",
        "",
        "## Coverage",
        "",
        f"- Series processed: **{agg.series_processed}**"
        + (f" (failed: {', '.join(agg.series_failed)})"
           if agg.series_failed else ""),
        f"- Games: **{len(agg.games_seen)}**",
        f"- Rounds: **{agg.rounds_count}**",
        f"- Events processed: **{agg.events_processed}**",
        f"- Ability casts seen: **{agg.casts_seen}** "
        f"({agg.casts_total:,} with a position, "
        f"{agg.casts_no_position:,} without a position, "
        f"{agg.casts_no_map_context:,} with no map context)",
        f"- Teams: **{len(agg.teams)}**, players: **{len(agg.players)}**, "
        f"maps: **{len(agg.maps)}**",
        "",
        "## Input integrity",
        "",
        f"- Series failed (missing/corrupt input): "
        f"{agg.series_failed or 'none'}",
    ] + [
        f"  - {sid}: {agg.series_failures[sid]}"
        for sid in agg.series_failed
    ] + [
        f"- Series with no ability-supplement file upstream: "
        f"{agg.series_missing_supplement or 'none'}",
        f"- Envelope sequence-number gaps (envelopes missing mid-file): "
        f"{agg.env_seq_gaps} (of {agg.env_seq_checked:,} envelopes checked)",
        f"- Points skipped for invalid coordinates/bounds (null/NaN/"
        f"degenerate): {agg.invalid_coord_points}",
        f"- Supplement records skipped for invalid numeric components: "
        f"{agg.suppl_invalid}",
        f"- Supplement records skipped for quality=gap_exceeded: "
        f"{agg.suppl_gap_exceeded}",
        "",
        "## Casts without positions (finding #7)",
        "",
        f"- Casts with no coordinates in the event (map context ok): "
        f"{agg.casts_no_position:,}",
        f"- Casts with no map context at cast time: "
        f"{agg.casts_no_map_context:,}",
        "- Without a position, by ability: "
        f"{dict(agg.casts_no_position_by_ability.most_common(10)) or 'none'}",
        "- These casts are still counted in the tendency counters and "
        "the supplement join; only the heatmap point and the placement "
        "cell require coordinates.",
        "",
        "## Excluded from ability rates (finding #8)",
        "",
        f"- Casts excluded (unknown round-start agent): "
        f"{agg.casts_excluded_unknown_agent:,}",
        f"- Casts excluded (unknown side): "
        f"{agg.casts_excluded_unknown_side:,}",
        f"- Casts excluded in total (unique casts): "
        f"{agg.casts_excluded_total:,}",
        "- The numerator and the denominator are measured on the same "
        "population (round-start agent, attack/defense side); excluded "
        "casts never enter a rate.",
        "",
        "## Supplement join (supplement <-> events)",
        "",
        f"- Supplement records: {agg.suppl_total} "
        f"({agg.suppl_in_grid} with `in_grid=true`)",
        f"- Joined on `grid_event_id`: {agg.suppl_joined} "
        f"(**{join_rate:.1%}** of in-grid records)",
        f"- Unmatched in-grid records: {agg.suppl_missed}",
        f"- Skipped after join (invalid numerics): {agg.suppl_invalid}",
        f"- Skipped after join (quality=gap_exceeded): "
        f"{agg.suppl_gap_exceeded}",
        "",
        "## Coordinate validation",
        "",
        f"- Heatmap points outside map bounds (pre-clamp): "
        f"**{agg.oob_points}** (all clamped into 0-1000; output has 0 "
        "out-of-range points by construction)",
        f"- Landing-zone points outside bounds (pre-clamp): "
        f"{agg.landing_oob} ({agg.landing_clamped} estimated landings "
        "clamped to bounds)",
        f"- Map bounds mismatches across series: "
        f"{dict(agg.map_bounds_mismatch) or 'none'}",
        f"- Points skipped for invalid coordinates/bounds: "
        f"{agg.invalid_coord_points}",
        "",
        "## Round-time buckets",
        "",
        f"- Bucket distribution: {dict(agg.bucket_counts)}",
        f"- Casts with unknown round time: {agg.bucket_unknown}",
        f"- Freezetime-end events rejected (outside 20-45 s window): "
        f"{agg.ft_end_rejected}",
        f"- Rounds whose proper start came from a sane freezetime-end "
        f"event: {agg.rounds_ft_ok:,} of {agg.rounds_count:,} "
        f"({(agg.rounds_ft_ok / agg.rounds_count if agg.rounds_count else 0.0):.1%} — the rest fell "
        "back to round start + 30 s under the old method)",
        f"- Buckets timed from the live game clock: "
        f"{agg.bucket_clock_used:,}; from the occurredAt fallback: "
        f"{agg.bucket_fallback:,} "
        f"(clock unusable: zero={agg.bucket_clock_zero:,}, "
        f"missing={agg.bucket_clock_missing:,}, "
        f"invalid={agg.bucket_clock_invalid:,}, "
        f"phase unknown={agg.bucket_clock_phase_unknown:,})",
        "",
        "## Operator evidence",
        "",
        f"- Rounds with Operator evidenced by inventory snapshot: "
        f"{agg.op_rounds_from_inventory}",
        f"- Rounds evidenced by Operator damage only: "
        f"{agg.op_rounds_from_damage_only} "
        f"({agg.op_damage_events:,} Operator-damage events)",
        f"- Rounds evidenced by Operator kill only (fallback): "
        f"{agg.op_rounds_from_kill_only}",
        f"- Total Operator kills: {sum(agg.op_kills.values())}",
        f"- Cross-game snapshots skipped (Operator-holder evidence "
        f"ignored because the snapshot belonged to another game or no "
        f"round was active): {agg.snapshots_skipped}",
        "",
        "## Output sizes (budget 8 MB total)",
        "",
    ]
    for fname in ("meta.json", "heatmaps.json", "operators.json",
                  "anti-strat.json", "self-scout.json", "landing-zones.json"):
        if fname in sizes:
            lines.append(f"- `{fname}`: {sizes[fname]:,} bytes")
    lines += [
        f"- **Total: {total_bytes:,} bytes "
        f"({total_bytes / (1024 * 1024):.2f} MB)**",
        "",
        "## Sampling",
        "",
        f"- Heatmap points: {heatmap_kept:,} kept of {agg.heatmap_total:,} "
        f"total (reservoir per map, cap {agg.heatmap_cap}/map)",
        f"- Landing zones: {landing_kept:,} kept of {agg.landing_total:,} "
        f"projected (reservoir per map, cap {agg.landing_cap}/map)",
        f"- Budget downsampling (halvings applied to fit 8 MB): "
        f"{halvings or 'none'} "
        f"(deterministic random subsampling, seed {DOWNSAMPLE_SEED})",
        "",
        "## Distribution per map (casts with a position)",
        "",
    ]
    for map_name, n in agg.heatmap_by_map_total.most_common():
        lines.append(f"- {map_name}: {n:,} casts")
    lines += [
        "",
        "## Caveats (see pipeline/README.md for detail)",
        "",
        "- Round-time buckets use the live seriesState game clock when "
        "usable (countdown from 100, 30 in buy phase, 45 after plant) "
        "and fall back to envelope `occurredAt` relative to the "
        "round-proper start (freezetime end, or round start + 30 s). "
        "GRID timestamps are occasionally delayed; fallback buckets are "
        "approximate.",
        "- Landing zones are ballistic ESTIMATES with nominal projectile "
        "speeds, not measured trajectories. Confidence is an uncalibrated "
        "score from distance to the nearest bracketing frame, the gap "
        "between the frames, and the record quality — capped at 0.75.",
        "- Operator ownership is evidenced by inventory snapshots and "
        "pickups, then by Operator damage, then by Operator kills as a "
        "documented fallback.",
        "",
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def repo_root() -> str:
    """Absolute path of the repo root (parent of pipeline/)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv: list[str] | None = None) -> int:
    """Run the pipeline: select series, aggregate, write docs/data/*.json."""
    parser = argparse.ArgumentParser(
        description="SIGHTLINE aggregation pipeline (GRID -> docs/data).")
    parser.add_argument("--data-dir", default=None,
                        help="Raw data root (default: $STL_DATA_DIR or "
                             "../data/raw relative to the repo).")
    parser.add_argument("--out-dir", default=None,
                        help="Output dir (default: <repo>/docs/data).")
    parser.add_argument("--limit", type=int, default=0,
                        help="Process at most N series (0 = all).")
    parser.add_argument("--heatmap-cap", type=int, default=HEATMAP_PER_MAP_CAP,
                        help="Heatmap reservoir cap per map.")
    parser.add_argument("--landing-cap", type=int, default=LANDING_PER_MAP_CAP,
                        help="Landing-zone reservoir cap per map.")
    parser.add_argument("--budget", type=int, default=TOTAL_BUDGET_BYTES,
                        help="Total output budget in bytes.")
    parser.add_argument("--checkpoint", default=None,
                        help="Pickle file for periodic state checkpoints "
                             "(outside the repo; enables --resume).")
    parser.add_argument("--resume", default=None,
                        help="Checkpoint file to resume from (skips series "
                             "already processed).")
    parser.add_argument("--validation-md", default=None,
                        help="Where to write the validation report "
                             "(default: <repo>/pipeline/VALIDATION.md; "
                             "tests point it at a temp file so a test run "
                             "never overwrites the real report).")
    args = parser.parse_args(argv)

    raw_dir = args.data_dir or data_dir()
    out_dir = args.out_dir or os.path.join(repo_root(), "docs", "data")
    os.makedirs(out_dir, exist_ok=True)

    rows = load_series_csv(os.path.join(raw_dir, "val", "series.csv"))
    selected = select_series(rows)
    if args.limit:
        selected = selected[: args.limit]
    print(f"Selected {len(selected)} series from {len(rows)} in series.csv",
          flush=True)

    # Fail explicitly BEFORE any output is replaced (finding #10): every
    # selected series must have its required events file. Missing files
    # are named and the run stops with a non-zero exit.
    missing_events = [
        row["series_id"]
        for row in selected
        if not os.path.exists(os.path.join(
            raw_dir, "val", f"events_{row['series_id']}_grid.jsonl.zst"))
    ]
    if missing_events:
        for series_id in missing_events:
            print(f"ERROR: required events file missing for series "
                  f"{series_id}: "
                  f"{os.path.join(raw_dir, 'val', 'events_' + series_id + '_grid.jsonl.zst')}",
                  file=sys.stderr, flush=True)
        print(f"ERROR: {len(missing_events)} required events file(s) "
              f"missing; refusing to replace the existing aggregates.",
              file=sys.stderr, flush=True)
        return 2

    def checkpoint_config() -> dict[str, Any]:
        """Run configuration a checkpoint is only valid for.

        Data dir + sampling caps + budget: resuming with different ones
        would mix aggregates from different inputs. ``--limit`` is
        deliberately NOT part of it: it is only a progress cap, and the
        resume logic (skip already-processed series) stays correct when
        the limit grows between runs — which is how a long run is
        resumed in chunks.
        """
        return {"data_dir": raw_dir,
                "heatmap_cap": args.heatmap_cap,
                "landing_cap": args.landing_cap,
                "budget": args.budget}

    def save_checkpoint() -> None:
        if not args.checkpoint:
            return
        tmp = args.checkpoint + ".tmp"
        with open(tmp, "wb") as fh:
            pickle.dump({"agg": agg, "series_ids": series_ids,
                         "config": checkpoint_config()}, fh)
        os.replace(tmp, args.checkpoint)

    series_ids: list[str] = []
    done: set[str] = set()
    if args.resume:
        with open(args.resume, "rb") as fh:
            state = pickle.load(fh)
        saved_config = state.get("config") or {}
        current_config = checkpoint_config()
        mismatched = [k for k in current_config
                      if saved_config.get(k) != current_config[k]]
        if mismatched:
            print("ERROR: checkpoint configuration does not match this "
                  f"run (mismatched: {mismatched}).\n  checkpoint: "
                  f"{saved_config}\n  this run: {current_config}\n"
                  "Refusing to resume with a different data dir, cap, "
                  "or budget.", file=sys.stderr, flush=True)
            return 2
        agg = state["agg"]
        series_ids = state["series_ids"]
        if not hasattr(agg, "casts_seen"):
            # Checkpoint predates the Phase 2 counters: its aggregates
            # cannot be resumed safely.
            print("ERROR: checkpoint was written by an older pipeline "
                  "version (missing Phase 2 counters); delete it and "
                  "re-run from scratch.", file=sys.stderr, flush=True)
            return 2
        # Failed series are RETRIED on resume (finding #10): only
        # successfully processed series count as done. Any failure
        # recorded in the checkpoint is cleared and re-recorded if the
        # retry fails again.
        agg.series_failed = []
        agg.series_failures = {}
        done = set(series_ids)
        print(f"Resumed from {args.resume}: {len(done)} series already done",
              flush=True)
    else:
        agg = Aggregator(args.heatmap_cap, args.landing_cap)
        # Meta CSVs enrich names for teams/players never seen in a full state.
        meta_dir = os.path.join(raw_dir, "meta")
        if os.path.exists(os.path.join(meta_dir, "teams.csv")):
            for tid, name in load_meta_teams(
                    os.path.join(meta_dir, "teams.csv")).items():
                agg.teams.setdefault(tid, name)
        if os.path.exists(os.path.join(meta_dir, "players.csv")):
            for pid, info in load_meta_players(
                    os.path.join(meta_dir, "players.csv")).items():
                agg.players.setdefault(pid, info)

    for i, row in enumerate(selected, 1):
        series_id = row["series_id"]
        if series_id in done:
            continue
        proc = SeriesProcessor(agg, raw_dir)
        try:
            proc.process_series(series_id)
        except (FileNotFoundError, InputIntegrityError, OSError,
                ValueError) as exc:
            # Missing/corrupt input for this series: record it explicitly
            # and keep going; the run exits non-zero at the end.
            agg.series_failed.append(series_id)
            agg.series_failures[series_id] = str(exc)
            print(f"ERROR: series {series_id} failed: {exc}",
                  file=sys.stderr, flush=True)
        else:
            agg.series_processed += 1
            series_ids.append(series_id)
        done.add(series_id)
        if agg.series_processed % 25 == 0 or i == len(selected):
            print(f"  [{i}/{len(selected)}] series {series_id} — "
                  f"events={agg.events_processed:,} "
                  f"rounds={agg.rounds_count} casts={agg.casts_total:,}",
                  flush=True)
            save_checkpoint()

    # Prune meta registries to teams/players actually observed in the
    # selected series (meta CSVs cover LoL + unselected VAL events too).
    # Teams/players seen in events were registered during processing; the
    # CSV preload above only fills names, so drop entries with no evidence.
    # (Evidence = appearing in a round state or a cast/kill event — all of
    # those paths call register_team/register_player, which cannot be told
    # apart from the preload, so instead we intersect with observed ids.)
    # Observed ids are tracked implicitly: heatmaps + operators + cast
    # counters reference them. Simplest robust check: keep a team/player
    # if it appears in any counter or point.
    observed_teams: set[str] = set()
    observed_players: set[str] = set()
    for (team, _m) in agg.rounds_team_map:
        observed_teams.add(team)
    for (_t, player, _m, _r) in agg.rounds_player:
        observed_players.add(player)
    for pts in agg.heatmap_points.values():
        for p in pts.items:
            observed_teams.add(p["team_id"])
            observed_players.add(p["player_id"])
    agg.teams = {t: n for t, n in agg.teams.items() if t in observed_teams}
    agg.players = {p: info for p, info in agg.players.items()
                   if p in observed_players}

    heatmaps = build_heatmaps(agg)
    landing_zones = build_landing_zones(agg)
    operators = build_operators(agg)
    anti_strat = generate_cards(agg, team_filter=None)
    self_scout = generate_cards(agg, team_filter=SELF_SCOUT_TEAMS)
    meta = build_meta(agg, series_ids, len(heatmaps))

    outputs: dict[str, tuple[Any, bool]] = {
        "meta.json": (meta, False),
        "heatmaps.json": (heatmaps, True),
        "operators.json": (operators, False),
        "anti-strat.json": (anti_strat, False),
        "self-scout.json": (self_scout, False),
        "landing-zones.json": (landing_zones, True),
    }
    sizes, halvings = enforce_budget(outputs, args.budget)
    heatmap_kept = len(outputs["heatmaps.json"][0])
    landing_kept = len(outputs["landing-zones.json"][0])
    # Keep meta's sampling note honest after any downsampling.
    outputs["meta.json"][0]["heatmap_sampling"]["points_kept"] = heatmap_kept
    sizes["meta.json"] = json_size(outputs["meta.json"][0], False)

    # Finding #11: if the budget cannot be met, stop BEFORE writing —
    # never publish aggregates that violate the size contract.
    total = sum(sizes.values())
    if total > args.budget:
        print(f"ERROR: output total {total:,} bytes exceeds the budget "
              f"{args.budget:,} bytes even after downsampling; refusing "
              f"to write. Reduce --heatmap-cap/--landing-cap or raise "
              f"--budget.", file=sys.stderr, flush=True)
        return 1

    for fname, (obj, compact) in outputs.items():
        with open(os.path.join(out_dir, fname), "w", encoding="utf-8") as fh:
            if compact:
                json.dump(obj, fh, separators=(",", ":"), ensure_ascii=False)
            else:
                json.dump(obj, fh, indent=2, ensure_ascii=False)
        print(f"  wrote {fname}: {sizes[fname]:,} bytes", flush=True)

    total = sum(sizes.values())
    print(f"Total output: {total:,} bytes "
          f"({total / (1024 * 1024):.2f} MB, budget {args.budget:,})",
          flush=True)
    print(f"Series: {agg.series_processed}, games: {len(agg.games_seen)}, "
          f"rounds: {agg.rounds_count}, events: {agg.events_processed:,}, "
          f"casts: {agg.casts_seen:,} seen / {agg.casts_total:,} with "
          f"position", flush=True)
    print(f"Supplement join: {agg.suppl_joined:,}/{agg.suppl_in_grid:,} "
          f"in-grid records", flush=True)
    print(f"Out-of-bounds heatmap points (pre-clamp): {agg.oob_points}",
          flush=True)
    print(f"Cards: anti-strat={len(anti_strat)} "
          f"self-scout={len(self_scout)} "
          f"operator profiles={len(operators)}", flush=True)
    print(f"Buckets: clock={agg.bucket_clock_used:,} "
          f"fallback={agg.bucket_fallback:,}; Operator evidence: "
          f"inventory={agg.op_rounds_from_inventory:,} "
          f"damage-only={agg.op_rounds_from_damage_only:,} "
          f"kill-only={agg.op_rounds_from_kill_only:,}", flush=True)

    write_validation_md(
        args.validation_md
        or os.path.join(repo_root(), "pipeline", "VALIDATION.md"),
        agg, sizes, heatmap_kept, landing_kept, halvings)
    print("Wrote validation report", flush=True)
    if agg.series_failed:
        # KEEP the checkpoint: the operator can fix the failing inputs
        # (or the code) and resume with --resume instead of re-running
        # the whole set.
        print(f"ERROR: {len(agg.series_failed)} series failed: "
              f"{', '.join(agg.series_failed)} (see VALIDATION.md and "
              f"meta.json input_integrity for details); aggregates are "
              f"PARTIAL; checkpoint kept for resume.",
              file=sys.stderr, flush=True)
        return 1
    if args.checkpoint and os.path.exists(args.checkpoint):
        os.remove(args.checkpoint)
        print(f"Removed checkpoint {args.checkpoint}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
