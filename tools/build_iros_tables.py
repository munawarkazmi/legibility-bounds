"""Write every table and every quoted number of the conference paper.

    python tools/build_iros_tables.py

Reads the records under results/iros/ and writes paper_iros/generated/. The
paper types no number by hand: a sentence that quotes a figure uses a macro
defined here, so it cannot disagree with the record it came from. Nothing is
written if any record reports a violation, or was produced against a geometry
other than the one this repository is pinned to.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from legibility_bounds import vendored  # noqa: E402

RESULTS = ROOT / "results" / "iros"
OUT = ROOT / "paper_iros" / "generated"
HEADER = (
    "% Written by tools/build_iros_tables.py from results/iros/. Do not edit:\n"
    "% a number typed by hand is a number that can disagree with the code.\n\n"
)


def load(name):
    if not (RESULTS / name).is_file() and "--draft" in sys.argv:
        stand_in = {
            "observers.json": {"rows": [dict(condition=c, beta=1.0, ceiling=1.25, gap=0.0)
                                        for c in ("geodesic", "straight_line")]},
        }
        print(f"DRAFT: {name} is missing, using a stand-in")
        return stand_in[name]
    record = json.loads((RESULTS / name).read_text(encoding="utf-8"))
    if record["geometry_commit"] != vendored.PINNED_COMMIT:
        raise SystemExit(f"{name} was produced against another geometry")
    if record.get("violations"):
        raise SystemExit(f"{name} records {record['violations']} violations")
    return record


def merged(prefix):
    rows, grids = [], set()
    for path in sorted(RESULTS.glob(f"{prefix}_*.json")):
        record = load(path.name)
        rows.extend(record["rows"])
        grids.add(record["grid"])
    if len(grids) > 1:
        raise SystemExit(f"{prefix} records were made at different lattices")
    return rows, (grids.pop() if grids else None)


def f4(value):
    return f"{value:.4f}"


def f3(value):
    return f"{value:.3f}"


def pct(share):
    return f"{100 * share:.0f}"


def quantile(values, q):
    values = sorted(values)
    if not values:
        return float("nan")
    position = q * (len(values) - 1)
    low = int(position)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (position - low)


def name_of(world):
    return world.replace("_", r"\_")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    macros = {}

    # The eight designed worlds.
    suite = load("suite.json")
    rows = suite["rows"]
    ceilings = sorted({r["ceiling"] for r in rows})
    gaps = [r["gap"] for r in rows]
    widest = max(rows, key=lambda r: r["gap"])
    macros.update({
        "SuiteWorlds": len({r["scenario"] for r in rows}),
        "SuiteCeilings": len(ceilings),
        "SuitePairs": len(rows),
        "SuiteLattice": f"{suite['grid']:g}",
        "SuiteGapMedian": f4(statistics.median(gaps)),
        "SuiteGapMax": f4(widest["gap"]),
        "SuiteGapMaxWorld": name_of(widest["scenario"]),
        "SuiteGapMaxCeiling": f"{widest['ceiling']:.2f}",
        "SuiteGapMin": f4(min(gaps)),
        "SuitePlannedWins": sum(1 for r in rows if r["source"] == "planned"),
        "SuiteSearchBudget": suite["search_budget"],
        "SuiteBestGain": f4(max((r["planned"] or 0) - r["search"] for r in rows)),
    })
    for ceiling in ceilings:
        here = [r["gap"] for r in rows if r["ceiling"] == ceiling]
        tag = {1.05: "A", 1.1: "B", 1.25: "C", 1.5: "D"}[ceiling]
        macros[f"SuiteGapMedian{tag}"] = f4(statistics.median(here))
        macros[f"SuiteGapMax{tag}"] = f4(max(here))
    tight = [r for r in rows if r["ceiling"] == ceilings[0] and r["planned"] is not None]
    macros["SuiteTightAgree"] = f3(max(abs(r["search"] - r["planned"]) for r in tight))
    lines = [
        r"\begin{table*}[t]", r"\centering",
        r"\caption{The designed worlds at four cost ceilings $c$. \emph{ach} is a "
        r"trajectory that exists, measured by the metric; \emph{bnd} is the bound no "
        r"admissible trajectory exceeds; \emph{sp} is the shortest path. Lattice "
        + macros["SuiteLattice"] + r", $\beta = 1$.}",
        r"\label{tab:suite}", r"\setlength{\tabcolsep}{4.5pt}",
        r"\begin{tabular}{lrr" + "rrr" * len(ceilings) + "}", r"\toprule",
        r" & & " + "".join(
            rf" & \multicolumn{{3}}{{c}}{{$c = {c:.2f}$}}" for c in ceilings
        ) + r" \\",
        "".join(rf"\cmidrule(lr){{{4 + 3 * i}-{6 + 3 * i}}}" for i in range(len(ceilings))),
        r"world & obst. & sp" + r" & ach & bnd & gap" * len(ceilings) + r" \\", r"\midrule",
    ]
    for world in sorted({r["scenario"] for r in rows}):
        mine = {r["ceiling"]: r for r in rows if r["scenario"] == world}
        first = mine[ceilings[0]]
        cells = "".join(
            f" & {f4(mine[c]['achieved'])} & {f4(mine[c]['bound'])} & {f3(mine[c]['gap'])}"
            for c in ceilings
        )
        lines.append(
            f"{name_of(world)} & {'yes' if first['has_obstacles'] else 'no'} & "
            f"{f4(first['shortest'])}{cells} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table*}"]
    (OUT / "suite.tex").write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")

    example = next(r for r in rows if r["scenario"] == "wall_choice" and r["ceiling"] == 1.5)
    threshold = int(example["bound"] * 100) / 100 + 0.01
    assert threshold > example["bound"]
    middle = next(r for r in rows if r["scenario"] == "fan_middle" and r["ceiling"] == 1.25)
    macros.update({
        "ExampleAchieved": f4(example["achieved"]), "ExampleBound": f4(example["bound"]),
        "ExampleGap": f4(example["gap"]), "ExampleThreshold": f"{threshold:.2f}",
        "ExampleShortest": f4(example["shortest"]),
        "MiddleShortest": f4(middle["shortest"]), "MiddleSearch": f4(middle["search"]),
        "MiddlePlanned": f4(middle["planned"]), "MiddleBound": f4(middle["bound"]),
        "MiddleRetraced": pct(middle["retraced"]),
    })

    # Random worlds.
    rand, grid = merged("random")
    seeds = {r["seed"] for r in rand}
    r_ceilings = sorted({r["ceiling"] for r in rand})
    scored = sum(
        (r["search_evaluations"] if r["search"] is not None else 0)
        + r["random_routes"] + 1
        for r in rand
    )
    with_search = [r for r in rand if r["search"] is not None]
    short = [r["achieved"] - r["search"] for r in with_search]
    regret = [r["bound"] - r["search"] for r in with_search]
    rankable, pairs = 0, 0
    for ceiling in r_ceilings:
        here = [r for r in rand if r["ceiling"] == ceiling]
        for i, a in enumerate(here):
            for b in here[i + 1:]:
                pairs += 1
                rankable += a["bound"] < b["achieved"] or b["bound"] < a["achieved"]
    kinds = [0] * 5
    for seed in seeds:
        row = next(r for r in rand if r["seed"] == seed)
        kinds = [k + v for k, v in zip(kinds, row["cell_kinds"])]
    # What was measured by the reference metric, which shares nothing with the
    # bound, is counted apart from what the fast scorer valued. The fast scorer
    # and the lattice take their distances from one routine, so only the first
    # kind of check can see an error in that routine.
    audit, audit_grid = merged("audit")
    zone_audit, _zone_grid = merged("zoneaudit")
    if not audit and "--draft" in sys.argv:
        audit = [dict(seed=0, measured=0, margin=1.0, fast_scorer_disagreement=0.0)]
        audit_grid = grid
    if not audit:
        raise SystemExit("the audit records are missing")
    if audit_grid != grid:
        raise SystemExit("the audit was made at a different lattice from the random worlds")
    if any(r["margin"] is not None and r["margin"] < 0 for r in audit + zone_audit):
        raise SystemExit("an audited trajectory stands above its bound")
    if not {r["seed"] for r in audit} >= seeds and "--draft" not in sys.argv:
        raise SystemExit("the audit does not cover every random world")
    from_witness = sum(
        (r["planned"] is not None) + (r["search"] is not None) for r in rand
    )
    from_audit = sum(r["measured"] for r in audit)
    from_zone_audit = sum(r["measured"] for r in zone_audit)
    margins = [r["worst_margin"] for r in rand] + [
        r["margin"] for r in audit + zone_audit if r["margin"] is not None
    ]
    disagreement = max(r["fast_scorer_disagreement"] for r in audit + zone_audit)
    if disagreement > 1e-9:
        raise SystemExit(f"the fast scorer is off by {disagreement:.3g} from the reference")
    exponent = max(-16, math.ceil(math.log10(disagreement))) if disagreement > 0 else -16
    macros.update({
        "RandWorlds": len(seeds), "RandPairs": len(rand), "RandLattice": f"{grid:g}",
        "RandCeilings": len(r_ceilings),
        "RandScored": f"{scored:,}".replace(",", r"\,"),
        "RandWorstMargin": f4(min(margins)),
        "RefMeasured": f"{from_witness + from_audit + from_zone_audit:,}".replace(",", r"\,"),
        "RefFromWitness": f"{from_witness:,}".replace(",", r"\,"),
        "RefFromAudit": f"{from_audit + from_zone_audit:,}".replace(",", r"\,"),
        "RefAgreement": f"10^{{{exponent}}}",
        "RandGapMedian": f4(statistics.median(r["gap"] for r in rand)),
        "RandGapNinety": f4(quantile([r["gap"] for r in rand], 0.9)),
        "RandGapMax": f4(max(r["gap"] for r in rand)),
        "RandUncertified": sum(
            next(r for r in rand if r["seed"] == s)["uncertified_cells"] for s in seeds
        ),
        "RandEdgeCells": f"{kinds[1]:,}".replace(",", r"\,"),
        "RandStarCells": f"{kinds[2]:,}".replace(",", r"\,"),
        "RandObstacleWorlds": len(seeds),
        "RandSearchBudget": json.loads(
            sorted(RESULTS.glob("random_*.json"))[0].read_text()
        )["search_budget"],
        "RandShortMedian": f4(statistics.median(short)),
        "RandShortBigShare": pct(sum(1 for v in short if v >= 0.05) / len(short)),
        "RandShortMax": f4(max(short)),
        "RandRegretMedian": f4(statistics.median(regret)),
        "RandSearchNearShare": pct(sum(1 for v in regret if v <= 0.03) / len(regret)),
        "RandRankable": pct(rankable / pairs),
        "RandRetracedMedian": pct(statistics.median(r["retraced"] for r in rand if r["retraced"] is not None)),
        "RandBuildSeconds": f"{statistics.median(r['build_seconds'] for r in rand):.1f}",
        "RandBoundSeconds": f"{statistics.median(r['bound_seconds'] for r in rand):.2f}",
        "RandWitnessSeconds": f"{statistics.median(r['witness_seconds'] for r in rand):.1f}",
    })
    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{Random worlds with tilted obstacles, lattice " + macros["RandLattice"]
        + r". \emph{gap} is bound minus achieved. \emph{search short} is how far the "
        r"local search fell below a trajectory that exists. No trajectory scored "
        r"exceeds its bound.}",
        r"\label{tab:random}", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{lrrrrrr}", r"\toprule",
        r" & & \multicolumn{3}{c}{gap} & \multicolumn{2}{c}{search short} \\",
        r"\cmidrule(lr){3-5}\cmidrule(lr){6-7}",
        r"$c$ & pairs & median & 90\% & max & median & $\ge 0.05$ \\", r"\midrule",
    ]
    for ceiling in r_ceilings:
        here = [r for r in rand if r["ceiling"] == ceiling]
        g = [r["gap"] for r in here]
        s = [r["achieved"] - r["search"] for r in here if r["search"] is not None]
        lines.append(
            f"{ceiling:.2f} & {len(here)} & {f4(statistics.median(g))} & "
            f"{f4(quantile(g, 0.9))} & {f4(max(g))} & {f4(statistics.median(s))} & "
            f"{pct(sum(1 for v in s if v >= 0.05) / len(s))}\\% \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    (OUT / "random.tex").write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")

    # Observers.
    observers = load("observers.json")
    orows = observers["rows"]
    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{Interval width under other observers, at $c = "
        + f"{orows[0]['ceiling']:.2f}" + r"$: median and largest gap over the worlds. "
        r"The straight-line observer is reported where there are obstacles, since "
        r"without them the two coincide.}",
        r"\label{tab:observers}", r"\begin{tabular}{llrrr}", r"\toprule",
        r"observer & $\beta$ & worlds & median & max \\", r"\midrule",
    ]
    for condition in ("geodesic", "straight_line"):
        for beta in sorted({r["beta"] for r in orows}):
            here = [r["gap"] for r in orows if r["condition"] == condition and r["beta"] == beta]
            if here:
                lines.append(
                    f"{condition.replace('_', ' ')} & {beta:g} & {len(here)} & "
                    f"{f4(statistics.median(here))} & {f4(max(here))} \\\\"
                )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    (OUT / "observers.tex").write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    geo = [r["gap"] for r in orows if r["condition"] == "geodesic"]
    line = [r["gap"] for r in orows if r["condition"] == "straight_line"]
    macros.update({
        "ObsRuns": len(orows), "ObsGeoMedian": f4(statistics.median(geo)),
        "ObsGeoMax": f4(max(geo)), "ObsLineMedian": f4(statistics.median(line)),
        "ObsLineMax": f4(max(line)),
    })

    # Refinement.
    refine = load("refine.json")["rows"]
    grids = sorted({r["grid"] for r in refine}, reverse=True)
    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{Gap against lattice spacing $h$, with the achieved value held fixed.}",
        r"\label{tab:refine}", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{lr" + "r" * len(grids) + "}", r"\toprule",
        r"world & $c$" + "".join(f" & ${g:g}$" for g in grids) + r" \\", r"\midrule",
    ]
    for world in sorted({r["scenario"] for r in refine}):
        for ceiling in sorted({r["ceiling"] for r in refine}):
            mine = {r["grid"]: r for r in refine if r["scenario"] == world and r["ceiling"] == ceiling}
            lines.append(
                f"{name_of(world)} & {ceiling:.2f}"
                + "".join(f" & {f4(mine[g]['gap'])}" for g in grids) + r" \\"
            )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    (OUT / "refine.tex").write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    finest = [r for r in refine if r["grid"] == grids[-1]]
    macros["RefineFinest"] = f"{grids[-1]:g}"
    macros["RefineFinestSeconds"] = f"{max(r['seconds'] for r in finest):.0f}"

    # Safety.
    safety = load("safety.json")["rows"]
    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{What respecting a keep-out zone costs. The price lies between "
        r"\emph{at least}, a free trajectory that exists minus the bound on safe ones, "
        r"and \emph{at most}, the bound on free ones minus a safe trajectory that exists.}",
        r"\label{tab:safety}", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{lrrrrr}", r"\toprule",
        r" & & free & safe & \multicolumn{2}{c}{price} \\", r"\cmidrule(lr){5-6}",
        r"world & $c$ & ach & bnd & at least & at most \\", r"\midrule",
    ]
    for r in safety:
        lines.append(
            f"{name_of(r['scenario'])} & {r['ceiling']:.2f} & {f4(r['free_achieved'])} & "
            f"{f4(r['safe_bound']) if r['safe_bound'] is not None else 'none'} & "
            f"{f4(r['price_at_least']) if r['price_at_least'] else '0'} & "
            f"{f4(r['price_at_most']) if r['price_at_most'] is not None else 'none'} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    (OUT / "safety.tex").write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    priced = [r for r in safety if r["price_at_least"]]
    top = max(priced, key=lambda r: r["price_at_least"])
    macros.update({
        "SafetyPairs": len(safety), "SafetyPriced": len(priced),
        "SafetyTopPrice": f4(top["price_at_least"]),
        "SafetyTopWorld": name_of(top["scenario"]), "SafetyTopCeiling": f"{top['ceiling']:.2f}",
    })
    zones, _grid = merged("zones")
    if not zones and "--draft" in sys.argv:
        print("DRAFT: no zone records yet, using a stand-in")
        zones = [dict(seed=0, price_at_most=0.0, price_at_least=None, safe_bound=0.0)]
    both = [r for r in zones if r["price_at_most"] is not None and r["safe_bound"] is not None]
    zpriced = [r for r in zones if r["price_at_least"]]
    macros.update({
        "ZoneWorlds": len({r["seed"] for r in zones}), "ZonePairs": len(zones),
        "ZonePriced": len(zpriced),
        "ZonePricedShare": pct(len(zpriced) / len(zones)),
        "ZoneTopPrice": f4(max((r["price_at_least"] for r in zpriced), default=0.0)),
        "ZoneWidthMedian": f4(statistics.median(
            r["price_at_most"] - (r["price_at_least"] or 0.0) for r in both
        )),
        "ZoneFreeShare": pct(
            sum(1 for r in both if r["price_at_most"] <= 0.02) / len(both)
        ),
    })

    # What the two safeguards are worth.
    if (RESULTS / "ablate.json").is_file():
        ablate = load("ablate.json")["rows"]
        centre = [r["bound"] - r["free_centres_only"] for r in ablate]
        longest = [r["bound"] - r["longest_count_only"] for r in ablate]
        macros.update({
            "AblPairs": len(ablate),
            "AblCentreCount": sum(1 for v in centre if v > 1e-9),
            "AblCentreMax": f4(max(centre)),
            "AblLongestCount": sum(1 for v in longest if v > 1e-9),
            "AblLongestMax": f4(max(longest)),
        })
    elif "--draft" in sys.argv:
        macros.update({k: "0" for k in (
            "AblPairs", "AblCentreCount", "AblCentreMax", "AblLongestCount", "AblLongestMax"
        )})
    else:
        raise SystemExit("ablate.json is missing")

    body = "".join(
        f"\\newcommand{{\\{key}}}{{{value}}}\n" for key, value in sorted(macros.items())
    )
    (OUT / "numbers.tex").write_text(HEADER + body, encoding="utf-8")
    print(f"{len(macros)} numbers and 5 tables written to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
