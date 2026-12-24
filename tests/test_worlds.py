"""The seeded worlds are part of the record, so they must not drift.

Every number reported on a random world was computed on the world its seed
drew on the day. A change to the generator that altered what a seed draws
would leave the records describing worlds that no longer exist, and nothing
else would notice. The fingerprints below are of the documents themselves.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from legibility_bounds import lattice as lattice_module
from legibility_bounds import worlds

FINGERPRINTS = {
    "rand_000": "7127d67efbb211fe",
    "rand_060": "1b26a29b9333bf96",
    "zone_000": "c2278c526db61964",
    "nonc_000": "bd081d9a93a7608a",
    "nonc_002": "198788354ecc88c4",
    "cup": "9ca36980ed307fec",
    "clut_000": "6c221decf605d06b",
    "clut_007": "2f21dd671e4b0647",
    "floor_plan": "46ef75f042c2a4fd",
}


def _fingerprint(document) -> str:
    text = json.dumps(document, sort_keys=True).encode()
    return hashlib.sha256(text).hexdigest()[:16]


def _draw(name):
    if name == "cup":
        return worlds.cup_world()
    if name == "floor_plan":
        return worlds.floor_plan()
    family, seed = name.split("_")
    if family == "nonc":
        return worlds.overlapping_world(int(seed))
    if family == "clut":
        return worlds.cluttered_world(int(seed))
    return worlds.random_world(int(seed), keep_out=family == "zone")


@pytest.mark.parametrize("name", sorted(FINGERPRINTS))
def test_a_seed_still_draws_the_world_it_drew(name):
    _scenario, document = _draw(name)
    assert _fingerprint(document) == FINGERPRINTS[name]


@pytest.mark.parametrize("seed", range(8))
def test_a_non_convex_world_has_pieces_that_cross_and_none_that_touch(seed):
    scenario, _document = worlds.overlapping_world(seed)
    polygons = [list(o.vertices) for o in scenario.obstacles]
    crossing = any(
        worlds._crossing(a, b) for i, a in enumerate(polygons) for b in polygons[:i]
    )
    assert crossing
    assert lattice_module.touching_pairs(scenario.obstacles) == set()
    places = [scenario.start] + [g.position for g in scenario.goals]
    assert all(o.distance_to_point(p) >= 0.3 for o in scenario.obstacles for p in places)


def test_the_cup_is_one_obstacle_in_three_pieces_with_the_goal_inside():
    scenario, _document = worlds.cup_world()
    assert len(scenario.obstacles) == 3
    assert lattice_module.touching_pairs(scenario.obstacles) == set()
    back, upper, lower = scenario.obstacles
    # Each arm overlaps the back, and the arms do not meet.
    assert any(back.contains_interior(v) for v in upper.vertices)
    assert any(back.contains_interior(v) for v in lower.vertices)
    x, y = scenario.true_goal_position
    assert 6.0 < x < 8.5 and 3.9 < y < 6.4


@pytest.mark.parametrize("seed", range(6))
def test_a_cluttered_world_is_busy_and_its_obstacles_stand_apart(seed):
    scenario, _document = worlds.cluttered_world(seed)
    assert 10 <= len(scenario.obstacles) <= 16
    assert 5 <= len(scenario.goals) <= 8
    assert lattice_module.touching_pairs(scenario.obstacles) == set()
    places = [scenario.start] + [g.position for g in scenario.goals]
    assert all(o.distance_to_point(p) >= 0.3 for o in scenario.obstacles for p in places)


def test_the_walls_of_the_floor_plan_overlap_where_they_meet():
    """Walls that only touched would leave a passage of no width between them."""
    scenario, _document = worlds.floor_plan()
    assert len(scenario.goals) == 6
    assert lattice_module.touching_pairs(scenario.obstacles) == set()
    polygons = [list(o.vertices) for o in scenario.obstacles]
    joined = sum(
        worlds._crossing(a, b) for i, a in enumerate(polygons) for b in polygons[:i]
    )
    # Each of the five walls between rooms runs into one corridor wall.
    assert joined == 5
