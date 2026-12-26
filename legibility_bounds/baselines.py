"""Two optimisers that look for a legible trajectory, to compare against.

The interval this project computes is only interesting beside a search that a
reader would call a fair attempt. A three-waypoint local search is not that.
This module holds two that are:

`climb`
    Gradient ascent on legibility over many waypoints, started from the
    shortest path, with the step preconditioned by a smoothness metric and
    kept inside the cost budget by projecting the gradient onto the budget's
    tangent. This is the method legibility was introduced with (Dragan and
    Srinivasa, Generating Legible Motion, RSS 2013), written for a budget on
    path length and for obstacles the trajectory may not enter.

`evolve`
    CMA-ES over the waypoints, from a given starting route. It needs no
    gradient and is not confined to the basin of its start, and it is run
    from several routes that pass different sides of the obstacles.

Both value candidates the same way. The objective depends on position alone,
so the observer's belief is tabulated once on a fine grid and a candidate is
valued by reading the table along it. That is some thousands of times faster
than the exact scorer and off by about a thousandth, which is enough to
search with and not enough to report. Nothing here is reported: the caller
values what comes back with the exact scorer and measures it with the vendored
metric.

A candidate that breaks the budget or enters an obstacle is not thrown away.
It is pulled back along the straight line towards the route the search
started from until it is admissible, and valued there. The start is
admissible, so every candidate has a value.
"""

from __future__ import annotations

import math

import numpy as np

from . import lattice as lattice_module
from .scoring import GROWTH, Router, Scorer, grown
from .vendored import metrics

# How many times longer than the straight line a stretch of a trajectory may
# be, between two of its points that see each other, before it is said to
# double back. A right-angle turn in the open is exactly this.
DETOUR = math.sqrt(2.0)


class Field:
    """The observer's belief in the true goal, tabulated on a grid."""

    def __init__(self, scorer: Scorer, grid: float = 0.025):
        scenario = scorer.scenario
        b = scenario.bounds
        self.origin = (b.xmin, b.ymin)
        self.grid = grid
        xs = b.xmin + grid * np.arange(int(round((b.xmax - b.xmin) / grid)) + 1)
        ys = b.ymin + grid * np.arange(int(round((b.ymax - b.ymin) / grid)) + 1)
        mesh_x, mesh_y = np.meshgrid(xs, ys)
        if scorer.index is None:
            costs = [np.hypot(mesh_x - g[0], mesh_y - g[1]) for g in scorer.goals]
        else:
            found = lattice_module._geodesic_costs(
                mesh_x, mesh_y, scenario.obstacles, scorer.index, scorer.goals,
                scorer.goals, None,
            )
            costs = [found[g] for g in scorer.goals]
        exponents = np.stack(
            [scorer.offset[k] - scorer.observer.beta * c for k, c in enumerate(costs)]
        )
        free = np.isfinite(exponents).all(axis=0)
        exponents = np.where(free, exponents, 0.0)
        exponents -= exponents.max(axis=0)
        weights = np.exp(exponents)
        belief = weights[scorer.true_index] / weights.sum(axis=0)
        belief[~free] = np.nan
        self.values = _spread(belief)

    def at(self, xs, ys):
        """The tabulated belief at each point, by bilinear interpolation."""
        rows, cols = self.values.shape
        fx = np.clip((xs - self.origin[0]) / self.grid, 0.0, cols - 1.000001)
        fy = np.clip((ys - self.origin[1]) / self.grid, 0.0, rows - 1.000001)
        ix = fx.astype(np.intp)
        iy = fy.astype(np.intp)
        tx = fx - ix
        ty = fy - iy
        v = self.values
        low = v[iy, ix] * (1.0 - tx) + v[iy, ix + 1] * tx
        high = v[iy + 1, ix] * (1.0 - tx) + v[iy + 1, ix + 1] * tx
        return low * (1.0 - ty) + high * ty


def _spread(values):
    """Fill the grid points inside obstacles from their free neighbours.

    Interpolation next to a wall reads the four corners of a grid square, and
    some of them are inside the wall. Each is given the mean of its neighbours
    that have a value, ring by ring, so that reading is smooth up to the wall.
    """
    values = values.copy()
    missing = np.isnan(values)
    while missing.any():
        padded = np.pad(values, 1, constant_values=np.nan)
        around = np.stack([
            padded[:-2, 1:-1], padded[2:, 1:-1], padded[1:-1, :-2], padded[1:-1, 2:],
        ])
        known = ~np.isnan(around)
        count = known.sum(axis=0)
        total = np.where(known, around, 0.0).sum(axis=0)
        fill = missing & (count > 0)
        if not fill.any():
            values[missing] = 0.0
            break
        values[fill] = total[fill] / count[fill]
        missing = np.isnan(values)
    return values


class Blockers:
    """Convex polygons, and a test for segments that pass through one."""

    def __init__(self, polygons):
        self.parts = []
        for polygon in polygons:
            v = np.array(polygon.vertices, dtype=float)
            ahead = np.roll(v, -1, axis=0)
            if float((v[:, 0] * ahead[:, 1] - ahead[:, 0] * v[:, 1]).sum()) < 0.0:
                v = v[::-1].copy()
                ahead = np.roll(v, -1, axis=0)
            edge = ahead - v
            normal = np.stack([edge[:, 1], -edge[:, 0]], axis=1)
            self.parts.append((v, normal, v.min(axis=0), v.max(axis=0)))

    def enters(self, a, b):
        """Whether each segment from a to b passes through the inside of a polygon.

        A point is inside a convex polygon when it is behind every edge. Along
        the segment that is one interval of the parameter for each edge, and
        the segment enters the polygon when the intervals have a stretch in
        common.
        """
        a = np.asarray(a, dtype=float)
        b = np.asarray(b, dtype=float)
        d = b - a
        hit = np.zeros(a.shape[:-1], dtype=bool)
        low = np.minimum(a, b)
        high = np.maximum(a, b)
        for v, normal, corner_low, corner_high in self.parts:
            near = ((high >= corner_low) & (low <= corner_high)).all(axis=-1)
            if not near.any():
                continue
            pa, pd = a[near], d[near]
            num = ((v[None, :, :] - pa[:, None, :]) * normal[None, :, :]).sum(axis=-1)
            den = (pd[:, None, :] * normal[None, :, :]).sum(axis=-1)
            with np.errstate(divide="ignore", invalid="ignore"):
                t = num / den
            enter = np.where(den < 0.0, t, -np.inf).max(axis=-1)
            leave = np.where(den > 0.0, t, np.inf).min(axis=-1)
            # A segment that runs along an edge's own line is beside the
            # polygon, not in it.
            outside = ((den == 0.0) & (num <= 0.0)).any(axis=-1)
            inside = ~outside & (np.maximum(enter, 0.0) < np.minimum(leave, 1.0))
            hit[near] |= inside
        return hit


class Arena:
    """One world, observer and budget, ready to value many polylines at once.

    A batch of candidates is an array of shape (candidates, points, 2) whose
    first and last points are the start and the true goal.
    """

    def __init__(self, scenario, observer, ceiling, scorer=None, field=None,
                 spacing: float = metrics.DEFAULT_SAMPLE_SPACING):
        self.scenario = scenario
        self.observer = observer
        self.ceiling = ceiling
        self.scorer = scorer or Scorer(scenario, observer)
        self.field = field or Field(self.scorer)
        self.spacing = spacing
        self.budget = ceiling * self.scorer.optimal
        # The same margin the router keeps, so a route it returns is admissible
        # here, and anything admissible here clears the real obstacles.
        self.blockers = Blockers(grown(scenario.obstacles))
        b = scenario.bounds
        self.low = np.array([b.xmin, b.ymin])
        self.high = np.array([b.xmax, b.ymax])
        self.span = max(b.xmax - b.xmin, b.ymax - b.ymin)
        self.start = np.array(scenario.start, dtype=float)
        self.goal = np.array(scenario.true_goal_position, dtype=float)
        self.shortest = Router(scenario, False).path(
            scenario.start, scenario.true_goal_position
        )
        # The lateral room the budget buys, as the vendored search reckons it.
        self.reach = min(
            max(self.scorer.optimal * math.sqrt(max(ceiling - 1.0, 0.0) / 2.0),
                0.001 * self.span),
            0.12 * self.span,
        )
        self.evaluations = 0

    def whole(self, inner):
        """Polylines from their interior waypoints: the two ends put back."""
        inner = np.asarray(inner, dtype=float)
        count = inner.shape[0]
        ends = np.broadcast_to(self.start, (count, 1, 2)), np.broadcast_to(self.goal, (count, 1, 2))
        return np.concatenate([ends[0], inner, ends[1]], axis=1)

    @staticmethod
    def lengths(polylines):
        step = np.diff(polylines, axis=1)
        return np.hypot(step[..., 0], step[..., 1]).sum(axis=1)

    def samples(self, polylines):
        """Sample points at equal arc length, as the metric takes them.

        Returns x, y, the number of steps of each polyline, and a mask of the
        samples that exist, since the polylines have different lengths.
        """
        step = np.diff(polylines, axis=1)
        leg = np.hypot(step[..., 0], step[..., 1])
        arcs = np.concatenate([np.zeros((len(polylines), 1)), np.cumsum(leg, axis=1)], axis=1)
        total = arcs[:, -1]
        count = np.maximum(1, np.ceil(total / self.spacing - 1e-12)).astype(np.intp)
        order = np.arange(count.max() + 1)[None, :]
        exists = order <= count[:, None]
        where = np.minimum(order, count[:, None]) * (total / count)[:, None]
        # Which leg each sample is on: how many interior corners lie behind it.
        index = (where[:, :, None] >= arcs[:, None, 1:-1]).sum(axis=-1)
        rows = np.arange(len(polylines))[:, None]
        behind = arcs[rows, index]
        length = np.maximum(leg[rows, index], 1e-300)
        t = np.clip((where - behind) / length, 0.0, 1.0)
        xs = polylines[rows, index, 0] + t * step[rows, index, 0]
        ys = polylines[rows, index, 1] + t * step[rows, index, 1]
        return xs, ys, count, exists

    def value(self, polylines):
        """Legibility of each polyline, read from the tabulated belief."""
        xs, ys, count, exists = self.samples(polylines)
        belief = self.field.at(xs, ys)
        order = np.arange(xs.shape[1])[None, :]
        weight = np.where(exists, 1.0 - order / count[:, None], 0.0)
        self.evaluations += len(polylines)
        return (weight * belief).sum(axis=1) / weight.sum(axis=1)

    def folding(self, polylines, every: int = 1):
        """How much of each polyline doubles back.

        A trajectory doubles back where two of its points that are in plain
        sight of each other are joined by a stretch of it more than `DETOUR`
        times as long as the straight line between them. The straight line is
        a way the robot could have gone, so that stretch is a detour and not a
        way round anything. With the square root of two a right-angle turn in
        the open is the limit: a sharper one counts, and so does a loop, and
        so does coming back to a place already left. A turn round the corner
        of an obstacle counts for nothing, since the two sides of the corner
        do not see each other, and neither does any part of a shortest path.

        The test is made on the samples the metric takes, or on one in
        `every` of them where a search only needs to be steered. The result
        is the number of such pairs divided by the number of samples, zero
        for a trajectory that never doubles back.
        """
        xs, ys, count, exists = self.samples(polylines)
        step = every * self.lengths(polylines) / count
        xs, ys, exists = xs[:, ::every], ys[:, ::every], exists[:, ::every]
        order = np.arange(xs.shape[1])
        gap = order[None, :] - order[:, None]
        chord = np.hypot(xs[:, :, None] - xs[:, None, :], ys[:, :, None] - ys[:, None, :])
        along = gap[None] * step[:, None, None]
        pair = exists[:, :, None] & exists[:, None, :] & (gap[None] > 0)
        long = pair & (along > DETOUR * chord * (1.0 + 1e-9) + 1e-12)
        result = np.zeros(len(polylines))
        n, i, j = np.nonzero(long)
        if len(n):
            a = np.stack([xs[n, i], ys[n, i]], axis=1)
            b = np.stack([xs[n, j], ys[n, j]], axis=1)
            seen = ~self.blockers.enters(a, b)
            np.add.at(result, n[seen], 1.0)
            result /= exists.sum(axis=1)
        return result

    def doubles_back(self, polylines):
        return self.folding(polylines) > 0.0

    def admissible(self, polylines):
        """Inside the world, within the budget, through no obstacle."""
        inside = ((polylines >= self.low) & (polylines <= self.high)).all(axis=(1, 2))
        ok = inside & (self.lengths(polylines) <= self.budget * (1.0 - 1e-12))
        if ok.any():
            a = polylines[ok, :-1].reshape(-1, 2)
            b = polylines[ok, 1:].reshape(-1, 2)
            blocked = self.blockers.enters(a, b).reshape(int(ok.sum()), -1).any(axis=1)
            ok[np.nonzero(ok)[0][blocked]] = False
        return ok

    def settle(self, anchor, inner, halvings: int = 7, hold: bool = False):
        """Each candidate pulled back towards the anchor until it is admissible.

        `anchor` holds the interior waypoints of an admissible route and
        `inner` those of the candidates. A candidate that is admissible is
        left alone. Any other is replaced by the furthest point found, by
        bisection, on the straight line from the anchor to it that is.

        With `hold`, a waypoint whose own move from the anchor is inadmissible
        with the others left where they were is first put back. Round a tight
        corner most joint moves are inadmissible because of one or two
        waypoints, and pulling the whole candidate back for their sake throws
        away what the others had to say.
        """
        offset = inner - anchor[None]
        share = np.ones(len(inner))
        fine = self.admissible(self.whole(inner))
        if hold and not fine.all():
            k = anchor.shape[0]
            each = np.arange(k)
            for row in np.nonzero(~fine)[0]:
                alone = np.repeat(anchor[None], k, axis=0)
                alone[each, each] += offset[row]
                offset[row] *= self.admissible(self.whole(alone))[:, None]
            fine = self.admissible(self.whole(anchor[None] + offset))
        if not fine.all():
            low = np.zeros(len(inner))
            high = np.ones(len(inner))
            todo = ~fine
            for _ in range(halvings):
                mid = 0.5 * (low + high)
                trial = anchor[None] + mid[todo, None, None] * offset[todo]
                good = self.admissible(self.whole(trial))
                rows = np.nonzero(todo)[0]
                low[rows[good]] = mid[rows[good]]
                high[rows[~good]] = mid[rows[~good]]
            share[todo] = low[todo]
        return self.whole(anchor[None] + share[:, None, None] * offset)


def spread(route, waypoints: int):
    """The interior waypoints of a route, with enough of them to search over.

    The route's own corners are kept, so the polyline through the result is
    the route itself, and its longest leg is halved until there are as many
    waypoints as asked for. A route with more corners than that keeps them all.
    """
    points = [np.array(p, dtype=float) for p in route]
    while len(points) - 2 < waypoints:
        legs = [float(np.hypot(*(b - a))) for a, b in zip(points, points[1:])]
        longest = int(np.argmax(legs))
        points.insert(longest + 1, 0.5 * (points[longest] + points[longest + 1]))
    return np.array(points[1:-1])


def climb(arena: Arena, waypoints: int = 16, iterations: int = 300, steady: bool = False,
          route=None):
    """Gradient ascent on legibility, from the shortest path unless a route is given.

    Each step is tried at several sizes. A waypoint whose own move would break
    the budget or enter an obstacle is held where it is for that step, and a
    step that is still inadmissible as a whole is shortened until it is not.
    With `steady`, a step that makes the trajectory double back is refused.

    Returns the value read from the table, the polyline, and the number of
    candidates valued.
    """
    before = arena.evaluations
    x = spread(arena.shortest if route is None else route, waypoints)
    k = len(x)
    # The smoothness metric of covariant gradient methods: a step is cheap
    # when neighbouring waypoints move together.
    metric = 2.0 * np.eye(k) - np.eye(k, k=1) - np.eye(k, k=-1)
    smooth = np.linalg.inv(metric)
    smooth /= np.abs(smooth).sum(axis=1).max()
    value = float(arena.value(arena.whole(x[None]))[0])
    step = arena.reach
    nudge = 1e-3
    floor = 1e-4 * arena.span
    basis = np.eye(2 * k).reshape(2 * k, k, 2)
    each = np.arange(k)
    for _ in range(iterations):
        probes = np.concatenate([x[None] + nudge * basis, x[None] - nudge * basis])
        read = arena.value(arena.whole(probes))
        gradient = ((read[: 2 * k] - read[2 * k:]) / (2.0 * nudge)).reshape(k, 2)
        direction = smooth @ gradient
        # On the budget the gradient is projected onto its tangent, in the
        # same metric, so that the step slides along the budget and does not
        # push against it.
        line = arena.whole(x[None])[0]
        legs = np.diff(line, axis=0)
        unit = legs / np.maximum(np.hypot(legs[:, 0], legs[:, 1]), 1e-300)[:, None]
        longer = unit[:-1] - unit[1:]
        if arena.lengths(line[None])[0] >= arena.budget * (1.0 - 1e-6):
            push = float((longer * direction).sum())
            if push > 0.0:
                along = smooth @ longer
                direction = direction - push / max(float((longer * along).sum()), 1e-300) * along
        size = float(np.hypot(direction[:, 0], direction[:, 1]).max())
        if size <= 0.0:
            break
        direction = direction / size
        moved = False
        while step >= floor and not moved:
            sizes = step * 0.5 ** np.arange(4)
            trials = []
            for scale in sizes:
                alone = np.repeat(x[None], k, axis=0)
                alone[each, each] += scale * direction
                free = arena.admissible(arena.whole(alone))
                trials.append(x + scale * direction * free[:, None])
            settled = arena.settle(x, np.array(trials))
            found = arena.value(settled)
            if steady:
                found = np.where(arena.doubles_back(settled), -np.inf, found)
            best = int(np.argmax(found))
            if found[best] > value + 1e-9:
                x = settled[best, 1:-1]
                value = float(found[best])
                step = min(2.0 * float(sizes[best]), arena.reach)
                moved = True
            else:
                step = float(sizes[-1]) / 2.0
        if not moved:
            break
    return value, arena.whole(x[None])[0], arena.evaluations - before


def evolve(arena: Arena, route, waypoints: int = 8, generations: int = 200,
           population: int = 16, steady: bool = False, seed: int = 0,
           spread_of_steps: float = 1.0 / 3.0):
    """CMA-ES over the waypoints, started from a route.

    Returns the value read from the table, the polyline, and the number of
    candidates valued. The route must be admissible, and with `steady` it must
    not double back, and neither will what is returned. `spread_of_steps` is
    the first step as a share of the lateral room the budget buys; a search
    restarted from its own result takes a smaller one.
    """
    import cma

    before = arena.evaluations
    anchor = spread(route, waypoints)
    k = len(anchor)
    best_line = arena.whole(anchor[None])[0]
    best_value = float(arena.value(best_line[None])[0])
    strategy = cma.CMAEvolutionStrategy(
        np.zeros(2 * k), arena.reach * spread_of_steps,
        {"popsize": population, "maxiter": generations, "seed": seed + 1,
         "verbose": -9, "tolfun": 1e-9, "tolx": 1e-7},
    )
    while not strategy.stop():
        asked = strategy.ask()
        moved = anchor[None] + np.array(asked).reshape(-1, k, 2)
        settled = arena.settle(anchor, moved, hold=True)
        found = arena.value(settled)
        # What is ranked is the value where the candidate came to rest, less a
        # charge for how far it had to be moved to get there. Without the
        # charge the search learns nothing from an inadmissible candidate and
        # wanders off into them.
        pulled = ((moved - settled[:, 1:-1]) ** 2).sum(axis=(1, 2)) / (k * arena.reach ** 2)
        ranked = found - 0.5 * pulled
        if steady:
            # A candidate that doubles back ranks below every one that does
            # not, and the less it does so the better, so that the search is
            # led out of it and not merely told no.
            # The search is steered by the test on every second sample, which
            # costs a quarter as much. Nothing is kept on its word: see below.
            folded = arena.folding(settled, every=2)
            found = np.where(folded > 0.0, -1.0 - folded, found)
            ranked = np.where(folded > 0.0, -1.0 - folded, ranked)
        strategy.tell(asked, list(-ranked))
        for top in np.argsort(-found)[:3]:
            if found[top] <= best_value:
                break
            if steady and arena.doubles_back(settled[top][None])[0]:
                continue
            best_value, best_line = float(found[top]), settled[top].copy()
            break
    return best_value, best_line, arena.evaluations - before


def starts(arena: Arena, most: int = 3, steady: bool = False):
    """Routes to start a search from, on different sides of the obstacles.

    The shortest path, and the shortest way through each free corner of an
    obstacle that fits the budget. The shortest path is always first. The
    others are ranked by what they score as they stand, and two that share a
    score to five places are taken to be the same route.
    """
    router = Router(arena.scenario, False)
    routes = [tuple(arena.shortest)]
    start, goal = arena.scenario.start, arena.scenario.true_goal_position
    for node in router.nodes:
        if router.inside(node):
            continue
        try:
            out = router.path(start, node)
            back = router.path(node, goal)
        except ValueError:
            continue
        route = tuple(out) + tuple(back[1:])
        routes.append(tuple(p for n, p in enumerate(route) if n == 0 or p != route[n - 1]))
    scored, seen = [], set()
    for route in routes:
        line = np.array(route, dtype=float)[None]
        if not arena.admissible(line)[0] or (steady and arena.doubles_back(line)[0]):
            continue
        score = float(arena.value(line)[0])
        key = round(score, 5)
        if key in seen:
            continue
        seen.add(key)
        scored.append((score, route))
    first, rest = scored[0], sorted(scored[1:], key=lambda item: -item[0])
    return [first[1]] + [route for _score, route in rest[: most - 1]]


def steadiest(arena: Arena, most: int = 2, generations: int = 300, seed: int = 0):
    """The best trajectory found that never doubles back.

    The gradient method and CMA-ES are both run under the rule, CMA-ES from
    the routes that keep it, and CMA-ES is then restarted from the best of
    what came back with a third of the step until a restart gains less than
    a ten-thousandth. Returns the value read from the table, the polyline,
    the name of the search it came from, and the number of candidates valued.
    """
    before = arena.evaluations
    line = np.array(arena.shortest, dtype=float)
    found = [(float(arena.value(line[None])[0]), line, "shortest")]
    climbed = climb(arena, steady=True)
    found.append((climbed[0], climbed[1], "climb"))
    for n, route in enumerate(starts(arena, most=most, steady=True)):
        evolved = evolve(arena, route, generations=generations, steady=True, seed=seed + n)
        found.append((evolved[0], evolved[1], "evolve"))
    found = [item for item in found if not arena.doubles_back(item[1][None])[0]]
    value, line, name = max(found, key=lambda item: item[0])
    for again in range(4):
        route = tidy(line)
        refined = evolve(arena, route, waypoints=max(8, len(route) - 2),
                         generations=generations, steady=True, seed=seed + 50 + again,
                         spread_of_steps=1.0 / 9.0)
        if refined[0] <= value + 1e-4 or arena.doubles_back(refined[1][None])[0]:
            break
        value, line, name = refined[0], refined[1], "evolve"
    return value, line, name, arena.evaluations - before


def tidy(polyline):
    """A polyline as plain tuples, with repeated points dropped."""
    points = [(float(x), float(y)) for x, y in polyline]
    return tuple(p for n, p in enumerate(points) if n == 0 or p != points[n - 1])
