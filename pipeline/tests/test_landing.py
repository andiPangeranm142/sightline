"""Tests for landing projection and supplement quality handling."""

import unittest
from unittest.mock import patch

from pipeline.aggregate import Aggregator, SeriesProcessor
from pipeline.landing import confidence_for, is_throwable, project_landing


def _record(weight=None, quality="ok", before_ms=-500, after_ms=500):
    """Supplement record with an interpolated weight and frame offsets."""
    rec: dict = {"quality": quality}
    if weight is not None:
        rec["interpolated"] = {"weight": weight}
    if before_ms is not None:
        rec["frame_before"] = {"offset_ms": before_ms}
    if after_ms is not None:
        rec["frame_after"] = {"offset_ms": after_ms}
    return rec


class ConfidenceTests(unittest.TestCase):
    """Item 1: confidence scores distance to the nearest frame, not the
    interpolation position — weights 0.04 and 0.96 must score alike."""

    def test_symmetric_distance_to_nearest_frame(self) -> None:
        self.assertEqual(confidence_for(_record(0.04)),
                         confidence_for(_record(0.96)))

    def test_on_frame_beats_midway(self) -> None:
        self.assertGreater(confidence_for(_record(0.0)),
                           confidence_for(_record(0.5)))
        self.assertGreater(confidence_for(_record(1.0)),
                           confidence_for(_record(0.5)))

    def test_long_gap_penalised(self) -> None:
        short = confidence_for(_record(0.1, before_ms=-500, after_ms=500))
        long = confidence_for(_record(0.1, before_ms=-10000,
                                      after_ms=10000))
        self.assertGreater(short, long)

    def test_quality_and_frame_after_bonuses(self) -> None:
        base = confidence_for(_record(0.5, quality="gap_exceeded",
                                      after_ms=None))
        self.assertEqual(base, 0.35)
        with_quality = confidence_for(_record(0.5, quality="ok",
                                              after_ms=None))
        self.assertEqual(with_quality, 0.45)
        with_after = confidence_for(_record(0.5, quality="ok"))
        self.assertEqual(with_after, 0.50)

    def test_missing_weight_gets_no_interpolation_term(self) -> None:
        self.assertEqual(confidence_for(_record(None)), 0.50)

    def test_nonfinite_weight_ignored(self) -> None:
        self.assertEqual(confidence_for(_record(float("nan"))), 0.50)

    def test_capped_at_075(self) -> None:
        self.assertLessEqual(confidence_for(_record(0.0)), 0.75)
        self.assertEqual(confidence_for(_record(0.0)), 0.75)


class LandingTests(unittest.TestCase):
    def test_timeout_is_not_a_landing(self) -> None:
        position = {"x": 0, "y": 0, "z": 0}
        view = {"x": 0.6, "y": 0, "z": 0.8}
        velocity = {"x": 0, "y": 0, "z": 0}
        self.assertIsNone(project_landing(position, view, velocity, "recon-bolt"))
        self.assertIsNotNone(project_landing(
            position, {"x": 1, "y": 0, "z": 0}, velocity, "recon-bolt"))

    def test_nonballistic_abilities_are_excluded(self) -> None:
        for ability in ("gatecrash", "curveball", "cloudburst"):
            with self.subTest(ability=ability):
                self.assertFalse(is_throwable(ability))
        self.assertTrue(is_throwable("recon-bolt"))

    def test_gap_exceeded_is_joined_but_not_projected(self) -> None:
        agg = Aggregator(10, 10)
        processor = SeriesProcessor(agg, "unused")
        bounds = {"min": {"x": 0, "y": 0}, "max": {"x": 10000, "y": 10000}}
        processor.ability_events["cast"] = {
            "map": "Test", "bounds": bounds, "team_id": "team",
            "player_id": "player", "ability": "recon-bolt",
        }
        interp = {
            "position": {"x": 500, "y": 500, "z": 0},
            "view": {"x": 1, "y": 0, "z": 0},
            "velocity": {"x": 0, "y": 0, "z": 0},
        }
        records = [
            {"in_grid": True, "grid_event_id": "cast", "quality": quality,
             "interpolated": interp}
            for quality in ("gap_exceeded", "ok")
        ]
        with patch("pipeline.aggregate.stream_jsonl_zst", return_value=iter(records)):
            processor.process_supplement("unused")
        self.assertEqual(agg.suppl_joined, 2)
        self.assertEqual(agg.landing_total, 1)


if __name__ == "__main__":
    unittest.main()