"""Random worlds, for testing the bound where no one chose the geometry.

Every wall in the original suite is a rectangle lying along lattice lines, and
two defects survived there for exactly that reason. These worlds are the
opposite: convex polygons at arbitrary angles, two to four goals, and a start
that moves. They are ordinary scenario documents, validated by the vendored
loader like any other, and a seed reproduces one exactly.

Obstacles are kept a quarter of a unit apart and away from the start and the
goals, so a world is a fair test of the bound rather than of the fallback for
cells two obstacles share. That fallback has its own tests.
"""

from __future__ import annotations

import math
import random

from .vendored import Scenario

BOUNDS = {"xmin": 0.0, "ymin": 0.0, "xmax": 12.0, "ymax": 10.0}


def _polygon(rng, cx, cy):
    sides = rng.choice([3, 4, 4, 5, 6])
    radius = rng.uniform(0.5, 1.7)
    while True:
        angles = sorted(rng.uniform(0, 2 * math.pi) for _ in range(sides))
        gaps = [(angles[(i + 1) % sides] - angles[i]) % (2 * math.pi) for i in range(sides)]
        if max(gaps) < 2.7 and min(gaps) > 0.5:
            break
    return [
        [round(cx + radius * math.cos(a), 4), round(cy + radius * math.sin(a), 4)]
        for a in angles
    ]


def _inside(point, polygon) -> bool:
    """Whether a point is inside a convex polygon given counter-clockwise."""
    return all(
        (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0]) >= 0
        for a, b in zip(polygon, polygon[1:] + polygon[:1])
    )


def _apart(first, second) -> float:
    """Distance between two polygons, and zero if one lies inside the other.

    The edges of a polygon nested in another are far from the other's edges,
    so the distance between boundaries alone would call the two disjoint.
    """
    from legible_motion_bench.geometry import segment_segment_distance

    if _inside(first[0], second) or _inside(second[0], first):
        return 0.0
    return min(
        segment_segment_distance(
            tuple(first[i]), tuple(first[(i + 1) % len(first)]),
            tuple(second[j]), tuple(second[(j + 1) % len(second)]),
        )
        for i in range(len(first))
        for j in range(len(second))
    )


def random_world(seed: int, keep_out: bool = False) -> tuple[Scenario, dict]:
    """One random world and the document it was loaded from.

    With `keep_out` the last polygon drawn becomes a keep-out zone rather than
    an obstacle, so the world has a safety constraint to price.
    """
    from legible_motion_bench.world import from_dict

    rng = random.Random(1000 + seed)
    while True:
        goals = [
            [round(rng.uniform(8.5, 11.5), 2), round(rng.uniform(0.8, 9.2), 2)]
            for _ in range(rng.choice([2, 2, 3, 4]))
        ]
        if min(math.dist(a, b) for i, a in enumerate(goals) for b in goals[:i]) < 1.8:
            continue
        polygons = []
        for _ in range(rng.choice([1, 2, 3, 4]) + (1 if keep_out else 0)):
            candidate = _polygon(rng, rng.uniform(2.8, 8.0), rng.uniform(1.5, 8.5))
            inside = all(0.3 <= x <= 11.7 and 0.3 <= y <= 9.7 for x, y in candidate)
            if inside and all(_apart(candidate, other) > 0.25 for other in polygons):
                polygons.append(candidate)
        if len(polygons) < (2 if keep_out else 1):
            continue
        zones = [polygons.pop()] if keep_out else []
        document = {
            "schema_version": 1,
            "id": f"{'zone' if keep_out else 'rand'}_{seed:03d}",
            "description": "A random world: tilted convex polygons, drawn from a seed.",
            "bounds": dict(BOUNDS),
            "start": [1.0, round(rng.uniform(2.0, 8.0), 2)],
            "goals": [
                {"id": "ABCD"[i], "position": g} for i, g in enumerate(goals)
            ],
            "true_goal": "A",
            "obstacles": [
                {"id": f"o{i}", "vertices": p} for i, p in enumerate(polygons)
            ],
            "keep_out_zones": [
                {"id": f"z{i}", "vertices": p} for i, p in enumerate(zones)
            ],
            "properties": [],
        }
        try:
            scenario = from_dict(document)
        except Exception:
            continue
        places = [scenario.start] + [g.position for g in scenario.goals]
        blockers = list(scenario.obstacles) + list(scenario.keep_out_zones)
        if any(b.distance_to_point(p) < 0.3 for b in blockers for p in places):
            continue
        return scenario, document
