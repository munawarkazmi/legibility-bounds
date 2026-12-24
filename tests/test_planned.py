"""The planned witness: what is planned is what is measured, and it is admissible."""

from __future__ import annotations

import pytest

from legibility_bounds import lattice as lattice_module
from legibility_bounds import planned, vendored, worlds
from legibility_bounds.reachability import reachability_bound
from legibility_bounds.scoring import Router, Scorer, sample_count

GRID = 0.1


@pytest.fixture(scope="module")
def middle():
    scenario = vendored.scenario("fan_middle")
    observer = vendored.Observer()
    return scenario, observer, lattice_module.build(scenario, observer, GRID)


def test_a_retimed_route_scores_exactly_what_was_planned(middle):
    scenario, observer, _built = middle
    route = [scenario.start, scenario.true_goal_position]
    found = planned.from_route(scenario, observer, 1.25, route)
    assert found is not None
    # The realisation puts every sample where the plan did, so the vendored
    # metric measures the planned value to rounding.
    assert found.legibility == pytest.approx(found.planned_value, abs=1e-9)
    assert found.cost_ratio <= 1.25
    scorer = Scorer(scenario, observer)
    assert found.samples == sample_count(1.25 * scorer.optimal, 0.05) + 1
    assert scorer.admissible(found.points, 1.25)


def test_spending_the_budget_along_the_shortest_route_beats_walking_it_once(middle):
    """The case the original suite recorded as having nothing better to find.

    The true goal is the middle of three, so every deviation loses and a
    search over shapes returns the straight line. The objective is normalised
    by the trajectory's own length, though, and a trajectory that reaches the
    goal early and spends the rest of its budget beside it scores higher.
    """
    scenario, observer, built = middle
    scorer = Scorer(scenario, observer)
    route = [scenario.start, scenario.true_goal_position]
    straight = scorer.legibility(route)
    found = planned.from_route(scenario, observer, 1.25, route)
    assert found.legibility > straight + 0.04
    assert found.retraced_share > 0.1
    bound = reachability_bound(scenario, observer, 1.25, grid=GRID, built=built).bound
    assert found.legibility <= bound


def test_a_route_longer_than_the_budget_is_refused(middle):
    scenario, observer, _built = middle
    route = [scenario.start, (6.0, 9.5), scenario.true_goal_position]
    assert planned.from_route(scenario, observer, 1.05, route) is None


@pytest.mark.parametrize("name,ceiling", [("wall_choice", 1.5), ("open_pair", 1.1), ("narrow_gap", 1.25)])
def test_the_best_witness_is_admissible_and_under_the_bound(name, ceiling):
    scenario = vendored.scenario(name)
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, GRID)
    found = planned.best(scenario, observer, ceiling, built)
    assert found is not None
    scorer = Scorer(scenario, observer)
    assert scorer.admissible(found.points, ceiling)
    assert found.legibility == pytest.approx(found.planned_value, abs=1e-9)
    bound = reachability_bound(scenario, observer, ceiling, grid=GRID, built=built).bound
    assert found.legibility <= bound
    # It is at least as good as walking the shortest path once.
    shortest = Router(scenario, False).path(scenario.start, scenario.true_goal_position)
    assert found.legibility >= scorer.legibility(shortest) - 1e-9


@pytest.mark.parametrize("seed", [0, 6])
def test_it_holds_where_the_walls_are_tilted(seed):
    scenario, _document = worlds.random_world(seed)
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, GRID)
    found = planned.best(scenario, observer, 1.25, built)
    assert found is not None
    assert Scorer(scenario, observer).admissible(found.points, 1.25)
    bound = reachability_bound(scenario, observer, 1.25, grid=GRID, built=built).bound
    assert found.legibility <= bound


def test_a_safe_witness_enters_no_keep_out_zone():
    scenario = vendored.scenario("keep_out_shortcut")
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, GRID, respect_keep_out=True)
    found = planned.best(scenario, observer, 1.25, built, respect_keep_out=True)
    assert found is not None
    assert found.keep_out_entries == 0
    bound = reachability_bound(
        scenario, observer, 1.25, grid=GRID, built=built, respect_keep_out=True
    ).bound
    assert found.legibility <= bound


def test_a_plan_needs_the_lattice_of_its_own_problem():
    scenario = vendored.scenario("keep_out_shortcut")
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, GRID)
    with pytest.raises(ValueError):
        planned.plan_route(scenario, observer, 1.25, built, respect_keep_out=True)
