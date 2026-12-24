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
from legibility_bounds.reachability import reachability_bound  # noqa: E402
from legibility_bounds.scoring import Router, Scorer, ScoringError, grown, sealed  # noqa: E402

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


def compass_search(scenario, observer, ceiling, budget, respect=False):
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
            waypoints=3, budget=budget, restarts=3, cost_budget=ceiling,
            respect_keep_out=respect, observer=observer,
        ).plan(enlarged)
    except PlannerError:
        return None, 0
    finally:
        metrics.legibility_and_time_to_confidence = original
    if not scorer.admissible(plan.points, ceiling, respect):
        return None, plan.settings["evaluations"]
    scored = metrics.evaluate(scenario, observer, plan.points)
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


def cmd_random(args):
    observer = vendored.Observer()
    first, last = (int(v) for v in args.seeds.split(":"))
    rows, documents = [], []
    for seed in range(first, last):
        scenario, document = worlds.random_world(seed)
        documents.append(document)
        started = time.perf_counter()
        built = lattice_module.build(scenario, observer, args.grid)
        build_seconds = time.perf_counter() - started
        scorer = Scorer(scenario, observer)
        router = Router(scenario, False)
        base = shortest_score(scenario, scorer, router)
        kinds = np.bincount(built.kind.ravel(), minlength=5).tolist()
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
        write(f"random_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "grid": args.grid, "search_budget": args.search,
            "random_routes_per_case": args.routes, "rows": rows, "worlds": documents,
            "violations": len(broken),
        })
    return 1 if broken else 0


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
    rows = []
    for seed in range(first, last):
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
        kind = "zoneaudit" if respect else "audit"
        write(f"{kind}_{first:03d}_{last:03d}.json", {
            "observer": observer.name, "grid": args.grid, "rows": rows,
            "violations": len(broken),
        })
    return 1 if broken else 0


def cmd_observers(args):
    rows = []
    names = sorted(p.stem for p in vendored.SCENARIO_DIR.glob("*.json"))
    names.remove("keep_out_shortcut")  # the same world as open_pair without its zone
    cases = [(designed(n), "designed") for n in names]
    cases += [(worlds.random_world(seed)[0], "random") for seed in range(args.random)]
    for scenario, family in cases:
        for condition in ("geodesic", "straight_line"):
            for beta in (0.5, 1.0, 2.0, 4.0):
                if condition == "straight_line" and not scenario.obstacles:
                    continue  # identical to the geodesic observer with no obstacles
                observer = vendored.Observer(condition=condition, beta=beta)
                built = lattice_module.build(scenario, observer, args.grid)
                bound = reachability_bound(scenario, observer, args.ceiling, grid=args.grid, built=built)
                found = planned.best(scenario, observer, args.ceiling, built)
                scorer = Scorer(scenario, observer)
                base = shortest_score(scenario, scorer, Router(scenario, False))
                achieved = max(base, found.legibility if found else 0.0)
                rows.append({
                    "scenario": scenario.id, "family": family, "condition": condition,
                    "beta": beta, "ceiling": args.ceiling, "shortest": base,
                    "achieved": achieved, "bound": bound.bound,
                    "gap": bound.bound - achieved,
                })
                print(f"{scenario.id:<18}{condition:<14} beta {beta:<4} achieved "
                      f"{achieved:.4f} bound {bound.bound:.4f} gap {rows[-1]['gap']:.4f}",
                      flush=True)
    broken = [r for r in rows if r["gap"] < 0]
    write("observers.json", {"grid": args.grid, "rows": rows, "violations": len(broken)})
    return 1 if broken else 0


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
        write("ablate.json", {"observer": observer.name, "grid": args.grid, "rows": rows})
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, grid in (("suite", 0.0125), ("safety", 0.0125), ("refine", 0.0),
                       ("random", 0.025), ("zones", 0.025), ("observers", 0.025),
                       ("ablate", 0.025), ("audit", 0.025)):
        p = sub.add_parser(name)
        p.add_argument("--grid", type=float, default=grid)
        p.add_argument("--polish", type=int, default=300)
        p.add_argument("--seeds", default="0:10")
        p.add_argument("--search", type=int, default=500 if name in ("suite", "safety") else 300)
        p.add_argument("--routes", type=int, default=10)
        p.add_argument("--random", type=int, default=20)
        p.add_argument("--ceiling", type=float, default=1.25)
        p.add_argument("--scenarios", default="open_pair,wall_choice,narrow_gap")
        p.add_argument("--zones", action="store_true")
    args = parser.parse_args(argv)
    return globals()[f"cmd_{args.command}"](args)


if __name__ == "__main__":
    raise SystemExit(main())
