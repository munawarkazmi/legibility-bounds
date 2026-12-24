"""An upper bound on achievable legibility, from reachability alone.

The argument
------------

Legibility is a weighted average of the observer's belief along the path,

    Leg = sum_i b(x_i) w_i / sum_i w_i,    w_i = 1 - i/N,

where `b` is a static field over the plane and `x_0 ... x_N` are the samples
the metric takes, equally spaced in arc length. Both facts that make this so
are asserted in `tests/test_vendored.py`: the belief depends only on position,
and the duration cancels out of the weighting.

The metric fixes the number of samples from the length: a trajectory of length
`L` is cut into `N = ceil(L / spacing)` equal steps, so each step is an arc of
at most `spacing`. Sample `i` therefore has at most `i` steps of arc behind it
and at most `N - i` ahead, and arc length is at least optimal cost-to-go:

    C*(S -> x_i) <= i * spacing      and      C*(x_i -> G) <= (N - i) * spacing

Write `M(i, j)` for the largest belief anywhere a trajectory can be with `i`
steps behind it and `j` ahead. Then for a trajectory of `N` steps

    Leg <= sum_i M(i, N - i) w_i / sum_i w_i

and the bound is the largest of these over every `N` the budget admits.

Why every N
-----------

An earlier version evaluated only the longest admissible length, on the
grounds that the reachable set grows with length. It does, for a fixed
fraction of the way along. But a shorter trajectory is sampled at a different
set of fractions and under different weights, so the longest length does not
cover it. The correction costs nothing: `M` is one table, and each `N` reads
one anti-diagonal of it.

What it throws away
-------------------

Everything connecting one sample to the next. The relaxation lets the point
jump anywhere the next entry of the table allows, so it bounds a trajectory
that need not be a trajectory.

Worlds with obstacles are handled in `lattice.py`, which is where the cell
cover and the argument for each kind of cell live. The one number to read
alongside a bound in such a world is `weight_from_band`: the share of the
result decided by cells that are not clear of every obstacle.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np

from . import lattice as lattice_module
from .lattice import Lattice, lipschitz_constant
from .vendored import Observer, Scenario, geodesic_cost, metrics

__all__ = [
    "BoundError",
    "ReachabilityBound",
    "belief_field",
    "lipschitz_constant",
    "reachability_bound",
]


class BoundError(ValueError):
    """Raised when a bound is asked for something it cannot mean."""


@dataclass(frozen=True)
class ReachabilityBound:
    scenario_id: str
    observer: str
    respect_keep_out: bool
    ceiling: float
    optimal_cost: float
    path_length: float
    samples: int
    binding_samples: int
    grid: float
    cell_detour: float
    band_detour: float
    detour_certified: bool
    bound: float
    weight_from_band: float
    band_cells: int
    uncertified_cells: int
    unusable_cells: int

    def as_record(self) -> dict:
        return asdict(self)


def belief_field(scenario: Scenario, observer: Observer, px, py):
    """Belief in the true goal at each of the given points.

    Kept as the obstacle-free vectorised form, and held to the vendored
    `Observer.posterior` by `tests/test_reachability.py` rather than by
    argument, in the way the sibling repository holds its fast paths to its
    slow ones. A world with obstacles goes through `lattice.build` instead,
    which uses the exact cost-to-go index.
    """
    if scenario.obstacles:
        raise BoundError(
            f"scenario {scenario.id!r} has obstacles, so the geodesic is not "
            f"the straight line and this field would be wrong. Build a "
            f"lattice instead."
        )
    px = np.asarray(px, dtype=float)
    py = np.asarray(py, dtype=float)
    baseline = observer.baseline(scenario)
    prior = observer.prior_for(scenario)

    exponents = {
        goal.id: observer.beta
        * (baseline[goal.id] - np.hypot(px - goal.position[0], py - goal.position[1]))
        for goal in scenario.goals
    }
    shift = np.maximum.reduce(list(exponents.values()))
    weights = {
        goal_id: prior[goal_id] * np.exp(value - shift)
        for goal_id, value in exponents.items()
    }
    return weights[scenario.true_goal] / sum(weights.values())


def reachability_bound(
    scenario: Scenario,
    observer: Observer,
    ceiling: float,
    grid: float = 0.01,
    spacing: float = metrics.DEFAULT_SAMPLE_SPACING,
    built: Lattice | None = None,
    respect_keep_out: bool = False,
) -> ReachabilityBound:
    """Upper bound on the legibility of any trajectory within the ceiling.

    Pass `built` to reuse a lattice across several ceilings, which is worth
    doing because building one is most of the cost in a world with obstacles
    and it does not depend on the ceiling at all.
    """
    if ceiling < 1.0:
        raise BoundError(
            f"the ceiling is a ratio against the optimal path and cannot be "
            f"below one, found {ceiling!r}"
        )
    if grid <= 0:
        raise BoundError(f"grid spacing must be positive, found {grid!r}")

    if built is None:
        built = lattice_module.build(
            scenario, observer, grid, respect_keep_out=respect_keep_out
        )
    elif built.grid != grid:
        raise BoundError(
            f"the lattice given was built at grid {built.grid!r} but a bound "
            f"at grid {grid!r} was asked for"
        )
    if built.scenario_id != scenario.id or built.observer != observer.name:
        raise BoundError(
            f"the lattice given is for {built.scenario_id!r} under "
            f"{built.observer!r}, not {scenario.id!r} under {observer.name!r}"
        )
    if built.respect_keep_out != respect_keep_out:
        raise BoundError(
            f"the lattice given describes the "
            f"{'safety-constrained' if built.respect_keep_out else 'unconstrained'}"
            f" problem, but the "
            f"{'safety-constrained' if respect_keep_out else 'unconstrained'}"
            f" bound was asked for. They are different problems with different "
            f"answers and their lattices are not interchangeable."
        )

    optimal = geodesic_cost(
        scenario.start, scenario.true_goal_position, scenario.obstacles
    )
    length = ceiling * optimal
    # The same rounding the metric applies, so the longest sample count
    # considered here is the longest the metric can produce within the budget.
    top = max(1, int(-(-length // spacing)))

    live = built.usable
    values = built.belief_bound()[live]
    clear = ~built.near_obstacle[live]
    spent, left = built.arc_bounds()
    spent, left = spent[live], left[live]
    prior = observer.prior_for(scenario)[scenario.true_goal]

    def tables(step):
        every = _step_table(values, spent, left, step, top)
        plain = _step_table(values[clear], spent[clear], left[clear], step, top)
        return every, plain

    # Every sample count below the top one has steps of at most `spacing`.
    # The top one is cut short by the budget, so its steps are shorter and it
    # gets a table of its own.
    full = tables(spacing)
    last = tables(length / top)

    best = None
    for count in range(1, top + 1):
        every, plain = last if count == top else full
        i = np.arange(count + 1)
        row = every[i, count - i].copy()
        if count > 1 and not np.isfinite(row[1:count]).all():
            # Some sample has nowhere to be. The cover holds every free point,
            # so no trajectory with this many samples exists.
            continue
        banded = row > plain[i, count - i]
        # The first sample is the start itself, where the belief is the prior
        # exactly, and the last carries no weight.
        row[0] = prior
        row[count] = 0.0
        banded[0] = banded[count] = False
        weight = 1.0 - i / count
        value = float((row * weight).sum() / weight.sum())
        if best is None or value > best[0]:
            best = (value, count, float((weight * banded).sum() / weight.sum()))
    if best is None:
        raise BoundError(
            f"no trajectory from the start to the goal of {scenario.id!r} fits "
            f"within ceiling {ceiling!r} of this problem, so there is nothing "
            f"to bound"
        )
    bound, binding, from_band = best
    certified = np.isfinite(built.detour) & np.isfinite(built.motion_detour) & live

    return ReachabilityBound(
        scenario_id=scenario.id,
        observer=observer.name,
        respect_keep_out=respect_keep_out,
        ceiling=ceiling,
        optimal_cost=optimal,
        path_length=length,
        samples=top + 1,
        binding_samples=binding + 1,
        grid=grid,
        cell_detour=built.cell_radius,
        band_detour=(
            float(np.maximum(built.detour, built.motion_detour)[certified].max())
            if certified.any() else math.inf
        ),
        detour_certified=built.detour_certified,
        bound=bound,
        weight_from_band=from_band,
        band_cells=int(built.near_obstacle.sum()),
        uncertified_cells=built.uncertified_cells,
        unusable_cells=int((~built.usable).sum()),
    )


def _steps(arc, step):
    """The fewest whole steps that cover each arc, rounded so a margin is let in."""
    return np.maximum(np.ceil(arc / step - 1e-9), 0).astype(np.int64)


def _step_table(values, spent, left, step, top):
    """M[i, j]: the largest value a trajectory can meet i steps in with j to go.

    A cell can be occupied with `i` steps behind only if the least arc needed
    to reach it fits in `i` steps, and likewise ahead. So each cell has a
    smallest `i` and a smallest `j`, the table takes the largest value at each
    such pair, and a running maximum along both axes turns "exactly" into
    "at most". The rounding is outwards, so a cell on the margin is let in.
    """
    table = np.full((top + 1, top + 1), -np.inf)
    if values.size == 0:
        return table
    first, second = _steps(spent, step), _steps(left, step)
    keep = (first <= top) & (second <= top)
    if not keep.any():
        return table
    flat = first[keep] * (top + 1) + second[keep]
    kept = values[keep]
    order = np.argsort(flat, kind="stable")
    flat, kept = flat[order], kept[order]
    starts = np.flatnonzero(np.r_[True, flat[1:] != flat[:-1]])
    table.ravel()[flat[starts]] = np.maximum.reduceat(kept, starts)
    np.maximum.accumulate(table, axis=0, out=table)
    np.maximum.accumulate(table, axis=1, out=table)
    return table
