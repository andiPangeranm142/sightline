"""Tests for pipeline coordinate validation and input integrity."""

import os
import tempfile
import unittest

import zstandard

from pipeline.gridio import (
    InputIntegrityError,
    bounds_valid,
    coords_finite,
    normalise_xy,
    stream_jsonl_zst,
)


def _write_zst_bytes(path: str, payload: bytes) -> None:
    with open(path, "wb") as fh:
        fh.write(zstandard.ZstdCompressor().compress(payload))


def _write_frames(path: str, frames: list[bytes]) -> None:
    cctx = zstandard.ZstdCompressor()
    with open(path, "wb") as fh:
        for frame in frames:
            fh.write(cctx.compress(frame))


class StreamIntegrityTests(unittest.TestCase):
    """Finding #14: truncated frames must fail loudly, not silently."""

    def _stream(self, payload: bytes) -> list:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "data.zst")
            _write_zst_bytes(path, payload)
            return list(stream_jsonl_zst(path))

    def test_intact_file_streams(self) -> None:
        self.assertEqual(
            self._stream(b'{"a": 1}\n{"a": 2}\n'),
            [{"a": 1}, {"a": 2}])

    def test_truncated_single_frame_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "data.zst")
            full = zstandard.ZstdCompressor().compress(
                b'{"a": 1}\n{"a": 2}\n{"a": 3}\n')
            with open(path, "wb") as fh:
                fh.write(full[:-1])
            with self.assertRaises(InputIntegrityError) as cm:
                list(stream_jsonl_zst(path))
            self.assertIn("truncated", str(cm.exception))
            self.assertIn(path, str(cm.exception))

    def test_truncated_second_frame_raises(self) -> None:
        # Truncation at a record boundary: the surviving records still
        # parse, so only the frame-end check can catch it.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "data.zst")
            cctx = zstandard.ZstdCompressor()
            data = cctx.compress(b'{"a": 1}\n') + cctx.compress(b'{"a": 2}\n')
            with open(path, "wb") as fh:
                fh.write(data[:-1])
            with self.assertRaises(InputIntegrityError):
                list(stream_jsonl_zst(path))

    def test_missing_final_newline_accepted_if_complete(self) -> None:
        # Regression (6 Dec 2026 full run): GRID omits the trailing
        # newline on the last record of 331/857 series; the frame is
        # complete and the final record parses, so it is real data.
        # Rejecting it silently dropped 331 series from the aggregates.
        self.assertEqual(
            self._stream(b'{"a": 1}\n{"a": 2}'),
            [{"a": 1}, {"a": 2}])

    def test_truncated_mid_record_raises_with_line(self) -> None:
        with self.assertRaises(InputIntegrityError) as cm:
            self._stream(b'{"a": 1}\n{"a": ')
        self.assertIn("line 2", str(cm.exception))

    def test_truncated_final_record_raises(self) -> None:
        # A final record that does not parse is a genuinely cut-short
        # file (as opposed to a complete record missing its newline).
        with self.assertRaises(InputIntegrityError) as cm:
            self._stream(b'{"a": 1}\n{"a": 2, "b":')
        self.assertIn("truncated final record", str(cm.exception))

    def test_nan_rejected(self) -> None:
        with self.assertRaises(InputIntegrityError):
            self._stream(b'{"a": NaN}\n{"a": 1}\n')

    def test_infinity_rejected(self) -> None:
        with self.assertRaises(InputIntegrityError):
            self._stream(b'{"a": Infinity}\n')

    def test_non_object_record_rejected(self) -> None:
        with self.assertRaises(InputIntegrityError):
            self._stream(b'[1, 2]\n')

    def test_empty_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "data.zst")
            with open(path, "wb"):
                pass
            with self.assertRaises(InputIntegrityError):
                list(stream_jsonl_zst(path))


class BoundsValidationTests(unittest.TestCase):
    """Finding #15: invalid bounds/coords are invalid, never (500, 500)."""

    def test_bounds_valid(self) -> None:
        good = {"min": {"x": 0, "y": 0}, "max": {"x": 100, "y": 200}}
        self.assertTrue(bounds_valid(good))
        self.assertFalse(bounds_valid(
            {"min": {"x": 0, "y": 0}, "max": {"x": 0, "y": 200}}))
        self.assertFalse(bounds_valid(
            {"min": {"x": 0, "y": 0}, "max": {"x": 100, "y": 0}}))
        self.assertFalse(bounds_valid(
            {"min": {"x": 0, "y": 0}, "max": {"x": -5, "y": 200}}))
        self.assertFalse(bounds_valid(
            {"min": {"x": 0, "y": 0}, "max": {"x": float("nan"), "y": 200}}))
        self.assertFalse(bounds_valid(None))
        self.assertFalse(bounds_valid(
            {"min": {"x": 0}, "max": {"x": 100, "y": 200}}))

    def test_coords_finite(self) -> None:
        self.assertTrue(coords_finite(1.5, -2))
        self.assertFalse(coords_finite(float("nan"), 1))
        self.assertFalse(coords_finite(None, 1))
        self.assertFalse(coords_finite("1", 1))

    def test_normalise_xy_rejects_nonfinite_coords(self) -> None:
        bounds = {"min": {"x": 0, "y": 0}, "max": {"x": 100, "y": 200}}
        self.assertEqual(normalise_xy(float("nan"), 100, bounds),
                         (500.0, 500.0, False))
        self.assertEqual(normalise_xy(50, float("inf"), bounds),
                         (500.0, 500.0, False))


class NormaliseXYTests(unittest.TestCase):
    def test_valid_bounds_and_clamping(self) -> None:
        bounds = {"min": {"x": 0, "y": 0}, "max": {"x": 100, "y": 200}}
        self.assertEqual(normalise_xy(50, 100, bounds), (500.0, 500.0, True))
        self.assertEqual(normalise_xy(-10, 250, bounds), (0.0, 1000.0, False))

    def test_degenerate_or_reversed_bounds_are_invalid(self) -> None:
        for max_x in (0, -1):
            with self.subTest(max_x=max_x):
                bounds = {"min": {"x": 0, "y": 0}, "max": {"x": max_x, "y": 200}}
                self.assertEqual(normalise_xy(0, 100, bounds), (500.0, 500.0, False))

        bounds = {"min": {"x": 0, "y": 0}, "max": {"x": 100, "y": 0}}
        self.assertEqual(normalise_xy(50, 0, bounds), (500.0, 500.0, False))


if __name__ == "__main__":
    unittest.main()
