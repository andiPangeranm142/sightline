"""I/O helpers for the SIGHTLINE aggregation pipeline.

Streaming-only access to GRID `.zst` files (never decompress whole files to
disk), plus small helpers for meta CSVs, map-name normalisation and
coordinate normalisation.

Data layout (outside the repo — GRID raw data is hackathon-only licensed):

    $STL_DATA_DIR/            (default: ../data/raw relative to the repo)
      val/series.csv
      val/events_<series_id>_grid.jsonl.zst
      supplement/<series_id>.jsonl.zst
      meta/*.csv
"""

from __future__ import annotations

import csv
import json
import math
import os
from datetime import datetime, timezone
from typing import Any, Iterator

import zstandard

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


def data_dir() -> str:
    """Raw-data root: $STL_DATA_DIR, else ../data/raw relative to the repo."""
    env = os.environ.get("STL_DATA_DIR")
    if env:
        return env
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(repo_root, "..", "data", "raw")


# ---------------------------------------------------------------------------
# Streaming .zst JSONL
# ---------------------------------------------------------------------------


class InputIntegrityError(ValueError):
    """Raised when a raw input file is truncated, corrupt, or malformed.

    Carries the file path and the problem so the pipeline can fail
    explicitly (non-zero exit) instead of silently producing partial
    aggregates.
    """


def _reject_non_json_constant(value: str) -> Any:
    """``json.loads`` parse_constant: NaN / Infinity are not valid data."""
    raise InputIntegrityError(
        f"non-finite JSON number {value!r} (NaN/Infinity are rejected)")


def stream_jsonl_zst(path: str) -> Iterator[dict[str, Any]]:
    """Yield JSON objects from a `.jsonl.zst` file via streaming decompression.

    The file is never fully decompressed to disk or memory; compressed
    data is fed to a ``decompressobj`` in small chunks and records are
    parsed line-by-line.

    Input-integrity checks (Junie review findings #14, #15) — any failure
    raises ``InputIntegrityError`` naming the file and the problem:

    * **Truncated zstd frame**: the stream must end exactly at a frame
      boundary (``decompressobj.eof``). A file cut mid-frame — even at a
      record boundary, where the surviving records still parse — is
      rejected.
    * **Truncated final record**: a final line that does not parse as a
      complete JSON object means the file was cut short. (A final record
      WITHOUT a trailing newline is accepted when it parses: GRID omits
      the trailing newline on the last record of some series — verified
      on real files with complete frames and complete final JSON.)
    * **Malformed JSON**: parse errors name the file and line number.
    * **NaN / Infinity**: rejected via ``parse_constant`` (Python's
      ``json`` accepts them by default; they silently become 0.0 in
      coordinate math downstream).
    * **Non-object records**: every line must decode to a JSON object.
    """
    dctx = zstandard.ZstdDecompressor()
    dobj = dctx.decompressobj()
    buf = b""
    line_no = 0
    frames_seen = 0
    saw_any_byte = False
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 15)  # small compressed chunks: a 1 MiB
            # chunk can decompress to ~100+ MiB at GRID ratios; 32 KiB
            # keeps the decompressed buffer to a few MiB.
            if not chunk:
                break
            saw_any_byte = True
            data = chunk
            while True:
                try:
                    out = dobj.decompress(data)
                except zstandard.ZstdError as exc:
                    raise InputIntegrityError(
                        f"{path}: corrupt zstd frame near line "
                        f"{line_no + 1}: {exc}") from exc
                buf += out
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line_no += 1
                    if line.strip():
                        yield _parse_line(path, line, line_no)
                if dobj.eof:
                    frames_seen += 1
                    data = dobj.unused_data
                    if not data:
                        break
                    dobj = dctx.decompressobj()
                    continue
                break
    if not saw_any_byte or frames_seen == 0 or not dobj.eof:
        raise InputIntegrityError(
            f"{path}: truncated zstd frame (stream ends mid-frame after "
            f"{line_no} complete lines; {frames_seen} frame(s) completed)")
    if buf.strip():
        # A final record without a trailing newline is accepted when it
        # parses as a complete JSON object (GRID omits the trailing
        # newline on the last record of some series). Only an
        # unparseable final record means the file was cut short.
        line_no += 1
        try:
            yield _parse_line(path, buf, line_no)
        except InputIntegrityError as exc:
            raise InputIntegrityError(
                f"{path}: truncated final record (line {line_no} is not "
                f"complete JSON)") from exc


def _parse_line(path: str, line: bytes, line_no: int) -> dict[str, Any]:
    """Parse one JSONL line; failures name the file and line number."""
    try:
        obj = json.loads(line, parse_constant=_reject_non_json_constant)
    except InputIntegrityError as exc:
        raise InputIntegrityError(f"{path} line {line_no}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise InputIntegrityError(
            f"{path} line {line_no}: malformed JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise InputIntegrityError(
            f"{path} line {line_no}: expected a JSON object, got "
            f"{type(obj).__name__}")
    return obj


def bounds_valid(bounds: Any) -> bool:
    """True when map bounds are finite numbers with max > min on both axes.

    Degenerate, reversed, missing, null, or non-finite bounds are invalid
    — callers must skip the point/record and count it, never store the
    (500, 500) fallback coordinate ``normalise_xy`` returns for them.
    """
    try:
        min_x = bounds["min"]["x"]
        max_x = bounds["max"]["x"]
        min_y = bounds["min"]["y"]
        max_y = bounds["max"]["y"]
    except (TypeError, KeyError):
        return False
    if not all(isinstance(v, (int, float)) and math.isfinite(v)
               for v in (min_x, max_x, min_y, max_y)):
        return False
    return max_x > min_x and max_y > min_y


def coords_finite(x: Any, y: Any) -> bool:
    """True when both coordinates are finite numbers (not null/NaN)."""
    return (isinstance(x, (int, float)) and isinstance(y, (int, float))
            and math.isfinite(x) and math.isfinite(y))


# ---------------------------------------------------------------------------
# Meta CSVs
# ---------------------------------------------------------------------------


def load_series_csv(path: str) -> list[dict[str, str]]:
    """Load val/series.csv (series_id, event, stage, teams, file paths)."""
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_meta_teams(path: str, title: str = "val") -> dict[str, str]:
    """team_id -> team name from meta/teams.csv (filtered by title)."""
    out: dict[str, str] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("title") == title:
                out[row["team_id"]] = row["name"]
    return out


def load_meta_players(path: str, title: str = "val") -> dict[str, dict[str, str]]:
    """player_id -> {name, team_id} from meta/players.csv (latest team)."""
    out: dict[str, dict[str, str]] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("title") == title:
                out[row["player_id"]] = {
                    "name": row["name"],
                    "team_id": row.get("latest_team_id", ""),
                }
    return out


# ---------------------------------------------------------------------------
# Time / names / coordinates
# ---------------------------------------------------------------------------


def parse_iso(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp (GRID uses trailing 'Z')."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def now_iso() -> str:
    """Current UTC time as an ISO-8601 string with 'Z' suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# GRID stores map names lowercase ("corrode"); the frontend contract uses
# Title Case ("Corrode") and its schematic geometry is keyed that way.
MAP_DISPLAY_NAMES = {
    "abyss": "Abyss",
    "ascent": "Ascent",
    "bind": "Bind",
    "breeze": "Breeze",
    "corrode": "Corrode",
    "fracture": "Fracture",
    "haven": "Haven",
    "icebox": "Icebox",
    "lotus": "Lotus",
    "pearl": "Pearl",
    "split": "Split",
    "sunset": "Sunset",
}


def display_map_name(raw: str) -> str:
    """Normalise a GRID map name to the frontend's Title Case form."""
    return MAP_DISPLAY_NAMES.get(raw.lower(), raw[:1].upper() + raw[1:])


def normalise_side(raw: str | None) -> str:
    """GRID 'attacker'/'defender' -> contract 'attack'/'defense'."""
    if raw == "attacker":
        return "attack"
    if raw == "defender":
        return "defense"
    return raw or "unknown"


def normalise_xy(
    x: float, y: float, bounds: dict[str, dict[str, float]]
) -> tuple[float, float, bool]:
    """Map raw GRID coords to the 0-1000 contract grid using map bounds.

    Returns (nx, ny, in_bounds). Values are clamped to [0, 1000]; the
    caller counts ``in_bounds == False`` as a validation signal. Degenerate
    or reversed bounds are invalid even when the fallback coordinate is 500.
    Callers must check ``bounds_valid(bounds)`` and ``coords_finite(x, y)``
    BEFORE calling this and skip the point when either fails — this
    function still returns the (500, 500) fallback for invalid bounds so
    existing callers keep working, but the fallback must never be stored.
    """
    if not coords_finite(x, y) or not bounds_valid(bounds):
        return (500.0, 500.0, False)
    min_x = bounds["min"]["x"]
    max_x = bounds["max"]["x"]
    min_y = bounds["min"]["y"]
    max_y = bounds["max"]["y"]
    nx = (x - min_x) / (max_x - min_x) * 1000.0 if max_x > min_x else 500.0
    ny = (y - min_y) / (max_y - min_y) * 1000.0 if max_y > min_y else 500.0
    in_bounds = (
        max_x > min_x and max_y > min_y
        and 0.0 <= nx <= 1000.0 and 0.0 <= ny <= 1000.0
    )
    return (
        round(min(1000.0, max(0.0, nx)), 1),
        round(min(1000.0, max(0.0, ny)), 1),
        in_bounds,
    )


def round_time_bucket(elapsed_seconds: float | None) -> str:
    """Bucket seconds-since-round-start into the contract buckets.

    None (no reliable round timing) -> "unknown".
    """
    if elapsed_seconds is None:
        return "unknown"
    if elapsed_seconds < 20:
        return "0-20s"
    if elapsed_seconds < 40:
        return "20-40s"
    if elapsed_seconds < 60:
        return "40-60s"
    return "60s+"
