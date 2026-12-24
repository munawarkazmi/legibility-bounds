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


def _crossing(first, second) -> bool:
    """Whether the boundaries of two polygons cross."""
    from legible_motion_bench.geometry import segment_segment_distance

    return any(
        segment_segment_distance(a, b, c, d) == 0.0
        for a, b in zip(first, first[1:] + first[:1])
        for c, d in zip(second, second[1:] + second[:1])
    )


def overlapping_world(seed: int) -> tuple[Scenario, dict]:
    """A random world whose obstacles are not convex.

    Convex polygons are drawn as before and allowed to overlap, so their
    unions have reflex corners at arbitrary angles. Two polygons either cross
    or stay a quarter of a unit apart: a pair that only touches would leave a
    passage of no width between them, which is a different question. At least
    one pair crosses, or the world would belong to the other family.
    """
    from legible_motion_bench.world import from_dict

    rng = random.Random(5000 + seed)
    while True:
        goals = [
            [round(rng.uniform(8.5, 11.5), 2), round(rng.uniform(0.8, 9.2), 2)]
            for _ in range(rng.choice([2, 2, 3, 4]))
        ]
        if min(math.dist(a, b) for i, a in enumerate(goals) for b in goals[:i]) < 1.8:
            continue
        polygons, centres, crossed = [], [], False
        for _ in range(rng.choice([2, 3, 3, 4])):
            if centres and rng.random() < 0.7:
                cx, cy = rng.choice(centres)
                turn, away = rng.uniform(0.0, 2.0 * math.pi), rng.uniform(0.5, 1.3)
                cx, cy = cx + away * math.cos(turn), cy + away * math.sin(turn)
            else:
                cx, cy = rng.uniform(2.8, 8.0), rng.uniform(1.5, 8.5)
            candidate = _polygon(rng, cx, cy)
            if not all(0.3 <= x <= 11.7 and 0.3 <= y <= 9.7 for x, y in candidate):
                continue
            crosses = [_crossing(candidate, other) for other in polygons]
            nested = any(
                _inside(candidate[0], other) or _inside(other[0], candidate)
                for other, hit in zip(polygons, crosses) if not hit
            )
            apart = all(
                hit or _apart(candidate, other) > 0.25
                for other, hit in zip(polygons, crosses)
            )
            if nested or not apart:
                continue
            polygons.append(candidate)
            centres.append((cx, cy))
            crossed = crossed or any(crosses)
        if not crossed:
            continue
        document = {
            "schema_version": 1,
            "id": f"nonc_{seed:03d}",
            "description": "A random world whose obstacles are unions of "
                           "overlapping convex polygons, drawn from a seed.",
            "bounds": dict(BOUNDS),
            "start": [1.0, round(rng.uniform(2.0, 8.0), 2)],
            "goals": [
                {"id": "ABCD"[i], "position": g} for i, g in enumerate(goals)
            ],
            "true_goal": "A",
            "obstacles": [
                {"id": f"o{i}", "vertices": p} for i, p in enumerate(polygons)
            ],
            "keep_out_zones": [],
            "properties": [],
        }
        try:
            scenario = from_dict(document)
        except Exception:
            continue
        places = [scenario.start] + [g.position for g in scenario.goals]
        if any(b.distance_to_point(p) < 0.3 for b in scenario.obstacles for p in places):
            continue
        return scenario, document


def cup_world() -> tuple[Scenario, dict]:
    """A cup that opens away from the start, with the true goal inside it.

    Three rectangles that overlap: a back and two arms. The robot starts
    behind the back and has to come round an arm to enter. The shorter way
    round heads for the other goal first, and the way that reads well is the
    longer one, so the cost ceiling decides which is available.
    """
    from legible_motion_bench.world import from_dict

    document = {
        "schema_version": 1,
        "id": "cup",
        "description": "A cup made of three overlapping rectangles, with the "
                       "true goal inside it.",
        "bounds": dict(BOUNDS),
        "start": [1.0, 5.0],
        "goals": [
            {"id": "A", "position": [7.5, 5.0]},
            {"id": "B", "position": [11.0, 2.0]},
        ],
        "true_goal": "A",
        "obstacles": [
            {"id": "back", "vertices": [[5.0, 2.8], [6.0, 2.8], [6.0, 7.5], [5.0, 7.5]]},
            {"id": "upper", "vertices": [[5.5, 6.4], [8.5, 6.4], [8.5, 7.2], [5.5, 7.2]]},
            {"id": "lower", "vertices": [[5.5, 3.1], [8.5, 3.1], [8.5, 3.9], [5.5, 3.9]]},
        ],
        "keep_out_zones": [],
        "properties": [],
    }
    return from_dict(document), document
