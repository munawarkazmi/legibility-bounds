"""The fast scorer against the vendored metric, and what counts as admissible."""

from __future__ import annotations

import pytest

from legibility_bounds import vendored, worlds
from legibility_bounds.scoring import (
    Router, Scorer, grown, router_with_crossings, sample_count,
)
from legible_motion_bench.geometry import polyline_enters_interior


@pytest.mark.parametrize("name", ["open_pair", "wall_choice", "narrow_gap", "fan_middle"])
def test_the_fast_scorer_is_the_vendored_metric(name):
    scenario = vendored.scenario(name)
    for observer in (vendored.Observer(), vendored.Observer(condition="straight_line", beta=2.0)):
        scorer = Scorer(scenario, observer)
        router = Router(scenario, False)
        compared = 0
        for middle in [(4.0, 8.2), (7.5, 8.6), (9.0, 6.0), (3.0, 4.0)]:
            if router.inside(middle):
                continue
            compared += 1
            route = router.path(scenario.start, middle) + router.path(
                middle, scenario.true_goal_position
            )[1:]
            slow = vendored.metrics.evaluate(scenario, observer, route)
            assert slow.feasible
            assert scorer.legibility(route) == pytest.approx(slow.legibility, abs=1e-12)
        assert compared >= 2


@pytest.mark.parametrize("seed", [0, 5, 9, 60])
def test_it_also_is_where_the_walls_are_tilted(seed):
    scenario, _document = worlds.random_world(seed)
    observer = vendored.Observer()
    scorer = Scorer(scenario, observer)
    router = Router(scenario, False)
    route = router.path(scenario.start, scenario.true_goal_position)
    slow = vendored.metrics.evaluate(scenario, observer, route)
    assert slow.feasible, slow.infeasibility
    assert scorer.legibility(route) == pytest.approx(slow.legibility, abs=1e-12)
    # The shortest path hugs one side of each wall and can miss an error on
    # the other, so detours through the corners of the world are scored too.
    b = scenario.bounds
    for corner in ((b.xmin + 0.5, b.ymin + 0.5), (b.xmin + 0.5, b.ymax - 0.5),
                   (b.xmax - 0.5, b.ymin + 0.5), (b.xmax - 0.5, b.ymax - 0.5)):
        if router.inside(corner):
            continue
        detour = router.path(scenario.start, corner)
        detour = detour + router.path(corner, scenario.true_goal_position)[1:]
        slow = vendored.metrics.evaluate(scenario, observer, detour)
        assert slow.feasible, slow.infeasibility
        assert scorer.legibility(detour) == pytest.approx(slow.legibility, abs=1e-12)


@pytest.mark.parametrize("seed", [0, 2, 5, 8])
def test_the_router_clears_the_real_obstacles_and_is_as_short_as_the_exact_one(seed):
    scenario, _document = worlds.random_world(seed)
    router = Router(scenario, False)
    for goal in scenario.goals:
        route = router.path(scenario.start, goal.position)
        for obstacle in scenario.obstacles:
            assert not polyline_enters_interior(route, obstacle)
        exact = vendored.geodesic_cost(scenario.start, goal.position, scenario.obstacles)
        assert vendored.polyline_length(route) == pytest.approx(exact, abs=1e-4)
        assert vendored.polyline_length(route) >= exact - 1e-12


def test_a_trajectory_that_leaves_the_world_is_not_admissible():
    scenario = vendored.scenario("open_pair")
    scorer = Scorer(scenario, vendored.Observer())
    inside = [scenario.start, (6.0, 9.9), scenario.true_goal_position]
    outside = [scenario.start, (6.0, 10.4), scenario.true_goal_position]
    assert scorer.admissible(inside, 1.5)
    # Feasible and within the budget by the vendored metric, and still refused.
    assert not vendored.metrics.feasibility(scenario, outside)
    assert not scorer.admissible(outside, 1.5)


def test_a_trajectory_over_budget_or_through_a_zone_is_not_admissible():
    scenario = vendored.scenario("keep_out_shortcut")
    scorer = Scorer(scenario, vendored.Observer())
    through = [scenario.start, (5.0, 8.0), scenario.true_goal_position]
    assert scorer.admissible(through, 1.5)
    assert not scorer.admissible(through, 1.5, respect_keep_out=True)
    assert not scorer.admissible(through, 1.01)


def test_growing_a_polygon_contains_it():
    scenario, _document = worlds.random_world(3)
    for polygon, bigger in zip(scenario.obstacles, grown(scenario.obstacles)):
        for vertex in polygon.vertices:
            assert bigger.contains_interior(vertex)


def test_the_sample_count_is_the_metrics_own():
    for length in (0.01, 0.05, 1.0, 10.0, 10.44, 13.572):
        samples = vendored.metrics.resample([(0.0, 0.0), (length, 0.0)], 0.05)
        assert sample_count(length, 0.05) == len(samples) - 1


def test_growing_moves_every_edge_out_by_the_same_small_margin():
    scenario = vendored.scenario("wall_choice")
    wall, bigger = scenario.obstacles[0], grown(scenario.obstacles, 1e-3)[0]
    xs = [v[0] for v in wall.vertices]
    ys = [v[1] for v in wall.vertices]
    bx = [v[0] for v in bigger.vertices]
    by = [v[1] for v in bigger.vertices]
    assert min(bx) == pytest.approx(min(xs) - 1e-3) and max(bx) == pytest.approx(max(xs) + 1e-3)
    assert min(by) == pytest.approx(min(ys) - 1e-3) and max(by) == pytest.approx(max(ys) + 1e-3)


def test_a_wall_that_reaches_the_edge_of_the_world_leaves_no_way_past_it():
    """The passage of zero width, and what sealing it changes.

    In door_pair a wall is drawn exactly up to the top edge of the world. The
    exact predicates let a trajectory run along that edge, between the wall and
    the world's boundary, without entering either, and the first lower ends
    recorded for this world did exactly that.
    """
    from legibility_bounds.scoring import sealed

    raw = vendored.scenario("door_pair")
    seam = [raw.start, (6.0, 10.0), (7.0, 10.0), raw.true_goal_position]
    observer = vendored.Observer()
    # As drawn, the metric accepts it.
    assert not vendored.metrics.feasibility(raw, seam)
    assert Scorer(raw, observer).admissible(seam, 1.5)
    # Sealed, it passes through the wall.
    closed = sealed(raw)
    assert vendored.metrics.feasibility(closed, seam)
    assert not Scorer(closed, observer).admissible(seam, 1.5)
    # Nothing inside the world has moved: the shortest path is the same.
    assert Scorer(closed, observer).optimal == pytest.approx(Scorer(raw, observer).optimal, abs=1e-12)
    # A world whose walls stop short of the edge is returned unchanged.
    plain = vendored.scenario("wall_choice")
    assert sealed(plain).obstacles == plain.obstacles


def _length(route) -> float:
    return sum(
        ((q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2) ** 0.5 for p, q in zip(route, route[1:])
    )


@pytest.mark.parametrize("which", ["cup", 0, 2, 3, 5])
def test_shortest_paths_round_a_non_convex_obstacle_need_no_node_where_pieces_cross(which):
    """The vendored graph against a separate one that has the crossings in it.

    The bound and the reference metric both take their distances from the
    vendored visibility graph, whose nodes are the corners of the convex
    pieces. If a union of pieces needed more nodes than that, both would be
    wrong together and no comparison between them would show it. The router
    here shares no code with that graph. It is given the crossing points as
    extra nodes, and its distances have to match the vendored ones.
    """
    import random as random_module

    scenario = worlds.cup_world()[0] if which == "cup" else worlds.overlapping_world(which)[0]
    plain = Router(scenario, False)
    richer, added = router_with_crossings(scenario)
    assert added >= 2
    rng = random_module.Random(17)
    b = scenario.bounds
    places = [scenario.start] + [g.position for g in scenario.goals]
    while len(places) < 14:
        p = (rng.uniform(b.xmin, b.xmax), rng.uniform(b.ymin, b.ymax))
        if all(o.distance_to_point(p) > 1e-3 for o in scenario.obstacles):
            places.append(p)
    compared = 0
    for i, first in enumerate(places):
        for second in places[i + 1:]:
            exact = vendored.geodesic_cost(first, second, scenario.obstacles)
            # The router turns at corners moved out by a few millionths, so
            # its paths are longer than the exact ones by about that much.
            for router in (plain, richer):
                found = _length(router.path(first, second))
                assert found == pytest.approx(exact, abs=1e-4)
                # A path that clears the obstacles is never shorter than the
                # true distance. If one were, the vendored graph would have
                # missed a way through.
                assert found >= exact - 1e-9
            compared += 1
    assert compared > 80
