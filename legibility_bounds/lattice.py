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
from dataclasses import dataclass, field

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
CLEAR, EDGE, STAR, UNCERTIFIED, DEAD, PIECES = 0, 1, 2, 3, 4, 5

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
    pieces       anything else that can be settled: a cell at a reflex corner
                 of a non-convex obstacle given as convex polygons that
                 overlap, a cell in a narrow passage between two obstacles, a
                 cell holding a corner of one polygon beside another. The
                 cell's square is cut along the edge lines of the polygons
                 that meet it into convex pieces of free space. Each piece is
                 bounded from its own centroid, which sees all of it, and the
                 cell takes the worst of its pieces. They are listed in
                 `pieces`, and the cell's own detour is zero because the
                 lattice stores the combined result.
    uncertified  what is left: a cell met by two polygons that touch without
                 overlapping. Obstacles are open, so the line they share is
                 free and has no width, and no point with room around it
                 represents it. The cell is kept, with a detour of infinity,
                 which downstream means a belief of one and a reachability
                 test on Euclidean distance alone.
    dead         the disc lies wholly inside one polygon, or the polygons that
                 meet the cell leave none of it free, so there is no free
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
    pieces: dict = field(default_factory=dict)


def _clip(points, a, b, keep_left: bool):
    """The part of a convex polygon on one closed side of the line from a to b."""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    sign = 1.0 if keep_left else -1.0
    out = []
    count = len(points)
    for i in range(count):
        p, q = points[i], points[(i + 1) % count]
        sp = sign * ((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax))
        sq = sign * ((bx - ax) * (q[1] - ay) - (by - ay) * (q[0] - ax))
        if sp >= 0.0:
            out.append(p)
        if (sp > 0.0 and sq < 0.0) or (sp < 0.0 and sq > 0.0):
            t = sp / (sp - sq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def _area(points) -> float:
    total = 0.0
    for i in range(len(points)):
        (x0, y0), (x1, y1) = points[i], points[(i + 1) % len(points)]
        total += x0 * y1 - x1 * y0
    return total / 2.0


# A piece thinner than this about its own centroid is not trusted to contain
# that centroid once rounding is allowed for, and its cell stays uncertified.
PIECE_MARGIN = 1e-11


def _centroid(points):
    """The centroid of a convex polygon, by the usual formula."""
    area = _area(points)
    cx = cy = 0.0
    for i in range(len(points)):
        (x0, y0), (x1, y1) = points[i], points[(i + 1) % len(points)]
        weight = x0 * y1 - x1 * y0
        cx += (x0 + x1) * weight
        cy += (y0 + y1) * weight
    return cx / (6.0 * area), cy / (6.0 * area)


def _depth(points, x: float, y: float) -> float:
    """How far inside a convex polygon a point is: negative if it is outside."""
    margin = math.inf
    for i in range(len(points)):
        (x0, y0), (x1, y1) = points[i], points[(i + 1) % len(points)]
        length = math.hypot(x1 - x0, y1 - y0)
        if length == 0.0:
            continue
        margin = min(margin, ((x1 - x0) * (y - y0) - (y1 - y0) * (x - x0)) / length)
    return margin


def free_pieces(square, polygons):
    """Cut what is free of a convex region into convex pieces.

    Taking a convex polygon K out of a convex region leaves, for each edge of
    K in turn, the part of what remains that is on the outer side of that
    edge. Each such part is convex, they cover everything outside K, and what
    is left at the end is inside K. Doing that for every polygon in turn
    leaves convex pieces whose union is the region less all the polygons.

    Returns one `(x, y, reach)` per piece: its centroid and the distance
    within which every point of the piece lies from it. A piece is convex and
    free, so the straight segment from its centroid to any of its points is
    free, and `reach` bounds a geodesic distance and not only a Euclidean
    one. Returns None when some piece is too thin to be trusted, and an empty
    list when nothing of the region is free.
    """
    pieces = [list(square)]
    for polygon in polygons:
        edges = [
            ((float(a[0]), float(a[1])), (float(b[0]), float(b[1])))
            for a, b in polygon.edges()
        ]
        kept = []
        for piece in pieces:
            rest = piece
            for a, b in edges:
                outer = _clip(rest, a, b, keep_left=False)
                if len(outer) >= 3 and _area(outer) > 0.0:
                    kept.append(outer)
                rest = _clip(rest, a, b, keep_left=True)
                if len(rest) < 3:
                    break
        pieces = kept
    out = []
    for piece in pieces:
        cx, cy = _centroid(piece)
        if not _depth(piece, cx, cy) >= PIECE_MARGIN:
            # A piece a few millionths across and some units from the origin
            # loses most of its figures to cancellation in the formula above,
            # and the point that comes out can lie beside the piece. Taken
            # about one of the piece's own corners there is nothing to cancel.
            # The first form is still tried first, because every bound on
            # record was computed with it and this leaves each of them as it
            # was: only a cell that would otherwise go uncertified gets here.
            ox, oy = piece[0]
            local = [(x - ox, y - oy) for x, y in piece]
            if not _area(local) > 0.0:
                return None
            cx, cy = _centroid(local)
            cx, cy = cx + ox, cy + oy
            if not _depth(piece, cx, cy) >= PIECE_MARGIN:
                return None
        reach = max(math.hypot(x - cx, y - cy) for x, y in piece) + 1e-9
        out.append((cx, cy, reach))
    return out


def _reaches(polygon, x: float, y: float, reach: float) -> bool:
    """Whether a convex polygon comes within `reach` of a point."""
    inside = True
    nearest = math.inf
    for a, b in polygon.edges():
        ex, ey = float(b[0]) - float(a[0]), float(b[1]) - float(a[1])
        if ex * (y - float(a[1])) - ey * (x - float(a[0])) < 0.0:
            inside = False
        t = ((x - float(a[0])) * ex + (y - float(a[1])) * ey) / (ex * ex + ey * ey)
        t = min(1.0, max(0.0, t))
        nearest = min(
            nearest, math.hypot(x - (float(a[0]) + t * ex), y - (float(a[1]) + t * ey))
        )
    return inside or nearest <= reach


def touching_pairs(polygons, within: float = 1e-7):
    """Pairs of polygons that touch without overlapping.

    Two convex polygons overlap when a corner of one is strictly inside the
    other or two of their edges cross. A pair that does neither and still
    comes within `within` of one another shares a boundary and nothing else,
    which leaves a free passage of no width between them.
    """
    from legible_motion_bench.geometry import segment_segment_distance

    def strictly_inside(point, polygon):
        return all(
            (float(b[0]) - float(a[0])) * (point[1] - float(a[1]))
            - (float(b[1]) - float(a[1])) * (point[0] - float(a[0])) > 1e-12
            for a, b in polygon.edges()
        )

    def cross(a, b, c, d):
        def turn(p, q, r):
            return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return (
            turn(a, b, c) * turn(a, b, d) < 0.0 and turn(c, d, a) * turn(c, d, b) < 0.0
        )

    out = set()
    for i, first in enumerate(polygons):
        for j in range(i + 1, len(polygons)):
            second = polygons[j]
            overlap = (
                any(strictly_inside(v, second) for v in first.vertices)
                or any(strictly_inside(v, first) for v in second.vertices)
                or any(
                    cross(a, b, c, d)
                    for a, b in first.edges() for c, d in second.edges()
                )
            )
            if overlap:
                continue
            gap = min(
                segment_segment_distance(a, b, c, d)
                for a, b in first.edges() for c, d in second.edges()
            )
            if gap <= within:
                out.add((i, j))
    return out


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

    # Whatever none of the three arguments settles is cut into convex pieces.
    # There are few such cells, so each is done on its own in plain arithmetic.
    pieces = {}
    left_over = np.argwhere(kind == UNCERTIFIED)
    if len(left_over):
        touching = touching_pairs(polygons)
        reach = radius * (1.0 + 2e-6) + 1e-9
        # A little more than the cell, so that a sliver of free space lying
        # along the cell's own boundary is cut wide enough to be seen.
        half = grid / 2.0 * (1.0 + 1e-6) + 1e-9
        for row, col in left_over:
            x, y = float(px[row, col]), float(py[row, col])
            near = [i for i, polygon in enumerate(polygons) if _reaches(polygon, x, y, reach)]
            if any((i, j) in touching for i in near for j in near):
                continue
            square = [
                (x - half, y - half), (x + half, y - half),
                (x + half, y + half), (x - half, y + half),
            ]
            found = free_pieces(square, [polygons[i] for i in near])
            if found is None:
                continue
            if not found:
                kind[row, col] = DEAD
                continue
            pieces[(int(row), int(col))] = found
            kind[row, col] = PIECES
            detour[row, col] = 0.0
            rep_x[row, col], rep_y[row, col] = found[0][0], found[0][1]

    for index, (v, _reach) in enumerate(vertices):
        here = (kind == STAR) & (star_vertex == index)
        rep_x = np.where(here, v[0], rep_x)
        rep_y = np.where(here, v[1], rep_y)
    star_vertex = np.where(kind == STAR, star_vertex, -1)
    return CellCover(
        kind, detour, rep_x, rep_y, star_vertex,
        tuple(v for v, _reach in vertices), centre_free, pieces,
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


def _piece_costs(cover, polygons, index, wanted):
    """Exact cost-to-go from every piece's centroid, for the cells cut in pieces.

    These are few and sit against obstacle boundaries, so each distance is
    asked of the vendored index, which decides every grazing case exactly. A
    cell with a centroid that turns out not to be free, which rounding could
    in principle produce, is handed back to the fallback.
    """
    from legible_motion_bench.costs import UnreachableGoal

    out = {}
    for cell, found in list(cover.pieces.items()):
        rows = []
        for x, y, reach in found:
            if any(polygon.contains_interior((x, y)) for polygon in polygons):
                rows = None
                break
            costs = {}
            for target in wanted:
                try:
                    costs[target] = index.cost_to((x, y), target)
                except UnreachableGoal:
                    costs[target] = math.inf
            rows.append((reach, costs))
        if rows is None:
            cover.kind[cell] = UNCERTIFIED
            cover.detour[cell] = np.inf
            del cover.pieces[cell]
            continue
        out[cell] = rows
    return out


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
    motion_pieces = (
        _piece_costs(motion_cover, blockers, motion_index, wanted) if blockers else {}
    )
    motion = _costs_at_representatives(
        motion_cover, blockers, motion_index, targets, wanted, progress
    )
    to_start, to_goal = motion[start].copy(), motion[goal].copy()
    # A cell cut in pieces has spent at least what its nearest piece has, and
    # each piece at least its centroid's distance less its own reach.
    for cell, rows in motion_pieces.items():
        to_start[cell] = min(costs[start] - reach for reach, costs in rows)
        to_goal[cell] = min(costs[goal] - reach for reach, costs in rows)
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
        belief_pieces = {}
    elif blockers == obstacles:
        near = motion_cover.kind != CLEAR
        detour = motion_detour
        seen = motion
        belief_pieces = motion_pieces
    else:
        belief_cover = classify_cells(mesh_x, mesh_y, obstacles, grid)
        belief_pieces = (
            _piece_costs(belief_cover, obstacles, index, goal_positions)
            if obstacles else {}
        )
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
    # A cell cut in pieces is bounded piece by piece and takes the largest
    # bound among them. Stored as log odds with no detour left to apply, which
    # is the same number `belief_bound` would otherwise compute.
    if terms:
        for cell, rows in belief_pieces.items():
            worst = math.inf
            for reach, costs in rows:
                if not all(math.isfinite(costs[g.position]) for g in scenario.goals):
                    continue
                own_here = baseline[true_goal] - costs[true_position]
                parts = [
                    math.log(prior[g.id] / prior[true_goal])
                    + observer.beta * ((baseline[g.id] - costs[g.position]) - own_here)
                    for g in scenario.goals if g.id != true_goal
                ]
                top = max(parts)
                here = top + math.log(sum(math.exp(v - top) for v in parts))
                worst = min(worst, here - 2.0 * observer.beta * reach)
            log_odds[cell] = worst
            detour[cell] = 0.0 if math.isfinite(worst) else np.inf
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
            if vertex in seen:
                continue
            seen.add(vertex)
            # A corner of one convex piece that lies inside another is not in
            # free space. No shortest path turns at it and nothing sees it, so
            # it is not a node.
            if any(other.contains_interior(vertex) for other in obstacles):
                continue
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
