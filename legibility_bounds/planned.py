"""A witness planned by dynamic programming, and realised exactly.

The bound says no trajectory within the budget beats some value. How narrow
the certified interval is then depends entirely on how good a trajectory can
be exhibited beneath it, and the anchored construction in `witness.py` leaves
a great deal on the table. This module plans one properly.

What makes a plan realisable
----------------------------

The metric sees a trajectory only at its samples: N + 1 points, one every
`L / N` of arc. So a trajectory is, as far as its score goes, a chain of
points in which each is within one step of arc of the last. The converse is
what matters here and it holds exactly. Given any chain whose consecutive
points are no further apart than a step along a free path, there is a
trajectory of length exactly N steps whose samples are those points: walk
from each point to the next along that path, and spend whatever arc is left
over by running a little way along the path and back. Nothing leaves the
path, so nothing new has to be checked for collision, and every step is
exactly one step long, so the samples fall where the chain put them.

That retracing is not a trick played on the metric. The objective is
normalised by the trajectory's own length, so a trajectory that reaches a
clear place early and then spends budget near it scores above one that
arrives late, and the optimum under a cost budget uses that. A bound that
did not allow for it would not be a bound.

The plan
--------

With j steps still to go, sample y_j contributes j * b(y_j), and

    Leg = 2 / (N (N + 1)) * sum_j j * b(y_j)

so the best chain is a longest path through layers indexed by j. It is
searched over a coarse lattice, moving at most `reach` cells every `moves`
steps, with the samples in between spread evenly along the straight move.
The lattice is turned to face the goal, because a square lattice is slowest
along its diagonals and the direct route should not be the one that pays.

The search is a heuristic and makes no claim. Belief is interpolated from
the bounding lattice, and positions are confined to lattice points. What is
claimed is only what the vendored metric then measures on the trajectory
built from the plan, which exists and is checked to be admissible.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .lattice import Lattice
from .scoring import Scorer, planning_blockers, sample_count
from .vendored import Observer, Scenario, metrics, polyline_length


@dataclass(frozen=True)
class Planned:
    scenario_id: str
    observer: str
    ceiling: float
    respect_keep_out: bool
    legibility: float
    cost_ratio: float
    keep_out_entries: int
    samples: int
    planned_value: float
    retraced_share: float
    points: tuple
    chain: tuple

    def as_record(self) -> dict:
        return {
            "scenario": self.scenario_id,
            "observer": self.observer,
            "ceiling": self.ceiling,
            "respect_keep_out": self.respect_keep_out,
            "legibility": self.legibility,
            "cost_ratio": self.cost_ratio,
            "keep_out_entries": self.keep_out_entries,
            "samples": self.samples,
            "planned_value": self.planned_value,
            "retraced_share": self.retraced_share,
        }


def _interpolator(built: Lattice):
    """Belief anywhere, bilinear between the lattice points that know it."""
    known = built.usable & np.isfinite(built.detour)
    value = np.where(known, built.belief, 0.0)
    weight = known.astype(float)
    x0, y0, grid = float(built.x[0, 0]), float(built.y[0, 0]), built.grid
    rows, cols = value.shape

    def belief(xs, ys):
        gx = (xs - x0) / grid
        gy = (ys - y0) / grid
        ix = np.clip(np.floor(gx).astype(int), 0, cols - 2)
        iy = np.clip(np.floor(gy).astype(int), 0, rows - 2)
        fx = np.clip(gx - ix, 0.0, 1.0)
        fy = np.clip(gy - iy, 0.0, 1.0)
        total = np.zeros(np.shape(xs))
        mass = np.zeros(np.shape(xs))
        for dy, wy in ((0, 1.0 - fy), (1, fy)):
            for dx, wx in ((0, 1.0 - fx), (1, fx)):
                w = wx * wy * weight[iy + dy, ix + dx]
                total += w * value[iy + dy, ix + dx]
                mass += w
        return np.where(mass > 0, total / np.where(mass > 0, mass, 1.0), 0.0)

    return belief


def _enters(edges, cross_start, direction):
    """Whether the segment from each point enters a convex polygon's interior.

    `cross_start[e]` is the cross product placing the start against edge e,
    positive on the inner side, and `direction[e]` is how fast that changes
    along the segment. The interior is where every edge reads positive, so the
    segment is inside between the last edge it crosses inwards and the first
    it crosses outwards.
    """
    low = np.zeros(np.shape(cross_start[0]))
    high = np.ones(np.shape(cross_start[0]))
    never = np.zeros(np.shape(cross_start[0]), dtype=bool)
    for e in range(edges):
        c0 = cross_start[e]
        cd = np.broadcast_to(direction[e], np.shape(c0))
        with np.errstate(divide="ignore", invalid="ignore"):
            t = -c0 / np.where(cd != 0, cd, 1.0)
        low = np.where(cd > 0, np.maximum(low, t), low)
        high = np.where(cd < 0, np.minimum(high, t), high)
        never |= (cd == 0) & (c0 <= 0)
    return ~never & (low < high - 1e-12)


def plan_route(
    scenario: Scenario,
    observer: Observer,
    ceiling: float,
    built: Lattice,
    respect_keep_out: bool = False,
    moves: int = 8,
    reach: int = 8,
    spacing: float = metrics.DEFAULT_SAMPLE_SPACING,
) -> tuple | None:
    """The route of one plan, as the points it visits, or None if none was found."""
    if built.respect_keep_out != respect_keep_out:
        raise ValueError(
            "the lattice given describes the other problem; a safe plan needs "
            "a lattice built with respect_keep_out"
        )
    scorer = Scorer(scenario, observer)
    budget = ceiling * scorer.optimal
    count = sample_count(budget, spacing)
    # A hair under the budget, so the realised length cannot round over it.
    step = budget / count * (1.0 - 1e-9)
    whole = (count - 1) // moves
    first = count - whole * moves
    if whole < 1:
        return None

    start = np.array(scenario.start, dtype=float)
    goal = np.array(scenario.true_goal_position, dtype=float)
    along = (goal - start) / np.hypot(*(goal - start))
    across = np.array([-along[1], along[0]])
    cell = moves * step / reach

    # A lattice turned to face the goal, with the start at its origin, cut to
    # the part of the world a trajectory within the budget can visit at all.
    b = scenario.bounds
    corners = np.array(
        [[b.xmin, b.ymin], [b.xmax, b.ymin], [b.xmax, b.ymax], [b.xmin, b.ymax]]
    ) - start
    reachable_half = budget / 2.0
    u = corners @ along / cell
    v = corners @ across / cell
    separation = float(np.hypot(*(goal - start)))
    minor = math.sqrt(max(reachable_half ** 2 - (separation / 2.0) ** 2, 0.0))
    u_low = max(math.floor(u.min()), math.floor((separation / 2 - reachable_half) / cell))
    u_high = min(math.ceil(u.max()), math.ceil((separation / 2 + reachable_half) / cell))
    v_low = max(math.floor(v.min()), math.floor(-minor / cell))
    v_high = min(math.ceil(v.max()), math.ceil(minor / cell))
    ii, jj = np.meshgrid(np.arange(u_low, u_high + 1), np.arange(v_low, v_high + 1))
    xs = start[0] + cell * (ii * along[0] + jj * across[0])
    ys = start[1] + cell * (ii * along[1] + jj * across[1])
    shape = xs.shape
    origin = (-v_low, -u_low)

    free = (xs >= b.xmin) & (xs <= b.xmax) & (ys >= b.ymin) & (ys <= b.ymax)
    free &= (
        np.hypot(xs - start[0], ys - start[1]) + np.hypot(xs - goal[0], ys - goal[1])
        <= budget
    )
    polygons = []
    for polygon in planning_blockers(scenario, respect_keep_out):
        crosses, vectors, inside = [], [], np.ones(shape, dtype=bool)
        for p, q in polygon.edges():
            ex, ey = q[0] - p[0], q[1] - p[1]
            c0 = ex * (ys - p[1]) - ey * (xs - p[0])
            crosses.append(c0)
            vectors.append((ex, ey, p))
            inside &= c0 > 0
        free &= ~inside
        polygons.append((crosses, vectors))
    if not free[origin]:
        return None

    belief = _interpolator(built)
    pad = reach

    def shifted(array, a, b_, fill):
        padded = np.full((shape[0] + 2 * pad, shape[1] + 2 * pad), fill, dtype=array.dtype)
        padded[pad:-pad, pad:-pad] = array
        return padded[pad + b_: pad + b_ + shape[0], pad + a: pad + a + shape[1]]

    # Every sample of every move falls on one finer lattice, `moves` to the
    # cell, so the belief is interpolated there once and each move then reads
    # its samples off it by striding rather than by interpolating again.
    margin = reach * moves
    fi, fj = np.meshgrid(
        np.arange(-margin, (shape[1] - 1) * moves + margin + 1),
        np.arange(-margin, (shape[0] - 1) * moves + margin + 1),
    )
    fine_cell = cell / moves
    fine = belief(
        xs[0, 0] + fine_cell * (fi * along[0] + fj * across[0]),
        ys[0, 0] + fine_cell * (fi * along[1] + fj * across[1]),
    )
    del fi, fj

    def sampled(a, b_, m):
        top_row = margin + m * b_
        top_col = margin + m * a
        return fine[
            top_row: top_row + (shape[0] - 1) * moves + 1: moves,
            top_col: top_col + (shape[1] - 1) * moves + 1: moves,
        ]

    offsets = [
        (a, b_)
        for a in range(-reach, reach + 1)
        for b_ in range(-reach, reach + 1)
        if a * a + b_ * b_ <= reach * reach
    ]
    plain = np.empty((len(offsets),) + shape, dtype=np.float32)
    ranked = np.empty((len(offsets),) + shape, dtype=np.float32)
    for n, (a, b_) in enumerate(offsets):
        dx = cell * (a * along[0] + b_ * across[0])
        dy = cell * (a * along[1] + b_ * across[1])
        allowed = free & shifted(free, a, b_, False)
        if a or b_:
            for crosses, vectors in polygons:
                direction = [ex * dy - ey * dx for ex, ey, _p in vectors]
                allowed &= ~_enters(len(crosses), crosses, direction)
        s0 = np.zeros(shape)
        s1 = np.zeros(shape)
        for m in range(moves):
            value = sampled(a, b_, m)
            s0 += value
            s1 += m * value
        plain[n] = np.where(allowed, s0, -np.inf)
        ranked[n] = s1

    # The last move, onto the goal, from every lattice point close enough.
    gx, gy = goal
    near = free & (np.hypot(xs - gx, ys - gy) <= moves * step)
    for crosses, vectors in polygons:
        direction = [
            (ex * (gy - p[1]) - ey * (gx - p[0])) - c0
            for c0, (ex, ey, p) in zip(crosses, vectors)
        ]
        near &= ~_enters(len(crosses), crosses, direction)
    value = np.zeros(shape)
    for m in range(moves):
        value += (moves - m) * belief(
            xs + (gx - xs) * m / moves, ys + (gy - ys) * m / moves
        )
    layer = np.where(near, value, -np.inf)

    choices = []
    for k in range(2, whole + 1):
        best = np.full(shape, -np.inf)
        chosen = np.zeros(shape, dtype=np.int16)
        padded = np.full((shape[0] + 2 * pad, shape[1] + 2 * pad), -np.inf)
        padded[pad:-pad, pad:-pad] = layer
        for n, (a, b_) in enumerate(offsets):
            candidate = (k * moves) * plain[n] - ranked[n] + padded[
                pad + b_: pad + b_ + shape[0], pad + a: pad + a + shape[1]
            ]
            better = candidate > best
            best = np.where(better, candidate, best)
            chosen = np.where(better, n, chosen)
        layer = best
        choices.append(chosen)

    # The first move, from the start, which takes whatever steps are left over.
    limit = (first * reach / moves) ** 2
    top = (-np.inf, None)
    for n, (a, b_) in enumerate(offsets):
        if a * a + b_ * b_ > limit + 1e-9 or not np.isfinite(plain[n][origin]):
            continue
        target = (origin[0] + b_, origin[1] + a)
        if not (0 <= target[0] < shape[0] and 0 <= target[1] < shape[1]):
            continue
        if not np.isfinite(layer[target]):
            continue
        dx = cell * (a * along[0] + b_ * across[0])
        dy = cell * (a * along[1] + b_ * across[1])
        m = np.arange(first)
        gained = float(
            ((count - m) * belief(start[0] + dx * m / first, start[1] + dy * m / first)).sum()
        )
        if gained + layer[target] > top[0]:
            top = (gained + float(layer[target]), target)
    if top[1] is None:
        return None

    # Read the plan back out: the lattice points visited, in order.
    stops = [tuple(start), (float(xs[top[1]]), float(ys[top[1]]))]
    durations = [first]
    here = top[1]
    for chosen in reversed(choices):
        a, b_ = offsets[int(chosen[here])]
        here = (here[0] + b_, here[1] + a)
        stops.append((float(xs[here]), float(ys[here])))
        durations.append(moves)
    stops.append((float(gx), float(gy)))
    durations.append(moves)

    return tuple(stops)


def retime(scorer: Scorer, route, budget: float, spacing: float, fine: int = 4):
    """The best way to spend the budget along a fixed route.

    The route is a polyline no longer than the budget. Where the robot is
    along it is one number, so choosing where each sample falls is a longest
    path problem in one dimension: with j steps to go the sample contributes
    j times the belief there, and consecutive samples are at most one step of
    arc apart. Positions are taken on a grid of `fine` to the step, on which
    the route's own end lies exactly, and the belief at every grid position is
    exact. Returns the value planned and the arc position of every sample.
    """
    arcs = [0.0]
    for a, b in zip(route, route[1:]):
        arcs.append(arcs[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = arcs[-1]
    count = sample_count(budget, spacing)
    step = budget / count * (1.0 - 1e-9)
    if total > count * step or total <= 0:
        return None
    cells = max(1, math.ceil(total / (step / fine)))
    pitch = total / cells
    window = int(math.floor(step / pitch + 1e-12))
    position = np.arange(cells + 1) * pitch
    xs = np.interp(position, arcs, [p[0] for p in route])
    ys = np.interp(position, arcs, [p[1] for p in route])
    belief = scorer.belief(xs, ys)

    layer = np.full(cells + 1, -np.inf)
    layer[cells] = 0.0
    moves = np.empty((count, cells + 1), dtype=np.int16)
    padded = np.full(cells + 1 + 2 * window, -np.inf)
    for j in range(1, count + 1):
        padded[window: window + cells + 1] = layer
        best = np.full(cells + 1, -np.inf)
        chosen = np.zeros(cells + 1, dtype=np.int16)
        for shift in range(-window, window + 1):
            candidate = padded[window + shift: window + shift + cells + 1]
            better = candidate > best
            best = np.where(better, candidate, best)
            chosen = np.where(better, shift, chosen)
        layer = j * belief + best
        moves[j - 1] = chosen
    if not np.isfinite(layer[0]):
        return None
    here = 0
    samples = [0.0]
    for j in range(count, 0, -1):
        here += int(moves[j - 1][here])
        samples.append(float(position[here]))
    samples[-1] = total
    return 2.0 * float(layer[0]) / (count * (count + 1)), samples, step


def from_route(
    scenario: Scenario,
    observer: Observer,
    ceiling: float,
    route,
    respect_keep_out: bool = False,
    spacing: float = metrics.DEFAULT_SAMPLE_SPACING,
    scorer: Scorer | None = None,
    measure: bool = True,
):
    """The best admissible trajectory that stays on this route, with its score.

    With `measure` false the trajectory is returned with the planned value in
    place of a measurement, for choosing between routes. Nothing is reported
    from that; the caller measures the one it keeps.
    """
    scorer = scorer or Scorer(scenario, observer)
    route = [(float(x), float(y)) for x, y in route]
    route = [p for n, p in enumerate(route) if n == 0 or p != route[n - 1]]
    if len(route) < 2 or not scorer.admissible(route, ceiling, respect_keep_out):
        return None
    timed = retime(scorer, route, ceiling * scorer.optimal, spacing)
    if timed is None:
        return None
    value, samples, step = timed
    points, chain, retraced = _lay(route, samples, step)
    if not measure:
        return value, points
    if not scorer.admissible(points, ceiling, respect_keep_out):
        return None
    scored = metrics.evaluate(scenario, observer, points, spacing=spacing)
    if not scored.feasible:
        return None
    return Planned(
        scenario_id=scenario.id,
        observer=observer.name,
        ceiling=ceiling,
        respect_keep_out=respect_keep_out,
        legibility=scored.legibility,
        cost_ratio=scored.cost_ratio,
        keep_out_entries=scored.safety.keep_out_entries,
        samples=scored.samples,
        planned_value=value,
        retraced_share=retraced,
        points=points,
        chain=chain,
    )


def _lay(route, samples, step):
    """A trajectory along the route with one step of arc between samples.

    `samples` are arc positions along the route, one per sample. The motion is
    planned in that one dimension and laid onto the route afterwards: each step
    moves to the next sample and spends what arc is left by overshooting along
    the route and coming back, or by backing up first where there is no route
    left ahead. Nothing leaves the route, so nothing new can collide.
    """
    arcs = [0.0]
    for a, b in zip(route, route[1:]):
        arcs.append(arcs[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = arcs[-1]

    turns = [samples[0]]
    spare_total = 0.0
    for here, there in zip(samples, samples[1:]):
        spare = step - abs(there - here)
        if spare > 1e-12:
            spare_total += spare
            ahead, behind = max(here, there), min(here, there)
            if ahead + spare / 2.0 <= total:
                turns.append(ahead + spare / 2.0)
            else:
                turns.append(behind - spare / 2.0)
        turns.append(there)

    def at(arc):
        arc = min(max(arc, 0.0), total)
        for n in range(len(route) - 1):
            if arc <= arcs[n + 1]:
                t = (arc - arcs[n]) / (arcs[n + 1] - arcs[n])
                a, b = route[n], route[n + 1]
                return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        return route[-1]

    points = [route[0]]
    for here, there in zip(turns, turns[1:]):
        low, high = min(here, there), max(here, there)
        between = [n for n in range(len(route)) if low < arcs[n] < high]
        if there < here:
            between.reverse()
        for n in between:
            if route[n] != points[-1]:
                points.append(route[n])
        point = at(there)
        if point != points[-1]:
            points.append(point)
    # Both ends land exactly on the route's own, whatever the arithmetic did.
    points[0] = route[0]
    points[-1] = route[-1]
    chain = tuple(at(arc) for arc in samples)
    length = polyline_length(points)
    return tuple(points), chain, (spare_total / length if length > 0 else 0.0)


def best(
    scenario: Scenario,
    observer: Observer,
    ceiling: float,
    built: Lattice,
    respect_keep_out: bool = False,
    spacing: float = metrics.DEFAULT_SAMPLE_SPACING,
    extra_routes=(),
    anchor_counts=(1, 2, 3, 5),
    polish_evaluations: int = 0,
) -> Planned | None:
    """The best witness over every route this project knows how to propose.

    Routes come from three places: the shortest path, the anchored
    construction at several pullbacks, and the planned route. Any others the
    caller has, a search result for instance, can be passed in. Each is
    retimed, the best planned value is kept, and only that one is measured.
    """
    from . import witness as anchored
    from .scoring import Router, ScoringError

    scorer = Scorer(scenario, observer)
    router = Router(scenario, respect_keep_out)
    routes = [tuple(r) for r in extra_routes]
    try:
        routes.append(router.path(scenario.start, scenario.true_goal_position))
    except ScoringError:
        pass
    for count in anchor_counts:
        for _pullback, route in anchored.routes(
            scenario, observer, ceiling, built, anchors=count,
            respect_keep_out=respect_keep_out, router=router, scorer=scorer,
            levels=12,
        )[:4]:
            routes.append(route)
    planned_route = plan_route(
        scenario, observer, ceiling, built, respect_keep_out=respect_keep_out,
        spacing=spacing,
    )
    if planned_route is not None:
        routes.append(planned_route)

    top = None
    for route in routes:
        found = from_route(
            scenario, observer, ceiling, route, respect_keep_out, spacing,
            scorer=scorer, measure=False,
        )
        if found is not None and (top is None or found[0] > top[0]):
            top = (found[0], route)
    if top is None:
        return None
    route = top[1]
    if polish_evaluations:
        route = polish(
            scenario, observer, ceiling, route, respect_keep_out, spacing,
            evaluations=polish_evaluations, scorer=scorer,
        )
    found = from_route(
        scenario, observer, ceiling, route, respect_keep_out, spacing, scorer=scorer
    )
    if found is None and route is not top[1]:
        found = from_route(
            scenario, observer, ceiling, top[1], respect_keep_out, spacing, scorer=scorer
        )
    return found


def polish(
    scenario: Scenario,
    observer: Observer,
    ceiling: float,
    route,
    respect_keep_out: bool = False,
    spacing: float = metrics.DEFAULT_SAMPLE_SPACING,
    controls: int = 9,
    evaluations: int = 400,
    scorer: Scorer | None = None,
):
    """Improve a route by moving its corners, judged by its best retiming.

    A compass search over a handful of control points. Each candidate route is
    refused unless it is admissible and is valued at the best way of spending
    the budget along it, so the search is over shapes and the timing is always
    solved rather than searched. Like every search it claims nothing about
    what it did not find; the route it returns is measured like any other.
    """
    scorer = scorer or Scorer(scenario, observer)
    route = [(float(x), float(y)) for x, y in route]

    def value(candidate):
        found = from_route(
            scenario, observer, ceiling, candidate, respect_keep_out, spacing,
            scorer=scorer, measure=False,
        )
        return None if found is None else found[0]

    current = value(route)
    if current is None:
        return route
    # Keep the route's own corners where it has few, and otherwise spread the
    # control points evenly along it.
    if len(route) - 2 < controls:
        arcs = [0.0]
        for a, b in zip(route, route[1:]):
            arcs.append(arcs[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        marks = sorted(set(arcs) | {arcs[-1] * k / (controls + 1) for k in range(controls + 2)})
        resampled = [
            (float(np.interp(m, arcs, [p[0] for p in route])),
             float(np.interp(m, arcs, [p[1] for p in route])))
            for m in marks
        ]
        again = value(resampled)
        if again is not None and again >= current - 1e-9:
            route, current = resampled, again
    spent = 0
    size = 0.08 * math.hypot(
        scenario.bounds.xmax - scenario.bounds.xmin,
        scenario.bounds.ymax - scenario.bounds.ymin,
    )
    while size > 2e-3 and spent < evaluations:
        improved = False
        for n in range(1, len(route) - 1):
            for dx, dy in ((size, 0), (-size, 0), (0, size), (0, -size)):
                if spent >= evaluations:
                    break
                candidate = list(route)
                candidate[n] = (route[n][0] + dx, route[n][1] + dy)
                spent += 1
                found = value(candidate)
                if found is not None and found > current + 1e-7:
                    route, current, improved = candidate, found, True
        if not improved:
            size /= 2.0
    return route
