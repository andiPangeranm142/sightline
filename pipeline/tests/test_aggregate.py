"""Tests for pipeline/aggregate.py fixes (Junie review, 24 Nov 2026).

Covers: per-team Operator profiles (finding #2), cross-game snapshot
leaks + map-context reset (finding #3), explicit numerator/denominator
on every card (finding #4), operator label honesty (finding #16), and
the expanded series selection (all 857 rows of val/series.csv).
"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta

import zstandard

from pipeline.aggregate import (
    EVENT_PREFIXES,
    Aggregator,
    SeriesProcessor,
    build_operators,
    generate_cards,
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


def _cast(pid: str, team_id: str, ability: str = "recon-bolt") -> dict:
    return {
        "type": "player-used-ability",
        "actor": {
            "id": pid,
            "state": {
                "teamId": team_id,
                "side": "attacker",
                "name": "Player One",
                "game": {"position": {"x": 500, "y": 500}},
            },
        },
        "target": {"id": ability},
    }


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


if __name__ == "__main__":
    unittest.main()
