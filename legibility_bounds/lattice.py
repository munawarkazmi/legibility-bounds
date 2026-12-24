"""A lattice over a world, carrying exact geodesic quantities at each point.

The bound needs three things at every point of the plane: the belief the
observer would hold there, the optimal cost to get there from the start, and
the optimal cost to reach the goal from it. All three are exact and come from
the vendored visibility-graph implementation. What a lattice adds is a finite
set of places to evaluate them, and the job of this module is to make a
lattice maximum into a real maximum rather than a sample of one.

One number per cell does that work: `detour`, an upper bound on the geodesic
distance between two points of the same cell. Everything else follows from it,
because both the belief and the reachability conditions are built out of
cost-to-go, and cost-to-go is 1-Lipschitz in the geodesic metric.

Cells near an obstacle
----------------------

Away from obstacles the detour is half a cell diagonal: the segment from the
lattice point to any point of the cell is obstacle free, so the geodesic
between them is that segment.

Near an obstacle that fails, and the difference has to be got right rather
than glossed. Two points a millimetre apart on opposite sides of a wall are a
wall's length apart geodesically, so no bound on the detour is available in
general, and none is claimed. What is available is a representative point for
each cell, chosen so that every free point of the cell sees it. `CellCover`
states the three cases in which one exists and the argument for each. Where
none applies the detour is infinite and the bounds fall back to what holds
unconditionally: a belief of one, and a reachability test on Euclidean
distance.

Every cell with a free part is kept, including one whose lattice point is
inside an obstacle. Dropping those was an error in an earlier version, hidden
by a benchmark whose walls all lie along lattice lines.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import visibility
from .vendored import (
    CostToGoIndex,
    Observer,
    Scenario,
    segment_segment_distance,
)

class LatticeError(ValueError):
    """Raised when a lattice cannot be built for the inputs given."""


def _sigmoid(z):
    """Logistic function, without overflowing on large negative input."""
    out = np.empty_like(np.asarray(z, dtype=float))
    positive = z >= 0
    with np.errstate(over="ignore"):
        out[positive] = 1.0 / (1.0 + np.exp(-z[positive]))
        tail = np.exp(z[~positive])
        out[~positive] = tail / (1.0 + tail)
    return out


def _reference(polygon, a, b) -> bool:
    """The vendored guarded predicate, for the cases the fast path declines."""
    return polygon.segment_enters_interior(a, b)


def _point_segment_distance(px, py, a, b):
    """Distance from each point to one segment, vectorised."""
    ax, ay = float(a[0]), float(a[1])
    ex, ey = float(b[0]) - ax, float(b[1]) - ay
    length_squared = ex * ex + ey * ey
    if length_squared <= 0.0:
        return np.hypot(px - ax, py - ay)
    t = np.clip(((px - ax) * ex + (py - ay) * ey) / length_squared, 0.0, 1.0)
    return np.hypot(px - (ax + t * ex), py - (ay + t * ey))


def _near_any_obstacle(px, py, obstacles, radius):
    """Cells whose disc of the given radius meets an obstacle.

    Computed in plain floating point, and deliberately generous: counting a
    cell as near an obstacle when it is not costs tightness, since such a cell
    gets the weaker detour bound, while missing one would cost soundness. The
    margin makes the error fall on the safe side.
    """
    margin = radius * 1e-6 + 1e-12
    near = np.zeros(px.shape, dtype=bool)
    for polygon in obstacles:
        distance = np.full(px.shape, np.inf)
        for v, w in polygon.edges():
            np.minimum(distance, _point_segment_distance(px, py, v, w), out=distance)
        inside = np.ones(px.shape, dtype=bool)
        for v, w in polygon.edges():
            ex, ey = float(w[0]) - float(v[0]), float(w[1]) - float(v[1])
            inside &= ex * (py - float(v[1])) - ey * (px - float(v[0])) >= 0.0
        near |= inside | (distance <= radius + margin)
    return near


def _crossings_with_circle(px, py, radius, a, b, tolerance):
    """How many times one segment crosses each cell's circle, and where it is
    too close to call.

    Returns the count and a mask of the cells whose count cannot be trusted,
    which is any cell where the segment is nearly tangent to the circle or
    meets it nearly at an endpoint. Those cells are treated as uncertified
    rather than guessed at.
    """
    ax, ay = float(a[0]), float(a[1])
    dx, dy = float(b[0]) - ax, float(b[1]) - ay
    fx, fy = ax - px, ay - py

    quadratic = dx * dx + dy * dy
    linear = 2.0 * (fx * dx + fy * dy)
    constant = fx * fx + fy * fy - radius * radius

    if quadratic <= 0.0:
        return np.zeros(px.shape, dtype=int), np.zeros(px.shape, dtype=bool)

    discriminant = linear * linear - 4.0 * quadratic * constant
    # A tangency only matters where it actually touches the segment. The line
    # through an edge can graze the circle far beyond that edge's ends, and
    # treating those cells as doubtful would cost certification for nothing.
    grazing = -linear / (2.0 * quadratic)
    unsure = (np.abs(discriminant) <= tolerance) & (
        (grazing >= -tolerance) & (grazing <= 1.0 + tolerance)
    )
    positive = discriminant > tolerance
    root = np.sqrt(np.where(positive, discriminant, 0.0))

    count = np.zeros(px.shape, dtype=int)
    for sign in (-1.0, 1.0):
        t = (-linear + sign * root) / (2.0 * quadratic)
        inside = positive & (t > tolerance) & (t < 1.0 - tolerance)
        near_end = positive & (np.abs(t) <= tolerance) | (
            positive & (np.abs(t - 1.0) <= tolerance)
        )
        count += inside.astype(int)
        unsure |= near_end
    return count, unsure



# Cell kinds, in the order they are preferred. Each is a different reason a
# cell's free part can be bounded from one representative point, and the
# argument for each is short enough to state where it is used.
CLEAR, EDGE, STAR, UNCERTIFIED, DEAD = 0, 1, 2, 3, 4

# How far a representative that sits on an obstacle edge is moved off it. The
# foot of a perpendicular is computed in floating point and may land a rounding
# error inside the obstacle, where no cost-to-go exists. Moving it outwards by
# this much puts it where the fast visibility test has room to decide, and the
# same amount is added to the cell's detour so the bound pays for the move.
EDGE_NUDGE = 1e-6


def vertex_reach(polygons):
    """For every vertex, how far the polygon is nothing but its own corner.

    Within this distance of a vertex v, the obstacle coincides with the wedge
    between v's two edges and no other obstacle is present. That is what the
    star argument below needs: every free point x of that disc sees v, because
    the segment from v to x could only enter the wedge's interior if x were
    inside it too. So the geodesic from x to v is the straight line.

    The distance is the smaller of two things: how far v is from the edges of
    its own polygon that do not end at it, and how far it is from every other
    polygon in the set.
    """
    out = []
    for index, polygon in enumerate(polygons):
        verts = polygon.vertices
        count = len(verts)
        for i, v in enumerate(verts):
            reach = math.inf
            for j in range(count):
                if j == i or (j + 1) % count == i:
                    continue
                a, b = verts[j], verts[(j + 1) % count]
                ex, ey = b[0] - a[0], b[1] - a[1]
                length = ex * ex + ey * ey
                t = ((v[0] - a[0]) * ex + (v[1] - a[1]) * ey) / length
                t = min(1.0, max(0.0, t))
                reach = min(
                    reach, math.hypot(v[0] - (a[0] + t * ex), v[1] - (a[1] + t * ey))
                )
            for other_index, other in enumerate(polygons):
                if other_index != index:
                    reach = min(reach, other.distance_to_point(v))
            out.append((v, reach))
    return out


@dataclass(frozen=True)
class CellCover:
    """Which argument bounds each cell, from which point, and by how much.

    A cell is the square of side `grid` about a lattice point. Its free part
    is everything in it that lies in no polygon's interior. For each cell this
    holds a representative point `rep` and a number `detour` such that every
    point of the free part is within `detour` of `rep` in the geodesic metric.

    clear        nothing meets the cell's circumscribed disc. The representative
                 is the lattice point and the detour is the cell radius.
    edge         one polygon meets the disc, through a single edge. The free
                 part is the disc cut by a half plane and is convex. If the
                 lattice point is free it is the representative; if it lies
                 inside the polygon the representative is the foot of its
                 perpendicular on that edge, and the detour is the half chord.
    star         a vertex v whose reach covers the whole cell. The free part is
                 star shaped about v, so v is the representative and the detour
                 is the furthest corner of the cell from v. This covers a cell
                 holding a corner, and a cell a sharp corner passes through.
    uncertified  none of the above. The cell is kept, with a detour of
                 infinity, which downstream means a belief of one and a
                 reachability test on Euclidean distance alone.
    dead         the disc lies wholly inside one polygon, so there is no free
                 point to bound.

    An earlier version dropped every cell whose lattice point was inside an
    obstacle. That is only right when the cell has no free part, which holds
    for a wall lying exactly along lattice lines and fails for a tilted one: a
    trajectory hugging a tilted wall passes through cells whose centres are
    inside it, and a bound that never looked at those cells is not a bound.
    """

    kind: np.ndarray
    detour: np.ndarray
    rep_x: np.ndarray
    rep_y: np.ndarray
    star_vertex: np.ndarray
    vertices: tuple
    centre_free: np.ndarray


def classify_cells(px, py, polygons, grid: float) -> CellCover:
    radius = grid * math.sqrt(2) / 2.0
    shape = px.shape
    kind = np.full(shape, CLEAR, dtype=np.int8)
    detour = np.full(shape, radius)
    rep_x, rep_y = px.astype(float).copy(), py.astype(float).copy()
    star_vertex = np.full(shape, -1, dtype=int)
    centre_free = np.ones(shape, dtype=bool)
    if not polygons:
        return CellCover(kind, detour, rep_x, rep_y, star_vertex, (), centre_free)

    tolerance = max(radius, 1.0) * 1e-9
    meeting = np.zeros(shape, dtype=int)
    dead = np.zeros(shape, dtype=bool)
    edge_ok = np.zeros(shape, dtype=bool)
    edge_inside = np.zeros(shape, dtype=bool)
    foot_x, foot_y = np.zeros(shape), np.zeros(shape)
    half_chord = np.zeros(shape)

    for polygon in polygons:
        # Signed distance to every edge line, positive on the inner side. The
        # smallest of them says where the point is: positive inside, negative
        # outside, and within the tolerance too close to call.
        inner = np.full(shape, np.inf)
        nearest = np.full(shape, np.inf)
        fx, fy = np.zeros(shape), np.zeros(shape)
        crossings = np.zeros(shape, dtype=int)
        unsure = np.zeros(shape, dtype=bool)
        for v, w in polygon.edges():
            ex, ey = float(w[0]) - float(v[0]), float(w[1]) - float(v[1])
            length = math.hypot(ex, ey)
            signed = (ex * (py - float(v[1])) - ey * (px - float(v[0]))) / length
            np.minimum(inner, signed, out=inner)
            distance = _point_segment_distance(px, py, v, w)
            closer = distance < nearest
            nearest = np.where(closer, distance, nearest)
            # The foot on this edge, moved off it along the outward normal.
            t = np.clip(
                ((px - float(v[0])) * ex + (py - float(v[1])) * ey) / (length * length),
                0.0, 1.0,
            )
            fx = np.where(closer, float(v[0]) + t * ex + EDGE_NUDGE * ey / length, fx)
            fy = np.where(closer, float(v[1]) + t * ey - EDGE_NUDGE * ex / length, fy)
            count, doubtful = _crossings_with_circle(px, py, radius, v, w, tolerance)
            crossings += count
            unsure |= doubtful
        holds_vertex = np.zeros(shape, dtype=bool)
        for vertex in polygon.vertices:
            holds_vertex |= (
                np.hypot(px - float(vertex[0]), py - float(vertex[1]))
                <= radius + tolerance
            )

        outside = inner < -tolerance
        meets = ~outside | (nearest <= radius + tolerance)
        swallowed = (inner > tolerance) & (nearest > radius + tolerance)
        single = meets & ~holds_vertex & (crossings == 2) & ~unsure & ~swallowed

        meeting += meets.astype(int)
        dead |= swallowed
        # A lattice point lying on the boundary itself counts as free here: it
        # is where a wall-hugging anchor sits when a wall runs along a lattice
        # line, and the router moves any waypoint that is too close.
        centre_free &= ~(inner > tolerance)
        edge_ok |= single
        take = single & ~outside
        edge_inside |= take
        foot_x = np.where(take, fx, foot_x)
        foot_y = np.where(take, fy, foot_y)
        half_chord = np.where(
            take, np.sqrt(np.maximum(radius * radius - nearest * nearest, 0.0)), half_chord
        )

    clear = meeting == 0
    edge = (meeting == 1) & edge_ok & ~dead

    # The star argument, tried for every vertex and kept for the nearest one
    # that covers the cell.
    vertices = vertex_reach(polygons)
    best = np.full(shape, np.inf)
    half = grid / 2.0
    for index, (v, reach) in enumerate(vertices):
        to_vertex = np.hypot(px - v[0], py - v[1])
        covers = to_vertex + radius < reach - tolerance
        furthest = np.hypot(np.abs(px - v[0]) + half, np.abs(py - v[1]) + half)
        better = covers & (furthest < best)
        best = np.where(better, furthest, best)
        star_vertex = np.where(better, index, star_vertex)
    star = np.isfinite(best) & ~clear & ~edge & ~dead

    kind = np.where(
        dead, DEAD,
        np.where(clear, CLEAR, np.where(edge, EDGE, np.where(star, STAR, UNCERTIFIED))),
    ).astype(np.int8)
    detour = np.where(
        kind == CLEAR, radius,
        np.where(
            kind == EDGE,
            np.where(edge_inside, half_chord + EDGE_NUDGE, radius),
            np.where(kind == STAR, best, np.inf),
        ),
    )
    moved = (kind == EDGE) & edge_inside
    rep_x = np.where(moved, foot_x, rep_x)
    rep_y = np.where(moved, foot_y, rep_y)
    for index, (v, _reach) in enumerate(vertices):
        here = (kind == STAR) & (star_vertex == index)
        rep_x = np.where(here, v[0], rep_x)
        rep_y = np.where(here, v[1], rep_y)
    star_vertex = np.where(kind == STAR, star_vertex, -1)
    return CellCover(
        kind, detour, rep_x, rep_y, star_vertex,
        tuple(v for v, _reach in vertices), centre_free,
    )


@dataclass(frozen=True)
class Lattice:
    """Exact geodesic quantities at every usable point of a square lattice.

    Every array below has the shape of the lattice. `usable` is true for every
    cell that may hold a point of an admissible trajectory. That includes a
    cell whose lattice point is inside an obstacle while part of the cell is
    not; such a cell is represented by another point, see `CellCover`. The
    geodesic arrays and the belief are taken at each cell's representative.

    `log_odds` is the log of the odds against the true goal at the lattice
    point, which is what the belief bound is stated in. `detour` is the one
    number per cell that everything else rests on.
    """

    scenario_id: str
    observer: str
    grid: float
    x: np.ndarray
    y: np.ndarray
    usable: np.ndarray
    near_obstacle: np.ndarray
    belief: np.ndarray
    log_odds: np.ndarray
    detour: np.ndarray
    motion_detour: np.ndarray
    geodesic_to_start: np.ndarray
    geodesic_to_goal: np.ndarray
    euclidean_to_start: np.ndarray
    euclidean_to_goal: np.ndarray
    beta: float
    respect_keep_out: bool = False
    kind: np.ndarray | None = None
    centre_free: np.ndarray | None = None
    start: tuple | None = None
    goal: tuple | None = None

    @property
    def detour_certified(self) -> bool:
        """Whether every usable band cell could claim the detour bound."""
        return self.uncertified_cells == 0

    @property
    def cell_radius(self) -> float:
        """Half the diagonal: the furthest a point can be from its lattice point."""
        return self.grid * math.sqrt(2) / 2.0

    @property
    def uncertified_cells(self) -> int:
        unbounded = ~np.isfinite(self.detour) | ~np.isfinite(self.motion_detour)
        return int((unbounded & self.usable).sum())

    def belief_bound(self) -> np.ndarray:
        """An upper bound on the belief anywhere in each cell.

        Write the belief as odds against the true goal:

            b = 1 / (1 + sum over the other goals of
                          (p_G / p_A) exp(beta[(C_G - g_G) - (C_A - g_A)]))

        Bounding `b` from above does not need an upper bound on any single
        cost-to-go, which is the thing an obstacle makes impossible. It needs
        a lower bound on the difference between two of them. Every cost-to-go
        is 1-Lipschitz in the geodesic metric, so moving a distance `D` inside
        a cell shifts that difference by at most `2D`, and

            b(x) <= 1 / (1 + odds(p) exp(-2 beta D))

        holds over the whole cell. Where `D` is infinite this returns one,
        which is all that can be said without it.
        """
        with np.errstate(over="ignore", invalid="ignore"):
            shifted = self.log_odds - 2.0 * self.beta * self.detour
            bound = _sigmoid(-np.where(np.isfinite(shifted), shifted, 0.0))
        known = np.isfinite(self.detour) & np.isfinite(self.log_odds)
        return np.clip(np.where(known, bound, 1.0), 0.0, 1.0)

    def arc_bounds(self):
        """The least arc a trajectory can have spent, and have left, in each cell.

        Two lower bounds on each and the larger is taken. The geodesic at the
        representative, relaxed by the cell's detour, is the sharper one where
        that detour is finite. Euclidean distance from the lattice point,
        relaxed by the cell radius, needs nothing at all, since a path that
        avoids obstacles is at least as long as the straight line.
        """
        with np.errstate(invalid="ignore"):
            from_start = np.where(
                np.isfinite(self.motion_detour),
                self.geodesic_to_start - self.motion_detour, -np.inf,
            )
            to_goal = np.where(
                np.isfinite(self.motion_detour),
                self.geodesic_to_goal - self.motion_detour, -np.inf,
            )
        spent = np.maximum(
            np.maximum(from_start, self.euclidean_to_start - self.cell_radius), 0.0
        )
        left = np.maximum(
            np.maximum(to_goal, self.euclidean_to_goal - self.cell_radius), 0.0
        )
        return spent, left

    def reachable(self, spent: float, remaining: float) -> np.ndarray:
        """Cells that may hold a path point with `spent` arc behind it.

        A point on a trajectory that has travelled `spent` and must still
        reach the goal within `remaining` satisfies both geodesic conditions,
        since arc length is at least geodesic distance.

        Two necessary conditions are applied and a cell has to pass both. The
        geodesic at the lattice point, relaxed by the cell's own detour, is
        the sharper one wherever that detour is finite. Euclidean distance is
        the weaker one but it needs nothing at all: a path avoiding obstacles
        is at least as long as the straight line, so it can never exclude a
        cell that should be in, even where the geodesic inside the cell is
        beyond reach.
        """
        with np.errstate(invalid="ignore"):
            geodesic = (self.geodesic_to_start <= spent + self.motion_detour) & (
                self.geodesic_to_goal <= remaining + self.motion_detour
            )
        euclidean = (self.euclidean_to_start <= spent + self.cell_radius) & (
            self.euclidean_to_goal <= remaining + self.cell_radius
        )
        return self.usable & euclidean & geodesic


def lipschitz_constant(observer: Observer) -> float:
    """A bound on the gradient of the belief, in the observer's own metric.

    Kept because it is the plainest statement of why a cell can be bounded at
    all, and because the reachability module reports it. The belief is a
    softmax whose terms are cost-to-go multiplied by beta, and cost-to-go has
    unit gradient, so

        |grad b| <= beta [ b (1 - b) + b * sum of the other beliefs ]
                  = 2 beta b (1 - b)
                  <= beta / 2

    for any number of goals. The belief bound above uses the odds form
    instead, which is the same fact stated multiplicatively and is tighter.
    """
    return lipschitz_constant_from_beta(observer.beta)


def lipschitz_constant_from_beta(beta: float) -> float:
    return beta / 2.0


def _costs_at_representatives(cover, polygons, index, targets, wanted, progress):
    """Exact cost-to-go from each cell's representative to every wanted target."""
    shape = cover.rep_x.shape
    if not polygons:
        return {
            p: np.hypot(cover.rep_x - p[0], cover.rep_y - p[1]) for p in wanted
        }
    costs = _geodesic_costs(
        cover.rep_x, cover.rep_y, polygons, index, targets, wanted, progress
    )
    # A star cell is represented by an obstacle vertex, which is a node of the
    # visibility graph, so its distances are the ones the index already holds
    # and no visibility question has to be asked of a point on a boundary.
    for number, vertex in enumerate(cover.vertices):
        here = cover.star_vertex == number
        if not here.any():
            continue
        for target in wanted:
            costs[target] = np.where(here, index.cost_to(vertex, target), costs[target])
    for target in wanted:
        costs[target] = np.where(
            (cover.kind == UNCERTIFIED) | (cover.kind == DEAD), np.inf, costs[target]
        )
    return costs


def build(
    scenario: Scenario,
    observer: Observer,
    grid: float,
    progress=None,
    respect_keep_out: bool = False,
) -> Lattice:
    """Evaluate the exact geometry over a lattice that covers this world.

    With `respect_keep_out` the lattice describes the safety-constrained
    problem instead: trajectories that never enter a keep-out zone. Keep-out
    zones constrain the robot and not the watcher, so they enter the
    reachability conditions and leave the belief alone, and that asymmetry is
    the whole of the difference. It costs a second classification and a second
    geodesic sweep, because the distances the motion obeys and the distances
    the observer reasons with are then two different things over one lattice.
    """
    if grid <= 0:
        raise LatticeError(f"grid spacing must be positive, found {grid!r}")

    bounds = scenario.bounds
    xs = np.arange(bounds.xmin, bounds.xmax + grid, grid)
    ys = np.arange(bounds.ymin, bounds.ymax + grid, grid)
    mesh_x, mesh_y = np.meshgrid(xs, ys)

    start = scenario.start
    goal = scenario.true_goal_position
    obstacles = tuple(scenario.obstacles)
    goal_positions = [g.position for g in scenario.goals]

    # What blocks the robot, and what the watcher reasons about, are not the
    # same set once keep-out zones are respected.
    blockers = obstacles
    if respect_keep_out:
        blockers = blockers + tuple(scenario.keep_out_zones)

    targets = list(goal_positions)
    if start not in targets:
        targets.append(start)
    wanted = list(dict.fromkeys([start, goal, *goal_positions]))
    index = CostToGoIndex(obstacles, targets) if obstacles else None
    baseline = observer.baseline(scenario, index)
    prior = observer.prior_for(scenario)
    radius = grid * math.sqrt(2) / 2.0

    # Where the robot can be. Every cell with a free part is kept and given a
    # representative; see CellCover for what that buys and why it is needed.
    motion_cover = classify_cells(mesh_x, mesh_y, blockers, grid)
    motion_index = CostToGoIndex(blockers, targets) if blockers else None
    motion = _costs_at_representatives(
        motion_cover, blockers, motion_index, targets, wanted, progress
    )
    to_start, to_goal = motion[start], motion[goal]
    certified_motion = np.isfinite(motion_cover.detour)
    usable = (motion_cover.kind != DEAD) & (
        ~certified_motion | (np.isfinite(to_start) & np.isfinite(to_goal))
    )
    motion_detour = np.where(certified_motion, motion_cover.detour, np.inf)

    # What the watcher believes there. Two different detours, because they
    # bound two different things. The belief is a function of the observer's
    # cost-to-go, which is defined over obstacles alone, so a keep-out zone
    # cannot make the belief harder to bound inside a cell.
    #
    # Using one array for both was a real error and not a tidiness point: it
    # made the safety-constrained bound come out above the unconstrained one
    # in `keep_out_shortcut`, because the keep-out boundary manufactured band
    # cells for a quantity it has no bearing on.
    if observer.condition != "geodesic":
        # This observer scores goals by straight-line distance, which is
        # defined everywhere and 1-Lipschitz in the plane, so every cell is
        # bounded from its own lattice point by the cell radius.
        near = np.zeros(mesh_x.shape, dtype=bool)
        detour = np.full(mesh_x.shape, radius)
        seen = {p: np.hypot(mesh_x - p[0], mesh_y - p[1]) for p in goal_positions}
    elif blockers == obstacles:
        near = motion_cover.kind != CLEAR
        detour = motion_detour
        seen = motion
    else:
        belief_cover = classify_cells(mesh_x, mesh_y, obstacles, grid)
        near = belief_cover.kind != CLEAR
        detour = np.where(
            (belief_cover.kind == UNCERTIFIED) | (belief_cover.kind == DEAD),
            np.inf, belief_cover.detour,
        )
        seen = _costs_at_representatives(
            belief_cover, obstacles, index, targets, goal_positions, progress
        )

    true_goal = scenario.true_goal
    true_position = scenario.true_goal_position
    own = baseline[true_goal] - seen[true_position]
    known = np.isfinite(detour) & np.isfinite(seen[true_position])
    terms = []
    for g in scenario.goals:
        if g.id == true_goal:
            continue
        # A cell with no certified representative carries infinities on both
        # sides, and their difference is meaningless rather than large. It is
        # zeroed here and the belief bound returns one for it.
        known &= np.isfinite(seen[g.position])
        with np.errstate(invalid="ignore"):
            difference = (baseline[g.id] - seen[g.position]) - own
        difference = np.where(np.isfinite(difference), difference, 0.0)
        terms.append(math.log(prior[g.id] / prior[true_goal]) + observer.beta * difference)

    if terms:
        stacked = np.stack(terms)
        peak = stacked.max(axis=0)
        log_odds = peak + np.log(np.exp(stacked - peak).sum(axis=0))
    else:
        # A single goal: the observer believes in it with certainty and the
        # odds against it are zero, so the log odds are minus infinity.
        log_odds = np.full(mesh_x.shape, -np.inf)
        known &= False

    detour = np.where(known | (not terms), detour, np.inf)
    belief = np.where(usable & np.isfinite(detour), _sigmoid(-log_odds), 0.0)
    if not terms:
        belief = np.where(usable, 1.0, 0.0)

    return Lattice(
        scenario_id=scenario.id,
        observer=observer.name,
        grid=grid,
        x=mesh_x,
        y=mesh_y,
        usable=usable,
        near_obstacle=near & usable,
        belief=belief,
        log_odds=log_odds,
        detour=detour,
        motion_detour=motion_detour,
        geodesic_to_start=to_start,
        geodesic_to_goal=to_goal,
        euclidean_to_start=np.hypot(mesh_x - start[0], mesh_y - start[1]),
        euclidean_to_goal=np.hypot(mesh_x - goal[0], mesh_y - goal[1]),
        beta=observer.beta,
        respect_keep_out=respect_keep_out,
        kind=motion_cover.kind,
        centre_free=motion_cover.centre_free & usable,
        start=(float(start[0]), float(start[1])),
        goal=(float(goal[0]), float(goal[1])),
    )


def _geodesic_costs(mesh_x, mesh_y, obstacles, index, nodes_from, wanted, progress):
    """Cost-to-go to every wanted target at every lattice point, in one sweep.

    A shortest path from a point to a target either runs straight there or
    turns first at an obstacle vertex, and that first hop is by definition a
    visible segment. So the cost is the smallest, over nodes visible from the
    point, of the hop plus the node's own distance to the target. That is the
    vendored index's own reasoning; what changes here is that the visibility
    test is answered for the whole lattice at once.

    The node-to-target distances come from the index's public interface. A
    node is visible from itself, so asking the index for the cost from a node
    returns exactly the distance it precomputed for it.
    """
    nodes, seen = [], set()
    for obstacle in obstacles:
        for vertex in obstacle.vertices:
            if vertex not in seen:
                seen.add(vertex)
                nodes.append(vertex)
    for target in nodes_from:
        if target not in seen:
            seen.add(target)
            nodes.append(target)

    from_node = {
        target: [index.cost_to(node, target) for node in nodes] for target in wanted
    }
    cost = {target: np.full(mesh_x.shape, np.inf) for target in wanted}

    for i, node in enumerate(nodes):
        if progress is not None:
            progress(i, len(nodes))
        seen_from = visibility.visible(
            mesh_x, mesh_y, node, obstacles, _reference
        ).visible
        hop = np.hypot(mesh_x - node[0], mesh_y - node[1])
        for target in wanted:
            remainder = from_node[target][i]
            if remainder == math.inf:
                continue
            np.minimum(
                cost[target], np.where(seen_from, hop + remainder, np.inf),
                out=cost[target],
            )
    return cost
