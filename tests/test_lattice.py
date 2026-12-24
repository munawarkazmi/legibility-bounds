"""The lattice says true things about a world with obstacles.

A coarse lattice is used throughout. Building one is the expensive step and
none of these tests are about resolution: they are about the quantities being
the ones they claim to be, and about the two inequalities the treatment of
obstacle-adjacent cells rests on.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from legibility_bounds import lattice as lattice_module
from legibility_bounds import vendored

TEST_GRID = 0.25


@pytest.fixture(scope="module")
def walled():
    scenario = vendored.scenario("wall_choice")
    assert scenario.obstacles, "wall_choice is supposed to have an obstacle"
    observer = vendored.Observer(condition="geodesic")
    return scenario, observer, lattice_module.build(scenario, observer, TEST_GRID)


def test_euclidean_distance_never_exceeds_the_geodesic(walled):
    """The inequality the whole treatment of obstacle-adjacent cells rests on.

    A cell too close to an obstacle to bound properly is still excluded from a
    reachable set when its Euclidean distance already breaks the budget. That
    is only sound because a path avoiding obstacles is at least as long as the
    straight line, so this asserts it over the whole lattice rather than
    trusting it.
    """
    _, _, built = walled
    # Where the cell is represented by its own lattice point, which is where
    # the two distances are measured from the same place.
    usable = built.usable & (built.kind == lattice_module.CLEAR)
    assert usable.any()
    assert (built.euclidean_to_start[usable] <= built.geodesic_to_start[usable] + 1e-9).all()
    assert (built.euclidean_to_goal[usable] <= built.geodesic_to_goal[usable] + 1e-9).all()


def test_the_geodesic_matches_the_reference_implementation(walled):
    """The index is the fast path; geodesic_cost rebuilds the graph each call."""
    scenario, _, built = walled
    usable = np.argwhere(built.usable & (built.kind == lattice_module.CLEAR))
    rng = np.random.default_rng(20260806)
    for row, col in usable[rng.choice(len(usable), size=40, replace=False)]:
        point = (float(built.x[row, col]), float(built.y[row, col]))
        expected = vendored.geodesic_cost(
            point, scenario.true_goal_position, scenario.obstacles
        )
        assert built.geodesic_to_goal[row, col] == pytest.approx(expected, abs=1e-9)


def test_the_belief_matches_the_reference_observer(walled):
    scenario, observer, built = walled
    usable = np.argwhere(built.usable)
    rng = np.random.default_rng(4)
    for row, col in usable[rng.choice(len(usable), size=40, replace=False)]:
        point = (float(built.x[row, col]), float(built.y[row, col]))
        expected = observer.posterior(scenario, [scenario.start, point])[
            scenario.true_goal
        ]
        assert built.belief[row, col] == pytest.approx(expected, abs=1e-12)


def test_a_cell_swallowed_by_an_obstacle_is_dead_and_every_other_is_kept(walled):
    scenario, _observer, built = walled
    for obstacle in scenario.obstacles:
        inside = np.ones(built.x.shape, dtype=bool)
        nearest = np.full(built.x.shape, np.inf)
        for v, w in obstacle.edges():
            ex, ey = w[0] - v[0], w[1] - v[1]
            inside &= ex * (built.y - v[1]) - ey * (built.x - v[0]) > 0
            nearest = np.minimum(
                nearest, lattice_module._point_segment_distance(built.x, built.y, v, w)
            )
        deep = inside & (nearest > built.cell_radius * 1.001)
        assert deep.any()
        assert (built.kind[deep] == lattice_module.DEAD).all()
        assert not built.usable[deep].any()
        # A cell that reaches the boundary has a free part and is never dropped.
        shallow = inside & (nearest < built.cell_radius * 0.999)
        assert (built.kind[shallow] != lattice_module.DEAD).all()
    assert built.usable[built.kind != lattice_module.DEAD].all()


def test_the_band_is_exactly_the_cells_that_are_not_clear(walled):
    _scenario, _observer, built = walled
    expected = (built.kind != lattice_module.CLEAR) & built.usable
    assert (built.near_obstacle == expected).all()
    assert built.near_obstacle.any()


def test_the_belief_bound_is_above_the_belief_and_is_a_probability(walled):
    _, _, built = walled
    bound = built.belief_bound()
    usable = built.usable
    assert (bound[usable] >= built.belief[usable] - 1e-12).all()
    assert (bound >= 0.0).all() and (bound <= 1.0).all()
    # The band is bounded more loosely than the rest, but no longer by the
    # cap of one wherever the detour is certified.
    band = built.near_obstacle & usable
    if built.detour_certified and band.any():
        assert (bound[band] < 1.0).any()


def test_an_obstacle_free_world_has_no_band_at_all(walled):
    scenario = vendored.scenario("open_pair")
    observer = vendored.Observer(condition="geodesic")
    built = lattice_module.build(scenario, observer, TEST_GRID)
    assert not built.near_obstacle.any()
    assert built.usable.all()
    assert built.geodesic_to_goal == pytest.approx(built.euclidean_to_goal)
