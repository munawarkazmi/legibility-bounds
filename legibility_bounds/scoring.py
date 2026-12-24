"""Scoring a trajectory quickly, and deciding whether it is admissible.

The number a result is reported with comes from the vendored metric and from
nowhere else. That metric walks a trajectory one sample at a time and asks the
visibility question once per sample and per node, which is correct and too
slow to sit inside a loop. `Scorer.legibility` is the same formula evaluated
for every sample at once, and `tests/test_scoring.py` holds the two together.
It is used to choose between candidates. What is finally claimed for the
chosen one is measured by the vendored metric.

Two further things live here because every tool needs them and they were not
written down anywhere.

A trajectory is admissible only inside the world's bounds. The vendored
metric does not check that, and the bound is computed over a lattice of the
bounds, so a trajectory that swings outside them is not one the bound speaks
about. `admissible` refuses it.

And a trajectory built from exact geodesics touches obstacle corners, where a
sample can land a rounding error inside the obstacle and the vendored metric
then refuses to score it. `grown` returns the obstacles enlarged by a part in
a million, so that a path planned around the enlarged ones clears the real
ones with room for floating point. Every wall in the original suite lies along
lattice lines, where that rounding never happens, which is why this was not
noticed until the walls were tilted.
"""

from __future__ import annotations

import math

import numpy as np

from . import lattice as lattice_module
from .vendored import (
    ConvexPolygon,
    CostToGoIndex,
    Observer,
    Scenario,
    geodesic_cost,
    metrics,
    polyline_length,
)

GROWTH = 1e-6


class ScoringError(ValueError):
    """Raised when a trajectory cannot be scored."""


def grown(polygons, growth: float = GROWTH):
    """Each polygon with every edge moved outwards by `growth`.

    An absolute margin, not a scaling: a long wall and a small pillar get the
    same clearance, and a wall that has been continued far beyond the world's
    edge is not moved inside it by more than that.
    """
    out = []
    for polygon in polygons:
        verts = polygon.vertices
        count = len(verts)
        moved = []
        for i, v in enumerate(verts):
            before, after = verts[i - 1], verts[(i + 1) % count]
            normals = []
            for a, b in ((before, v), (v, after)):
                ex, ey = b[0] - a[0], b[1] - a[1]
                length = math.hypot(ex, ey)
                normals.append((ey / length, -ex / length))
            (ax, ay), (bx, by) = normals
            scale = growth / (1.0 + ax * bx + ay * by)
            moved.append((v[0] + scale * (ax + bx), v[1] + scale * (ay + by)))
        out.append(ConvexPolygon.from_vertices(polygon.id, moved))
    return tuple(out)


def sealed(scenario: Scenario, far: float = 1.0e3) -> Scenario:
    """The same world, with walls that reach its edge continued beyond it.

    Obstacles are open sets and the world is closed, so a wall drawn exactly
    up to the edge of the world leaves a passage of zero width along that
    edge: a trajectory may run between the wall and the world's boundary
    without entering either. The exact predicates allow it, the shortest-path
    search uses it, and a trajectory built from exact geodesics will take it
    when it pays. No robot can. Two of the designed worlds have such walls, and
    the lower ends first recorded for them ran through that passage.

    This returns the scenario with every obstacle edge that lies along the
    world's boundary pushed far outside it, which closes the passage and
    changes nothing inside the world. It applies where the two neighbouring
    edges run straight out, which is a wall meeting the boundary squarely. An
    obstacle that touches the boundary any other way is left as it is.
    """
    import dataclasses

    b = scenario.bounds

    def side(p):
        if abs(p[0] - b.xmin) < 1e-12:
            return (-1.0, 0.0)
        if abs(p[0] - b.xmax) < 1e-12:
            return (1.0, 0.0)
        if abs(p[1] - b.ymin) < 1e-12:
            return (0.0, -1.0)
        if abs(p[1] - b.ymax) < 1e-12:
            return (0.0, 1.0)
        return None

    def continued(polygon):
        verts = list(polygon.vertices)
        count = len(verts)
        for i in range(count):
            a, c = verts[i], verts[(i + 1) % count]
            n = side(a)
            if n is None or side(c) != n:
                continue
            along = (-n[1], n[0])
            if abs((c[0] - a[0]) * n[0] + (c[1] - a[1]) * n[1]) > 1e-12:
                continue
            before, after = verts[i - 1], verts[(i + 2) % count]
            square = all(
                abs((q[0] - p[0]) * along[0] + (q[1] - p[1]) * along[1]) < 1e-12
                for p, q in ((before, a), (c, after))
            )
            if not square:
                continue
            verts[i] = (a[0] + far * n[0], a[1] + far * n[1])
            verts[(i + 1) % count] = (c[0] + far * n[0], c[1] + far * n[1])
        return ConvexPolygon.from_vertices(polygon.id, verts)

    return dataclasses.replace(
        scenario,
        obstacles=tuple(continued(p) for p in scenario.obstacles),
        keep_out_zones=tuple(continued(p) for p in scenario.keep_out_zones),
    )


def planning_blockers(scenario: Scenario, respect_keep_out: bool):
    """What a constructed trajectory steers around: the real blockers, enlarged."""
    blockers = tuple(scenario.obstacles)
    if respect_keep_out:
        blockers += tuple(scenario.keep_out_zones)
    return grown(blockers)


def within_bounds(scenario: Scenario, points) -> bool:
    """Whether every vertex is inside the bounds, and so every segment is."""
    b = scenario.bounds
    return all(b.xmin <= x <= b.xmax and b.ymin <= y <= b.ymax for x, y in points)


def sample_count(length: float, spacing: float) -> int:
    """How many steps the metric cuts a trajectory of this length into."""
    return max(1, int(-(-length // spacing)))


class Scorer:
    """One scenario and one observer, with everything reusable built once."""

    def __init__(self, scenario: Scenario, observer: Observer):
        self.scenario = scenario
        self.observer = observer
        self.goals = [g.position for g in scenario.goals]
        self.true_index = [g.id for g in scenario.goals].index(scenario.true_goal)
        geodesic = observer.condition == "geodesic" and scenario.obstacles
        self.index = CostToGoIndex(scenario.obstacles, self.goals) if geodesic else None
        baseline = observer.baseline(scenario, self.index)
        prior = observer.prior_for(scenario)
        self.offset = np.array(
            [math.log(prior[g.id]) + observer.beta * baseline[g.id] for g in scenario.goals]
        )
        self.optimal = geodesic_cost(
            scenario.start, scenario.true_goal_position, scenario.obstacles
        )

    def belief(self, xs, ys) -> np.ndarray:
        """Belief in the true goal at each of the given points."""
        xs = np.asarray(xs, dtype=float)
        ys = np.asarray(ys, dtype=float)
        if self.index is None:
            costs = [np.hypot(xs - g[0], ys - g[1]) for g in self.goals]
        else:
            found = lattice_module._geodesic_costs(
                xs[None, :], ys[None, :], self.scenario.obstacles, self.index,
                self.goals, self.goals, None,
            )
            costs = [found[g][0] for g in self.goals]
        exponents = np.stack(
            [self.offset[k] - self.observer.beta * c for k, c in enumerate(costs)]
        )
        if not np.isfinite(exponents).all():
            raise ScoringError(
                f"a sample of this trajectory has no cost-to-go in "
                f"{self.scenario.id!r}, which means it is inside an obstacle"
            )
        exponents -= exponents.max(axis=0)
        weights = np.exp(exponents)
        return weights[self.true_index] / weights.sum(axis=0)

    def legibility(self, points, spacing: float = metrics.DEFAULT_SAMPLE_SPACING) -> float:
        """The vendored legibility of a feasible trajectory, computed at once."""
        samples = np.array(metrics.resample(points, spacing))
        belief = self.belief(samples[:, 0], samples[:, 1])
        steps = len(samples) - 1
        weight = 1.0 - np.arange(steps + 1) / steps
        return float((belief * weight).sum() / weight.sum())

    def admissible(self, points, ceiling: float, respect_keep_out: bool = False) -> bool:
        """Inside the bounds, feasible, within the budget, and safe if asked."""
        path = [(float(x), float(y)) for x, y in points]
        if not within_bounds(self.scenario, path):
            return False
        if metrics.feasibility(self.scenario, path):
            return False
        if polyline_length(path) > ceiling * self.optimal:
            return False
        if respect_keep_out and metrics.safety(self.scenario, path).keep_out_entries:
            return False
        return True


class Router:
    """Shortest paths around the enlarged blockers, in floating point.

    The vendored geodesic is exact and rebuilds its visibility graph on every
    call, deciding each grazing case with rational arithmetic. A constructed
    witness asks for hundreds of joins, nearly all of them grazing, since that
    is what a path around a corner does. This answers the same question in
    floating point, turning at corners of blockers enlarged a little further
    than the ones it tests against, so that a path it returns clears the real
    obstacles with room to spare. It is trusted for nothing: every trajectory
    built from these joins is checked for admissibility with the vendored exact
    predicates before it is used.
    """

    def __init__(self, scenario: Scenario, respect_keep_out: bool):
        real = tuple(scenario.obstacles)
        if respect_keep_out:
            real += tuple(scenario.keep_out_zones)
        self.tested = grown(real, GROWTH)
        self.edges = []
        for polygon in self.tested:
            v = np.array(polygon.vertices, dtype=float)
            self.edges.append((v, np.roll(v, -1, axis=0) - v))
        # How far wide of each real corner this router turns.
        self.nodes_clearance = 3.0 * GROWTH
        self.nodes = [
            v for polygon in grown(real, self.nodes_clearance) for v in polygon.vertices
        ]
        count = len(self.nodes)
        self.links = [[] for _ in range(count)]
        for i in range(count):
            for j in range(i + 1, count):
                if self.clear(self.nodes[i], self.nodes[j]):
                    d = math.hypot(
                        self.nodes[i][0] - self.nodes[j][0],
                        self.nodes[i][1] - self.nodes[j][1],
                    )
                    self.links[i].append((j, d))
                    self.links[j].append((i, d))

    def inside(self, p) -> bool:
        for v, e in self.edges:
            cross = e[:, 0] * (p[1] - v[:, 1]) - e[:, 1] * (p[0] - v[:, 0])
            if (cross > 0).all():
                return True
        return False

    def outside(self, p):
        """The point itself if it is free, or the nearest free point if not.

        A waypoint that lands inside a blocker is moved to the nearest point of
        that blocker's boundary and a little beyond, so that a route can still
        be threaded through it. The route is checked afterwards like any other.
        """
        p = (float(p[0]), float(p[1]))
        for _attempt in range(4):
            moved = False
            for v, e in self.edges:
                cross = e[:, 0] * (p[1] - v[:, 1]) - e[:, 1] * (p[0] - v[:, 0])
                if not (cross > 0).all():
                    continue
                length = np.hypot(e[:, 0], e[:, 1])
                k = int(np.argmin(cross / length))
                depth = float(cross[k] / length[k]) + 5.0 * GROWTH
                p = (
                    p[0] + depth * e[k, 1] / length[k],
                    p[1] - depth * e[k, 0] / length[k],
                )
                moved = True
            if not moved:
                break
        return p

    def clear(self, a, b) -> bool:
        """Whether the segment stays out of every tested polygon's interior."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        for v, e in self.edges:
            c0 = e[:, 0] * (a[1] - v[:, 1]) - e[:, 1] * (a[0] - v[:, 0])
            cd = e[:, 0] * dy - e[:, 1] * dx
            if ((cd == 0) & (c0 <= 0)).any():
                continue
            with np.errstate(divide="ignore", invalid="ignore"):
                t = -c0 / np.where(cd != 0, cd, 1.0)
            low = max(0.0, float(t[cd > 0].max()) if (cd > 0).any() else 0.0)
            high = min(1.0, float(t[cd < 0].min()) if (cd < 0).any() else 1.0)
            if low < high - 1e-12:
                return False
        return True

    def path(self, a, b):
        """The shortest route from a to b that the tested polygons allow."""
        import heapq

        a = (float(a[0]), float(a[1]))
        b = (float(b[0]), float(b[1]))
        if self.inside(a) or self.inside(b):
            raise ScoringError(f"a waypoint of this route lies inside a blocker")
        if self.clear(a, b):
            return (a, b)
        count = len(self.nodes)
        ends = [
            math.hypot(n[0] - b[0], n[1] - b[1]) if self.clear(n, b) else None
            for n in self.nodes
        ]
        best = [math.inf] * count
        before = [-1] * count
        queue = []
        for i, n in enumerate(self.nodes):
            if self.clear(a, n):
                best[i] = math.hypot(n[0] - a[0], n[1] - a[1])
                heapq.heappush(queue, (best[i], i))
        finish, last = math.inf, -1
        while queue:
            d, i = heapq.heappop(queue)
            if d > best[i] or d >= finish:
                continue
            if ends[i] is not None and d + ends[i] < finish:
                finish, last = d + ends[i], i
            for j, w in self.links[i]:
                if d + w < best[j]:
                    best[j], before[j] = d + w, i
                    heapq.heappush(queue, (d + w, j))
        if last < 0:
            raise ScoringError("no route between two waypoints avoids the blockers")
        route = [b]
        while last >= 0:
            route.append(self.nodes[last])
            last = before[last]
        route.append(a)
        return tuple(reversed(route))


def router_with_crossings(scenario: Scenario):
    """A router whose graph also has a node wherever two obstacles' edges cross.

    The points where the pieces of a non-convex obstacle cross are corners of
    their union. They are reflex corners, where the free space is locally
    convex, so no shortest path turns at one and a visibility graph does not
    need them. This builds the graph that has them anyway, so that the claim
    can be tested instead of trusted. Returns the router and how many nodes
    were added.
    """
    router = Router(scenario, False)
    added = []
    for i, (v1, e1) in enumerate(router.edges):
        for v2, e2 in router.edges[i + 1:]:
            for a in range(len(v1)):
                for b in range(len(v2)):
                    den = e1[a, 0] * e2[b, 1] - e1[a, 1] * e2[b, 0]
                    if abs(den) < 1e-12:
                        continue
                    dx, dy = v2[b, 0] - v1[a, 0], v2[b, 1] - v1[a, 1]
                    t = (dx * e2[b, 1] - dy * e2[b, 0]) / den
                    u = (dx * e1[a, 1] - dy * e1[a, 0]) / den
                    if not (0.0 <= t <= 1.0 and 0.0 <= u <= 1.0):
                        continue
                    x, y = v1[a, 0] + t * e1[a, 0], v1[a, 1] + t * e1[a, 1]
                    # Outward normals of the two edges, and a step along their
                    # sum, which leads into the free wedge at the crossing.
                    n1 = (e1[a, 1], -e1[a, 0])
                    n2 = (e2[b, 1], -e2[b, 0])
                    s1 = math.hypot(n1[0], n1[1])
                    s2 = math.hypot(n2[0], n2[1])
                    mx, my = n1[0] / s1 + n2[0] / s2, n1[1] / s1 + n2[1] / s2
                    size = math.hypot(mx, my)
                    if size < 1e-9:
                        continue
                    point = (x + 5e-6 * mx / size, y + 5e-6 * my / size)
                    if not router.inside(point):
                        added.append(point)
    if not added:
        raise ScoringError("no two obstacles of this world cross")
    router.nodes = list(router.nodes) + added
    count = len(router.nodes)
    router.links = [[] for _ in range(count)]
    for i in range(count):
        for j in range(i + 1, count):
            if router.clear(router.nodes[i], router.nodes[j]):
                d = math.hypot(
                    router.nodes[i][0] - router.nodes[j][0],
                    router.nodes[i][1] - router.nodes[j][1],
                )
                router.links[i].append((j, d))
                router.links[j].append((i, d))
    return router, len(added)
