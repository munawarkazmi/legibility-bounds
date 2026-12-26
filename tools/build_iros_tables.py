"""Write every table and every quoted number of the conference paper.

    python tools/build_iros_tables.py

Reads the records under results/iros/ and writes paper_iros/generated/. The
paper types no number by hand: a sentence that quotes a figure uses a macro
defined here, so it cannot disagree with the record it came from. Nothing is
written if any record reports a violation, or was produced against a geometry
other than the one this repository is pinned to.

One world never carries two lower ends for the same question. Wherever two
runs found a trajectory for the same world, budget and observer, the better
of the two is the lower end in every table that mentions it. That includes
the runs of the gradient method and CMA-ES (the `strong` records): whatever
they found that beats the witness is the lower end from then on. Any admissible
trajectory measured by the reference metric is a valid lower end, so taking
the best one found is not a choice between results.

A lower end is printed rounded down and a bound rounded up, so an interval as
printed always contains the one computed, and a difference shown beside two
printed figures is the difference of those figures. A reader who subtracts
two columns gets the third, and no printed certificate claims more than the
record does. Statistics over many worlds are taken from the records unrounded.

With --draft, records that have not been produced yet are replaced by
stand-ins so that the paper can be typeset while they run. A draft build
says so on every line it invents and must never be circulated.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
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
DRAFT = "--draft" in sys.argv


def strong_offers(found):
    """What one run of the two optimisers found, each with the name of its source.

    In the order they are offered, so that a tie stays with the earlier one.
    A CMA-ES route handed to the witness's own timing is a CMA-ES result, and
    the best trajectory that never doubles back belongs to whichever of the
    two searches it came from.
    """
    steady = "gradient" if found["steady_from"].startswith("climb") else "cmaes"
    return [(found["evolve"], "cmaes"), (found["evolve_retimed"], "cmaes"),
            (found["climb"], "gradient"), (found["steady"], steady)]
# The world that is open_pair with a keep-out zone added. Without the zone
# respected it is the same problem, so it is not a designed world of its own.
SAME_AS = {"keep_out_shortcut": "open_pair"}


def load(name):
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
        if "grid" in record:
            grids.add(record["grid"])
    if len(grids) > 1:
        raise SystemExit(f"{prefix} records were made at different lattices")
    return rows, (grids.pop() if grids else None)


def missing(what):
    if not DRAFT:
        raise SystemExit(f"{what} is missing")
    print(f"DRAFT: {what} is missing, its numbers are left as ??")


# What is added to every bound before it is reported. A bound's distances,
# exponentials and sums are rounded to nearest and not outwards. Their
# combined effect on a bound is below 1e-11 by a forward analysis, which
# STATUS.md sets out, and measured at 1.6e-13 at most by moving each world.
# The margin is a hundred times the first. It is added wherever a bound is
# printed or decides a claim, and no other printed figure may turn on it.
MARGIN = 1e-9


def f4(value):
    """A statistic to four places, which the margin on a bound must not move."""
    shown = f"{value:.4f}"
    if isinstance(value, Decimal):
        return shown  # made of figures as printed, the margin already in them
    if round(value + MARGIN, 4) != round(value, 4) or round(value - MARGIN, 4) != round(value, 4):
        raise SystemExit(f"a printed figure, {value!r}, turns on the margin added to a bound")
    return shown


PLACE = Decimal("0.0001")


def down(value):
    """A measured legibility as printed: four places, never above the record."""
    return Decimal(repr(float(value))).quantize(PLACE, rounding=ROUND_FLOOR)


def up(value):
    """A bound as printed: the margin added, then four places, never below."""
    return (Decimal(repr(float(value))) + Decimal(repr(MARGIN))).quantize(
        PLACE, rounding=ROUND_CEILING
    )


def middle_of(values):
    """The median of printed figures, to the same four places."""
    values = sorted(values)
    half = len(values) // 2
    mid = values[half] if len(values) % 2 else (values[half - 1] + values[half]) / 2
    return mid.quantize(PLACE, rounding=ROUND_HALF_UP)


def f3(value):
    return f"{value:.3f}"


def pct(share):
    return f"{100 * share:.0f}"


def count(value):
    return f"{value:,}".replace(",", r"\,")


def word(value):
    """A small count written out, as running text wants it."""
    names = ("zero one two three four five six seven eight nine ten eleven twelve").split()
    return names[value] if 0 <= value < len(names) else str(value)


def quantile(values, q):
    values = sorted(values)
    if not values:
        return float("nan")
    position = q * (len(values) - 1)
    low = int(position)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (position - low)


def sci(value):
    """A small magnitude to two figures, rounded up so that "at most" holds."""
    exponent = math.floor(math.log10(value))
    mantissa = math.ceil(value / 10 ** exponent * 10 - 1e-9) / 10
    if mantissa >= 10:
        mantissa, exponent = 1.0, exponent + 1
    return f"{mantissa:g} \\times 10^{{{exponent}}}"


def name_of(world):
    return world.replace("_", r"\_")


def table(name, lines):
    (OUT / name).write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    macros = {}

    # ------------------------------------------------------------------
    # Designed worlds, and the keep-out prices that share their lower ends.
    suite = load("suite.json")
    safety = load("safety.json")["rows"]
    rows = [dict(r) for r in suite["rows"]]
    # The local search at its default size. What the local search found is the
    # better of that run and the shorter one made first.
    default_size = {}
    if (RESULTS / "baseline_designed.json").is_file():
        record = load("baseline_designed.json")
        default_size = {(r["scenario"], r["ceiling"]): r["search"] for r in record["rows"]}
        macros["BaselineEvaluations"] = count(record["evaluations"])
    else:
        missing("baseline_designed.json")

    def with_default_search(r):
        again = default_size.get((r["scenario"], r["ceiling"]))
        if again is not None and again > r["search"]:
            r["search"] = again
        if r["search"] > r["bound"] + 1e-12:
            raise SystemExit(f"{r['scenario']}: the local search stands above the bound")
        r["achieved"] = max(r["achieved"], r["search"])
        r["source"] = "planned" if (r["planned"] or 0.0) >= r["search"] else "search"
        return r

    rows = [with_default_search(r) for r in rows]
    by_key = {(r["scenario"], r["ceiling"]): r for r in rows}
    by_key_names = {r["scenario"] for r in rows}
    for alias, original in SAME_AS.items():
        for r in rows:
            if r["scenario"] == alias:
                twin = by_key[(original, r["ceiling"])]
                if abs(twin["bound"] - r["bound"]) > 1e-12:
                    raise SystemExit(f"{alias} and {original} are not the same problem")

    # The best free trajectory known for each world and budget, whichever run
    # found it, and which of the two ways of looking it came from. The alias
    # and its original share theirs.
    best_free, best_from = {}, {}

    def offer(world, ceiling, value, source):
        if value is None:
            return
        key = (SAME_AS.get(world, world), ceiling)
        if value > best_free.get(key, 0.0):
            best_free[key], best_from[key] = value, source

    for r in rows:
        offer(r["scenario"], r["ceiling"], r["planned"], "planned")
        offer(r["scenario"], r["ceiling"], r["search"], "search")
    # The gradient method and CMA-ES, run in every designed world. A CMA-ES
    # route handed to the witness's own timing, and the search made again
    # under the rule against doubling back, are CMA-ES results too.
    strong_designed = {}
    if (RESULTS / "strong_designed.json").is_file():
        strong_designed = {
            (r["scenario"], r["ceiling"]): r for r in load("strong_designed.json")["rows"]
        }
    else:
        missing("strong_designed.json")

    def offer_strong(world, ceiling, found):
        for value, source in strong_offers(found):
            offer(world, ceiling, value, source)

    for (world, ceiling), found in strong_designed.items():
        if world in by_key_names:
            if abs(found["bound"] - by_key[(world, ceiling)]["bound"]) > 1e-12:
                raise SystemExit(f"{world}: the strong run was set against another bound")
            offer_strong(world, ceiling, found)
    for r in safety:
        # A trajectory that keeps out of the zone is admissible without the
        # zone as well, so a safe lower end is also a free one.
        for kind in ("free", "safe"):
            offer(r["scenario"], r["ceiling"], r[f"{kind}_planned"], "planned")
            offer(r["scenario"], r["ceiling"], r[f"{kind}_search"], "search")
            parts = [v for v in (r[f"{kind}_planned"], r[f"{kind}_search"]) if v]
            if (max(parts) if parts else None) != (r[f"{kind}_achieved"] or None):
                raise SystemExit(f"{r['scenario']}: a lower end that neither search explains")
        if (r["safe_search"] or 0.0) > (r["safe_planned"] or 0.0):
            raise SystemExit("the paper says the local search supplies no lower end")
    for r in rows:
        key = (SAME_AS.get(r["scenario"], r["scenario"]), r["ceiling"])
        r["achieved"], r["source"] = best_free[key], best_from[key]
        r["gap"] = r["bound"] - r["achieved"]
        if r["gap"] < 0:
            raise SystemExit(f"{r['scenario']} at {r['ceiling']}: a trajectory above its bound")
    rows = [r for r in rows if r["scenario"] not in SAME_AS]

    cup = []
    if (RESULTS / "cup.json").is_file():
        cup = [with_default_search(dict(r)) for r in load("cup.json")["rows"]]
        # A path round the cup turns at four corners, which three waypoints
        # cannot represent, so there the local search is the five-waypoint one.
        if (RESULTS / "cup_five.json").is_file():
            five = {r["ceiling"]: r["search_five"] for r in load("cup_five.json")["rows"]}
            for r in cup:
                found = five[r["ceiling"]]
                if found is not None and found > r["bound"]:
                    raise SystemExit("the five-waypoint search stands above the cup's bound")
                r["search"] = max(r["shortest"], found or 0.0)
                r["achieved"] = max(r["achieved"], r["search"])
                r["source"] = "planned" if (r["planned"] or 0.0) >= r["search"] else "search"
        else:
            missing("cup_five.json")
        for r in cup:
            found = strong_designed.get((r["scenario"], r["ceiling"]))
            if found is not None:
                if abs(found["bound"] - r["bound"]) > 1e-12:
                    raise SystemExit("the cup's strong run was set against another bound")
                for value, source in strong_offers(found):
                    if value is not None and value > r["achieved"]:
                        r["achieved"], r["source"] = value, source
            r["gap"] = r["bound"] - r["achieved"]
            if r["gap"] < 0:
                raise SystemExit("a trajectory in the cup stands above its bound")
    else:
        missing("cup.json")
    designed = rows + cup
    ceilings = sorted({r["ceiling"] for r in rows})
    # The designed worlds are printed row by row, so their gaps are those of
    # the printed figures.
    for r in designed:
        r["shown_gap"] = up(r["bound"]) - down(r["achieved"])
    gaps = [r["shown_gap"] for r in designed]
    widest = max(designed, key=lambda r: r["shown_gap"])
    convex_worlds = sorted({r["scenario"] for r in rows})
    macros.update({
        "SuiteWorlds": len({r["scenario"] for r in designed}),
        "SuiteConvexWorlds": len(convex_worlds),
        "SuiteCeilings": len(ceilings),
        "SuitePairs": len(designed),
        "SuiteLattice": f"{suite['grid']:g}",
        "SuiteUncertified": sum(r["uncertified_cells"] for r in suite["rows"]),
        "SuiteGapMedian": f4(middle_of(gaps)),
        "SuiteGapMax": f4(widest["shown_gap"]),
        "SuiteGapMaxWorld": name_of(widest["scenario"]),
        "SuiteGapMaxCeiling": f"{widest['ceiling']:.2f}",
        "SuitePlannedWins": sum(1 for r in designed if r["source"] == "planned"),
        "SuiteCmaWins": sum(1 for r in designed if r["source"] == "cmaes"),
        "SuiteGradientWins": sum(1 for r in designed if r["source"] == "gradient"),
    })
    if (macros["SuitePlannedWins"] + macros["SuiteCmaWins"] + macros["SuiteGradientWins"]
            != len(designed)):
        raise SystemExit("the paper names three sources for the designed worlds' lower ends")
    for ceiling in ceilings:
        here = [r["shown_gap"] for r in designed if r["ceiling"] == ceiling]
        tag = {1.05: "A", 1.1: "B", 1.25: "C", 1.5: "D"}[ceiling]
        macros[f"SuiteGapMedian{tag}"] = f4(middle_of(here))
    # Where two different ways of looking for a trajectory agree. The cup is
    # left out: the local search stays on the wrong side of it, which is its
    # own result and is reported as one.
    tight = [r for r in rows if r["ceiling"] == ceilings[0] and r["planned"] is not None]
    if strong_designed:
        # Rounded up, since the paper says "within".
        macros["SuiteTightAgree"] = f3(math.ceil(1000 * max(
            abs(strong_designed[(r["scenario"], r["ceiling"])]["evolve"] - r["planned"])
            for r in tight
        ) - 1e-9) / 1000)

    lines = [
        r"\begin{table*}[t]", r"\centering",
        r"\caption{The designed worlds at four cost budgets $c$. \emph{ach} is the "
        r"legibility of a trajectory that exists, measured by the reference metric; "
        r"\emph{bnd} is the bound that no trajectory within the budget exceeds; "
r"\emph{sp} is the legibility of the shortest path. The obstacle in \emph{cup} "
        r"is not convex. "
        r"Lattice $h = " + macros["SuiteLattice"] + r"$, $\beta = 1$.}",
        r"\label{tab:suite}", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{lr" + "rrr" * len(ceilings) + "}", r"\toprule",
        r" & " + "".join(
            rf" & \multicolumn{{3}}{{c}}{{$c = {c:.2f}$}}" for c in ceilings
        ) + r" \\",
        "".join(rf"\cmidrule(lr){{{3 + 3 * i}-{5 + 3 * i}}}" for i in range(len(ceilings))),
        r"world & sp" + r" & ach & bnd & gap" * len(ceilings) + r" \\", r"\midrule",
    ]
    for world in convex_worlds + sorted({r["scenario"] for r in cup}):
        mine = {r["ceiling"]: r for r in designed if r["scenario"] == world}
        cells = "".join(
            f" & {down(mine[c]['achieved'])} & {up(mine[c]['bound'])} & {mine[c]['shown_gap']}"
            for c in ceilings
        )
        lines.append(f"{name_of(world)} & {down(mine[ceilings[0]]['shortest'])}{cells} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table*}"]
    table("suite.tex", lines)

    example = next(r for r in rows if r["scenario"] == "wall_choice" and r["ceiling"] == 1.5)
    threshold = int(example["bound"] * 100) / 100 + 0.01
    assert threshold > example["bound"]
    middle = next(r for r in rows if r["scenario"] == "fan_middle" and r["ceiling"] == 1.25)
    if strong_designed:
        steady = strong_designed[("fan_middle", 1.25)]["steady"]
        macros["MiddleSteady"] = down(steady)
        if not steady < middle["planned"] - 0.01:
            raise SystemExit("the paper says refusing to double back costs fan_middle something")
        example_strong = strong_designed[("wall_choice", 1.5)]
        macros["ExampleGradient"] = down(example_strong["climb"])
    macros.update({
        "ExampleAchieved": down(example["achieved"]), "ExampleBound": up(example["bound"]),
        "ExampleThreshold": f"{threshold:.2f}", "ExampleShortest": down(example["shortest"]),
        "MiddleShortest": down(middle["shortest"]), "MiddleSearch": down(middle["search"]),
        "MiddlePlanned": down(middle["planned"]), "MiddleBound": up(middle["bound"]),
    })
    if cup:
        tightest = min(cup, key=lambda r: r["ceiling"])
        loosest = max(cup, key=lambda r: r["ceiling"])
        macros.update({
            "CupGapMax": f4(max(r["shown_gap"] for r in cup)),
            "CupShortest": down(tightest["shortest"]),
            "CupAchievedTight": down(tightest["achieved"]),
            "CupAchievedLoose": down(loosest["achieved"]),
            "CupBoundLoose": up(loosest["bound"]),
            "CupUncertified": max(r["uncertified_cells"] for r in cup),
            "CupPieceCells": cup[0]["cell_kinds"][5],
        })
        if macros["CupUncertified"] != 0:
            raise SystemExit("the paper says the cup world leaves no cell to the fallback")
        macros.update({
            "CupSearchTight": down(tightest["search"]),
            "CupSearchLoose": down(loosest["search"]),
        })
        if strong_designed:
            ours = [strong_designed[(r["scenario"], r["ceiling"])] for r in cup]
            macros.update({
                "CupGradientTight": down(min(ours, key=lambda r: r["ceiling"])["climb"]),
                "CupGradientLoose": down(max(ours, key=lambda r: r["ceiling"])["climb"]),
                # The witness and CMA-ES both go over the top; how far apart
                # they end, rounded up since the paper says "within".
                "CupTwoAgree": f3(math.ceil(1000 * max(
                    abs(o["evolve"] - r["planned"]) for o, r in zip(ours, cup)
                ) - 1e-9) / 1000),
            })
            if max(o["climb"] for o in ours) > min(r["planned"] for r in cup) - 0.1:
                raise SystemExit("the paper says the gradient method stays below the cup")

    # Keep-out prices on the designed worlds, from the shared lower ends. Both
    # ends of both intervals are printed, so that each price can be checked.
    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{What respecting a keep-out zone costs in \world{WORLDS}, with the "
        r"lower end (ach) and the bound (bnd) of the free and of the safe problem. The "
        r"price is \emph{at least} the free lower end less the safe bound, and \emph{at "
        r"most} the free bound less the safe lower end.}",
        r"\label{tab:safety}", r"\setlength{\tabcolsep}{4.5pt}",
        r"\begin{tabular}{rrrrrrr}", r"\toprule",
        r" & \multicolumn{2}{c}{free} & \multicolumn{2}{c}{safe} & \multicolumn{2}{c}{price} \\",
        r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}\cmidrule(lr){6-7}",
        r"$c$ & ach & bnd & ach & bnd & at least & at most \\",
    ]
    priced, last_world, table_worlds = [], None, []
    for r in safety:
        world = SAME_AS.get(r["scenario"], r["scenario"])
        free = down(best_free[(world, r["ceiling"])])
        free_bound = by_key[(world, r["ceiling"])]["bound"]
        if abs(free_bound - r["free_bound"]) > 1e-9:
            raise SystemExit(f"{r['scenario']}: two free bounds for one world and budget")
        # Both sides from the figures as printed, each rounded the way that
        # cannot overstate it: the least the zone costs is a lower end less a
        # bound, and the most is a bound less a lower end.
        at_least = free - up(r["safe_bound"]) if r["safe_bound"] is not None else None
        at_most = (
            up(free_bound) - down(r["safe_achieved"])
            if r["safe_achieved"] is not None else None
        )
        if at_least is not None and at_most is not None and at_least > at_most:
            raise SystemExit(f"{r['scenario']} at {r['ceiling']}: the price bracket is inverted")
        if at_least is not None and at_least > 0:
            priced.append((at_least, r))
        if r["scenario"] != last_world:
            last_world = r["scenario"]
            lines.append(r"\midrule")
            table_worlds.append(name_of(r["scenario"]))
        lines.append(
            f"{r['ceiling']:.2f} & {free} & {up(free_bound)} & "
            f"{down(r['safe_achieved']) if r['safe_achieved'] is not None else 'none'} & "
            f"{up(r['safe_bound']) if r['safe_bound'] is not None else 'none'} & "
            f"{at_least if at_least is not None and at_least > 0 else '0'} & "
            f"{at_most if at_most is not None else 'none'} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    if len(table_worlds) != 2:
        raise SystemExit("the caption of the keep-out table names two worlds, above and below")
    lines = [
        line.replace(r"\world{WORLDS}", r"\world{" + table_worlds[0] + r"} (above) and \world{"
                     + table_worlds[1] + "} (below)")
        for line in lines
    ]
    table("safety.tex", lines)
    top_price, top = max(priced, key=lambda item: item[0])
    macros.update({
        "SafetyPairs": len(safety), "SafetyPriced": len(priced),
        "SafetyTopPrice": f4(top_price),
        "SafetyTopWorld": name_of(top["scenario"]), "SafetyTopCeiling": f"{top['ceiling']:.2f}",
    })
    if load("safety.json")["grid"] != suite["grid"]:
        raise SystemExit("the paper gives one lattice for every designed world")
    if macros["SuiteUncertified"] != 0:
        raise SystemExit("the paper says no cell of a designed world's free problem was given the fallback")
    # Which cells were given the bounds that need no representative. The paper
    # says the only ones anywhere are in one keep-out world, where the zone
    # touches a pillar.
    if not (RESULTS / "fallback.json").is_file():
        missing("the count of cells given the fallback in the keep-out worlds")
    else:
        fallen = load("fallback.json")
        if fallen["grid"] != suite["grid"]:
            raise SystemExit("the fallback cells were counted at another lattice")
        if {r["scenario"] for r in fallen["rows"]} != {r["scenario"] for r in safety}:
            raise SystemExit("the fallback cells were not counted in every designed keep-out world")
        if any(r["free_uncertified_cells"] for r in fallen["rows"] + fallen["random_rows"]):
            raise SystemExit("a cell of a free problem was given the fallback")
        with_cells = [r for r in fallen["rows"] if r["safe_uncertified_cells"]]
        if len(with_cells) != 1 or name_of(with_cells[0]["scenario"]) != name_of(top["scenario"]):
            raise SystemExit("the paper says the fallback is used only where the zone touches the pillar")
        if any(r["safe_uncertified_cells"] for r in fallen["random_rows"]):
            raise SystemExit("a cell of a random keep-out world was given the fallback")
        macros["SafetyFallbackCells"] = with_cells[0]["safe_uncertified_cells"]
        fallback_seeds = {r["seed"] for r in fallen["random_rows"]}
        fallback_random_grid = fallen["random_grid"]
    zones, zones_grid = merged("zones")
    both = [r for r in zones if r["price_at_most"] is not None and r["safe_bound"] is not None]
    zpriced = [r for r in zones if r["price_at_least"] and r["price_at_least"] > MARGIN]
    macros.update({
        "ZoneWorlds": len({r["seed"] for r in zones}), "ZonePairs": len(zones),
        "ZonePriced": len(zpriced),
        "ZoneTopPrice": down(max((r["price_at_least"] - MARGIN for r in zpriced), default=0.0)),
        "ZoneWidthMedian": f4(statistics.median(
            r["price_at_most"] - (r["price_at_least"] or 0.0) for r in both
        )),
        "ZoneFreeShare": pct(
            sum(1 for r in both if r["price_at_most"] + MARGIN <= 0.02) / len(both)
        ),
    })
    if len(zpriced) != 1:
        raise SystemExit("the paper speaks of the one random world whose zone has a price")

    # ------------------------------------------------------------------
    # Random worlds: convex obstacles, and unions of convex obstacles.
    rand, grid = merged("random")
    seeds = {r["seed"] for r in rand}
    r_ceilings = sorted({r["ceiling"] for r in rand})

    nonc, nonc_grid = merged("nonconvex")
    if not nonc:
        missing("the non-convex worlds")
    elif nonc_grid != grid:
        raise SystemExit("the non-convex worlds were bounded at a different lattice")

    if zones_grid != grid:
        raise SystemExit("the paper gives one lattice for every random world")
    if (RESULTS / "fallback.json").is_file() and (
            fallback_seeds != {r["seed"] for r in zones} or fallback_random_grid != grid):
        raise SystemExit("the fallback cells were not counted in every random keep-out world")
    macros["SearchedRandomWorlds"] = len(seeds) + len({r["seed"] for r in nonc})
    # Every trajectory the reference metric measured in these worlds, by the
    # search that produced it. Kept from the records as they were written,
    # before any of them is credited with another search's result.
    ledger = {}

    def note(family, seed, ceiling, value, source):
        if value is not None:
            ledger.setdefault((family, seed, ceiling), []).append((value, source))

    for family, records in (("random", rand), ("nonconvex", nonc)):
        for r in records:
            note(family, r["seed"], r["ceiling"], r["planned"], "witness")
            note(family, r["seed"], r["ceiling"], r["search"], "local")

    base_rows, _ = merged("baseline")
    nonc_base_rows, _ = merged("nonconvexbaseline")
    for family, records, again_rows in (("random", rand, base_rows),
                                        ("nonconvex", nonc, nonc_base_rows)):
        wanted = {(r["seed"], r["ceiling"]) for r in records}
        for r in again_rows:
            if (r["seed"], r["ceiling"]) in wanted:
                note(family, r["seed"], r["ceiling"], r["search"], "local")
    measured_again = 0
    for records, again_rows, what in (
        (rand, base_rows, "the default-size search on the random worlds"),
        (nonc, nonc_base_rows, "the default-size search on the non-convex worlds"),
    ):
        again = {(r["seed"], r["ceiling"]): r["search"] for r in again_rows}
        if records and not {(r["seed"], r["ceiling"]) for r in records} <= set(again):
            missing(what)
        for r in records:
            found = again.get((r["seed"], r["ceiling"]))
            if found is None:
                continue
            measured_again += 1
            if found > r["bound"]:
                raise SystemExit(f"{r['scenario']}: the local search stands above the bound")
            if r["search"] is None or found > r["search"]:
                r["search"] = found
            if found > r["achieved"]:
                r["achieved"] = found
                r["gap"] = r["bound"] - found
            r["worst_margin"] = min(r["worst_margin"], r["bound"] - found)

    # A search that comes back with nothing admissible is credited with the
    # shortest path, which is where it starts from. The designed worlds were
    # always treated that way; leaving such a case out of a share instead
    # would change what the share is of.
    # Counted first: a credited shortest path is not a trajectory the search
    # returned, and it is not among those the reference metric measured.
    returned = sum(
        (r["planned"] is not None) + (r["search"] is not None) for r in rand + nonc
    )
    credited = 0
    for r in rand + nonc:
        if r["search"] is None or r["search"] < r["shortest"]:
            credited += 1
            r["search"] = r["shortest"]
    macros["SearchCredited"] = credited

    # The local search again, larger still and with more shape, where that was
    # run. If it found something better than the witness, that is the lower end.
    budget, _ = merged("budget")
    if not budget:
        missing("the larger search")
    if budget:
        span = sorted({r["seed"] for r in budget})
        if span != list(range(0, span[-1] + 1)):
            raise SystemExit("the paper calls the larger search's worlds the first ones")
    larger = {(r["seed"], r["ceiling"]): r for r in budget}
    for r in budget:
        note("random", r["seed"], r["ceiling"], r["large"], "local")
        note("random", r["seed"], r["ceiling"], r["large_five"], "local")
    for r in rand:
        again = larger.get((r["seed"], r["ceiling"]))
        if again is None:
            continue
        found = max(v for v in (again["large"], again["large_five"], 0.0) if v is not None)
        if found > r["bound"]:
            raise SystemExit(f"world {r['seed']}: the larger search stands above the bound")
        if found > r["achieved"]:
            r["achieved"] = found
            r["gap"] = r["bound"] - found

    # The gradient method and CMA-ES, in every random world. Each result was
    # measured by the reference metric when it was recorded; whatever beats
    # the lower end so far becomes it.
    strong_rand, _ = merged("strong_random")
    strong_nonc, _ = merged("strong_nonconvex")
    measured_strong = 0
    for records, strong, what, family in (
        (rand, strong_rand, "the gradient method and CMA-ES on the random worlds", "random"),
        (nonc, strong_nonc, "the gradient method and CMA-ES on the non-convex worlds", "nonconvex"),
    ):
        found = {(r["scenario"], r["ceiling"]): r for r in strong}
        if len(found) != len(strong):
            raise SystemExit(f"{what}: a world and budget recorded twice")
        if records and {(r["scenario"], r["ceiling"]) for r in records} != set(found):
            missing(what)
        for r in records:
            mine = found.get((r["scenario"], r["ceiling"]))
            r["source"] = "planned" if (r["planned"] or 0.0) >= r["achieved"] - 1e-12 else "search"
            if mine is None:
                for key in ("climb", "evolve", "steady"):
                    r[key] = None
                r["evolve_doubles_back"] = None
                continue
            if abs(mine["bound"] - r["bound"]) > 1e-12:
                raise SystemExit(f"{r['scenario']}: the strong run was set against another bound")
            for value, source in strong_offers(mine):
                if value is not None and value > r["bound"]:
                    raise SystemExit(f"{r['scenario']}: a trajectory above its bound")
                if value is not None and value > r["achieved"]:
                    r["achieved"], r["source"] = value, source
            r["gap"] = r["bound"] - r["achieved"]
            r["worst_margin"] = min(r["worst_margin"], mine["worst_margin"])
            measured_strong += mine["measured"]
            note(family, r["seed"], r["ceiling"], mine["climb"], "gradient")
            note(family, r["seed"], r["ceiling"], mine["evolve"], "cmaes")
            note(family, r["seed"], r["ceiling"], mine["evolve_retimed"], "cmaes")
            note(family, r["seed"], r["ceiling"], mine["steady"], "steady")
            for key in ("climb", "evolve", "steady", "evolve_doubles_back",
                        "climb_evaluations", "evolve_evaluations"):
                r[key] = mine[key]
            if mine["steady"] is None:
                raise SystemExit(f"{r['scenario']}: nothing that never doubles back was measured")

    # Gradient ascent started from every route CMA-ES is started from, on the
    # worlds with convex obstacles, with each optimiser timed apart. That run
    # made the earlier two again and was stopped if either came back
    # different, and the same is required here of what it wrote down.
    same_rand, _ = merged("sameroutes_random")
    if strong_rand and not same_rand:
        missing("gradient ascent from the routes CMA-ES starts from")
    if same_rand:
        found = {(r["scenario"], r["ceiling"]): r for r in same_rand}
        if len(found) != len(same_rand) or set(found) != {(r["scenario"], r["ceiling"]) for r in rand}:
            raise SystemExit("gradient ascent from CMA-ES's routes does not cover the random worlds once each")
        for r in rand:
            mine = found[(r["scenario"], r["ceiling"])]
            if any(abs(mine[key] - r[key]) > 1e-12 for key in ("bound", "climb", "evolve")):
                raise SystemExit(f"{r['scenario']}: the timed run is not the run on record")
            if mine["climb_routes"] > r["bound"]:
                raise SystemExit(f"{r['scenario']}: a trajectory above its bound")
            if mine["climb_routes"] < r["climb"] - 1e-12 or mine["climb_from_routes"][0] != mine["climb"]:
                raise SystemExit(f"{r['scenario']}: the first route is the shortest path")
            if mine["climb_routes"] > r["achieved"]:
                r["achieved"], r["source"] = mine["climb_routes"], "gradient"
                r["gap"] = r["bound"] - r["achieved"]
            r["worst_margin"] = min(r["worst_margin"], mine["worst_margin"])
            measured_strong += mine["measured"]
            for value in mine["climb_from_routes"][1:]:
                note("random", r["seed"], r["ceiling"], value, "gradient")
            for key in ("climb_routes", "climb_routes_evaluations", "climb_routes_seconds",
                        "climb_seconds", "evolve_seconds", "routes_seconds", "field_seconds",
                        "routes"):
                r[key] = mine[key]
        setups_same = {
            tuple(load(path.name)[key] for key in (
                "climb_waypoints", "evolve_waypoints", "evolve_population",
                "evolve_generations", "evolve_starts_at_most", "field_grid"))
            for path in sorted(RESULTS.glob("sameroutes_*.json"))
        }

    # How the two optimisers were set up, which every one of their records
    # states, and which the paper quotes from them.
    setups = set()
    for path in sorted(RESULTS.glob("strong_*.json")):
        record = load(path.name)
        setups.add(tuple(record[key] for key in (
            "climb_waypoints", "evolve_waypoints", "evolve_population",
            "evolve_generations", "evolve_starts_at_most", "field_grid", "detour",
        )))
    if len(setups) > 1:
        raise SystemExit("the optimisers were not set up the same way in every record")
    if setups:
        setup = setups.pop()
        if abs(setup[6] - math.sqrt(2.0)) > 1e-12:
            raise SystemExit("the paper gives the limit on doubling back as the root of two")
        if same_rand and setups_same != {setup[:6]}:
            raise SystemExit("the timed run set the optimisers up differently")
        macros.update({
            "SearchGradWaypoints": setup[0], "SearchEvolveWaypoints": setup[1],
            "SearchEvolvePopulation": setup[2], "SearchEvolveGenerations": setup[3],
            "SearchEvolveStarts": setup[4], "SearchFieldGrid": f"{setup[5]:g}",
        })

    SEARCHES = ("search", "climb", "evolve")

    def reached(r, key):
        """What a search is credited with: its result, or the shortest path."""
        return max(r["shortest"], r[key]) if r.get(key) is not None else r["shortest"]

    def near(records, key):
        return sum(
            1 for r in records if r["bound"] + MARGIN - reached(r, key) <= 0.03
        ) / len(records)

    def short_big(records, key):
        return sum(1 for r in records if r["achieved"] - reached(r, key) >= 0.05) / len(records)

    def family_rows(records, label):
        out = []
        for ceiling in r_ceilings:
            here = [r for r in records if r["ceiling"] == ceiling]
            if not here:
                continue
            g = [r["gap"] for r in here]
            cells = [label, f"{ceiling:.2f}", str(len(here)), f4(statistics.median(g)),
                     f4(quantile(g, 0.9)), f4(max(g))]
            cells += [pct(near(here, key)) for key in SEARCHES]
            cells += [pct(short_big(here, key)) for key in SEARCHES]
            steady = [r["bound"] - r["steady"] for r in here]
            cells += [
                pct(sum(1 for r in here if r["evolve_doubles_back"]) / len(here)),
                f4(statistics.median(steady)),
                pct(sum(1 for v in steady if v + MARGIN <= 0.03) / len(steady)),
            ]
            out.append(" & ".join(cells) + r" \\")
            label = ""
        return out

    lines = [
        r"\begin{table*}[t]", r"\centering",
        r"\caption{Random worlds, lattice $h = " + f"{grid:g}" + r"$. \emph{gap} is the "
        r"bound less the best trajectory found. The next six columns give, for the "
        r"three-waypoint local search, the gradient method and CMA-ES, the share of cases "
        r"certified within 0.03 of the optimum and the share at least 0.05 below a "
        r"trajectory that exists. The last three concern doubling back: how often what "
        r"CMA-ES returns does, and the median gap and the share within 0.03 for the best "
        r"trajectory found that does not.}",
        r"\label{tab:random}", r"\setlength{\tabcolsep}{3.4pt}",
        r"\begin{tabular}{lrrrrrrrrrrrrrr}", r"\toprule",
        r" & & & \multicolumn{3}{c}{gap} & \multicolumn{3}{c}{within 0.03 of the bound (\%)}"
        r" & \multicolumn{3}{c}{at least 0.05 short (\%)}"
        r" & \multicolumn{3}{c}{doubling back} \\",
        r"\cmidrule(lr){4-6}\cmidrule(lr){7-9}\cmidrule(lr){10-12}\cmidrule(lr){13-15}",
        r"obstacles & $c$ & worlds & median & 90\% & max & local & gradient & CMA-ES"
        r" & local & gradient & CMA-ES & occurs (\%) & gap without & $\le 0.03$ (\%) \\",
        r"\midrule",
    ]
    lines += family_rows(rand, "convex")
    if nonc:
        lines.append(r"\midrule")
        lines += family_rows(nonc, "non-convex")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table*}"]
    table("random.tex", lines)

    with_search = [r for r in rand if r["search"] is not None]
    short = [r["achieved"] - r["search"] for r in with_search]
    regret = [r["bound"] - r["search"] for r in with_search]
    rankable, pairs = 0, 0
    for ceiling in r_ceilings:
        here = [r for r in rand if r["ceiling"] == ceiling]
        for i, a in enumerate(here):
            for b in here[i + 1:]:
                pairs += 1
                rankable += (
                    a["bound"] + MARGIN < b["achieved"] or b["bound"] + MARGIN < a["achieved"]
                )
    first_rows = {}
    for r in rand:
        first_rows.setdefault(r["seed"], r)
    gaps = [r["gap"] for r in rand]
    macros.update({
        "RandWorlds": len(seeds), "RandPairs": len(rand), "RandLattice": f"{grid:g}",
        "RandCeilings": len(r_ceilings),
        "RandGapMedian": f4(statistics.median(gaps)),
        "RandGapNinety": f4(quantile(gaps, 0.9)),
        "RandGapMax": f4(max(gaps)),
        "RandRankable": pct(rankable / pairs),
        "RandSearchNearShare": pct(sum(1 for v in regret if v + MARGIN <= 0.03) / len(regret)),
        "RandShortBigShare": pct(sum(1 for v in short if v >= 0.05) / len(short)),
        "RandShortMax": f4(max(short)),
        "RandUncertified": sum(r["uncertified_cells"] for r in first_rows.values()),
        "RandBuildSeconds": f"{statistics.median(r['build_seconds'] for r in rand):.1f}",
        "RandBoundSeconds": f"{statistics.median(r['bound_seconds'] for r in rand):.2f}",
        "RandWitnessSeconds": f"{statistics.median(r['witness_seconds'] for r in rand):.1f}",
        "RandRetracedMedian": pct(statistics.median(
            r["retraced"] for r in rand if r["retraced"] is not None
        )),
    })
    if strong_rand:
        def worst_short(records, key):
            return max(r["achieved"] - reached(r, key) for r in records)

        macros.update({
            "RandGradNearShare": pct(near(rand, "climb")),
            "RandGradShortBigShare": pct(short_big(rand, "climb")),
            "RandGradShortMax": f4(worst_short(rand, "climb")),
            "RandEvolveNearShare": pct(near(rand, "evolve")),
            "RandEvolveShortBig": sum(1 for r in rand if r["achieved"] - reached(r, "evolve") >= 0.05),
            "RandEvolveShortMax": f4(worst_short(rand, "evolve")),
            "RandCmaWins": sum(1 for r in rand if r["source"] == "cmaes"),
            "RandPlannedWins": sum(1 for r in rand if r["source"] == "planned"),
            "RandGradWins": sum(1 for r in rand if r["source"] == "gradient"),
            "RandEvolveEvaluations": count(int(statistics.median(r["evolve_evaluations"] for r in rand))),
            "RandGradEvaluations": count(int(statistics.median(r["climb_evaluations"] for r in rand))),
        })
        if same_rand:
            worlds_once = {}
            for r in rand:
                worlds_once.setdefault(r["seed"], r)
            macros.update({
                # Gradient ascent from every route CMA-ES is started from.
                "RandGradRoutesNearShare": pct(near(rand, "climb_routes")),
                "RandGradRoutesShortBigShare": pct(short_big(rand, "climb_routes")),
                "RandGradRoutesShortMax": f4(worst_short(rand, "climb_routes")),
                "RandGradRoutesEvaluations": count(int(statistics.median(
                    r["climb_routes_evaluations"] for r in rand))),
                "RandGradRoutesBeatsCma": sum(
                    1 for r in rand if r["climb_routes"] > reached(r, "evolve") + 1e-12),
                "RandRoutesMedian": int(statistics.median(r["routes"] for r in rand)),
                # One core. CMA-ES is charged for finding its routes.
                "RandGradSeconds": f"{statistics.median(r['climb_seconds'] for r in rand):.2f}",
                "RandGradRoutesSeconds": f"{statistics.median(r['routes_seconds'] + r['climb_routes_seconds'] for r in rand):.1f}",
                "RandEvolveSeconds": f"{statistics.median(r['routes_seconds'] + r['evolve_seconds'] for r in rand):.1f}",
                "RandFieldSeconds": f"{statistics.median(r['field_seconds'] for r in worlds_once.values()):.1f}",
            })
            # "Most of what it left unfound was a matter of where it started."
            from_one = sum(1 for r in rand if r["achieved"] - reached(r, "climb") >= 0.05)
            from_all = sum(1 for r in rand if r["achieved"] - reached(r, "climb_routes") >= 0.05)
            if not from_all * 4 <= from_one:
                raise SystemExit("the paper says gradient ascent from CMA-ES's routes leaves little unfound")
            if not near(rand, "climb") < near(rand, "climb_routes") < near(rand, "evolve"):
                raise SystemExit("the paper orders the three by how often each is within 0.03 of the bound")
            if any(r["routes"] > macros["SearchEvolveStarts"] for r in rand):
                raise SystemExit("a case was started from more routes than the paper says")
        if macros["RandEvolveShortBig"] != 0:
            raise SystemExit("the paper says CMA-ES is never 0.05 short in the random worlds")
        if (macros["RandCmaWins"] + macros["RandPlannedWins"] + macros["RandGradWins"]
                != len(rand)):
            raise SystemExit("the paper names three sources for the random worlds' lower ends")
        # What refusing to double back costs, budget by budget.
        for ceiling, tag in zip(r_ceilings, "ABC"):
            here = [r for r in rand if r["ceiling"] == ceiling]
            cost = [r["achieved"] - r["steady"] for r in here]
            restricted = [r["bound"] - r["steady"] for r in here]
            macros.update({
                f"FoldShare{tag}": pct(sum(1 for r in here if r["evolve_doubles_back"]) / len(here)),
                f"FoldNear{tag}": pct(
                    sum(1 for v in restricted if v + MARGIN <= 0.03) / len(here)
                ),
                f"FoldCostMedian{tag}": f4(statistics.median(cost)),
                f"FoldCostMax{tag}": f4(max(cost)),
            })
        if len(r_ceilings) != 3:
            raise SystemExit("the paper speaks of three budgets in the random worlds")
        macros["FoldCostMax"] = f4(max(r["achieved"] - r["steady"] for r in rand))
        furthest = max(rand, key=lambda r: r["achieved"] - reached(r, "evolve"))
        if furthest["source"] != "planned":
            raise SystemExit("the paper says the witness is ahead where CMA-ES is furthest behind")
        if float(macros["FoldCostMedianA"]) != 0 or float(macros["FoldCostMedianB"]) != 0:
            raise SystemExit("the paper says refusing to double back costs nothing at the "
                             "median at the two tighter budgets")
        if nonc:
            macros.update({
                "NoncGradShortBigShare": pct(short_big(nonc, "climb")),
                "NoncEvolveNearShare": pct(near(nonc, "evolve")),
            })
    # The world of the first figure: its numbers are the records' own.
    shown = next(r for r in rand if r["seed"] == 1 and r["ceiling"] == 1.25)
    macros.update({
        "MechCeiling": f"{shown['ceiling']:.2f}",
        "MechShortest": down(shown["shortest"]), "MechGradient": down(shown["climb"]),
        "MechBest": down(shown["achieved"]), "MechBound": up(shown["bound"]),
        # Differences of the figures as printed, so that a reader who
        # subtracts them gets the number in the text.
        "MechFound": down(shown["achieved"]) - down(shown["climb"]),
        "MechLeft": up(shown["bound"]) - down(shown["achieved"]),
    })
    if shown["source"] != "cmaes":
        raise SystemExit("the first figure draws what CMA-ES found as the best trajectory")
    if macros["RandUncertified"] != 0:
        raise SystemExit("the paper says no cell of a random world fell to the fallback")
    zone_worlds = {r["seed"] for r in zones}
    macros["AllRandomWorlds"] = len(seeds) + len(zone_worlds) + len({r["seed"] for r in nonc})
    if nonc:
        ngaps = [r["gap"] for r in nonc]
        nfirst = {}
        for r in nonc:
            nfirst.setdefault(r["seed"], r)
        macros.update({
            "NoncWorlds": len(nfirst), "NoncPairs": len(nonc),
            "NoncGapMedian": f4(statistics.median(ngaps)), "NoncGapMax": f4(max(ngaps)),
            "NoncUncertified": sum(r["cell_kinds"][3] for r in nfirst.values()),
            "NoncPieceCells": count(sum(r["cell_kinds"][5] for r in nfirst.values())),
        })
        if macros["NoncUncertified"] != 0:
            raise SystemExit("the paper says no cell of a random world fell to the fallback")

    # What the reference metric measured, which is the only evidence of
    # soundness counted. The lattice and the fast scorer take their distances
    # from one routine, so agreement between those two shows nothing about it.
    audit, audit_grid = merged("audit")
    zone_audit, _ = merged("zoneaudit")
    nonc_audit, _ = merged("nonconvexaudit")
    if audit_grid != grid:
        raise SystemExit("the audit was made at a different lattice from the random worlds")
    if not {r["seed"] for r in audit} >= seeds:
        raise SystemExit("the audit does not cover every random world")
    if nonc and not {r["seed"] for r in nonc_audit} >= {r["seed"] for r in nonc}:
        missing("the audit of the non-convex worlds")
    audited = audit + zone_audit + nonc_audit
    if any(r["margin"] is not None and r["margin"] < 0 for r in audited):
        raise SystemExit("an audited trajectory stands above its bound")
    # The other random worlds. Where there is a keep-out zone the lower ends
    # are witnesses, one with the zone open and one with it closed, and the
    # second is sometimes the first over again. In the cluttered worlds they
    # are what the two optimisers returned.
    elsewhere, elsewhere_margins = 0, []
    for r in zones:
        for kind in ("free", "safe"):
            value, bound = r[f"{kind}_achieved"], r[f"{kind}_bound"]
            if not value:
                continue
            if bound is None or value > bound:
                raise SystemExit(f"{r['scenario']}: a witness above its bound")
            note("zones", r["seed"], r["ceiling"], value, "witness")
            elsewhere += 1
            elsewhere_margins.append(bound - value)
    cluttered_rows, _ = merged("cluttered")
    for r in cluttered_rows:
        for key, source in (("climb", "gradient"), ("evolve", "cmaes")):
            if r[key] is None:
                continue
            if r[key] > r["bound"]:
                raise SystemExit(f"{r['scenario']}: a trajectory above its bound")
            note("cluttered", r["scenario"], r["ceiling"], r[key], source)
            elsewhere += 1
            elsewhere_margins.append(r["bound"] - r[key])
    measured_ends = returned + sum(
        (r["large"] is not None) + (r["large_five"] is not None) for r in budget
    )
    measured_ends += measured_again + measured_strong + elsewhere
    if sum(len(entries) for entries in ledger.values()) != measured_ends:
        raise SystemExit("the ledger of measured trajectories and the count of measurements disagree")
    # A search run twice can return the same trajectory twice, and the best
    # trajectory that never doubles back is often one already measured. Each
    # trajectory is counted once, under the first search in this order that
    # produced it. Two measurements in one world at one budget that agree to
    # twelve places are taken to be one trajectory.
    order = ("witness", "local", "gradient", "cmaes", "steady")
    distinct = dict.fromkeys(order, 0)
    where = {}
    for (family, _world, _ceiling), entries in ledger.items():
        seen = []
        for value, source in sorted(entries, key=lambda entry: order.index(entry[1])):
            if all(abs(value - other) > 1e-12 for other in seen):
                seen.append(value)
                distinct[source] += 1
                where[(family, source)] = where.get((family, source), 0) + 1
    # The paper says where the witnesses, the gradient method's trajectories
    # and CMA-ES's come from, world family by world family.
    if {family for family, _source in where} != {"random", "nonconvex", "zones", "cluttered"}:
        raise SystemExit("the paper names four families of random worlds in its count")
    if {source for family, source in where if family == "zones"} != {"witness"} or {
            source for family, source in where if family == "cluttered"} != {"gradient", "cmaes"}:
        raise SystemExit("the paper says which searches were measured in which worlds")
    if where[("cluttered", "gradient")] != where[("cluttered", "cmaes")]:
        raise SystemExit("the paper gives one number for both optimisers in the cluttered worlds")
    from_audit = sum(r["measured"] for r in audited)
    margins = [r["worst_margin"] for r in rand + nonc] + [
        r["margin"] for r in audited if r["margin"] is not None
    ] + elsewhere_margins
    disagreement = max(r["fast_scorer_disagreement"] for r in audited)
    if disagreement > 1e-9:
        raise SystemExit(f"the fast scorer is off by {disagreement:.3g} from the reference")
    exponent = max(-16, math.ceil(math.log10(disagreement))) if disagreement > 0 else -16
    macros.update({
        "RefMeasured": count(sum(distinct.values()) + from_audit),
        "RefMeasurements": count(measured_ends + from_audit),
        "RefWitnesses": count(distinct["witness"]), "RefLocal": count(distinct["local"]),
        "RefGradient": count(distinct["gradient"]), "RefCma": count(distinct["cmaes"]),
        "RefSteady": count(distinct["steady"]),
        "RefZoneWitnesses": count(where[("zones", "witness")]),
        "RefClutEach": count(where[("cluttered", "cmaes")]),
        "RefFromAudit": count(from_audit),
        "RefWorstMargin": f4(min(margins)),
        "RefAgreement": f"10^{{{exponent}}}",
        "RefWorlds": len(seeds) + len({r["seed"] for r in nonc})
        + len({r["seed"] for r in zone_audit}) + len({r["scenario"] for r in cluttered_rows}),
    })
    if {r["seed"] for r in zone_audit} != zone_worlds:
        raise SystemExit("the audit does not cover every random world with a zone")
    # The paper says the local search is among the sources of a lower end and
    # supplies none. The designed and convex worlds are checked where their
    # sources are counted; these are the rest.
    if any(r["source"] == "search" for r in nonc):
        raise SystemExit("the local search supplies a lower end in a non-convex world")

    # How the runs of the local search behind the two tables ended. A world
    # that is another one under a second name was searched twice and counts
    # once, and in the cup the search the paper reports is the five-waypoint
    # one, so that is the run counted there.
    ended = []
    cup_names = {r["scenario"] for r in cup}
    for path in sorted(RESULTS.glob("*baseline*.json")):
        record = load(path.name)
        ended += [
            (r["evaluations"], record["evaluations"], r["search"]) for r in record["rows"]
            if r["scenario"] not in SAME_AS and r["scenario"] not in cup_names
        ]
    if cup and (RESULTS / "cup_five.json").is_file():
        record = load("cup_five.json")
        ended += [
            (r["evaluations"], record["evaluations"], r["search_five"]) for r in record["rows"]
        ]
    if len(ended) != len(designed) + len(rand) + len(nonc):
        raise SystemExit("the local search runs are not one for each row of the two tables")
    macros.update({
        "BaselineRuns": len(ended),
        "BaselineAtCap": sum(1 for used, limit, _value in ended if used >= limit),
        "BaselineEmpty": sum(1 for _used, _limit, value in ended if value is None),
        "BaselineUsedMedian": f"{statistics.median(used for used, _l, _v in ended):.0f}",
    })

    # What the larger search changes.
    if budget:
        table_search = {(r["seed"], r["ceiling"]): r["search"] for r in rand}

        def shortfall(r, key):
            usual = table_search[(r["seed"], r["ceiling"])]
            values = dict(r, search=usual)
            best = max(v for v in (r["planned"], usual, r["large"], r["large_five"])
                       if v is not None)
            return best - (values[key] if values[key] is not None else 0.0)
        small = [shortfall(r, "search") for r in budget]
        big = [shortfall(r, "large") for r in budget]
        five = [shortfall(r, "large_five") for r in budget]
        macros.update({
            "BudgetWorlds": len(budget),
            "BudgetCeiling": f"{budget[0]['ceiling']:.2f}",
            "BudgetEvaluations": count(10 * budget[0]["small_budget"]),
            "BudgetFirstSeed": min(r["seed"] for r in budget),
            "BudgetLastSeed": max(r["seed"] for r in budget),
            "BudgetLargeUsed": f"{statistics.median(r['large_evaluations'] for r in budget):.0f}",
            "BudgetSmallMedian": f4(statistics.median(small)),
            "BudgetLargeMedian": f4(statistics.median(big)),
            "BudgetFiveMedian": f4(statistics.median(five)),
            "BudgetSmallBig": sum(1 for v in small if v >= 0.05),
            "BudgetLargeBig": sum(1 for v in big if v >= 0.05),
            "BudgetFiveBig": sum(1 for v in five if v >= 0.05),
            "BudgetSearchWins": sum(
                1 for r in budget
                if max(v for v in (r["large"], r["large_five"], 0.0) if v is not None)
                > r["planned"] + 1e-9
            ),
        })

    # The shared visibility graph against a router that shares no code with it,
    # with and without a node wherever two pieces of an obstacle cross. The
    # router's paths clear the real obstacles, so a distance of its that came
    # out below the graph's would mean the graph had missed a shorter way.
    if (RESULTS / "graphcheck.json").is_file():
        graph = load("graphcheck.json")
        wanted = {r["scenario"] for r in nonc} | {r["scenario"] for r in cup}
        if {r["scenario"] for r in graph["rows"]} != wanted:
            raise SystemExit("the graph check does not cover every non-convex world")
        shorter = max(
            max(r["router_shorter_by_plain"], r["router_shorter_by_with_crossings"])
            for r in graph["rows"]
        )
        if shorter > 1e-9:
            raise SystemExit("the paper says the router is never shorter than the graph")
        if len({r["random_points"] for r in graph["rows"]}) != 1:
            raise SystemExit("the paper gives one number of random points for every world")
        macros.update({
            "GraphWorlds": len(graph["rows"]),
            # Every pair, those that no path joins included: the router and
            # the graph had to agree on which those are, or the record would
            # count a violation and would not have loaded.
            "GraphPairs": count(sum(r["pairs"] + r["pairs_cut_off"] for r in graph["rows"])),
            "GraphRandom": graph["rows"][0]["random_points"],
            "GraphWorst": sci(max(
                max(r["router_longer_by_plain"], r["router_longer_by_with_crossings"])
                for r in graph["rows"]
            )),
            "GraphClearance": sci(graph["router_clearance"]),
        })
    else:
        missing("graphcheck.json")

    # What the two repairs to the proof are worth in numbers.
    ablate, _ = merged("ablate")
    if not {r["seed"] for r in ablate} >= seeds:
        missing("the ablation on every random world")
    if ablate:
        centre = [r["bound"] - r["free_centres_only"] for r in ablate]
        longest = [r["bound"] - r["longest_count_only"] for r in ablate]
        macros.update({
            "AblPairs": len(ablate),
            "AblCentreCount": sum(1 for v in centre if v > 1e-9),
            "AblCentreMax": f4(max(centre)),
            "AblLongestCount": sum(1 for v in longest if v > 1e-9),
            "AblLongestMax": f4(max(longest)),
        })

    # ------------------------------------------------------------------
    # Other observers, on every random world at one budget.
    orows, obs_grid = merged("observers")
    if not orows:
        missing("the observer sweep")
    else:
        if obs_grid != grid:
            raise SystemExit("the observer sweep was made at a different lattice")
        at = orows[0]["ceiling"]
        # The default observer's row comes from the random-world records, with
        # the lower end the other rows have: the witness, or the shortest path
        # where that is better. The optimisers were not run under the other
        # observers, and a row helped by them would not compare with the rest.
        orows = orows + [
            dict(seed=r["seed"], condition="geodesic", beta=1.0, ceiling=at,
                 gap=r["bound"] - max(r["planned"] or 0.0, r["shortest"]))
            for r in rand if r["ceiling"] == at
        ]
        for condition, beta in {(r["condition"], r["beta"]) for r in orows}:
            covered = {
                r["seed"] for r in orows
                if r["condition"] == condition and r["beta"] == beta
            }
            if covered != seeds:
                missing(f"the observer sweep on every random world ({condition}, {beta:g})")
                break
        lines = [
            r"\begin{table}[t]", r"\centering",
            r"\caption{Interval width under other observers, on the "
            + str(len({r["seed"] for r in orows})) + r" random worlds with convex "
            r"obstacles at $c = " + f"{at:.2f}" + r"$. The lower end in every row is the "
            r"witness alone, so the geodesic row at $\beta = 1$ is a little wider than in "
            r"Table~\ref{tab:random}. In the last row the true goal has half "
            r"the prior weight of each other goal.}",
            r"\label{tab:observers}", r"\begin{tabular}{llrrr}", r"\toprule",
            r"observer & $\beta$ & median & 90\% & max \\", r"\midrule",
        ]
        for condition in ("geodesic", "straight_line"):
            for beta in sorted({r["beta"] for r in orows}):
                here = [
                    r["gap"] for r in orows
                    if r["condition"] == condition and r["beta"] == beta
                ]
                lines.append(
                    f"{condition.replace('_', ' ')} & {beta:g} & "
                    f"{f4(statistics.median(here))} & {f4(quantile(here, 0.9))} & "
                    f"{f4(max(here))} \\\\"
                )
            lines.append(r"\midrule")
        # One setting with a prior that is not uniform: the true goal starts
        # at half the weight of each other goal.
        skewed, skew_grid = merged("prior")
        if not skewed or {r["seed"] for r in skewed} != seeds:
            missing("the skewed-prior run on every random world")
        if skewed:
            if skew_grid != grid or skewed[0]["ceiling"] != at:
                raise SystemExit("the skewed-prior run does not match the observer sweep")
            here = [r["gap"] for r in skewed]
            lines.append(
                f"geodesic, skewed prior & {skewed[0]['beta']:g} & "
                f"{f4(statistics.median(here))} & {f4(quantile(here, 0.9))} & "
                f"{f4(max(here))} \\\\"
            )
            macros.update({
                "PriorMedian": f4(statistics.median(here)), "PriorMax": f4(max(here)),
            })
        else:
            lines.pop()
        lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
        table("observers.tex", lines)
        geo = [r["gap"] for r in orows if r["condition"] == "geodesic"]
        line = [r["gap"] for r in orows if r["condition"] == "straight_line"]
        settings = {(r["condition"], r["beta"]) for r in orows}
        medians = [
            statistics.median(
                r["gap"] for r in orows if (r["condition"], r["beta"]) == setting
            )
            for setting in settings
        ]
        if skewed:
            medians.append(statistics.median(r["gap"] for r in skewed))
        macros["ObsMedianMax"] = f4(max(medians))
        drows = []
        if (RESULTS / "designedobservers.json").is_file():
            drows = load("designedobservers.json")["rows"]
            if any(r["gap"] < 0 for r in drows):
                raise SystemExit("a designed world breaks its bound under another observer")
            dgeo = [r for r in drows if r["condition"] == "geodesic"]
            dline = max(
                (r for r in drows if r["condition"] == "straight_line"),
                key=lambda r: r["gap"],
            )
            if len({r["scenario"] for r in dgeo}) != macros["SuiteWorlds"]:
                raise SystemExit("the observer sweep does not cover every designed world")
            dfile = load("designedobservers.json")
            macros.update({
                "ObsDesignedCeiling": f"{dfile['ceiling']:.2f}",
                "ObsDesignedLattice": f"{dfile['grid']:g}",
                # The straight-line observer is the geodesic one where there
                # is nothing to go round, so it is run only where there is.
                "ObsDesignedLineWorlds": len({
                    r["scenario"] for r in drows if r["condition"] == "straight_line"
                }),
                "ObsDesignedGeoMax": f4(max(r["gap"] for r in dgeo)),
                "ObsDesignedLineMax": f4(dline["gap"]),
                "ObsDesignedLineMaxWorld": name_of(dline["scenario"]),
            })
        else:
            missing("designedobservers.json")
        total_runs = len(orows) + len(drows) + len(skewed)
        if max(r["beta"] for r in orows) > 4:
            raise SystemExit("an observer is sharper than the analysis of rounding allows for")
        macros.update({
            "ObsRuns": count(total_runs),
            "ObsRandomRuns": count(len(orows) + len(skewed)), "ObsDesignedRuns": len(drows),
            "ObsConditions": len({(r["condition"], r["beta"]) for r in orows})
            + (1 if skewed else 0),
            "ObsGeoMedian": f4(statistics.median(geo)), "ObsGeoMax": f4(max(geo)),
            "ObsLineMedian": f4(statistics.median(line)),
            "ObsLineNinety": f4(quantile(line, 0.9)), "ObsLineMax": f4(max(line)),
        })

    # ------------------------------------------------------------------
    # The two discretisations: the lattice, and the sample spacing.
    refine = load("refine.json")["rows"]
    grids = sorted({r["grid"] for r in refine}, reverse=True)
    spacing = load("spacing.json")["rows"] if (RESULTS / "spacing.json").is_file() else []
    if not spacing:
        missing("spacing.json")
    spacings = sorted({r["spacing"] for r in spacing}, reverse=True)
    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{The gap against lattice spacing $h$ in three designed worlds, chosen "
        r"to have no obstacle, one wall and one narrow passage, with the lower end "
        r"held fixed.}",
        r"\label{tab:refine}", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{lr" + "r" * len(grids) + "}", r"\toprule",
        r" & & \multicolumn{" + str(len(grids)) + r"}{c}{lattice spacing $h$} \\",
        r"\cmidrule(lr){3-" + str(2 + len(grids)) + "}",
        r"world & $c$" + "".join(f" & {g:g}" for g in grids) + r" \\", r"\midrule",
    ]
    last_steps = []
    for world in sorted({r["scenario"] for r in refine}):
        for ceiling in sorted({r["ceiling"] for r in refine}):
            mine = {
                r["grid"]: r for r in refine
                if r["scenario"] == world and r["ceiling"] == ceiling
            }
            # The lower end held fixed is the one the first table prints, and
            # the bound at that table's lattice is that table's bound.
            ours = by_key[(world, ceiling)]
            if abs(mine[suite["grid"]]["bound"] - ours["bound"]) > 1e-9:
                raise SystemExit(f"{world}: the refinement and the suite disagree on a bound")
            shown = {g: up(mine[g]["bound"]) - down(ours["achieved"]) for g in grids}
            steps = [mine[a]["bound"] - mine[b]["bound"] for a, b in zip(grids, grids[1:])]
            for before, after in zip(steps, steps[1:]):
                if not 0.4 <= after / before <= 0.6:
                    raise SystemExit("the paper says each halving removes about half as much")
            if mine[grids[-1]]["bound"] - steps[-1] <= ours["achieved"]:
                raise SystemExit("the paper says the gap is heading for a limit above zero")
            last_steps.append(shown[grids[-2]] - shown[grids[-1]])
            lines.append(
                f"{name_of(world)} & {ceiling:.2f}"
                + "".join(f" & {shown[g]}" for g in grids) + r" \\"
            )
    macros["RefineLastStep"] = max(last_steps)
    macros["RefineSpacings"] = len(grids)
    if spacing:
        # Both ends at each sample spacing, by the same procedure at each: the
        # witness construction alone. What is reported is how far each end
        # moves between the coarsest spacing and the finest.
        moved = {"achieved": [], "bound": [], "retraced": []}
        for world in {r["scenario"] for r in spacing}:
            for ceiling in {r["ceiling"] for r in spacing}:
                mine = [
                    r for r in spacing
                    if r["scenario"] == world and r["ceiling"] == ceiling
                ]
                for key, values in moved.items():
                    here = [r[key] for r in mine if r[key] is not None]
                    values.append(max(here) - min(here))
        budgets = sorted({r["ceiling"] for r in spacing})
        macros.update({
            "SpacingValues": ", ".join(f"{v:g}" for v in spacings[:-1]) + f" and {spacings[-1]:g}",
            "SpacingBudgets": " and ".join(f"{v:.2f}" for v in budgets),
            "SpacingCoarse": f"{spacings[0]:g}", "SpacingFine": f"{spacings[-1]:g}",
            "SpacingAchievedMoves": f4(max(moved["achieved"])),
            "SpacingBoundMoves": f4(max(moved["bound"])),
            "SpacingRetraceMoves": f"{100 * max(moved['retraced']):.1f}",
        })
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    table("refine.tex", lines)

    # ------------------------------------------------------------------
    # Busier worlds: many obstacles and goals, and one floor of a building.
    # Their lower ends come from the two optimisers alone.
    clutter, clutter_grid = merged("cluttered")
    if not clutter:
        missing("the cluttered worlds")
    else:
        if clutter_grid != grid:
            raise SystemExit("the cluttered worlds were bounded at a different lattice")
        first = {}
        for r in clutter:
            first.setdefault(r["scenario"], r)
        cgaps = [r["gap"] for r in clutter]
        if min(cgaps) < 0:
            raise SystemExit("a trajectory in a cluttered world stands above its bound")
        macros.update({
            "ClutWorlds": len(first), "ClutPairs": len(clutter),
            "ClutObstaclesLow": min(r["obstacles"] for r in first.values()),
            "ClutObstaclesHigh": max(r["obstacles"] for r in first.values()),
            "ClutCornersLow": min(r["corners"] for r in first.values()),
            "ClutCornersHigh": max(r["corners"] for r in first.values()),
            "ClutGoalsLow": min(r["goals"] for r in first.values()),
            "ClutGoalsHigh": max(r["goals"] for r in first.values()),
            "ClutGapMedian": f4(statistics.median(cgaps)), "ClutGapMax": f4(max(cgaps)),
            "ClutGapMin": f4(min(cgaps)),
            "ClutGradShortBig": sum(
                1 for r in clutter if r["achieved"] - max(r["shortest"], r["climb"] or 0.0) >= 0.05
            ),
            "ClutBuildSeconds": f"{statistics.median(r['build_seconds'] for r in first.values()):.0f}",
            "ClutBoundSeconds": f"{statistics.median(r['bound_seconds'] for r in clutter):.2f}",
            "ClutMeasured": sum((r["climb"] is not None) + (r["evolve"] is not None) for r in clutter),
        })
        if sum(r["uncertified_cells"] for r in first.values()) != 0:
            raise SystemExit("the paper says no cell of a cluttered world fell to the fallback")
        macros["AllRandomWorlds"] += len(first)
        if macros["RefWorlds"] != macros["AllRandomWorlds"]:
            raise SystemExit("the count of measured trajectories does not cover every random world")
    if (RESULTS / "floor.json").is_file():
        floor = load("floor.json")["rows"]
        fgaps = [r["gap"] for r in floor]
        loose = max(floor, key=lambda r: r["ceiling"])
        if min(fgaps) < 0 or floor[0]["uncertified_cells"] != 0:
            raise SystemExit("the floor plan breaks its bound or leaves a cell to the fallback")
        if load("floor.json")["grid"] != grid:
            raise SystemExit("the paper bounds the floor plan on the lattice of the random worlds")
        if len(floor) != macros["SuiteCeilings"]:
            raise SystemExit("the paper says the floor plan was run at the designed worlds' budgets")
        macros.update({
            "FloorGoals": floor[0]["goals"], "FloorWalls": floor[0]["obstacles"],
            "FloorCorners": floor[0]["corners"], "FloorPieceCells": floor[0]["cell_kinds"][5],
            "FloorGapLow": f4(min(fgaps)), "FloorGapHigh": f4(max(fgaps)),
            "FloorCeiling": f"{loose['ceiling']:.2f}",
            "FloorShortest": down(loose["shortest"]), "FloorGradient": down(loose["climb"]),
            "FloorBest": down(loose["achieved"]), "FloorBound": up(loose["bound"]),
            "FloorBuildSeconds": f"{floor[0]['build_seconds']:.0f}",
        })
        if loose["achieved"] != loose["evolve"]:
            raise SystemExit("the paper says CMA-ES supplies the floor plan's lower end")
    else:
        missing("floor.json")

    # Every bound again, with its world moved. The paper says this of every
    # bound under the default observer, so each one on record must be among
    # them, and must be the bound the unmoved world was given here.
    shifted, _ = merged("shift")
    if not shifted:
        missing("the bounds of the worlds moved")
    else:
        on_record = {}

        def known(family, rows_, free="bound", safe=None):
            for r in rows_:
                on_record[(family, r["scenario"], r["ceiling"], False)] = r[free]
                if safe and r[safe] is not None:
                    on_record[(family, r["scenario"], r["ceiling"], True)] = r[safe]

        known("designed", suite["rows"])
        known("designed", load("cup.json")["rows"])
        known("designed", load("safety.json")["rows"], "free_bound", "safe_bound")
        known("random", merged("random")[0])
        known("nonconvex", merged("nonconvex")[0])
        known("zones", zones, "free_bound", "safe_bound")
        known("cluttered", cluttered_rows)
        known("floor", load("floor.json")["rows"])
        again = {
            (r["family"], r["scenario"], r["ceiling"], r["respect_keep_out"]): r
            for r in shifted if r["bound"] is not None
        }
        if not set(on_record) <= set(again):
            raise SystemExit("a bound on record was not computed again with its world moved")
        if any(abs(again[key]["bound"] - value) > 1e-12 for key, value in on_record.items()):
            raise SystemExit("a world that was to be moved was given another bound than on record")
        # The forward analysis behind the margin, set out in STATUS.md, takes a
        # shortest path to have at most 68 legs, which is one more than the
        # corners of the busiest world.
        if max(r["corners"] for r in cluttered_rows + load("floor.json")["rows"]) > 67:
            raise SystemExit("a world has more corners than the analysis of rounding allows for")
        if any(tuple(r["uncertified_cells"])[0] != tuple(r["uncertified_cells"])[1] for r in shifted):
            raise SystemExit("moving a world changed how many of its cells take the fallback")
        if len({tuple(load(p.name)["shift"]) for p in RESULTS.glob("shift_*.json")}) != 1:
            raise SystemExit("the worlds were not all moved by the same offset")
        offset = load(sorted(RESULTS.glob("shift_*.json"))[0].name)["shift"]
        furthest_moved = max(abs(again[key]["difference"]) for key in on_record)
        if furthest_moved > 1e-12:
            raise SystemExit(f"moving a world moved a bound by {furthest_moved:.3g}")
        macros.update({
            "ShiftBounds": count(len(on_record)),
            "ShiftX": f"{offset[0]:g}", "ShiftY": f"{offset[1]:g}",
            "ShiftMax": "10^{%d}" % max(-16, math.ceil(math.log10(furthest_moved)))
            if furthest_moved > 0 else "10^{-16}",
            "ShiftKindsMoved": sum(
                1 for key in on_record if again[key]["cells_of_another_kind"]
            ),
        })

    # Every macro the paper uses must have come from a record.
    import re
    used = set(re.findall(
        r"\\((?:Suite|Rand|Nonc|Ref|Budget|Abl|Obs|Spacing|Cup|Zone|Safety|Mech|Example"
        r"|Middle|AllRandom|Baseline|Prior|Search|Refine|Graph|Fold|Clut|Floor|Shift)[A-Za-z]*)",
        (ROOT / "paper_iros" / "paper.tex").read_text(encoding="utf-8"),
    ))
    absent = sorted(
        key for key in used - set(macros)
        if not (key.endswith("Word") and key[:-4] in macros)
    )
    if absent and not DRAFT:
        raise SystemExit(f"the paper quotes numbers no record supplies: {absent}")
    for key in absent:
        macros[key] = "??"
    # The same counts spelt out, for use inside sentences.
    for key in ("SuiteWorlds", "SuiteConvexWorlds", "ObsConditions", "SafetyPairs",
                "SafetyPriced", "ObsDesignedLineWorlds", "RefineSpacings", "GraphRandom",
                "ClutWorlds", "FloorGoals", "SuiteGradientWins", "SearchEvolveStarts",
                "SearchEvolveWaypoints"):
        if isinstance(macros.get(key), int):
            macros[key + "Word"] = word(macros[key])
    body = "".join(
        f"\\newcommand{{\\{key}}}{{{value}}}\n" for key, value in sorted(macros.items())
    )
    if DRAFT:
        body = "% DRAFT BUILD: some records were missing. Not for circulation.\n" + body
    (OUT / "numbers.tex").write_text(HEADER + body, encoding="utf-8")
    print(f"{len(macros)} numbers and 5 tables written to {OUT}"
          + (" (DRAFT)" if DRAFT else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
