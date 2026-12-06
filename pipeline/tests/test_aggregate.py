"""Tests for pipeline/aggregate.py fixes (Junie review, 24 Nov 2026).

Covers: per-team Operator profiles (finding #2), cross-game snapshot
leaks + map-context reset (finding #3), explicit numerator/denominator
on every card (finding #4), operator label honesty (finding #16), and
the expanded series selection (all 857 rows of val/series.csv).
"""

import json
import os
import pickle
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import zstandard

from pipeline.aggregate import (
    DOWNSAMPLE_SEED,
    EVENT_PREFIXES,
    Aggregator,
    SeriesProcessor,
    build_operators,
    enforce_budget,
    generate_cards,
    main,
    select_series,
)
from pipeline.gridio import data_dir, load_series_csv

BOUNDS = {"min": {"x": 0, "y": 0}, "max": {"x": 10000, "y": 10000}}
BASE_TIME = datetime(2026, 1, 1, 0, 0, 0)


def _iso(offset_s: int) -> str:
    return (BASE_TIME + timedelta(seconds=offset_s)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _player(pid: str, name: str, agent: str, items: list[str],
            pos: dict[str, int] | None = None) -> dict:
    out: dict = {
        "id": pid,
        "name": name,
        "character": {"name": agent},
        "inventory": {"items": [{"id": it} for it in items]},
    }
    if pos is not None:
        out["position"] = pos
    return out


def _team(tid: str, side: str, name: str, players: list[dict]) -> dict:
    return {"id": tid, "side": side, "name": name, "players": players}


def _round_start(gid: str, rno: int, map_name: str | None,
                 teams: list[dict]) -> dict:
    state: dict = {"teams": teams}
    if map_name is not None:
        state["map"] = {"name": map_name, "bounds": BOUNDS}
    return {
        "type": "game-started-round",
        "actor": {
            "id": gid,
            "type": "game",
            "state": state,
            "stateDelta": {"segments": [
                {"id": f"round-{rno}", "type": "round",
                 "sequenceNumber": rno}]},
        },
    }


def _snapshot(etype: str, gid: str, teams: list[dict],
              rno: int | None = None) -> dict:
    ev: dict = {
        "type": etype,
        "actor": {"id": gid, "type": "game", "state": {"teams": teams}},
    }
    if rno is not None:
        ev["actor"]["stateDelta"] = {"segments": [
            {"id": f"round-{rno}", "type": "round", "sequenceNumber": rno,
             "finished": True}]}
    return ev


def _cast(pid: str, team_id: str, ability: str = "recon-bolt",
          position: dict[str, int] | None = None,
          side: str = "attacker", clock: float | None = None) -> dict:
    state: dict = {"teamId": team_id, "side": side, "name": "Player One"}
    if position is None:
        position = {"x": 500, "y": 500}
    state["game"] = {"position": position}
    ev: dict = {
        "type": "player-used-ability",
        "actor": {"id": pid, "state": state},
        "target": {"id": ability},
    }
    if clock is not None:
        ev["seriesState"] = {"games": [
            {"id": "game-a", "clock": {"currentSeconds": clock}}]}
    return ev


def _cast_no_position(pid: str, team_id: str,
                      ability: str = "recon-bolt",
                      side: str = "attacker") -> dict:
    """A cast whose actor state carries no coordinates at all."""
    return {
        "type": "player-used-ability",
        "actor": {
            "id": pid,
            "state": {"teamId": team_id, "side": side, "name": "Player One",
                      "game": {}},
        },
        "target": {"id": ability},
    }


def _clock_set(value: int) -> dict:
    """A game-set-gameClock event setting the round clock to ``value``."""
    return {
        "type": "game-set-gameClock",
        "actor": {"id": "game-a", "type": "game",
                  "state": {"clock": {"currentSeconds": value}}},
    }


def _plant(clock: float) -> dict:
    """A spike-plant event; the seriesState clock is the plant time."""
    return {
        "type": "player-completed-plantBomb",
        "actor": {"id": "p1", "type": "player", "state": {}},
        "seriesState": {"games": [
            {"id": "game-a", "clock": {"currentSeconds": clock}}]},
    }


def _damage(pid: str, team_id: str, weapon: str = "operator") -> dict:
    return {
        "type": "player-damaged-player",
        "actor": {
            "id": pid,
            "state": {"teamId": team_id, "side": "attacker"},
            "stateDelta": {"round": {"damageDealtSources": [
                {"source": {"name": weapon}, "damageAmount": 100}]}},
        },
    }


def _kill_op(pid: str, team_id: str) -> dict:
    return {
        "type": "player-killed-player",
        "actor": {
            "id": pid,
            "state": {"teamId": team_id, "side": "attacker"},
            "stateDelta": {"round": {"weaponKills": {"operator": 1}}},
        },
    }


def _ft_end() -> dict:
    return {"type": "round-ended-freezetime",
            "actor": {"id": "round-1", "type": "round", "state": {}}}


def _write_zst(path: str, envelopes: list[dict]) -> None:
    data = "".join(
        json.dumps({"id": f"env-{i}", "occurredAt": _iso(i * 60),
                    "seriesId": "test", "sequenceNumber": i,
                    "events": [ev]})
        + "\n"
        for i, ev in enumerate(envelopes)
    ).encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(zstandard.ZstdCompressor().compress(data))


def _run_events(envelopes: list[dict]) -> tuple[Aggregator, SeriesProcessor]:
    agg = Aggregator(10, 10)
    proc = SeriesProcessor(agg, "unused")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "events.zst")
        _write_zst(path, envelopes)
        proc.process_events(path)
    return agg, proc


def _write_zst_timed(path: str, items: list[tuple[int, dict]]) -> None:
    """Write envelopes at explicit second offsets (for clock tests)."""
    data = "".join(
        json.dumps({"id": f"env-{i}", "occurredAt": _iso(off),
                    "seriesId": "test", "sequenceNumber": i + 1,
                    "events": [ev]})
        + "\n"
        for i, (off, ev) in enumerate(items)
    ).encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(zstandard.ZstdCompressor().compress(data))


def _run_events_timed(items: list[tuple[int, dict]]
                      ) -> tuple[Aggregator, SeriesProcessor]:
    agg = Aggregator(10, 10)
    proc = SeriesProcessor(agg, "unused")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "events.zst")
        _write_zst_timed(path, items)
        proc.process_events(path)
    return agg, proc


class OperatorTeamSplitTests(unittest.TestCase):
    """Finding #2: one profile per (team, player), not per player."""

    def test_player_on_two_teams_gets_two_profiles(self) -> None:
        p1_op = _player("p1", "Player One", "jett", ["operator"],
                        {"x": 100, "y": 200})
        p1_plain = _player("p1", "Player One", "jett", [])
        p9 = _player("p9", "Player Nine", "sova", [])
        envelopes = [
            # Game A, team 1: p1 holds the Operator in rounds 1 and 2.
            _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1_op]),
                _team("9", "defender", "Team Nine", [p9])]),
            _round_start("game-a", 2, "haven", [
                _team("1", "attacker", "Team One", [p1_op]),
                _team("9", "defender", "Team Nine", [p9])]),
            # Game B, team 2: p1 holds the Operator in round 1 only.
            _round_start("game-b", 1, "haven", [
                _team("2", "attacker", "Team Two", [p1_op]),
                _team("9", "defender", "Team Nine", [p9])]),
            _round_start("game-b", 2, "haven", [
                _team("2", "attacker", "Team Two", [p1_plain]),
                _team("9", "defender", "Team Nine", [p9])]),
        ]
        agg, _proc = _run_events(envelopes)
        profiles = [p for p in build_operators(agg)
                    if p["player_id"] == "p1"]
        self.assertEqual(len(profiles), 2)
        by_team = {p["team_id"]: p for p in profiles}
        self.assertEqual(set(by_team), {"1", "2"})
        # Registry keeps the latest team; profiles must not.
        self.assertEqual(agg.players["p1"]["team_id"], "2")

        t1 = by_team["1"]["maps"]["Haven"]
        self.assertEqual(t1["rounds_with_operator"], 2)
        self.assertEqual(t1["rounds_played"], 2)
        self.assertEqual(t1["observed_ownership_by_round"],
                         {"1": 1.0, "2": 1.0})
        t2 = by_team["2"]["maps"]["Haven"]
        self.assertEqual(t2["rounds_with_operator"], 1)
        self.assertEqual(t2["rounds_played"], 2)
        self.assertEqual(t2["observed_ownership_by_round"],
                         {"1": 1.0, "2": 0.0})


class CrossGameLeakTests(unittest.TestCase):
    """Finding #3: snapshots from another game must not leak in."""

    def test_other_game_gameclock_snapshot_marks_no_holder(self) -> None:
        p1 = _player("p1", "Player One", "jett", [])
        p2_op = _player("p2", "Player Two", "jett", ["operator"])
        p2_plain = _player("p2", "Player Two", "jett", [])
        p9 = _player("p9", "Player Nine", "sova", [])
        envelopes = [
            _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]),
            # Game B starts: its gameClock snapshot arrives BEFORE game
            # B's first round-start, while game A's round 1 is active.
            # It carries an Operator holder — that must NOT land in
            # game A's round.
            _snapshot("game-started-gameClock", "game-b", [
                _team("2", "attacker", "Team Two", [p2_op]),
                _team("9", "defender", "Team Nine", [p9])]),
            _round_start("game-b", 1, "haven", [
                _team("2", "attacker", "Team Two", [p2_plain]),
                _team("9", "defender", "Team Nine", [p9])]),
        ]
        agg, proc = _run_events(envelopes)
        self.assertEqual(agg.snapshots_skipped, 1)
        self.assertEqual(dict(agg.op_rounds), {})
        self.assertEqual(
            [p for p in build_operators(agg) if p["player_id"] == "p2"], [])
        # Team/player/agent mapping is still registered (safe: per-game).
        self.assertEqual(proc.game_agents["game-b"]["p2"], "jett")

    def test_round_start_without_map_does_not_inherit(self) -> None:
        p1 = _player("p1", "Player One", "jett", [])
        p9 = _player("p9", "Player Nine", "sova", [])
        envelopes = [
            _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]),
            # Round 2 starts with no map info at all.
            _round_start("game-a", 2, None, [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]),
            _cast("p1", "1"),
        ]
        agg, proc = _run_events(envelopes)
        self.assertIsNone(proc.map_name)
        self.assertIsNone(proc.bounds)
        # The cast had no valid map context, so it is dropped, not
        # attributed to the previous round's map.
        self.assertEqual(agg.casts_total, 0)
        self.assertEqual(agg.rounds_team_map.get(("1", "Haven")), 1)
        self.assertEqual(
            sum(v for (t, p, m, _r), v in agg.rounds_player.items()
                if (t, p, m) == ("1", "p1", "Haven")),
            1)


class CardDenominatorTests(unittest.TestCase):
    """Finding #4: every card carries numerator/denominator."""

    def _synthetic_agg(self) -> Aggregator:
        agg = Aggregator(10, 10)
        # Team t1 on Haven: 10 rounds (6 attack / 4 defense).
        agg.rounds_team_map[("t1", "Haven")] = 10
        agg.rounds_team_map_side[("t1", "Haven", "attack")] = 6
        agg.rounds_team_map_side[("t1", "Haven", "defense")] = 4
        agg.agent_rounds[("t1", "Haven", "sova", "attack")] = 6
        agg.agent_rounds[("t1", "Haven", "sova", "defense")] = 4
        # Sova casts recon-bolt in 6 attack rounds, 0 defense rounds.
        agg.cast_rounds[("t1", "Haven", "sova", "recon-bolt", "attack")] = 6
        # Second team keeps the global baseline at 0.40, below the
        # 0.90 ubiquity cutoff: baseline = (6 + 2) / (10 + 10).
        agg.rounds_team_map[("t2", "Haven")] = 10
        agg.agent_rounds[("t2", "Haven", "sova", "attack")] = 5
        agg.agent_rounds[("t2", "Haven", "sova", "defense")] = 5
        agg.cast_rounds[("t2", "Haven", "sova", "recon-bolt", "attack")] = 2
        # Cast-sector: 5 of t1's 6 recon-bolt rounds from sector B2.
        agg.cell_rounds[("t1", "Haven", "recon-bolt", "B2")] = 5
        agg.ability_rounds[("t1", "Haven", "recon-bolt")] = 6
        # Operator: t1 holds it in 5 of 6 attack rounds.
        agg.op_team_rounds[("t1", "Haven", "attack")] = 5
        return agg

    def test_every_card_has_numerator_denominator(self) -> None:
        cards = generate_cards(self._synthetic_agg(), team_filter=None)
        self.assertGreater(len(cards), 0)
        for card in cards:
            with self.subTest(card=card["tendency"]):
                self.assertIsInstance(card["numerator"], int)
                self.assertIsInstance(card["denominator"], int)
                self.assertEqual(card["n"], card["numerator"])
                self.assertEqual(
                    card["frequency"],
                    round(card["numerator"] / card["denominator"], 3))

    def test_each_family_uses_the_right_denominator(self) -> None:
        cards = generate_cards(self._synthetic_agg(), team_filter=None)
        by_kind = {c["tendency"]: c for c in cards}
        # Side-variant ability card: 6 attack casts / 6 attack agent rounds.
        ability = [c for c in cards if "recon bolt" in c["tendency"].lower()
                   and "attack" in c["tendency"]]
        self.assertEqual(len(ability), 1)
        self.assertEqual((ability[0]["numerator"],
                          ability[0]["denominator"]), (6, 6))
        # Cast-sector card: 5 sector rounds / 10 team rounds on the map.
        sector = [c for c in cards if "sector B2" in c["tendency"]]
        self.assertEqual(len(sector), 1)
        self.assertEqual((sector[0]["numerator"],
                          sector[0]["denominator"]), (5, 10))
        self.assertEqual(sector[0]["frequency"], 0.5)
        # Operator card: 5 Operator rounds / 6 attack rounds.
        operator = [c for c in cards if c["tendency"].startswith("Operator")]
        self.assertEqual(len(operator), 1)
        self.assertEqual((operator[0]["numerator"],
                          operator[0]["denominator"]), (5, 6))
        self.assertEqual(operator[0]["frequency"], round(5 / 6, 3))


class OperatorLabelTests(unittest.TestCase):
    """Finding #16: observed ownership, rounds_played, deduped setups."""

    def test_observed_ownership_key_and_deduped_setups(self) -> None:
        agg = Aggregator(10, 10)
        agg.players["p1"] = {"name": "Player One", "team_id": "2"}
        agg.op_rounds[("1", "p1", "Haven")] = 2
        agg.op_rounds_by_no[("1", "p1", "Haven", 1)] = 1
        agg.op_rounds_by_no[("1", "p1", "Haven", 2)] = 1
        agg.rounds_player[("1", "p1", "Haven", 1)] = 1
        agg.rounds_player[("1", "p1", "Haven", 2)] = 1
        agg.op_kills[("1", "p1", "Haven")] = 3
        # Same (x, y, side) twice + same spot on the other side + a
        # different spot: 4 sampled observations, 3 unique positions.
        for pos in ({"x": 10.0, "y": 20.0, "side": "attack"},
                    {"x": 10.0, "y": 20.0, "side": "attack"},
                    {"x": 10.0, "y": 20.0, "side": "defense"},
                    {"x": 30.0, "y": 40.0, "side": "attack"}):
            agg.op_setup[("1", "p1", "Haven")].add(pos)
        profiles = build_operators(agg)
        self.assertEqual(len(profiles), 1)
        prof = profiles[0]
        # Profile team comes from the evidence, not the registry.
        self.assertEqual(prof["team_id"], "1")
        entry = prof["maps"]["Haven"]
        self.assertNotIn("buy_rate_by_round", entry)
        self.assertEqual(entry["observed_ownership_by_round"],
                         {"1": 1.0, "2": 1.0})
        self.assertEqual(entry["rounds_played"], 2)
        self.assertEqual(entry["rounds_with_operator"], 2)
        self.assertEqual(entry["operator_kills"], 3)
        self.assertEqual(len(entry["setup_positions"]), 3)
        self.assertEqual(
            {(p["x"], p["y"], p["side"]) for p in entry["setup_positions"]},
            {(10.0, 20.0, "attack"), (10.0, 20.0, "defense"),
             (30.0, 40.0, "attack")})


class SelectionTests(unittest.TestCase):
    """Expanded selection: every row of val/series.csv is selected."""

    @unittest.skipUnless(
        os.path.exists(os.path.join(data_dir(), "val", "series.csv")),
        "val/series.csv not present in the local data dir")
    def test_select_series_returns_all_857_rows(self) -> None:
        rows = load_series_csv(os.path.join(data_dir(), "val", "series.csv"))
        self.assertEqual(len(rows), 857)
        selected = select_series(rows)
        self.assertEqual(len(selected), 857)
        counts = {"VCT": 0, "Game Changers": 0, "VALORANT Masters": 0}
        for row in selected:
            for prefix in counts:
                if row["event"].startswith(prefix):
                    counts[prefix] += 1
                    break
            else:
                self.fail(f"unmatched event: {row['event']!r}")
        self.assertEqual(counts, {"VCT": 106, "Game Changers": 727,
                                  "VALORANT Masters": 24})


class CastCountingTests(unittest.TestCase):
    """Finding #7: casts without positions are counted, not dropped."""

    def test_cast_without_position_is_counted(self) -> None:
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        envelopes = [
            _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]),
            _cast_no_position("p1", "1", "recon-bolt"),
            _cast("p1", "1", "recon-bolt"),
        ]
        agg, _proc = _run_events(envelopes)
        self.assertEqual(agg.casts_seen, 2)
        self.assertEqual(agg.casts_total, 1)  # only the positioned cast
        self.assertEqual(agg.casts_no_position, 1)
        self.assertEqual(agg.casts_no_map_context, 0)
        self.assertEqual(dict(agg.casts_no_position_by_ability),
                         {"recon-bolt": 1})
        # The position-less cast still counts towards ability frequency.
        self.assertEqual(
            agg.ability_rounds.get(("1", "Haven", "recon-bolt")), 1)
        self.assertEqual(
            agg.cast_rounds.get(("1", "Haven", "sova", "recon-bolt",
                                 "attack")), 1)

    def test_cast_without_map_context_is_counted(self) -> None:
        # A cast before any round start: no map, no position, no join —
        # but the cast itself is recorded.
        agg, _proc = _run_events([_cast_no_position("p1", "1")])
        self.assertEqual(agg.casts_seen, 1)
        self.assertEqual(agg.casts_total, 0)
        self.assertEqual(agg.casts_no_map_context, 1)
        self.assertEqual(agg.casts_no_position, 0)

    def test_positionless_cast_still_joins_supplement(self) -> None:
        agg = Aggregator(10, 10)
        proc = SeriesProcessor(agg, "unused")
        bounds = {"min": {"x": 0, "y": 0}, "max": {"x": 10000, "y": 10000}}
        proc.ability_events["cast"] = {
            "map": "Test", "bounds": bounds, "team_id": "team",
            "player_id": "player", "ability": "recon-bolt",
        }
        interp = {
            "position": {"x": 500, "y": 500, "z": 0},
            "view": {"x": 1, "y": 0, "z": 0},
            "velocity": {"x": 0, "y": 0, "z": 0},
        }
        records = [{"in_grid": True, "grid_event_id": "cast",
                    "quality": "ok", "interpolated": interp}]
        with patch("pipeline.aggregate.stream_jsonl_zst",
                   return_value=iter(records)):
            proc.process_supplement("unused")
        self.assertEqual(agg.suppl_joined, 1)
        self.assertEqual(agg.landing_total, 1)


class RatePopulationTests(unittest.TestCase):
    """Finding #8: numerator and denominator share one population."""

    def _five_rounds_with_unknown_side_casts(self):
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        envelopes = []
        for rno in range(1, 6):
            envelopes.append(_round_start("game-a", rno, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]))
            envelopes.append(_cast("p1", "1", "recon-bolt"))
            # Same cast, unknown side: must NOT enter the numerator.
            envelopes.append(_cast("p1", "1", "recon-bolt",
                                   side="spectator"))
        # Second team keeps the global baseline below the 0.90 cutoff.
        p2 = _player("p2", "Player Two", "sova", [])
        for rno in range(1, 11):
            envelopes.append(_round_start("game-b", rno, "haven", [
                _team("2", "attacker", "Team Two", [p2]),
                _team("9", "defender", "Team Nine", [p9])]))
            if rno <= 2:
                envelopes.append(_cast("p2", "2", "recon-bolt"))
        return _run_events(envelopes)

    def test_unknown_side_casts_never_inflate_a_rate(self) -> None:
        agg, _proc = self._five_rounds_with_unknown_side_casts()
        self.assertEqual(agg.casts_excluded_unknown_side, 5)
        self.assertEqual(agg.casts_excluded_total, 5)
        cards = generate_cards(agg, team_filter=None)
        ability = [c for c in cards if "recon bolt" in c["tendency"].lower()]
        self.assertEqual(len(ability), 1)
        # 5 attack casts / 5 attack agent rounds — never above 1.0.
        self.assertEqual((ability[0]["numerator"],
                          ability[0]["denominator"]), (5, 5))
        self.assertEqual(ability[0]["frequency"], 1.0)
        for card in cards:
            self.assertLessEqual(card["frequency"], 1.0)

    def test_cast_uses_round_start_agent_not_later_snapshot(self) -> None:
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        # Round 1: p1 is Sova at round start. A round-end snapshot then
        # reports p1 as Jett (stale/other-game mapping); the cast that
        # follows must still count as Sova — the denominator's agent.
        envelopes = [
            _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]),
            _snapshot("game-ended-round", "game-a", [
                _team("1", "attacker", "Team One",
                      [_player("p1", "Player One", "jett", [])]),
                _team("9", "defender", "Team Nine", [p9])], rno=1),
            _cast("p1", "1", "recon-bolt"),
        ]
        agg, _proc = _run_events(envelopes)
        self.assertEqual(
            agg.cast_rounds.get(("1", "Haven", "sova", "recon-bolt",
                                 "attack")), 1)
        self.assertIsNone(
            agg.cast_rounds.get(("1", "Haven", "jett", "recon-bolt",
                                 "attack")))
        self.assertEqual(agg.casts_excluded_unknown_agent, 0)

    def test_cast_before_first_snapshot_is_excluded_not_misattributed(self) -> None:
        # p2 never appears in a round-start snapshot, so its agent is
        # unknown: the cast is counted as excluded, not as "unknown"
        # agent rounds (whose denominator is zero).
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        envelopes = [
            _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]),
            _cast("p2", "1", "recon-bolt"),
        ]
        agg, _proc = _run_events(envelopes)
        self.assertEqual(agg.casts_excluded_unknown_agent, 1)
        self.assertEqual(agg.cast_rounds, {})
        # The heatmap point itself is still recorded (agent "unknown").
        self.assertEqual(agg.casts_total, 1)


class DeterministicSubsamplingTests(unittest.TestCase):
    """Finding #9: budget downsampling is deterministic random, not stride."""

    def _outputs(self, n: int = 2000):
        points = [{"i": i, "v": "x" * 20} for i in range(n)]
        return {
            "meta.json": ({"a": 1}, False),
            "heatmaps.json": (points, True),
        }

    def _one_halving_budget(self, outputs) -> int:
        """A budget one byte under the total: exactly one halving fits."""
        from pipeline.aggregate import json_size
        total = sum(json_size(obj, comp)
                    for obj, comp in outputs.values())
        return total - 1

    def test_halving_is_deterministic(self) -> None:
        outputs1 = self._outputs()
        budget = self._one_halving_budget(outputs1)
        sizes1, halv1 = enforce_budget(outputs1, budget)
        outputs2 = self._outputs()
        sizes2, halv2 = enforce_budget(outputs2, budget)
        self.assertEqual(halv1, halv2)
        self.assertEqual(halv1, {"heatmaps.json": 1})
        self.assertEqual(sizes1, sizes2)
        self.assertEqual(outputs1["heatmaps.json"][0],
                         outputs2["heatmaps.json"][0])

    def test_halving_is_not_the_stride(self) -> None:
        outputs = self._outputs()
        budget = self._one_halving_budget(outputs)
        before = [p["i"] for p in outputs["heatmaps.json"][0]]
        enforce_budget(outputs, budget)
        after = [p["i"] for p in outputs["heatmaps.json"][0]]
        self.assertEqual(len(after), len(before) // 2)
        # The old stride kept exactly every second sorted item; a random
        # sample of the same size does not.
        self.assertNotEqual(after, before[::2])
        self.assertNotEqual(set(after), set(before[::2]))
        # ...and it is not all-even: a stride sample is all even indices.
        self.assertFalse(all(i % 2 == 0 for i in after))
        # The file stays in canonical (JSON-string) order.
        self.assertEqual(
            after,
            sorted(after, key=lambda i: json.dumps({"i": i, "v": "x" * 20},
                                                   sort_keys=True)))

    def test_same_seed_reproduces_the_sample(self) -> None:
        self.assertEqual(DOWNSAMPLE_SEED, 42)


class ClockBucketTests(unittest.TestCase):
    """Item 8: round-time buckets from the live game clock."""

    def _round_with_clock(self, cast_offset: int, cast_clock: float,
                          ft_offset: int = 30) -> tuple[Aggregator, SeriesProcessor]:
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        items = [
            (0, _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])])),
            (ft_offset, _ft_end()),
            (ft_offset + 1, _clock_set(100)),
            (cast_offset, _cast("p1", "1", "recon-bolt", clock=cast_clock)),
        ]
        return _run_events_timed(items)

    def test_clock_beats_delayed_occurred_at(self) -> None:
        # The cast envelope arrives 200 s after round start (occurredAt
        # would say 60s+), but the live clock says 5 s into the round.
        agg, _proc = self._round_with_clock(200, 95)
        self.assertEqual(agg.bucket_clock_used, 1)
        self.assertEqual(agg.bucket_fallback, 0)
        self.assertEqual(dict(agg.bucket_counts), {"0-20s": 1})

    def test_buy_phase_clock_maps_to_first_bucket(self) -> None:
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        items = [
            (0, _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])])),
            (1, _clock_set(30)),
            (10, _cast("p1", "1", "recon-bolt", clock=25)),
        ]
        agg, _proc = _run_events_timed(items)
        self.assertEqual(agg.bucket_clock_used, 1)
        self.assertEqual(dict(agg.bucket_counts), {"0-20s": 1})

    def test_post_plant_clock_uses_plant_time(self) -> None:
        # Planted when the clock read 60 (40 s elapsed); a cast with the
        # clock at 40 is 45 s into the round, not 60 s.
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        items = [
            (0, _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])])),
            (30, _ft_end()),
            (31, _clock_set(100)),
            (70, _plant(60)),
            (75, _cast("p1", "1", "recon-bolt", clock=40)),
        ]
        agg, _proc = _run_events_timed(items)
        self.assertEqual(agg.bucket_clock_used, 1)
        self.assertEqual(dict(agg.bucket_counts), {"40-60s": 1})

    def test_stale_zero_clock_falls_back_to_occurred_at(self) -> None:
        agg, _proc = self._round_with_clock(45, 0)
        self.assertEqual(agg.bucket_clock_zero, 1)
        self.assertEqual(agg.bucket_clock_used, 0)
        self.assertEqual(agg.bucket_fallback, 1)
        # occurredAt 45 s after round start, proper start at 30 s:
        # 15 s elapsed -> 0-20s.
        self.assertEqual(dict(agg.bucket_counts), {"0-20s": 1})

    def test_clock_above_45_trusted_without_phase(self) -> None:
        # No clock-set event seen at all, but a clock of 90 can only be
        # the live-round countdown (10 s elapsed).
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        items = [
            (0, _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])])),
            (30, _ft_end()),
            (40, _cast("p1", "1", "recon-bolt", clock=90)),
        ]
        agg, _proc = _run_events_timed(items)
        self.assertEqual(agg.bucket_clock_used, 1)
        self.assertEqual(dict(agg.bucket_counts), {"0-20s": 1})


class OperatorDamageTests(unittest.TestCase):
    """Item 8: Operator damage is possession evidence, above kills."""

    def _round(self, *events):
        p1 = _player("p1", "Player One", "jett", [])
        p9 = _player("p9", "Player Nine", "sova", [])
        return [
            _round_start("game-a", 1, "haven", [
                _team("1", "attacker", "Team One", [p1]),
                _team("9", "defender", "Team Nine", [p9])]),
            *events,
        ]

    def test_damage_only_round_is_not_kill_only(self) -> None:
        agg, _proc = _run_events(self._round(_damage("p1", "1")))
        self.assertEqual(agg.op_rounds_from_damage_only, 1)
        self.assertEqual(agg.op_rounds_from_kill_only, 0)
        self.assertEqual(agg.op_rounds_from_inventory, 0)
        self.assertEqual(dict(agg.op_rounds), {("1", "p1", "Haven"): 1})

    def test_damage_beats_later_kill(self) -> None:
        agg, _proc = _run_events(self._round(
            _damage("p1", "1"), _kill_op("p1", "1")))
        self.assertEqual(agg.op_rounds_from_damage_only, 1)
        self.assertEqual(agg.op_rounds_from_kill_only, 0)

    def test_kill_only_round_unchanged(self) -> None:
        agg, _proc = _run_events(self._round(_kill_op("p1", "1")))
        self.assertEqual(agg.op_rounds_from_kill_only, 1)
        self.assertEqual(agg.op_rounds_from_damage_only, 0)

    def test_non_operator_damage_is_not_evidence(self) -> None:
        agg, _proc = _run_events(self._round(_damage("p1", "1", "vandal")))
        self.assertEqual(dict(agg.op_rounds), {})
        self.assertEqual(agg.op_damage_events, 0)

    def test_later_snapshot_upgrades_kill_to_inventory(self) -> None:
        p1_op = _player("p1", "Player One", "jett", ["operator"])
        p9 = _player("p9", "Player Nine", "sova", [])
        envelopes = self._round(_kill_op("p1", "1"))
        envelopes.append(_snapshot("game-ended-round", "game-a", [
            _team("1", "attacker", "Team One", [p1_op]),
            _team("9", "defender", "Team Nine", [p9])], rno=1))
        agg, _proc = _run_events(envelopes)
        self.assertEqual(agg.op_rounds_from_inventory, 1)
        self.assertEqual(agg.op_rounds_from_kill_only, 0)


class InputIntegrityMainTests(unittest.TestCase):
    """Finding #10: missing/corrupt input fails explicitly, non-zero."""

    def _fake_raw(self, tmp: str, series: list[str],
                  events: dict[str, bytes] | None = None) -> str:
        raw = os.path.join(tmp, "raw")
        os.makedirs(os.path.join(raw, "val"), exist_ok=True)
        os.makedirs(os.path.join(raw, "supplement"), exist_ok=True)
        with open(os.path.join(raw, "val", "series.csv"), "w") as fh:
            fh.write("series_id,event,stage,teams,file\n")
            for sid in series:
                fh.write(f"{sid},VCT Test,Stage,Team A vs Team B,\n")
        for sid, payload in (events or {}).items():
            with open(os.path.join(raw, "val",
                                   f"events_{sid}_grid.jsonl.zst"),
                      "wb") as fh:
                fh.write(payload)
        return raw

    def _one_round_payload(self) -> bytes:
        p1 = _player("p1", "Player One", "sova", [])
        p9 = _player("p9", "Player Nine", "jett", [])
        data = "".join(
            json.dumps({"id": f"env-{i}", "occurredAt": _iso(i * 60),
                        "seriesId": "s1", "sequenceNumber": i + 1,
                        "events": [ev]}) + "\n"
            for i, ev in enumerate([
                _round_start("game-a", 1, "haven", [
                    _team("1", "attacker", "Team One", [p1]),
                    _team("9", "defender", "Team Nine", [p9])]),
                _cast("p1", "1"),
            ])
        ).encode("utf-8")
        return zstandard.ZstdCompressor().compress(data)

    def test_missing_events_file_exits_2_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw = self._fake_raw(tmp, ["s1", "s2"],
                                 {"s1": self._one_round_payload()})
            out = os.path.join(tmp, "out")
            code = main(["--data-dir", raw, "--out-dir", out,
                         "--validation-md", os.path.join(tmp, "val.md")])
            self.assertEqual(code, 2)
            self.assertFalse(os.path.exists(os.path.join(out, "meta.json")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "val.md")))

    def test_process_series_missing_file_raises_naming_it(self) -> None:
        agg = Aggregator(10, 10)
        proc = SeriesProcessor(agg, "/nonexistent-dir")
        with self.assertRaises(FileNotFoundError) as cm:
            proc.process_series("s1")
        self.assertIn("events_s1_grid.jsonl.zst", str(cm.exception))

    def test_truncated_events_file_exits_1_and_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            full = self._one_round_payload()
            raw = self._fake_raw(tmp, ["s1"],
                                 {"s1": full[:-2]})  # cut mid-frame
            out = os.path.join(tmp, "out")
            val = os.path.join(tmp, "val.md")
            code = main(["--data-dir", raw, "--out-dir", out,
                         "--validation-md", val])
            self.assertEqual(code, 1)
            self.assertTrue(os.path.exists(os.path.join(out, "meta.json")))
            report = open(val, encoding="utf-8").read()
            self.assertIn("s1", report)
            self.assertIn("truncated", report)
            meta = json.load(open(os.path.join(out, "meta.json")))
            self.assertEqual(meta["input_integrity"]["series_failed"],
                             ["s1"])

    def test_final_record_without_newline_processes(self) -> None:
        # Regression (6 Dec 2026 full run): a complete events file whose
        # last record lacks a trailing newline must process normally
        # (exit 0), not fail the series.
        with tempfile.TemporaryDirectory() as tmp:
            full = self._one_round_payload()
            # Strip the trailing newline off the last decompressed line,
            # then recompress: a complete frame, complete final record.
            import zstandard as _z
            data = _z.ZstdDecompressor().decompress(full)
            self.assertTrue(data.endswith(b"\n"))
            raw = self._fake_raw(
                tmp, ["s1"],
                {"s1": _z.ZstdCompressor().compress(data[:-1])})
            out = os.path.join(tmp, "out")
            val = os.path.join(tmp, "val.md")
            code = main(["--data-dir", raw, "--out-dir", out,
                         "--validation-md", val])
            self.assertEqual(code, 0)
            meta = json.load(open(os.path.join(out, "meta.json")))
            self.assertEqual(meta["input_integrity"]["series_failed"], [])

    def test_failed_run_keeps_checkpoint_for_resume(self) -> None:
        # A run that exits 1 with failed series must keep its checkpoint
        # (6 Dec 2026: the partial run deleted it, losing the resume
        # point for 526 processed series).
        with tempfile.TemporaryDirectory() as tmp:
            full = self._one_round_payload()
            raw = self._fake_raw(tmp, ["s1"],
                                 {"s1": full[:-2]})  # cut mid-frame
            out = os.path.join(tmp, "out")
            ckpt = os.path.join(tmp, "ckpt.pkl")
            code = main(["--data-dir", raw, "--out-dir", out,
                         "--validation-md", os.path.join(tmp, "val.md"),
                         "--checkpoint", ckpt])
            self.assertEqual(code, 1)
            self.assertTrue(os.path.exists(ckpt),
                            "checkpoint must survive a failed run")

    def test_resume_retries_failed_series(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw = self._fake_raw(tmp, ["s1"],
                                 {"s1": self._one_round_payload()})
            ckpt = os.path.join(tmp, "ckpt.pkl")
            agg = Aggregator(10, 10)
            agg.series_failed = ["s1"]
            agg.series_failures = {"s1": "boom"}
            with open(ckpt, "wb") as fh:
                pickle.dump({"agg": agg, "series_ids": [],
                             "config": {"limit": 0, "data_dir": raw,
                                        "heatmap_cap": 10, "landing_cap": 10,
                                        "budget": 8 * 1024 * 1024}}, fh)
            out = os.path.join(tmp, "out")
            code = main(["--data-dir", raw, "--out-dir", out,
                         "--heatmap-cap", "10", "--landing-cap", "10",
                         "--resume", ckpt,
                         "--validation-md", os.path.join(tmp, "val.md")])
            self.assertEqual(code, 0)
            meta = json.load(open(os.path.join(out, "meta.json")))
            self.assertEqual(meta["series_count"], 1)
            self.assertEqual(meta["input_integrity"]["series_failed"], [])

    def test_resume_with_mismatched_config_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw = self._fake_raw(tmp, ["s1"],
                                 {"s1": self._one_round_payload()})
            ckpt = os.path.join(tmp, "ckpt.pkl")
            agg = Aggregator(10, 10)
            with open(ckpt, "wb") as fh:
                pickle.dump({"agg": agg, "series_ids": [],
                             "config": {"limit": 0, "data_dir": raw,
                                        "heatmap_cap": 999,
                                        "landing_cap": 10,
                                        "budget": 8 * 1024 * 1024}}, fh)
            code = main(["--data-dir", raw,
                         "--out-dir", os.path.join(tmp, "out"),
                         "--resume", ckpt,
                         "--validation-md", os.path.join(tmp, "val.md")])
            self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
