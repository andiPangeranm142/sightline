"""Landing-zone estimation for thrown (projectile) abilities.

Model (simple ballistic projection — an ESTIMATE, never a ground truth):

* Launch point = supplement ``interpolated.position`` (3D, GRID units).
* Initial velocity = ``view`` (unit aim vector) * nominal projectile speed
  for the ability class + the player's ``velocity`` at cast (a thrown
  projectile inherits the thrower's momentum).
* Gravity ``GRAVITY`` pulls the projectile down; the flight is integrated
  in fixed steps until the projectile falls back to ``DROP_BELOW_LAUNCH``
  units under its launch height (approximating flat ground below the
  caster's eye level). Flights exceeding ``MAX_FLIGHT_S`` are discarded.
* The result is clamped to the map bounds and reported with a confidence
  score derived from the supplement record's ``quality``, its distance to
  the nearest bracketing frame (``interpolated.weight`` — symmetric in
  ``weight`` and ``1 - weight``), and the gap between the bracketing
  frames. The score is an UNCALIBRATED heuristic, capped at 0.75.

Nominal speeds are modelling assumptions, NOT measured VALORANT constants —
GRID does not publish per-ability projectile speeds. Confidence is capped
at 0.75 for this reason. Abilities whose trajectory is not a simple
ballistic arc (map-targeted smokes, walls, drones, steered projectiles,
teleports, ground-targeted blasts) are EXCLUDED: no estimate is better
than a misleading one.
"""

from __future__ import annotations

import math
from typing import Any

GRAVITY = 800.0  # GRID units / s^2 (VALORANT-scale units, ~cm)
DROP_BELOW_LAUNCH = 150.0  # eye height above ground, GRID units
MAX_FLIGHT_S = 4.0
STEP_S = 0.02

METHOD = (
    "ESTIMATE: simple ballistic projection from supplement position + view "
    "+ velocity (nominal projectile speed per ability class, gravity "
    "800 u/s^2, flat ground 150 units below the throw point)"
)

# ability_id -> (nominal speed in GRID units/s, class label).
# Only thrown projectiles with a ballistic arc belong here.
THROWABLE_ABILITIES: dict[str, tuple[float, str]] = {
    # Sova — darts fly fast and flat.
    "recon-bolt": (2000.0, "dart"),
    "shock-bolt": (2000.0, "dart"),
    # KAY/O — thrown grenade / knife / flash.
    "frag-ment": (1100.0, "grenade"),
    "zero-point": (1400.0, "knife"),
    "flash-drive": (1400.0, "flash"),
    # Viper / Phoenix / Brimstone-style thrown mollies & grenades.
    "snake-bite": (1100.0, "molly"),
    "hot-hands": (1100.0, "molly"),
    "paint-shells": (1100.0, "grenade"),
    "nanoswarm": (1100.0, "grenade"),
    "blast-pack": (1100.0, "satchel"),
    # Fade — thrown orbs.
    "haunt": (1300.0, "orb"),
    "seize": (1300.0, "orb"),
    # Deadlock / Gekko / Tejo — thrown grenades.
    "gravnet": (1100.0, "grenade"),
    "mosh-pit": (1100.0, "grenade"),
    "dizzy": (1300.0, "orb"),
    "special-delivery": (1100.0, "grenade"),
    # Thrown flashes / smokes / bolts.
    "blindside": (1400.0, "flash"),
    "cyber-cage": (1300.0, "smoke"),
    "relay-bolt": (1400.0, "bolt"),
    "undercut": (1400.0, "bolt"),
    "meddle": (1300.0, "orb"),
    "saturate": (1300.0, "orb"),
    "razorvine": (1100.0, "grenade"),
}


def is_throwable(ability_id: str) -> bool:
    """True if the ability is a thrown projectile this model applies to."""
    return ability_id in THROWABLE_ABILITIES


def _gap_factor(record: dict[str, Any]) -> float:
    """Interpolation-drift penalty from the bracketing-frame gap.

    The supplement's ``frame_before`` / ``frame_after`` carry
    ``offset_ms`` (milliseconds from the cast). A short gap means the
    interpolated position is tightly bracketed; a long gap means the
    player could have moved far between frames. Full credit for gaps up
    to 1500 ms (typical GRID frames are ~1000 ms apart), linearly down
    to 0.5 at 10000 ms, floored at 0.5. Unknown gap -> 1.0 (no penalty).
    """
    fb = record.get("frame_before") or {}
    fa = record.get("frame_after") or {}
    before = fb.get("offset_ms")
    after = fa.get("offset_ms")
    if not (isinstance(before, (int, float))
            and isinstance(after, (int, float))):
        return 1.0
    gap = float(after) - float(before)
    if gap <= 1500.0:
        return 1.0
    return max(0.5, 1.0 - (gap - 1500.0) / 17000.0)


def confidence_for(record: dict[str, Any]) -> float:
    """Confidence 0-0.75 from supplement quality + interpolation geometry.

    UNCALIBRATED heuristic score (not a measured accuracy):

    * Base 0.35 (the ballistic model itself is approximate).
    * Up to 0.25 from how close the cast is to the nearest bracketing
      frame: ``weight`` is the cast's fractional position between
      ``frame_before`` and ``frame_after``, so distance to the nearest
      frame is ``min(weight, 1 - weight)`` — 0 exactly on a frame, 0.5
      midway. Weights 0.04 and 0.96 score IDENTICALLY (both 0.04 from a
      frame); the old code scored them 0.01 vs 0.24. The term is scaled
      by the gap factor (long bracketing gaps = more drift).
    * +0.10 for quality "ok".
    * +0.05 when a ``frame_after`` exists (a real post-cast frame
      anchors the interpolation).
    * Capped at 0.75: GRID publishes no per-ability projectile speeds,
      so no landing estimate may claim higher confidence.
    """
    conf = 0.35
    interp = record.get("interpolated") or {}
    weight = interp.get("weight")
    if isinstance(weight, (int, float)) and math.isfinite(weight):
        w = max(0.0, min(1.0, float(weight)))
        nearest = min(w, 1.0 - w)  # 0 = on a frame, 0.5 = midway
        conf += 0.25 * (1.0 - 2.0 * nearest) * _gap_factor(record)
    if record.get("quality") == "ok":
        conf += 0.10
    if record.get("frame_after"):
        conf += 0.05
    return round(min(0.75, conf), 2)


def project_landing(
    position: dict[str, float],
    view: dict[str, float],
    velocity: dict[str, float],
    ability_id: str,
) -> tuple[float, float] | None:
    """Project a landing (x, y) in RAW GRID coords, or None if unusable.

    Returns None when the view vector is degenerate (zero-length), the
    ability is unsupported, or the flight does not reach the assumed ground
    in time — the caller then skips the record.
    """
    spec = THROWABLE_ABILITIES.get(ability_id)
    if spec is None:
        return None
    speed, _cls = spec
    vx, vy, vz = (float(view.get("x", 0.0)), float(view.get("y", 0.0)),
                  float(view.get("z", 0.0)))
    mag = math.sqrt(vx * vx + vy * vy + vz * vz)
    if mag < 1e-6:
        return None
    vx, vy, vz = vx / mag, vy / mag, vz / mag
    # Initial velocity: aim * speed + thrower momentum.
    px = vx * speed + float(velocity.get("x", 0.0))
    py = vy * speed + float(velocity.get("y", 0.0))
    pz = vz * speed + float(velocity.get("z", 0.0))
    x = float(position.get("x", 0.0))
    y = float(position.get("y", 0.0))
    z = float(position.get("z", 0.0))
    ground_z = z - DROP_BELOW_LAUNCH
    t = 0.0
    while t < MAX_FLIGHT_S:
        pz -= GRAVITY * STEP_S
        x += px * STEP_S
        y += py * STEP_S
        z += pz * STEP_S
        t += STEP_S
        if z <= ground_z:
            return (x, y)
    return None
