"""The optimisers the bound is compared with must be fair and must be honest.

Fair means they search the real problem: what they call admissible clears the
real obstacles, and the table they read agrees with the exact scorer. Honest
means a trajectory said not to double back does not.
"""

from __future__ import annotations

import random

import numpy as np
import pytest

from legibility_bounds import baselines, vendored, worlds
from legibility_bounds.scoring import Scorer


@pytest.fixture(scope="module")
def arena():
    scenario, _document = worlds.random_world(1)
    observer = vendored.Observer()
    return baselines.Arena(scenario, observer, 1.25)


def _random_lines(arena, count, seed):
    """Polylines near the shortest path, about half of them within the budget."""
    rng = random.Random(seed)
    inner = baselines.spread(arena.shortest, 6)
    for _ in range(count):
        size = rng.uniform(0.0, 0.5 * arena.reach)
        moved = [(x + rng.gauss(0.0, size), y + rng.gauss(0.0, size)) for x, y in inner]
        yield [arena.scenario.start] + moved + [arena.scenario.true_goal_position]


def test_what_is_admissible_here_is_admissible_exactly(arena):
    """The float test may refuse a trajectory the exact one allows, never the reverse."""
    allowed = 0
    for points in _random_lines(arena, 300, 3):
        if arena.admissible(np.array(points)[None])[0]:
            allowed += 1
            assert arena.scorer.admissible(points, arena.ceiling)
    assert allowed >= 10


def test_the_table_agrees_with_the_exact_scorer(arena):
    compared = 0
    for points in _random_lines(arena, 300, 4):
        if arena.scorer.admissible(points, arena.ceiling):
            read = float(arena.value(np.array(points)[None])[0])
            assert read == pytest.approx(arena.scorer.legibility(points), abs=1e-3)
            compared += 1
    assert compared >= 10


def test_a_segment_through_a_polygon_is_seen_and_one_beside_it_is_not():
    square = vendored.ConvexPolygon.from_vertices("s", [(0, 0), (2, 0), (2, 2), (0, 2)])
    blockers = baselines.Blockers([square])
    a = np.array([(-1.0, 1.0), (-1.0, 3.0), (-1.0, -1.0), (1.0, 1.0), (-1.0, 2.0)])
    b = np.array([(3.0, 1.0), (3.0, 3.0), (-1.0, 3.0), (1.0, 1.0), (3.0, 2.0)])
    # Straight through, clear above, clear to the left, a point inside, and
    # one that only runs along an edge.
    assert blockers.enters(a, b).tolist() == [True, False, False, True, False]


def test_going_out_and_coming_back_is_doubling_back(arena):
    start, goal = np.array(arena.scenario.start), np.array(arena.scenario.true_goal_position)
    straight = np.array(arena.shortest)
    assert not arena.doubles_back(straight[None])[0]
    aside = start + np.array([0.0, 0.6])
    there_and_back = np.array([start, aside, start + np.array([0.01, 0.0]), goal])
    assert arena.doubles_back(there_and_back[None])[0]


def _zigzag(start, goal, turn, legs=6):
    """From start to goal in equal legs that turn by `turn` degrees at every corner."""
    along = goal - start
    across = np.array([-along[1], along[0]]) / legs
    lift = 0.5 * np.tan(np.radians(turn) / 2.0)
    points = [start]
    for leg in range(legs):
        side = 1.0 if leg % 2 == 0 else -1.0
        points.append(start + along * (leg + 0.5) / legs + side * lift * across)
        points.append(start + along * (leg + 1.0) / legs)
    return np.array(points)


def test_a_right_angle_turn_in_the_open_is_the_limit():
    """Between two points in plain sight, root two times the straight line and no more."""
    scenario = vendored.scenario("open_pair")
    arena = baselines.Arena(scenario, vendored.Observer(), 3.0)
    start, goal = arena.start, arena.goal
    for turn in (30, 60, 85):
        assert not arena.doubles_back(_zigzag(start, goal, turn)[None])[0]
    for turn in (95, 120, 160):
        assert arena.doubles_back(_zigzag(start, goal, turn)[None])[0]
    # The cheaper test a search is steered by agrees on these.
    assert arena.folding(_zigzag(start, goal, 120)[None], every=2)[0] > 0.0
    assert arena.folding(_zigzag(start, goal, 60)[None], every=2)[0] == 0.0


def test_a_loop_is_doubling_back(arena):
    start, goal = arena.start, arena.goal
    along = (goal - start) / np.hypot(*(goal - start))
    across = np.array([-along[1], along[0]])
    centre = start + 1.2 * along + 0.25 * across
    angles = np.linspace(-0.5 * np.pi, 1.5 * np.pi, 25)
    loop = [centre + 0.25 * (np.cos(t) * along + np.sin(t) * across) for t in angles]
    line = np.array([start] + loop + [goal])
    assert arena.doubles_back(line[None])[0]


def test_the_shortest_path_round_a_corner_does_not_double_back():
    """Two sides of an obstacle's corner do not see each other, however sharp the turn."""
    observer = vendored.Observer()
    for seed in range(12):
        scenario, _document = worlds.random_world(seed)
        arena = baselines.Arena(scenario, observer, 1.1)
        assert not arena.doubles_back(np.array(arena.shortest)[None])[0]


def test_spreading_waypoints_leaves_the_route_as_it_was(arena):
    inner = baselines.spread(arena.shortest, 9)
    assert len(inner) >= 9
    line = arena.whole(inner[None])
    assert float(arena.lengths(line)[0]) == pytest.approx(
        float(arena.lengths(np.array(arena.shortest)[None])[0]), abs=1e-9
    )


def test_the_gradient_method_ends_admissible_and_no_worse_than_it_began(arena):
    began = float(arena.value(np.array(arena.shortest)[None])[0])
    value, line, _evaluations = baselines.climb(arena)
    assert value >= began
    points = baselines.tidy(line)
    assert arena.scorer.admissible(points, arena.ceiling)
    steady_value, steady_line, _ = baselines.climb(arena, steady=True)
    assert steady_value >= began
    assert not arena.doubles_back(steady_line[None])[0]


def test_the_gradient_method_can_start_from_any_route(arena):
    # From the shortest path it is the same search, to the last digit.
    plain = baselines.climb(arena)
    named = baselines.climb(arena, route=arena.shortest)
    assert named[0] == plain[0] and np.array_equal(named[1], plain[1])
    # From another route it ends admissible and no worse than that route.
    for route in baselines.starts(arena, most=3)[1:]:
        began = float(arena.value(np.array(route)[None])[0])
        value, line, _evaluations = baselines.climb(arena, route=route)
        assert value >= began
        assert arena.scorer.admissible(baselines.tidy(line), arena.ceiling)


def test_the_evolution_strategy_ends_admissible_and_no_worse_than_it_began(arena):
    pytest.importorskip("cma")
    routes = baselines.starts(arena, most=2)
    assert routes[0] == tuple(arena.shortest)
    for route in routes:
        began = float(arena.value(np.array(route)[None])[0])
        value, line, _evaluations = baselines.evolve(arena, route, generations=40)
        assert value >= began
        assert arena.scorer.admissible(baselines.tidy(line), arena.ceiling)
    value, line, _ = baselines.evolve(arena, routes[0], generations=40, steady=True)
    assert not arena.doubles_back(line[None])[0]


def test_the_best_trajectory_that_never_doubles_back_never_does():
    """World 73 is one where the unrestricted search paces up and down by the goal."""
    pytest.importorskip("cma")
    scenario, _document = worlds.random_world(73)
    arena = baselines.Arena(scenario, vendored.Observer(), 1.5)
    began = float(arena.value(np.array(arena.shortest)[None])[0])
    value, line, name, evaluations = baselines.steadiest(arena, generations=30)
    assert value >= began
    assert not arena.doubles_back(line[None])[0]
    assert arena.scorer.admissible(baselines.tidy(line), arena.ceiling)
    assert name in ("shortest", "climb", "evolve") and evaluations > 0


def test_the_scorer_fixture_is_the_one_the_arena_was_given():
    scenario, _document = worlds.random_world(1)
    observer = vendored.Observer()
    scorer = Scorer(scenario, observer)
    arena = baselines.Arena(scenario, observer, 1.25, scorer=scorer)
    assert arena.scorer is scorer
    assert arena.budget == pytest.approx(1.25 * scorer.optimal)
