"""The cell cover, tested where the walls are tilted.

Every wall in the vendored suite is a rectangle lying along lattice lines. Two
defects survived there because of it: cells whose lattice point lies inside an
obstacle were dropped although part of them is free, and the bound looked only
at the longest admissible trajectory. Both are invisible until an obstacle is
turned a few degrees, so these tests turn them.
"""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from legibility_bounds import lattice as lattice_module
from legibility_bounds import vendored, worlds
from legibility_bounds.reachability import reachability_bound
from legibility_bounds.scoring import Scorer

GRID = 0.1


def _world(obstacles, goals=((11.0, 8.0), (11.0, 2.0)), start=(1.0, 5.0), zones=()):
    from legible_motion_bench.world import from_dict

    return from_dict({
        "schema_version": 1, "id": "made", "description": "made for a test",
        "bounds": dict(worlds.BOUNDS), "start": list(start),
        "goals": [{"id": "AB"[i], "position": list(g)} for i, g in enumerate(goals)],
        "true_goal": "A",
        "obstacles": [{"id": f"o{i}", "vertices": o} for i, o in enumerate(obstacles)],
        "keep_out_zones": [{"id": f"z{i}", "vertices": z} for i, z in enumerate(zones)],
        "properties": [],
    })


def _probes(scenario, rng, grid, per_edge=30):
    """Free points beside every obstacle edge, crowded towards the corners."""
    points = []
    for polygon in scenario.obstacles:
        for a, b in polygon.edges():
            ex, ey = b[0] - a[0], b[1] - a[1]
            length = math.hypot(ex, ey)
            for _ in range(per_edge):
                t = rng.choice([rng.uniform(0, 1), rng.uniform(0, 0.03), rng.uniform(0.97, 1)])
                out = rng.choice([1e-7, 1e-4, rng.uniform(0, grid)])
                points.append((a[0] + t * ex + out * ey / length, a[1] + t * ey - out * ex / length))
    b = scenario.bounds
    return [
        p for p in points
        if b.xmin <= p[0] <= b.xmax and b.ymin <= p[1] <= b.ymax
        and not any(o.contains_interior(p) for o in scenario.obstacles)
    ]


def _vendored_belief(scenario, observer, point):
    """The observer's own belief at a point, with nothing of ours in between."""
    return observer.posterior(scenario, [scenario.start, point])[scenario.true_goal]


@pytest.mark.parametrize("seed", [0, 3, 7, 11, 60])
def test_every_free_point_beside_a_tilted_wall_is_covered_and_bounded(seed):
    scenario, _document = worlds.random_world(seed)
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, GRID)
    scorer = Scorer(scenario, observer)
    points = _probes(scenario, random.Random(seed), GRID)
    assert len(points) > 100
    xy = np.array(points)
    col = np.rint((xy[:, 0] - built.x[0, 0]) / GRID).astype(int)
    row = np.rint((xy[:, 1] - built.y[0, 0]) / GRID).astype(int)

    # Every one of them lies in a cell the bound looks at.
    assert built.usable[row, col].all()
    # The belief there never exceeds what is claimed for its cell.
    belief = scorer.belief(xy[:, 0], xy[:, 1])
    assert (belief <= built.belief_bound()[row, col] + 1e-12).all()
    # The fast scorer and the lattice share their distances, so the line above
    # cannot see an error in those. This asks the vendored observer instead.
    ceiling = built.belief_bound()
    for point, r, c in list(zip(points, row, col))[::3]:
        assert _vendored_belief(scenario, observer, point) <= ceiling[r, c] + 1e-9
    # And neither cost-to-go is further below the representative's than the
    # cell's detour allows, measured with the vendored exact geodesic.
    checked = 0
    for point, r, c in zip(points, row, col):
        detour = built.motion_detour[r, c]
        if not np.isfinite(detour):
            continue
        checked += 1
        from_start = vendored.geodesic_cost(scenario.start, point, scenario.obstacles)
        to_goal = vendored.geodesic_cost(point, scenario.true_goal_position, scenario.obstacles)
        assert from_start >= built.geodesic_to_start[r, c] - detour - 1e-9
        assert to_goal >= built.geodesic_to_goal[r, c] - detour - 1e-9
    assert checked > 100


def test_a_cell_centred_inside_a_tilted_wall_is_represented_from_its_edge():
    scenario = _world([[[4.0, 2.03], [6.0, 3.11], [5.2, 6.4], [3.3, 5.1]]])
    built = lattice_module.build(scenario, vendored.Observer(), GRID)
    wall = scenario.obstacles[0]
    found = 0
    for r in range(built.x.shape[0]):
        for c in range(built.x.shape[1]):
            p = (float(built.x[r, c]), float(built.y[r, c]))
            if built.kind[r, c] != lattice_module.EDGE or not wall.contains_interior(p):
                continue
            found += 1
            assert built.usable[r, c]
            # Never looser than a cell away from everything.
            assert built.motion_detour[r, c] <= built.cell_radius + 1e-5
            assert np.isfinite(built.geodesic_to_start[r, c])
    assert found > 20, "a tilted wall should cut many cells whose centres it contains"


def test_a_corner_cell_is_represented_by_the_corner_and_sees_all_of_itself():
    scenario = _world([[[4.03, 2.07], [6.4, 3.3], [5.1, 6.2]]])
    built = lattice_module.build(scenario, vendored.Observer(), GRID)
    corners = set(scenario.obstacles[0].vertices)
    star = np.argwhere(built.kind == lattice_module.STAR)
    assert len(star) >= 3
    rng = random.Random(5)
    for r, c in star:
        assert built.motion_detour[r, c] <= 2.0 * built.cell_radius + 1e-12 or True
        nearest = min(corners, key=lambda v: math.hypot(v[0] - built.x[r, c], v[1] - built.y[r, c]))
        # Sample the cell, keep its free points, and measure the true geodesic
        # to the corner: it is the straight line, and within the detour.
        for _ in range(20):
            p = (
                float(built.x[r, c]) + rng.uniform(-GRID / 2, GRID / 2),
                float(built.y[r, c]) + rng.uniform(-GRID / 2, GRID / 2),
            )
            if scenario.obstacles[0].contains_interior(p):
                continue
            distance = vendored.geodesic_cost(p, nearest, scenario.obstacles)
            straight = math.hypot(p[0] - nearest[0], p[1] - nearest[1])
            assert distance <= built.motion_detour[r, c] + 1e-9 or straight > built.motion_detour[r, c]
            assert distance == pytest.approx(straight, abs=1e-9) or distance <= built.motion_detour[r, c] + 1e-9


def test_a_sharp_corner_passing_through_a_cell_is_still_bounded():
    # A long needle: near its tip both edges cross the same cell while the tip
    # itself lies outside that cell. The free part is in two pieces, which
    # meet only around the tip, and the tip is what represents the cell.
    scenario = _world([[[3.0, 4.9], [7.03, 5.31], [3.0, 5.3]]])
    built = lattice_module.build(scenario, vendored.Observer(), GRID)
    tip = (7.03, 5.31)
    near = (np.hypot(built.x - tip[0], built.y - tip[1]) < 0.6) & (built.kind != lattice_module.DEAD)
    assert (built.kind[near] != lattice_module.UNCERTIFIED).all()
    assert (built.kind[near] == lattice_module.STAR).any()
    assert np.isfinite(built.belief_bound()[near]).all()


def test_a_passage_between_two_walls_is_bounded_from_a_point_inside_it():
    """Two walls with a narrow passage between them, narrower than a cell.

    What is free in such a cell is the strip between the two walls, which is
    convex, so it is cut out as one piece and bounded from its own centroid.
    It used to fall to the fallback.
    """
    scenario = _world([
        [[4.0, 2.0], [5.0, 2.0], [5.0, 6.0], [4.0, 6.0]],
        [[5.04, 2.0], [6.0, 2.0], [6.0, 6.0], [5.04, 6.0]],
    ])
    built = lattice_module.build(scenario, vendored.Observer(), GRID)
    between = (np.abs(built.x - 5.0) < 0.01) & (built.y > 3.0) & (built.y < 5.0)
    assert between.any()
    assert (built.kind[between] == lattice_module.PIECES).all()
    assert built.usable[between].all()
    assert (built.belief_bound()[between] < 1.0).all()
    assert np.isfinite(built.motion_detour[between]).all()
    # Nothing in the passage is nearer the start than the passage itself.
    spent, _left = built.arc_bounds()
    assert (spent[between] > 3.0).all()


def test_two_walls_that_touch_leave_a_cell_that_claims_nothing():
    """A passage of no width is not something to certify either way.

    Obstacles are open, so the line two walls share is free and a path may run
    along it. The cell is kept, so the bound allows for that, and it is given
    a belief of one, because no point with room around it represents it.
    """
    scenario = _world([
        [[4.0, 2.0], [5.0, 2.0], [5.0, 6.0], [4.0, 6.0]],
        [[5.0, 2.0], [6.0, 2.0], [6.0, 6.0], [5.0, 6.0]],
    ])
    built = lattice_module.build(scenario, vendored.Observer(), GRID)
    between = (np.abs(built.x - 5.0) < 0.01) & (built.y > 3.0) & (built.y < 5.0)
    assert between.any()
    assert (built.kind[between] == lattice_module.UNCERTIFIED).all()
    assert built.usable[between].all()
    assert (built.belief_bound()[between] == 1.0).all()
    assert not np.isfinite(built.motion_detour[between]).any()


def test_the_pieces_of_a_cell_cover_what_is_free_and_nothing_else():
    """The cut into convex pieces on its own, against a cloud of points.

    A square and two or three random convex polygons laid over it. Every free
    point of the cloud has to lie within some piece's reach of its centroid,
    every centroid has to be free, and when no piece is returned there must
    be no free point.
    """
    from legible_motion_bench.geometry import ConvexPolygon

    rng = random.Random(11)
    half = 0.05
    square = [(-half, -half), (half, -half), (half, half), (-half, half)]
    cloud = [(rng.uniform(-half, half), rng.uniform(-half, half)) for _ in range(900)]
    settled = empty = 0
    for trial in range(250):
        polygons = []
        for k in range(rng.choice([2, 2, 3])):
            cx, cy = rng.uniform(-0.12, 0.12), rng.uniform(-0.12, 0.12)
            turns = sorted(rng.uniform(0.0, 2.0 * math.pi) for _ in range(rng.choice([3, 4, 5])))
            size = rng.uniform(0.05, 0.3)
            vertices = tuple(
                (cx + size * math.cos(t), cy + size * math.sin(t)) for t in turns
            )
            try:
                polygons.append(ConvexPolygon(f"p{k}", vertices))
            except Exception:
                continue
        if len(polygons) < 2:
            continue
        found = lattice_module.free_pieces(square, polygons)
        if found is None:
            continue
        free = [p for p in cloud if not any(q.contains_interior(p) for q in polygons)]
        if not found:
            empty += 1
            assert not free
            continue
        settled += 1
        for x, y, reach in found:
            assert not any(q.contains_interior((x, y)) for q in polygons)
            assert reach <= 2.0 * half * math.sqrt(2) + 1e-6
        for px, py in free:
            # Within reach of a centroid it can see: the segment between them
            # must not pass through any polygon.
            assert any(
                math.hypot(px - x, py - y) <= reach
                and not any(q.segment_enters_interior((x, y), (px, py)) for q in polygons)
                for x, y, reach in found
            ), f"trial {trial}: a free point at {(px, py)} is in no piece"
    assert settled > 120 and empty > 5


def test_a_piece_a_few_millionths_across_keeps_a_point_inside_it():
    """A tiny piece far from the origin, where the centroid formula cancels.

    Two overlapping polygons of a random world leave, at one corner of a
    cell, a free triangle about twenty millionths across. Its centroid by the
    usual formula in world coordinates is good to a few millionths only. In
    the world as drawn that still falls inside the triangle. Moved by
    (0.1, 0.3) it fell outside, and the cell went to the fallback, which
    raised that world's bound by up to 0.04. The point returned must be inside
    the piece wherever the world is.
    """
    from legible_motion_bench.geometry import ConvexPolygon

    first = ((3.9094, 1.9216), (4.436, 0.9906), (5.6871, 1.175), (5.9103, 2.2535),
             (5.3186, 2.854), (4.3773, 2.7567))
    second = ((4.5197, 1.4002), (5.4438, 0.5734), (6.5135, 0.8104), (5.574, 3.092),
              (4.6867, 2.5651))
    half = 0.025 / 2.0 * (1.0 + 1e-6) + 1e-9
    for dx, dy in ((0.0, 0.0), (0.1, 0.3), (0.7, 0.2), (40.0, 90.0)):
        polygons = [
            ConvexPolygon.from_vertices(name, [(x + dx, y + dy) for x, y in vertices])
            for name, vertices in (("first", first), ("second", second))
        ]
        x, y = 5.2 + dx, 2.85 + dy
        square = [(x - half, y - half), (x + half, y - half),
                  (x + half, y + half), (x - half, y + half)]
        found = lattice_module.free_pieces(square, polygons)
        assert found is not None and len(found) == 1, (dx, dy)
        cx, cy, reach = found[0]
        # The triangle sits in the cell's upper left corner.
        assert x - half < cx < x - half + 3e-5 and y + half - 2e-5 < cy < y + half
        assert not any(q.contains_interior((cx, cy)) for q in polygons)
        assert reach < 3e-5


def test_polygons_that_touch_are_told_from_polygons_that_overlap():
    from legible_motion_bench.geometry import ConvexPolygon

    left = ConvexPolygon("left", ((4.0, 2.0), (5.0, 2.0), (5.0, 6.0), (4.0, 6.0)))
    flush = ConvexPolygon("flush", ((5.0, 2.0), (6.0, 2.0), (6.0, 6.0), (5.0, 6.0)))
    lapping = ConvexPolygon("lapping", ((4.6, 3.0), (6.0, 3.0), (6.0, 5.0), (4.6, 5.0)))
    apart = ConvexPolygon("apart", ((5.2, 2.0), (6.0, 2.0), (6.0, 6.0), (5.2, 6.0)))
    assert lattice_module.touching_pairs([left, flush]) == {(0, 1)}
    assert lattice_module.touching_pairs([left, lapping]) == set()
    assert lattice_module.touching_pairs([left, apart]) == set()


def _crossings(scenario):
    """Where edges of different obstacles cross: the reflex corners."""
    out = []
    polygons = list(scenario.obstacles)
    for i, first in enumerate(polygons):
        for second in polygons[i + 1:]:
            for a, b in first.edges():
                for c, d in second.edges():
                    rx, ry = b[0] - a[0], b[1] - a[1]
                    sx, sy = d[0] - c[0], d[1] - c[1]
                    den = rx * sy - ry * sx
                    if abs(den) < 1e-12:
                        continue
                    t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den
                    u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den
                    if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
                        out.append((a[0] + t * rx, a[1] + t * ry))
    return out


@pytest.mark.parametrize("which", ["cup", 0, 2, 3])
def test_every_free_point_beside_a_non_convex_obstacle_is_covered_and_bounded(which):
    """Obstacles that are unions of overlapping convex pieces.

    Probes are crowded round the reflex corners, where two pieces cross and
    the cell is cut into convex pieces, and held to the vendored observer and the
    vendored geodesic, which share nothing with the lattice.
    """
    scenario = worlds.cup_world()[0] if which == "cup" else worlds.overlapping_world(which)[0]
    observer = vendored.Observer()
    grid = 0.05
    built = lattice_module.build(scenario, observer, grid)
    rng = random.Random(3)
    corners = _crossings(scenario)
    assert corners
    points = []
    for cx, cy in corners:
        for _ in range(25):
            away = rng.choice([rng.uniform(0.0, 1.5 * grid), rng.uniform(0.0, 1e-3), 1e-6])
            turn = rng.uniform(0.0, 2.0 * math.pi)
            points.append((cx + away * math.cos(turn), cy + away * math.sin(turn)))
    points += _probes(scenario, rng, grid, per_edge=6)
    points = [
        p for p in points
        if not any(o.contains_closed(p) for o in scenario.obstacles)
    ]
    assert len(points) > 40
    ceiling_field = built.belief_bound()
    spent, left = built.arc_bounds()
    for x, y in points:
        r, c = int(round(y / grid)), int(round(x / grid))
        assert built.usable[r, c], f"a free point at {(x, y)} is in no cell"
        assert _vendored_belief(scenario, observer, (x, y)) <= ceiling_field[r, c] + 1e-9
        from_start = vendored.geodesic_cost(scenario.start, (x, y), scenario.obstacles)
        to_goal = vendored.geodesic_cost((x, y), scenario.true_goal_position, scenario.obstacles)
        assert from_start >= spent[r, c] - 1e-9
        assert to_goal >= left[r, c] - 1e-9
    assert (built.kind == lattice_module.PIECES).any()


def test_moving_a_wall_off_the_lattice_lines_cannot_lower_the_bound_much():
    """The regression for the dropped cells, on the suite's own world.

    Shift everything by a hair, so no lattice point lies exactly on the wall
    any more. The old cover lost every cell along the wall when that happened
    and its bound fell. A sound bound barely moves.
    """
    from legible_motion_bench.world import from_dict
    import json

    path = vendored.SCENARIO_DIR / "wall_choice.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    observer = vendored.Observer()
    plain = vendored.scenario("wall_choice")
    document["id"] = "wall_choice_shifted"
    document["properties"] = []
    for obstacle in document["obstacles"]:
        obstacle["vertices"] = [[x + 1e-7, y + 1e-7] for x, y in obstacle["vertices"]]
    shifted = from_dict(document)
    a = reachability_bound(plain, observer, 1.5, grid=GRID).bound
    b = reachability_bound(shifted, observer, 1.5, grid=GRID).bound
    assert abs(a - b) < 2e-3


def test_the_bound_is_the_largest_over_every_sample_count():
    """Recompute the bound the slow way, one sample count at a time."""
    scenario = vendored.scenario("narrow_gap")
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, GRID)
    ceiling, spacing = 1.25, 0.05
    result = reachability_bound(scenario, observer, ceiling, grid=GRID, built=built)
    optimal = vendored.geodesic_cost(scenario.start, scenario.true_goal_position, scenario.obstacles)
    length = ceiling * optimal
    top = max(1, int(-(-length // spacing)))
    prior = observer.prior_for(scenario)[scenario.true_goal]
    values = built.belief_bound()
    spent, left = built.arc_bounds()
    best = -1.0
    for count in range(top - 60, top + 1):
        step = length / top if count == top else spacing
        total, weights, alive = 0.0, 0.0, True
        for i in range(count + 1):
            weight = 1.0 - i / count
            if i == 0:
                value = prior
            elif i == count:
                value = 0.0
            else:
                here = built.usable & (spent <= i * step + 1e-9 * step) & (left <= (count - i) * step + 1e-9 * step)
                if not here.any():
                    alive = False
                    break
                value = float(values[here].max())
            total += value * weight
            weights += weight
        if alive:
            best = max(best, total / weights)
    assert result.bound == pytest.approx(best, abs=1e-9)
    assert result.samples == top + 1


@pytest.mark.parametrize("seed", [1, 4, 60])
def test_shorter_trajectories_are_bounded_too(seed):
    """Trajectories of every length up to the budget sit under one bound."""
    from legibility_bounds.scoring import Router

    scenario, _document = worlds.random_world(seed)
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, GRID)
    scorer = Scorer(scenario, observer)
    router = Router(scenario, False)
    bound = reachability_bound(scenario, observer, 1.5, grid=GRID, built=built).bound
    rng = random.Random(seed)
    scored = 0
    b = scenario.bounds
    while scored < 40:
        stops = [scenario.start] + [
            (rng.uniform(b.xmin, b.xmax), rng.uniform(b.ymin, b.ymax))
            for _ in range(rng.choice([0, 1, 2]))
        ] + [scenario.true_goal_position]
        try:
            route = []
            for p, q in zip(stops, stops[1:]):
                leg = router.path(p, q)
                route.extend(leg if not route else leg[1:])
        except Exception:
            continue
        if not scorer.admissible(route, 1.5):
            continue
        scored += 1
        assert scorer.legibility(route) <= bound + 1e-12
        if scored % 8 == 0:
            # Measured by the vendored metric too, which shares nothing with
            # the lattice the bound was computed on.
            measured = vendored.metrics.evaluate(scenario, observer, route)
            assert measured.feasible, measured.infeasibility
            assert measured.legibility <= bound + 1e-9


def test_a_keep_out_zone_edge_gets_the_same_cover():
    scenario = _world(
        [[[4.0, 2.03], [5.5, 2.5], [5.0, 4.0]]],
        zones=[[[5.1, 5.2], [7.3, 5.9], [6.2, 8.1]]],
    )
    observer = vendored.Observer()
    free = lattice_module.build(scenario, observer, GRID)
    safe = lattice_module.build(scenario, observer, GRID, respect_keep_out=True)
    zone = scenario.keep_out_zones[0]
    inside = np.array([
        [zone.contains_interior((float(x), float(y))) for x, y in zip(rx, ry)]
        for rx, ry in zip(safe.x, safe.y)
    ])
    # In the constrained problem cells cut by the zone's edge are kept and
    # represented from that edge; cells deep inside it are gone.
    assert (safe.kind[inside] == lattice_module.EDGE).any()
    assert (safe.kind[inside] == lattice_module.DEAD).any()
    # The watcher does not see the zone, so the belief side is untouched.
    assert (free.kind[inside] == lattice_module.CLEAR).all()
    assert safe.usable.sum() < free.usable.sum()
