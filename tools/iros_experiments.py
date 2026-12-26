"""The experiments behind the conference paper, one subcommand each.

    python tools/iros_experiments.py suite      the eight designed worlds
    python tools/iros_experiments.py safety     certified price of a keep-out zone
    python tools/iros_experiments.py refine     the bound against lattice spacing
    python tools/iros_experiments.py random     random worlds with tilted obstacles
    python tools/iros_experiments.py zones      random worlds with a keep-out zone
    python tools/iros_experiments.py observers  other observers and coefficients
    python tools/iros_experiments.py ablate     what the two corrections are worth

Each writes one record under results/iros/. Every number in the paper is
generated from those records by tools/build_iros_tables.py and none is typed.

Two things are the same in every experiment. The upper end of an interval is
the reachability bound. The lower end is a trajectory that exists, is checked
admissible with the exact predicates, and is measured by the vendored metric.
A run stops with a non-zero status if any trajectory it scored exceeds the
bound claimed against it.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from legibility_bounds import lattice as lattice_module  # noqa: E402
from legibility_bounds import planned, vendored, worlds  # noqa: E402
from legibility_bounds.reachability import BoundError, reachability_bound  # noqa: E402
from legibility_bounds.scoring import (  # noqa: E402
    Router, Scorer, ScoringError, grown, router_with_crossings, sealed,
)

from legible_motion_bench.planners.legible import LegiblePlanner  # noqa: E402
from legible_motion_bench.planners.base import PlannerError  # noqa: E402

OUT = ROOT / "results" / "iros"
SUITE_CEILINGS = (1.05, 1.1, 1.25, 1.5)
RANDOM_CEILINGS = (1.1, 1.25, 1.5)


def write(name, record):
    OUT.mkdir(parents=True, exist_ok=True)
    record = {"geometry_commit": vendored.PINNED_COMMIT, **record}
    (OUT / name).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    if not name.startswith(("random_", "zones_", "ablate")):
        print(f"written to {OUT / name}", flush=True)


def compass_search(scenario, observer, ceiling, budget, respect=False, waypoints=3, restarts=3):
    """The vendored local search, made usable where walls are tilted.

    Its shortest-path seed runs flush along obstacle edges, where a sample can
    land a rounding error inside and the vendored metric then refuses the
    whole trajectory. So it plans around the obstacles enlarged by a part in a
    million, and its candidates are valued by the vectorised scorer on the
    real world. What is reported is the vendored metric's measurement of the
    trajectory it returns.
    """
    scorer = Scorer(scenario, observer)
    enlarged = dataclasses.replace(
        scenario,
        obstacles=grown(scenario.obstacles),
        keep_out_zones=grown(scenario.keep_out_zones),
    )
    metrics = vendored.metrics
    original = metrics.legibility_and_time_to_confidence

    def fast(_scenario, _observer, samples, speed, threshold):
        points = np.array(samples)
        try:
            belief = scorer.belief(points[:, 0], points[:, 1])
        except ScoringError:
            return 0.0, None, 1.0
        weight = 1.0 - np.arange(len(points)) / (len(points) - 1)
        return float((belief * weight).sum() / weight.sum()), None, 1.0

    metrics.legibility_and_time_to_confidence = fast
    try:
        plan = LegiblePlanner(
            waypoints=waypoints, budget=budget, restarts=restarts, cost_budget=ceiling,
            respect_keep_out=respect, observer=observer,
        ).plan(enlarged)
    except PlannerError:
        return None, 0
    finally:
        metrics.legibility_and_time_to_confidence = original
    if not scorer.admissible(plan.points, ceiling, respect):
        return None, plan.settings["evaluations"]
    scored = metrics.evaluate(scenario, observer, plan.points)
    # Kept for the one caller that draws the trajectory and not only its score.
    compass_search.last_points = tuple(plan.points)
    return scored.legibility, plan.settings["evaluations"]


def random_routes(scenario, scorer, router, ceiling, count, seed, respect=False):
    """Admissible trajectories nobody optimised, each with its exact score."""
    rng = random.Random(seed)
    b = scenario.bounds
    scores = []
    for _ in range(count):
        for _attempt in range(20):
            stops = [scenario.start]
            for _k in range(rng.choice([1, 2, 3])):
                stops.append((rng.uniform(b.xmin, b.xmax), rng.uniform(b.ymin, b.ymax)))
            stops.append(scenario.true_goal_position)
            try:
                route = []
                for p, q in zip(stops, stops[1:]):
                    leg = router.path(p, q)
                    route.extend(leg if not route else leg[1:])
            except ScoringError:
                continue
            found = planned.from_route(
                scenario, scorer.observer, ceiling, route, respect, scorer=scorer,
                measure=False,
            )
            if found is not None:
                scores.append(found[0])
                break
    return scores


def shortest_score(scenario, scorer, router):
    return scorer.legibility(router.path(scenario.start, scenario.true_goal_position))


def designed(name):
    """A designed world, with any wall that reaches the world's edge sealed."""
    return sealed(vendored.scenario(name))


def cmd_suite(args):
    observer = vendored.Observer()
    old = json.loads((ROOT / "results" / "suite_bounds.json").read_text())
    before_all = {(r["scenario"], r["ceiling"]): r for r in old["rows"]}
    rows = []
    for name in sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json")):
        scenario = designed(name)
        started = time.perf_counter()
        built = lattice_module.build(scenario, observer, args.grid)
        build_seconds = time.perf_counter() - started
        scorer = Scorer(scenario, observer)
        base = shortest_score(scenario, scorer, Router(scenario, False))
        for ceiling in SUITE_CEILINGS:
            started = time.perf_counter()
            bound = reachability_bound(scenario, observer, ceiling, grid=args.grid, built=built)
            bound_seconds = time.perf_counter() - started
            before = before_all[(name, ceiling)]
            started = time.perf_counter()
            found = planned.best(
                scenario, observer, ceiling, built, polish_evaluations=args.polish
            )
            witness_seconds = time.perf_counter() - started
            search, _evaluations = compass_search(scenario, observer, ceiling, args.search)
            search = base if search is None else max(search, base)
            achieved = max(search, found.legibility if found else 0.0)
            row = {
                "scenario": name, "ceiling": ceiling,
                "has_obstacles": bool(scenario.obstacles),
                "shortest": base,
                "search": search,
                "old_achieved": before["achieved"], "old_bound": before["bound"],
                "planned": None if found is None else found.legibility,
                "retraced": None if found is None else found.retraced_share,
                "achieved": achieved,
                "source": "planned" if found and found.legibility >= search else "search",
                "bound": bound.bound, "gap": bound.bound - achieved,
                "samples": bound.samples, "binding_samples": bound.binding_samples,
                "weight_from_band": bound.weight_from_band,
                "uncertified_cells": bound.uncertified_cells,
                "build_seconds": build_seconds, "bound_seconds": bound_seconds,
                "witness_seconds": witness_seconds,
            }
            rows.append(row)
            print(
                f"{name:<18}{ceiling:>6.2f}  search {search:.4f}  planned "
                f"{row['planned'] or 0:.4f}  bound {bound.bound:.4f}  gap {row['gap']:.4f}"
                f"  (was {before['achieved']:.4f} / {before['bound']:.4f})", flush=True,
            )
    broken = [r for r in rows if r["gap"] < 0]
    write("suite.json", {
        "observer": observer.name, "grid": args.grid, "search_budget": args.search,
        "polish": args.polish, "rows": rows, "violations": len(broken),
    })
    return 1 if broken else 0


def cmd_safety(args):
    observer = vendored.Observer()
    rows = []
    for name in sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json")):
        scenario = designed(name)
        if not scenario.keep_out_zones:
            continue
        free_built = lattice_module.build(scenario, observer, args.grid)
        safe_built = lattice_module.build(scenario, observer, args.grid, respect_keep_out=True)
        for ceiling in SUITE_CEILINGS:
            # The local search runs here too, around the enlarged blockers, so
            # that neither lower end can come from a trajectory that slips
            # through the passage of zero width where a zone touches a wall.
            free_search, _ = compass_search(scenario, observer, ceiling, args.search)
            safe_search, _ = compass_search(scenario, observer, ceiling, args.search, respect=True)
            rows.append(_price_row(
                scenario, observer, ceiling, args.grid, free_built, safe_built,
                {"free_achieved": free_search or 0.0, "safe_achieved": safe_search},
                args.polish,
            ))
    broken = [r for r in rows if r["violation"]]
    write("safety.json", {
        "observer": observer.name, "grid": args.grid,
        "search_budget": args.search, "rows": rows,
        "violations": len(broken),
    })
    return 1 if broken else 0


def cmd_fallback(args):
    """How many cells of each keep-out world take the bounds that need no representative.

    With the zones left open there are none, as the records of the designed
    worlds already say. With the zones closed to the robot, a cell that meets
    a zone and an obstacle where the two touch has no point that represents
    it, and this counts those cells.
    """
    observer = vendored.Observer()
    rows = []
    for name in sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json")):
        scenario = designed(name)
        if not scenario.keep_out_zones:
            continue
        free_built = lattice_module.build(scenario, observer, args.grid)
        safe_built = lattice_module.build(scenario, observer, args.grid, respect_keep_out=True)
        rows.append({
            "scenario": scenario.id,
            "free_uncertified_cells": int(free_built.uncertified_cells),
            "safe_uncertified_cells": int(safe_built.uncertified_cells),
        })
        print(rows[-1], flush=True)
    # The random worlds with a zone, at their own lattice.
    first, last = (int(v) for v in args.seeds.split(":"))
    random_rows = []
    for seed in range(first, last):
        scenario, _document = worlds.random_world(seed, keep_out=True)
        free_built = lattice_module.build(scenario, observer, args.random_grid)
        safe_built = lattice_module.build(scenario, observer, args.random_grid, respect_keep_out=True)
        random_rows.append({
            "scenario": scenario.id, "seed": seed,
            "free_uncertified_cells": int(free_built.uncertified_cells),
            "safe_uncertified_cells": int(safe_built.uncertified_cells),
        })
        print(random_rows[-1], flush=True)
    write("fallback.json", {
        "observer": observer.name, "grid": args.grid, "rows": rows,
        "random_grid": args.random_grid, "random_rows": random_rows,
    })
    return 0


def _price_row(scenario, observer, ceiling, grid, free_built, safe_built, before, polish):
    free_bound = reachability_bound(scenario, observer, ceiling, grid=grid, built=free_built)
    try:
        safe_bound = reachability_bound(
            scenario, observer, ceiling, grid=grid, built=safe_built, respect_keep_out=True
        ).bound
    except Exception:
        safe_bound = None  # no safe trajectory fits the budget at all
    free = planned.best(scenario, observer, ceiling, free_built, polish_evaluations=polish)
    safe = planned.best(
        scenario, observer, ceiling, safe_built, respect_keep_out=True,
        polish_evaluations=polish,
    ) if safe_bound is not None else None
    free_achieved = max(
        before["free_achieved"] if before else 0.0, free.legibility if free else 0.0
    )
    safe_values = [v for v in (
        before.get("safe_achieved") if before else None,
        safe.legibility if safe else None,
    ) if v is not None]
    safe_achieved = max(safe_values) if safe_values else None
    low = None if safe_bound is None else free_achieved - safe_bound
    row = {
        "scenario": scenario.id, "ceiling": ceiling,
        "free_achieved": free_achieved, "free_bound": free_bound.bound,
        "safe_achieved": safe_achieved, "safe_bound": safe_bound,
        # Which of the two ways of looking found each lower end.
        "free_planned": free.legibility if free else None,
        "free_search": before["free_achieved"] if before else None,
        "safe_planned": safe.legibility if safe else None,
        "safe_search": before.get("safe_achieved") if before else None,
        "free_planned_enters_zone": bool(free and free.keep_out_entries),
        "price_at_least": low if low is not None and low > 0 else None,
        "price_at_most": (
            None if safe_achieved is None else free_bound.bound - safe_achieved
        ),
        "violation": bool(
            free_achieved > free_bound.bound
            or (safe_achieved is not None and safe_bound is not None
                and safe_achieved > safe_bound)
        ),
    }
    print(
        f"{scenario.id:<18}{ceiling:>6.2f}  free {free_achieved:.4f}/{free_bound.bound:.4f}"
        f"  safe {safe_achieved if safe_achieved is not None else float('nan'):.4f}/"
        f"{safe_bound if safe_bound is not None else float('nan'):.4f}"
        f"  price at least {row['price_at_least'] or 0:.4f}", flush=True,
    )
    return row


SHIFT = (0.1, 0.3)


def moved(scenario, dx, dy):
    """The same world somewhere else: every coordinate shifted by one offset."""

    def at(p):
        return (p[0] + dx, p[1] + dy)

    def polygons(group):
        return tuple(
            vendored.ConvexPolygon.from_vertices(o.id, [at(v) for v in o.vertices])
            for o in group
        )

    b = scenario.bounds
    return dataclasses.replace(
        scenario,
        bounds=type(b)(b.xmin + dx, b.ymin + dy, b.xmax + dx, b.ymax + dy),
        start=at(scenario.start),
        goals=tuple(dataclasses.replace(g, position=at(g.position)) for g in scenario.goals),
        obstacles=polygons(scenario.obstacles),
        keep_out_zones=polygons(scenario.keep_out_zones),
        properties=(),
    )


def cmd_shift(args):
    """How far a bound moves when the whole world is moved.

    The lattice is anchored to the world's rectangle, so a world shifted by
    one offset is the same problem on the same cover, with every coordinate
    and so every rounding different. The bound's distances, exponentials and
    sums are plain double precision, and the difference between the two
    bounds is a measure of what that rounding is worth. Walls that reach the
    world's edge are sealed after the shift, as they are before any bound.
    """
    observer = vendored.Observer()
    first, last = (int(v) for v in args.seeds.split(":"))
    family = args.family
    if family == "designed":
        names = sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json"))
        raw = [(None, vendored.scenario(name)) for name in names]
        raw.append((None, worlds.cup_world()[0]))
        ceilings, grid, label = SUITE_CEILINGS, 0.0125, "shift_designed.json"
    elif family == "floor":
        raw = [(None, worlds.floor_plan()[0])]
        ceilings, grid, label = SUITE_CEILINGS, 0.025, "shift_floor.json"
    else:
        make = {
            "random": worlds.random_world,
            "nonconvex": worlds.overlapping_world,
            "zones": lambda seed: worlds.random_world(seed, keep_out=True),
            "cluttered": worlds.cluttered_world,
        }[family]
        raw = [(seed, make(seed)[0]) for seed in range(first, last)]
        ceilings, grid = RANDOM_CEILINGS, 0.025
        label = f"shift_{family}_{first:03d}_{last:03d}.json"
    rows = []
    for seed, scenario in raw:
        pair = (sealed(scenario), sealed(moved(scenario, *SHIFT)))
        for respect in ((False, True) if scenario.keep_out_zones else (False,)):
            built = [
                lattice_module.build(s, observer, grid, respect_keep_out=respect) for s in pair
            ]
            kinds = [np.bincount(b.kind.ravel(), minlength=6) for b in built]
            for ceiling in ceilings:
                found = []
                for s, b in zip(pair, built):
                    try:
                        found.append(reachability_bound(
                            s, observer, ceiling, grid=grid, built=b, respect_keep_out=respect
                        ).bound)
                    except BoundError:
                        found.append(None)  # no trajectory fits the budget at all
                if (found[0] is None) != (found[1] is None):
                    raise SystemExit(f"{scenario.id} {ceiling:.2f}: one of the two has no bound")
                rows.append({
                    "family": family, "scenario": scenario.id, "seed": seed, "grid": grid,
                    "ceiling": ceiling, "respect_keep_out": respect,
                    "bound": found[0], "moved_bound": found[1],
                    "difference": None if found[0] is None else found[1] - found[0],
                    "cells_of_another_kind": int(np.abs(kinds[0] - kinds[1]).sum() // 2),
                    "uncertified_cells": [int(b.uncertified_cells) for b in built],
                })
                r = rows[-1]
                print(f"{scenario.id:<20}{ceiling:>6.2f} {'safe' if respect else 'free'} "
                      f"{r['difference'] if r['difference'] is not None else float('nan'):+.3e}"
                      f"  cells of another kind {r['cells_of_another_kind']}", flush=True)
        write(label, {"observer": observer.name, "shift": list(SHIFT), "rows": rows})
    return 0


def cmd_refine(args):
    observer = vendored.Observer()
    suite = json.loads((OUT / "suite.json").read_text())
    achieved = {(r["scenario"], r["ceiling"]): r["achieved"] for r in suite["rows"]}
    rows = []
    for name in args.scenarios.split(","):
        scenario = designed(name)
        for ceiling in (1.05, 1.25):
            for grid in (0.1, 0.05, 0.025, 0.0125, 0.00625):
                started = time.perf_counter()
                built = lattice_module.build(scenario, observer, grid)
                bound = reachability_bound(scenario, observer, ceiling, grid=grid, built=built)
                rows.append({
                    "scenario": name, "ceiling": ceiling, "grid": grid,
                    "cells": int(built.usable.size), "bound": bound.bound,
                    "achieved": achieved[(name, ceiling)],
                    "gap": bound.bound - achieved[(name, ceiling)],
                    "seconds": time.perf_counter() - started,
                })
                print(f"{name:<14}{ceiling:>6.2f} grid {grid:<8} bound {bound.bound:.4f} "
                      f"gap {rows[-1]['gap']:.4f}  {rows[-1]['seconds']:.1f}s", flush=True)
    write("refine.json", {"observer": observer.name, "rows": rows})
    return 0


def cmd_random(args, family="random"):
    observer = vendored.Observer()
    first, last = (int(v) for v in args.seeds.split(":"))
    draw = {
        "random": worlds.random_world, "nonconvex": worlds.overlapping_world,
        "cluttered": worlds.cluttered_world,
    }[family]
    rows, documents = [], []
    for seed in range(first, last):
        scenario, document = draw(seed)
        documents.append(document)
        started = time.perf_counter()
        built = lattice_module.build(scenario, observer, args.grid)
        build_seconds = time.perf_counter() - started
        scorer = Scorer(scenario, observer)
        router = Router(scenario, False)
        base = shortest_score(scenario, scorer, router)
        kinds = np.bincount(built.kind.ravel(), minlength=6).tolist()
        for ceiling in RANDOM_CEILINGS:
            started = time.perf_counter()
            bound = reachability_bound(scenario, observer, ceiling, grid=args.grid, built=built)
            bound_seconds = time.perf_counter() - started
            started = time.perf_counter()
            found = planned.best(scenario, observer, ceiling, built)
            witness_seconds = time.perf_counter() - started
            search, evaluations = compass_search(scenario, observer, ceiling, args.search)
            tried = random_routes(scenario, scorer, router, ceiling, args.routes, seed)
            scores = [v for v in (
                base, search, found.legibility if found else None, *tried
            ) if v is not None]
            achieved = max(v for v in (base, search, found.legibility if found else None)
                           if v is not None)
            rows.append({
                "seed": seed, "scenario": scenario.id, "ceiling": ceiling,
                "goals": len(scenario.goals), "obstacles": len(scenario.obstacles),
                "corners": sum(len(o.vertices) for o in scenario.obstacles),
                "shortest": base, "search": search, "search_evaluations": evaluations,
                "planned": None if found is None else found.legibility,
                "retraced": None if found is None else found.retraced_share,
                "achieved": achieved, "bound": bound.bound, "gap": bound.bound - achieved,
                "random_routes": len(tried), "random_best": max(tried) if tried else None,
                "worst_margin": bound.bound - max(scores),
                "weight_from_band": bound.weight_from_band,
                "uncertified_cells": bound.uncertified_cells, "cell_kinds": kinds,
                "build_seconds": build_seconds, "bound_seconds": bound_seconds,
                "witness_seconds": witness_seconds,
            })
            r = rows[-1]
            print(f"{scenario.id} {ceiling:.2f} short {base:.4f} search "
                  f"{search if search is not None else float('nan'):.4f} planned "
                  f"{r['planned'] or 0:.4f} bound {bound.bound:.4f} gap {r['gap']:.4f}",
                  flush=True)
        # Written after every world, so a run that is cut short keeps what it did.
        broken = [r for r in rows if r["worst_margin"] < 0]
        write(f"{family}_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "grid": args.grid, "search_budget": args.search,
            "random_routes_per_case": args.routes, "rows": rows, "worlds": documents,
            "violations": len(broken),
        })
    return 1 if broken else 0


def cmd_nonconvex(args):
    """The random-world experiment on obstacles that are not convex."""
    return cmd_random(args, family="nonconvex")


def _busy(args, cases, ceilings, label):
    """Both ends in worlds too busy for the exact scorer to search in.

    With fifty obstacle corners the exact scorer takes seconds for one
    trajectory, because a path that turns at corners has samples in line with
    them and each of those is decided by a rational predicate. So nothing here
    searches with it. The bound is computed as everywhere else. The lower end
    is the better of the two optimisers in `baselines`, which search on the
    tabulated belief, and their result is then checked with exact predicates
    and measured once by the vendored metric, like every other lower end.
    The time of each stage is recorded, since how the cost grows is part of
    what these worlds are for.
    """
    from legibility_bounds import baselines

    observer = vendored.Observer()
    rows = []
    for number, scenario in enumerate(cases):
        started = time.perf_counter()
        built = lattice_module.build(scenario, observer, args.grid)
        build_seconds = time.perf_counter() - started
        scorer = Scorer(scenario, observer)
        started = time.perf_counter()
        field = baselines.Field(scorer)
        field_seconds = time.perf_counter() - started
        kinds = np.bincount(built.kind.ravel(), minlength=6).tolist()
        base = None
        for ceiling in ceilings:
            started = time.perf_counter()
            bound = reachability_bound(scenario, observer, ceiling, grid=args.grid, built=built)
            bound_seconds = time.perf_counter() - started
            started = time.perf_counter()
            arena = baselines.Arena(scenario, observer, ceiling, scorer=scorer, field=field)
            climbed = baselines.climb(arena)
            routes = baselines.starts(arena, most=args.starts)
            evolved = [
                baselines.evolve(arena, route, generations=args.generations,
                                 seed=1000 * number + 10 * n)
                for n, route in enumerate(routes)
            ]
            top = max(evolved, key=lambda found: found[0])
            search_seconds = time.perf_counter() - started
            started = time.perf_counter()
            if base is None:
                # The shortest path is the same at every budget: measured once.
                base = vendored.metrics.evaluate(
                    scenario, observer, baselines.tidy(arena.shortest)
                ).legibility
            measured = {"shortest": base}
            for name, line in (("climb", climbed[1]), ("evolve", top[1])):
                points = baselines.tidy(line)
                measured[name] = (
                    vendored.metrics.evaluate(scenario, observer, points).legibility
                    if scorer.admissible(points, ceiling) else None
                )
            measure_seconds = time.perf_counter() - started
            achieved = max(v for v in measured.values() if v is not None)
            rows.append({
                "scenario": scenario.id, "ceiling": ceiling,
                "goals": len(scenario.goals), "obstacles": len(scenario.obstacles),
                "corners": sum(len(o.vertices) for o in scenario.obstacles),
                "shortest": measured["shortest"], "climb": measured["climb"],
                "evolve": measured["evolve"],
                "evolve_doubles_back": bool(arena.doubles_back(top[1][None])[0]),
                "evolve_starts": len(routes),
                "achieved": achieved, "bound": bound.bound, "gap": bound.bound - achieved,
                "uncertified_cells": bound.uncertified_cells, "cell_kinds": kinds,
                "build_seconds": build_seconds, "field_seconds": field_seconds,
                "bound_seconds": bound_seconds, "search_seconds": search_seconds,
                "measure_seconds": measure_seconds,
            })
            r = rows[-1]
            print(f"{scenario.id} {ceiling:.2f} short {r['shortest'] or 0:.4f} climb "
                  f"{r['climb'] or 0:.4f} evolve {r['evolve'] or 0:.4f} bound "
                  f"{bound.bound:.4f} gap {r['gap']:.4f} | build {build_seconds:.0f}s field "
                  f"{field_seconds:.0f}s search {search_seconds:.0f}s measure "
                  f"{measure_seconds:.0f}s", flush=True)
            write(label, {
                "observer": observer.name, "grid": args.grid, "field_grid": field.grid,
                "evolve_generations": args.generations, "evolve_starts_at_most": args.starts,
                "rows": rows, "violations": sum(1 for r in rows if r["gap"] < 0),
            })
    return 1 if any(r["gap"] < 0 for r in rows) else 0


def cmd_cluttered(args):
    """Random worlds where obstacles and goals are many."""
    first, last = (int(v) for v in args.seeds.split(":"))
    cases = [worlds.cluttered_world(seed)[0] for seed in range(first, last)]
    return _busy(args, cases, RANDOM_CEILINGS, f"cluttered_{first:03d}_{last:03d}.json")


def cmd_floor(args):
    """One floor of a building: a corridor, seven rooms and six goals."""
    return _busy(args, [sealed(worlds.floor_plan()[0])], SUITE_CEILINGS, "floor.json")


def _one_designed(args, scenario, label):
    """A designed non-convex world at the ceilings of the designed suite."""
    observer = vendored.Observer()
    started = time.perf_counter()
    built = lattice_module.build(scenario, observer, args.grid)
    build_seconds = time.perf_counter() - started
    scorer = Scorer(scenario, observer)
    base = shortest_score(scenario, scorer, Router(scenario, False))
    kinds = np.bincount(built.kind.ravel(), minlength=6).tolist()
    rows = []
    for ceiling in SUITE_CEILINGS:
        started = time.perf_counter()
        bound = reachability_bound(scenario, observer, ceiling, grid=args.grid, built=built)
        bound_seconds = time.perf_counter() - started
        started = time.perf_counter()
        found = planned.best(scenario, observer, ceiling, built, polish_evaluations=args.polish)
        witness_seconds = time.perf_counter() - started
        search, _evaluations = compass_search(scenario, observer, ceiling, args.search)
        search = base if search is None else max(search, base)
        achieved = max(search, found.legibility if found else 0.0)
        rows.append({
            "scenario": scenario.id, "ceiling": ceiling, "shortest": base,
            "search": search, "planned": None if found is None else found.legibility,
            "retraced": None if found is None else found.retraced_share,
            "achieved": achieved, "bound": bound.bound, "gap": bound.bound - achieved,
            "uncertified_cells": bound.uncertified_cells, "cell_kinds": kinds,
            "goals": len(scenario.goals), "obstacles": len(scenario.obstacles),
            "corners": sum(len(o.vertices) for o in scenario.obstacles),
            "build_seconds": build_seconds, "bound_seconds": bound_seconds,
            "witness_seconds": witness_seconds,
        })
        print(f"{scenario.id} {ceiling:.2f} search {search:.4f} planned "
              f"{rows[-1]['planned'] or 0:.4f} bound {bound.bound:.4f} "
              f"gap {rows[-1]['gap']:.4f}", flush=True)
        write(label, {
            "observer": observer.name, "grid": args.grid, "search_budget": args.search,
            "rows": rows, "violations": sum(1 for r in rows if r["gap"] < 0),
        })
    return 1 if any(r["gap"] < 0 for r in rows) else 0


def cmd_cup(args):
    """The designed non-convex world, at the ceilings of the designed suite."""
    return _one_designed(args, sealed(worlds.cup_world()[0]), "cup.json")


def cmd_zones(args):
    observer = vendored.Observer()
    first, last = (int(v) for v in args.seeds.split(":"))
    rows, documents = [], []
    for seed in range(first, last):
        scenario, document = worlds.random_world(seed, keep_out=True)
        documents.append(document)
        free_built = lattice_module.build(scenario, observer, args.grid)
        safe_built = lattice_module.build(scenario, observer, args.grid, respect_keep_out=True)
        for ceiling in RANDOM_CEILINGS:
            row = _price_row(
                scenario, observer, ceiling, args.grid, free_built, safe_built, None, 0
            )
            row["seed"] = seed
            rows.append(row)
        broken = [r for r in rows if r["violation"]]
        write(f"zones_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "grid": args.grid, "rows": rows,
            "worlds": documents, "violations": len(broken),
        })
    return 1 if broken else 0


def cmd_audit(args):
    """Trajectories nobody optimised, each measured by the reference metric.

    The lattice and the fast scorer take their distances from one routine, so
    agreement between them says nothing about that routine. On 23 December
    2026 it was found wrong beside tilted walls, and what found it was a
    witness measured by the vendored metric, which shares nothing with the
    bound. This command makes that kind of check the rule: every trajectory
    here is walked one sample at a time by the vendored metric and compared
    with the bound, and with the fast scorer's value for the same trajectory.
    """
    observer = vendored.Observer()
    first, last = (int(v) for v in args.seeds.split(":"))
    respect = bool(args.zones)
    overlap = bool(args.overlap)
    rows = []
    for seed in range(first, last):
        if overlap:
            scenario, _document = worlds.overlapping_world(seed)
        else:
            scenario, _document = worlds.random_world(seed, keep_out=respect)
        built = lattice_module.build(scenario, observer, args.grid, respect_keep_out=respect)
        scorer = Scorer(scenario, observer)
        router = Router(scenario, respect)
        rng = random.Random(7919 * seed + 13)
        b = scenario.bounds
        for ceiling in RANDOM_CEILINGS:
            bound = reachability_bound(
                scenario, observer, ceiling, grid=args.grid, built=built,
                respect_keep_out=respect,
            ).bound
            measured, disagreement, attempts = [], 0.0, 0
            while len(measured) < args.routes and attempts < 40 * args.routes:
                attempts += 1
                stops = [scenario.start]
                for _k in range(rng.choice([0, 1, 1, 2, 3])):
                    stops.append((rng.uniform(b.xmin, b.xmax), rng.uniform(b.ymin, b.ymax)))
                stops.append(scenario.true_goal_position)
                try:
                    route = []
                    for p, q in zip(stops, stops[1:]):
                        leg = router.path(p, q)
                        route.extend(leg if not route else leg[1:])
                except ScoringError:
                    continue
                found = planned.from_route(
                    scenario, observer, ceiling, route, respect, scorer=scorer
                )
                if found is None:
                    continue
                measured.append(found.legibility)
                disagreement = max(disagreement, abs(found.legibility - found.planned_value))
            rows.append({
                "seed": seed, "scenario": scenario.id, "ceiling": ceiling,
                "respect_keep_out": respect, "bound": bound,
                "measured": len(measured),
                "best": max(measured) if measured else None,
                "margin": bound - max(measured) if measured else None,
                "fast_scorer_disagreement": disagreement,
            })
            r = rows[-1]
            print(f"{scenario.id} {ceiling:.2f} measured {r['measured']} best "
                  f"{r['best'] or 0:.4f} bound {bound:.4f} fast scorer off by "
                  f"{disagreement:.1e}", flush=True)
        broken = [r for r in rows if r["margin"] is not None and r["margin"] < 0]
        kind = "nonconvexaudit" if overlap else "zoneaudit" if respect else "audit"
        write(f"{kind}_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "grid": args.grid, "rows": rows,
            "violations": len(broken),
        })
    return 1 if broken else 0


def cmd_observers(args):
    """The interval under other observers, on the random worlds.

    Every random world in the slice is run at one ceiling under each observer
    but the default one, whose interval is already in the random records and
    is read from there by the table builder, so that one world never carries
    two lower ends for the same question.
    """
    if args.designed:
        # The designed worlds, each under every observer, the default included,
        # all on this command's lattice so that the rows can be compared.
        names = sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json"))
        names.remove("keep_out_shortcut")  # open_pair with a zone it does not respect here
        cases = [(None, designed(name)) for name in names]
        cases.append((None, sealed(worlds.cup_world()[0])))
        label = "designedobservers.json"
    else:
        first, last = (int(v) for v in args.seeds.split(":"))
        cases = [(seed, worlds.random_world(seed)[0]) for seed in range(first, last)]
        label = f"observers_{first:03d}_{last:03d}.json"
    rows = []
    for seed, scenario in cases:
        for condition in ("geodesic", "straight_line"):
            for beta in (0.5, 1.0, 2.0, 4.0):
                if seed is not None and condition == "geodesic" and beta == 1.0:
                    continue
                if condition == "straight_line" and not scenario.obstacles:
                    continue  # identical to the geodesic observer with no obstacles
                observer = vendored.Observer(condition=condition, beta=beta)
                built = lattice_module.build(scenario, observer, args.grid)
                bound = reachability_bound(
                    scenario, observer, args.ceiling, grid=args.grid, built=built
                )
                found = planned.best(scenario, observer, args.ceiling, built)
                scorer = Scorer(scenario, observer)
                base = shortest_score(scenario, scorer, Router(scenario, False))
                achieved = max(base, found.legibility if found else 0.0)
                rows.append({
                    "seed": seed, "scenario": scenario.id, "condition": condition,
                    "beta": beta, "ceiling": args.ceiling, "shortest": base,
                    "achieved": achieved, "bound": bound.bound,
                    "gap": bound.bound - achieved,
                })
                print(f"{scenario.id:<10}{condition:<14} beta {beta:<4} achieved "
                      f"{achieved:.4f} bound {bound.bound:.4f} gap {rows[-1]['gap']:.4f}",
                      flush=True)
        broken = [r for r in rows if r["gap"] < 0]
        write(label, {
            "grid": args.grid, "ceiling": args.ceiling, "rows": rows,
            "violations": len(broken),
        })
    return 1 if broken else 0


def cmd_prior(args):
    """The interval when the observer starts out doubting the true goal.

    Every other observer setting uses a uniform prior. Here the true goal is
    given half the prior weight of each other goal, so the observer begins
    below an even guess and the motion has more to overcome.
    """
    first, last = (int(v) for v in args.seeds.split(":"))
    rows = []
    for seed in range(first, last):
        scenario, _document = worlds.random_world(seed)
        weights = {g.id: (1.0 if g.id == scenario.true_goal else 2.0) for g in scenario.goals}
        total = sum(weights.values())
        observer = vendored.Observer(prior={k: v / total for k, v in weights.items()})
        built = lattice_module.build(scenario, observer, args.grid)
        bound = reachability_bound(scenario, observer, args.ceiling, grid=args.grid, built=built)
        found = planned.best(scenario, observer, args.ceiling, built)
        scorer = Scorer(scenario, observer)
        base = shortest_score(scenario, scorer, Router(scenario, False))
        achieved = max(base, found.legibility if found else 0.0)
        rows.append({
            "seed": seed, "scenario": scenario.id, "condition": "geodesic",
            "beta": observer.beta, "prior": "true goal at half weight",
            "prior_of_true_goal": weights[scenario.true_goal] / total,
            "ceiling": args.ceiling, "shortest": base, "achieved": achieved,
            "bound": bound.bound, "gap": bound.bound - achieved,
        })
        print(f"{scenario.id:<10} prior {rows[-1]['prior_of_true_goal']:.3f} achieved "
              f"{achieved:.4f} bound {bound.bound:.4f} gap {rows[-1]['gap']:.4f}", flush=True)
        broken = [r for r in rows if r["gap"] < 0]
        write(f"prior_{first:03d}_{last:03d}.json", {
            "grid": args.grid, "ceiling": args.ceiling, "rows": rows,
            "violations": len(broken),
        })
    return 1 if broken else 0


def cmd_cupfive(args):
    """The local search in the cup with five waypoints.

    A path round the cup turns at four corners, so three waypoints cannot
    represent one and the search comes back empty or worse than the shortest
    path. Five waypoints can represent either way round.
    """
    observer = vendored.Observer()
    scenario = sealed(worlds.cup_world()[0])
    rows = []
    for ceiling in SUITE_CEILINGS:
        value, evaluations = compass_search(
            scenario, observer, ceiling, args.evaluations, waypoints=5
        )
        rows.append({
            "scenario": scenario.id, "ceiling": ceiling, "search_five": value,
            "evaluations": evaluations,
        })
        print(f"cup {ceiling:.2f} five waypoints "
              f"{value if value is not None else float('nan'):.4f} in {evaluations}", flush=True)
        write("cup_five.json", {
            "observer": observer.name, "evaluations": args.evaluations, "rows": rows,
        })
    return 0


def cmd_graphcheck(args):
    """The shared visibility graph against a router that shares no code with it.

    The bound and the reference metric both take their distances from the
    vendored graph, whose nodes are the corners of the convex pieces. In every
    world whose obstacles are not convex, a separate router is built twice,
    once as it is and once with a node added wherever two pieces cross, and
    its distances are compared with the vendored ones between every two of:
    the start, the goals, every corner of an obstacle that is not buried in
    another piece, every point where two pieces cross, and ten random free
    points. A corner or a crossing is taken where the router has it, a few
    millionths clear of the obstacle, since the router does not route from a
    point on an obstacle's own boundary.

    A path the router returns clears the real obstacles, so it cannot be
    shorter than the true distance. It turns a few millionths wide of each
    corner, so it can be longer by about that much. A router distance below
    the vendored one would mean the vendored graph had missed a shorter way.
    """
    first, last = (int(v) for v in args.seeds.split(":"))
    cases = [worlds.cup_world()[0]]
    cases += [worlds.overlapping_world(seed)[0] for seed in range(first, last)]
    tolerance = 1e-4
    rows = []
    for scenario in cases:
        plain = Router(scenario, False)
        richer, added = router_with_crossings(scenario)
        corners = [node for node in plain.nodes if not plain.inside(node)]
        crossings = list(richer.nodes[len(plain.nodes):])
        rng = random.Random(17)
        b = scenario.bounds
        scattered = []
        while len(scattered) < 10:
            p = (rng.uniform(b.xmin, b.xmax), rng.uniform(b.ymin, b.ymax))
            if all(o.distance_to_point(p) > 1e-3 for o in scenario.obstacles):
                scattered.append(p)
        places = [scenario.start] + [g.position for g in scenario.goals]
        places += corners + crossings + scattered
        # Plain floats: the vendored predicates turn them into exact rationals.
        places = [(float(x), float(y)) for x, y in places]
        pairs = cut_off = broken = 0
        longer = {"plain": 0.0, "crossings": 0.0}
        shorter = {"plain": 0.0, "crossings": 0.0}
        for i, start in enumerate(places):
            for end in places[i + 1:]:
                try:
                    exact = vendored.geodesic_cost(start, end, scenario.obstacles)
                except vendored.GeometryError:
                    exact = None
                found = {}
                for name, router in (("plain", plain), ("crossings", richer)):
                    try:
                        route = router.path(start, end)
                        found[name] = sum(math.dist(p, q) for p, q in zip(route, route[1:]))
                    except ScoringError:
                        found[name] = None
                if exact is None:
                    # A point walled in by the pieces: all three must say so.
                    cut_off += 1
                    broken += any(v is not None for v in found.values())
                    continue
                pairs += 1
                for name, value in found.items():
                    if value is None:
                        broken += 1
                        continue
                    longer[name] = max(longer[name], value - exact)
                    shorter[name] = max(shorter[name], exact - value)
                    broken += abs(value - exact) > tolerance
        rows.append({
            "scenario": scenario.id, "goals": len(scenario.goals),
            "corners": len(corners), "crossing_nodes": added,
            "random_points": len(scattered), "pairs": pairs, "pairs_cut_off": cut_off,
            "router_longer_by_plain": longer["plain"],
            "router_longer_by_with_crossings": longer["crossings"],
            "router_shorter_by_plain": shorter["plain"],
            "router_shorter_by_with_crossings": shorter["crossings"],
            "disagreements": broken,
        })
        print(f"{scenario.id:<10} {len(corners):>2} corners {added:>2} crossings, {pairs} pairs "
              f"({cut_off} cut off): router longer by at most {longer['plain']:.2e} / "
              f"{longer['crossings']:.2e}, shorter by at most {shorter['plain']:.1e} / "
              f"{shorter['crossings']:.1e}", flush=True)
        write("graphcheck.json", {
            "tolerance": tolerance, "router_clearance": plain.nodes_clearance,
            "rows": rows, "violations": sum(r["disagreements"] for r in rows),
        })
    return 1 if any(r["disagreements"] for r in rows) else 0


def _recorded_bounds(only=""):
    """The bound of every world and budget already on record, by world name.

    With `only`, the bounds of that one record. Runs made side by side write
    their records a world at a time, and a run that read every record could
    meet one half written.
    """
    bounds = {}
    # Read from the repository's own records, wherever this run writes its own.
    records = Path(__file__).resolve().parents[1] / "results" / "iros"
    patterns = (only,) if only else (
        "random_*.json", "nonconvex_[0-9]*.json", "suite.json", "cup.json",
        "cluttered_*.json", "floor.json",
    )
    for pattern in patterns:
        for path in sorted(records.glob(pattern)):
            for r in json.loads(path.read_text(encoding="utf-8"))["rows"]:
                bounds[(r["scenario"], r["ceiling"])] = r["bound"]
    return bounds


def cmd_strong(args):
    """Two optimisers a reader would call a fair attempt, in every world.

    The gradient method legibility was introduced with, from the shortest
    path over sixteen waypoints, and CMA-ES over eight, restarted from routes
    that pass different sides of the obstacles. Each result is checked with
    exact predicates and measured by the vendored metric, and set against the
    bound already on record for that world and budget.

    Three more things are recorded. The best CMA-ES route is handed to the
    witness's own retiming, to see what it is worth as a lower end. Whether
    each result doubles back is noted. And the best trajectory found that does
    not double back is kept, searching again under that rule where the
    unrestricted search came back with one that does.
    """
    from legibility_bounds import baselines

    observer = vendored.Observer()
    bounds = _recorded_bounds(args.bounds_from)
    if args.family == "designed":
        names = sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json"))
        cases = [designed(n) for n in names if n != "keep_out_shortcut"]
        cases.append(sealed(worlds.cup_world()[0]))
        ceilings, label = SUITE_CEILINGS, "strong_designed.json"
    elif args.family == "floor":
        cases = [sealed(worlds.floor_plan()[0])]
        ceilings, label = SUITE_CEILINGS, "strong_floor.json"
    else:
        first, last = (int(v) for v in args.seeds.split(":"))
        draw = {
            "random": worlds.random_world, "nonconvex": worlds.overlapping_world,
            "cluttered": worlds.cluttered_world,
        }[args.family]
        cases = [draw(seed)[0] for seed in range(first, last)]
        ceilings = RANDOM_CEILINGS
        label = f"strong_{args.family}_{first:03d}_{last:03d}.json"
    rows = []
    for number, scenario in enumerate(cases):
        scorer = Scorer(scenario, observer)
        field = baselines.Field(scorer)
        for ceiling in ceilings:
            started = time.perf_counter()
            arena = baselines.Arena(scenario, observer, ceiling, scorer=scorer, field=field)
            bound = bounds[(scenario.id, ceiling)]

            def measured(line):
                points = baselines.tidy(line)
                if not scorer.admissible(points, ceiling):
                    return None
                return vendored.metrics.evaluate(scenario, observer, points).legibility

            def folds(line):
                return bool(arena.doubles_back(np.asarray(line, dtype=float)[None])[0])

            climbed = baselines.climb(arena)
            routes = baselines.starts(arena, most=args.starts)
            evolved = [
                baselines.evolve(arena, route, generations=args.generations,
                                 seed=1000 * number + 10 * n)
                for n, route in enumerate(routes)
            ]
            top = max(evolved, key=lambda found: found[0])
            # The best trajectory that does not double back: whatever the
            # free searches found that does not, or, where the best of them
            # does, a search made again under the rule.
            plain = [("shortest", np.array(arena.shortest, dtype=float))]
            plain += [("climb", climbed[1])] + [("evolve", found[1]) for found in evolved]
            plain = [(name, line) for name, line in plain if not folds(line)]
            steady_evaluations = 0
            if folds(top[1]) or (folds(climbed[1]) and climbed[0] > top[0]):
                again = baselines.steadiest(
                    arena, generations=args.generations, seed=1000 * number + 5
                )
                plain.append((again[2] + ", steady", again[1]))
                steady_evaluations = again[3]
            steady_name, steady_line = max(
                plain, key=lambda item: float(arena.value(item[1][None])[0])
            )
            retimed = planned.from_route(
                scenario, observer, ceiling, baselines.tidy(top[1]), scorer=scorer
            )
            row = {
                "scenario": scenario.id, "ceiling": ceiling, "bound": bound,
                "shortest": scorer.legibility(arena.shortest),
                "climb": measured(climbed[1]), "climb_doubles_back": folds(climbed[1]),
                "climb_evaluations": climbed[2],
                "evolve": measured(top[1]), "evolve_doubles_back": folds(top[1]),
                "evolve_starts": len(routes),
                "evolve_evaluations": sum(found[2] for found in evolved),
                "evolve_retimed": None if retimed is None else retimed.legibility,
                "evolve_retimed_retraced": None if retimed is None else retimed.retraced_share,
                "steady": measured(steady_line), "steady_from": steady_name,
                "steady_evaluations": steady_evaluations,
                "steady_length": float(arena.lengths(steady_line[None])[0]) / scorer.optimal,
                "best_length": float(arena.lengths(top[1][None])[0]) / scorer.optimal,
                "seconds": time.perf_counter() - started,
            }
            if args.family not in ("designed", "floor"):
                row["seed"] = int(args.seeds.split(":")[0]) + number
            values = [row[k] for k in ("climb", "evolve", "evolve_retimed", "steady")]
            row["measured"] = sum(v is not None for v in values)
            row["refused"] = sum(v is None for v in values)
            row["worst_margin"] = bound - max(v for v in values if v is not None)
            rows.append(row)
            print(f"{scenario.id} {ceiling:.2f} climb {row['climb'] or 0:.4f} evolve "
                  f"{row['evolve'] or 0:.4f} retimed {row['evolve_retimed'] or 0:.4f} steady "
                  f"{row['steady'] or 0:.4f} ({steady_name}) bound {bound:.4f} "
                  f"in {row['seconds']:.1f}s", flush=True)
        write(label, {
            "observer": observer.name, "family": args.family,
            "climb_waypoints": 16, "evolve_waypoints": 8, "evolve_population": 16,
            "evolve_generations": args.generations, "evolve_starts_at_most": args.starts,
            "field_grid": field.grid, "detour": baselines.DETOUR, "rows": rows,
            "violations": sum(1 for r in rows if r["worst_margin"] < 0),
        })
    return 1 if any(r["worst_margin"] < 0 for r in rows) else 0


def cmd_sameroutes(args):
    """Gradient ascent from every route CMA-ES starts from, and what each optimiser costs.

    The gradient method starts from the shortest path and CMA-ES from up to
    four routes on different sides of the obstacles, so a shortfall of the
    first against the second could come from where it starts and not from how
    it searches. Here gradient ascent is run from each of those routes, and
    every result is checked with exact predicates and measured by the vendored
    metric.

    Both optimisers are also timed apart. Each is run as the earlier record
    ran it, with the seeds that record used, and what it returns must be what
    is on record to the last digit before its time is kept. The seeds follow a
    world's place in the run, so the worlds must be given in the same batches.
    """
    from legibility_bounds import baselines

    observer = vendored.Observer()
    bounds = _recorded_bounds(args.bounds_from)
    first, last = (int(v) for v in args.seeds.split(":"))
    records = Path(__file__).resolve().parents[1] / "results" / "iros"
    earlier = records / f"strong_{args.family}_{first:03d}_{last:03d}.json"
    if not earlier.is_file():
        raise SystemExit(f"no earlier record for this batch: {earlier.name}")
    earlier = json.loads(earlier.read_text(encoding="utf-8"))
    if (earlier["evolve_generations"], earlier["evolve_starts_at_most"]) != (args.generations, args.starts):
        raise SystemExit("the earlier record was made with other settings")
    recorded = {(r["scenario"], r["ceiling"]): r for r in earlier["rows"]}
    draw = {"random": worlds.random_world, "nonconvex": worlds.overlapping_world}[args.family]
    cases = [draw(seed)[0] for seed in range(first, last)]
    rows = []
    for number, scenario in enumerate(cases):
        scorer = Scorer(scenario, observer)
        started = time.perf_counter()
        field = baselines.Field(scorer)
        field_seconds = time.perf_counter() - started
        for ceiling in RANDOM_CEILINGS:
            arena = baselines.Arena(scenario, observer, ceiling, scorer=scorer, field=field)
            bound = bounds[(scenario.id, ceiling)]
            before = recorded[(scenario.id, ceiling)]

            def measured(line):
                points = baselines.tidy(line)
                if not scorer.admissible(points, ceiling):
                    return None
                return vendored.metrics.evaluate(scenario, observer, points).legibility

            started = time.perf_counter()
            climbed = baselines.climb(arena)
            climb_seconds = time.perf_counter() - started
            started = time.perf_counter()
            routes = baselines.starts(arena, most=args.starts)
            routes_seconds = time.perf_counter() - started
            started = time.perf_counter()
            evolved = [
                baselines.evolve(arena, route, generations=args.generations,
                                 seed=1000 * number + 10 * n)
                for n, route in enumerate(routes)
            ]
            evolve_seconds = time.perf_counter() - started
            top = max(evolved, key=lambda found: found[0])
            again = {"climb": measured(climbed[1]), "evolve": measured(top[1])}
            for name, value in again.items():
                if value is None or before[name] is None or abs(value - before[name]) > 1e-12:
                    raise SystemExit(
                        f"{scenario.id} {ceiling:.2f}: {name} came back as {value}, "
                        f"and the record has {before[name]}"
                    )
            # The first route is the shortest path, which is the run just made.
            started = time.perf_counter()
            others = [baselines.climb(arena, route=route) for route in routes[1:]]
            others_seconds = time.perf_counter() - started
            from_routes = [again["climb"]] + [measured(found[1]) for found in others]
            lines = [climbed[1]] + [found[1] for found in others]
            kept = [(v, n) for n, v in enumerate(from_routes) if v is not None]
            best, which = max(kept)
            row = {
                "scenario": scenario.id, "seed": first + number, "ceiling": ceiling, "bound": bound,
                "routes": len(routes), "field_seconds": field_seconds,
                "routes_seconds": routes_seconds,
                "climb": again["climb"], "climb_seconds": climb_seconds,
                "climb_evaluations": climbed[2],
                "evolve": again["evolve"], "evolve_seconds": evolve_seconds,
                "evolve_evaluations": sum(found[2] for found in evolved),
                "climb_from_routes": from_routes, "climb_routes": best,
                "climb_routes_from": which,
                "climb_routes_doubles_back": bool(arena.doubles_back(lines[which][None])[0]),
                "climb_routes_seconds": climb_seconds + others_seconds,
                "climb_routes_evaluations": climbed[2] + sum(found[2] for found in others),
                "measured": sum(v is not None for v in from_routes[1:]),
                "refused": sum(v is None for v in from_routes[1:]),
                "worst_margin": bound - max(best, again["evolve"]),
            }
            rows.append(row)
            print(f"{scenario.id} {ceiling:.2f} climb {row['climb']:.4f} in {climb_seconds:.1f}s, "
                  f"from {len(routes)} routes {best:.4f} (route {which}), evolve "
                  f"{row['evolve']:.4f} in {evolve_seconds:.1f}s, bound {bound:.4f}", flush=True)
        write(f"sameroutes_{args.family}_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "family": args.family,
            "climb_waypoints": 16, "evolve_waypoints": 8, "evolve_population": 16,
            "evolve_generations": args.generations, "evolve_starts_at_most": args.starts,
            "field_grid": field.grid, "rows": rows,
            "violations": sum(1 for r in rows if r["worst_margin"] < 0),
        })
    return 1 if any(r["worst_margin"] < 0 for r in rows) else 0


def cmd_spacing(args):
    """Both ends of the interval at other sample spacings.

    The spacing is part of the problem: the objective is a sum over samples,
    and the bound, the witness and the reference measurement are each made at
    the spacing asked for. The lattice stays fixed and well below every
    spacing used.
    """
    observer = vendored.Observer()
    rows = []
    for name in args.scenarios.split(","):
        scenario = designed(name)
        built = lattice_module.build(scenario, observer, args.grid)
        scorer = Scorer(scenario, observer)
        route = Router(scenario, False).path(scenario.start, scenario.true_goal_position)
        for ceiling in (1.05, 1.25):
            for spacing in (0.1, 0.05, 0.025):
                bound = reachability_bound(
                    scenario, observer, ceiling, spacing=spacing, grid=args.grid, built=built
                )
                found = planned.best(scenario, observer, ceiling, built, spacing=spacing)
                base = vendored.metrics.evaluate(
                    scenario, observer, route, spacing=spacing
                ).legibility
                achieved = max(base, found.legibility if found else 0.0)
                rows.append({
                    "scenario": name, "ceiling": ceiling, "spacing": spacing,
                    "samples": bound.samples, "shortest": base,
                    "achieved": achieved, "bound": bound.bound,
                    "gap": bound.bound - achieved,
                    "retraced": None if found is None else found.retraced_share,
                })
                print(f"{name:<14}{ceiling:>6.2f} spacing {spacing:<6} achieved "
                      f"{achieved:.4f} bound {bound.bound:.4f} gap {rows[-1]['gap']:.4f}",
                      flush=True)
            write("spacing.json", {
                "observer": observer.name, "grid": args.grid, "rows": rows,
                "violations": sum(1 for r in rows if r["gap"] < 0),
            })
    return 1 if any(r["gap"] < 0 for r in rows) else 0


def cmd_baseline(args):
    """The local search at the size its own package runs it at by default.

    The first runs gave it 300 evaluations on the random worlds and 500 on the
    designed ones, and most of them used every one. A search that ran out of
    evaluations says little about what a search can find, so this gives it
    the default of the package it comes from, and the tables take the better
    of the two runs as what the local search found.
    """
    observer = vendored.Observer()
    rows = []
    if args.designed:
        cases = [
            (name, None, designed(name), SUITE_CEILINGS)
            for name in sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json"))
        ]
        cases.append(("cup", None, sealed(worlds.cup_world()[0]), SUITE_CEILINGS))
        label = "baseline_designed.json"
    else:
        first, last = (int(v) for v in args.seeds.split(":"))
        draw = worlds.overlapping_world if args.overlap else worlds.random_world
        cases = []
        for seed in range(first, last):
            scenario = draw(seed)[0]
            cases.append((scenario.id, seed, scenario, RANDOM_CEILINGS))
        family = "nonconvexbaseline" if args.overlap else "baseline"
        label = f"{family}_{first:03d}_{last:03d}.json"
    for name, seed, scenario, ceilings in cases:
        for ceiling in ceilings:
            started = time.perf_counter()
            value, evaluations = compass_search(scenario, observer, ceiling, args.evaluations)
            rows.append({
                "scenario": name, "seed": seed, "ceiling": ceiling, "search": value,
                "evaluations": evaluations, "seconds": time.perf_counter() - started,
            })
            print(f"{name} {ceiling:.2f} search {value if value is not None else float('nan'):.4f} "
                  f"in {evaluations} evaluations", flush=True)
        write(label, {
            "observer": observer.name, "evaluations": args.evaluations, "rows": rows,
        })
    return 0


def cmd_budget(args):
    """The local search again, with ten times the evaluations and more shape.

    The shortfall reported for the search is a statement about one search.
    This asks how much of it is the size of the search, by giving it ten times
    the evaluations, and then five waypoints instead of three as well.
    """
    observer = vendored.Observer()
    first, last = (int(v) for v in args.seeds.split(":"))
    planned_end, small = {}, {}
    for path in sorted(OUT.glob("random_*.json")):
        for r in json.loads(path.read_text())["rows"]:
            planned_end[(r["seed"], r["ceiling"])] = (r["planned"], r["bound"])
            small[(r["seed"], r["ceiling"])] = r["search"]
    rows = []
    for seed in range(first, last):
        scenario, _document = worlds.random_world(seed)
        witness, bound = planned_end[(seed, args.ceiling)]
        row = {
            "seed": seed, "scenario": scenario.id, "ceiling": args.ceiling,
            "planned": witness, "bound": bound, "search": small[(seed, args.ceiling)],
            "small_budget": args.search,
        }
        for label, waypoints in (("large", 3), ("large_five", 5)):
            started = time.perf_counter()
            value, evaluations = compass_search(
                scenario, observer, args.ceiling, 10 * args.search, waypoints=waypoints
            )
            row[label] = value
            row[f"{label}_evaluations"] = evaluations
            row[f"{label}_seconds"] = time.perf_counter() - started
            if value is not None and value > bound:
                row["violation"] = True
        rows.append(row)
        print(f"{scenario.id} search {row['search'] or 0:.4f} at ten times "
              f"{row['large'] or 0:.4f} with five waypoints {row['large_five'] or 0:.4f} "
              f"witness {witness:.4f} bound {bound:.4f}", flush=True)
        write(f"budget_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "ceiling": args.ceiling, "rows": rows,
            "violations": sum(1 for r in rows if r.get("violation")),
        })
    return 1 if any(r.get("violation") for r in rows) else 0


def _variant(built, scenario, observer, ceiling, every_count, whole_cover, spacing=0.05):
    """The bound with one of its two safeguards switched off.

    Neither variant is a bound. They are what an implementation computes if it
    looks only at the longest sample count, or keeps a cell only when its
    lattice point is free, and they are here so the difference can be measured
    rather than argued.
    """
    from legibility_bounds.reachability import _step_table

    optimal = vendored.geodesic_cost(
        scenario.start, scenario.true_goal_position, scenario.obstacles
    )
    length = ceiling * optimal
    top = max(1, int(-(-length // spacing)))
    live = built.usable if whole_cover else (built.usable & built.centre_free)
    values = built.belief_bound()[live]
    spent, left = built.arc_bounds()
    spent, left = spent[live], left[live]
    prior = observer.prior_for(scenario)[scenario.true_goal]
    best = -1.0
    for count in (range(1, top + 1) if every_count else (top,)):
        table = _step_table(values, spent, left, length / top if count == top else spacing, top)
        i = np.arange(count + 1)
        row = table[i, count - i].copy()
        if every_count and count > 1 and not np.isfinite(row[1:count]).all():
            continue
        # An empty entry reads as one, which is what the original did.
        row = np.where(np.isfinite(row), row, 1.0)
        row[0], row[count] = prior, 0.0
        weight = 1.0 - i / count
        best = max(best, float((row * weight).sum() / weight.sum()))
    return best


def cmd_ablate(args):
    observer = vendored.Observer()
    first, last = (int(v) for v in args.seeds.split(":"))
    achieved = {}
    for path in sorted(OUT.glob("random_*.json")):
        for r in json.loads(path.read_text())["rows"]:
            achieved[(r["seed"], r["ceiling"])] = r["achieved"]
    rows = []
    for seed in range(first, last):
        scenario, _document = worlds.random_world(seed)
        built = lattice_module.build(scenario, observer, args.grid)
        centres_inside = int((built.usable & ~built.centre_free).sum())
        for ceiling in RANDOM_CEILINGS:
            full = reachability_bound(scenario, observer, ceiling, grid=args.grid, built=built).bound
            rows.append({
                "seed": seed, "ceiling": ceiling, "bound": full,
                "longest_count_only": _variant(built, scenario, observer, ceiling, False, True),
                "free_centres_only": _variant(built, scenario, observer, ceiling, True, False),
                "cells_with_centre_inside": centres_inside,
                "achieved": achieved.get((seed, ceiling)),
            })
            r = rows[-1]
            print(f"{scenario.id} {ceiling:.2f} bound {full:.4f} longest only "
                  f"{r['longest_count_only']:.4f} free centres only "
                  f"{r['free_centres_only']:.4f}", flush=True)
        write(f"ablate_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "grid": args.grid, "rows": rows,
        })
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, grid in (("suite", 0.0125), ("safety", 0.0125), ("refine", 0.0),
                       ("random", 0.025), ("zones", 0.025), ("observers", 0.025),
                       ("ablate", 0.025), ("audit", 0.025), ("spacing", 0.0125),
                       ("budget", 0.025), ("nonconvex", 0.025), ("cup", 0.0125),
                       ("baseline", 0.0), ("prior", 0.025), ("cupfive", 0.0),
                       ("graphcheck", 0.0), ("strong", 0.0), ("sameroutes", 0.0),
                       ("fallback", 0.0125),
                       ("shift", 0.0),
                       ("cluttered", 0.025),
                       ("floor", 0.025)):
        p = sub.add_parser(name)
        p.add_argument("--grid", type=float, default=grid)
        p.add_argument("--polish", type=int, default=300)
        p.add_argument("--seeds", default="0:10")
        p.add_argument(
            "--search", type=int, default=500 if name in ("suite", "safety", "cup") else 300
        )
        p.add_argument("--routes", type=int, default=10)
        p.add_argument("--random", type=int, default=20)
        p.add_argument("--ceiling", type=float, default=1.25)
        p.add_argument("--scenarios", default="open_pair,wall_choice,narrow_gap")
        p.add_argument("--zones", action="store_true")
        p.add_argument("--overlap", action="store_true")
        p.add_argument("--designed", action="store_true")
        p.add_argument("--evaluations", type=int, default=2000)
        p.add_argument("--family", default="random",
                       choices=("random", "nonconvex", "designed", "cluttered", "floor",
                                "zones"))
        p.add_argument("--starts", type=int, default=4)
        p.add_argument("--generations", type=int, default=300)
        p.add_argument("--random-grid", type=float, default=0.025)
        p.add_argument("--bounds-from", default="")
    args = parser.parse_args(argv)
    return globals()[f"cmd_{args.command}"](args)


if __name__ == "__main__":
    raise SystemExit(main())
