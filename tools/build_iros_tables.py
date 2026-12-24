"""Write every table and every quoted number of the conference paper.

    python tools/build_iros_tables.py

Reads the records under results/iros/ and writes paper_iros/generated/. The
paper types no number by hand: a sentence that quotes a figure uses a macro
defined here, so it cannot disagree with the record it came from. Nothing is
written if any record reports a violation, or was produced against a geometry
other than the one this repository is pinned to.

One world never carries two lower ends for the same question. Wherever two
runs found a trajectory for the same world, budget and observer, the better
of the two is the lower end in every table that mentions it. Any admissible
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


def f4(value):
    return f"{value:.4f}"


PLACE = Decimal("0.0001")


def down(value):
    """A measured legibility as printed: four places, never above the record."""
    return Decimal(repr(float(value))).quantize(PLACE, rounding=ROUND_FLOOR)


def up(value):
    """A bound as printed: four places, never below the record."""
    return Decimal(repr(float(value))).quantize(PLACE, rounding=ROUND_CEILING)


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
    for r in safety:
        # A trajectory that keeps out of the zone is admissible without the
        # zone as well, so a safe lower end is also a free one.
        for kind in ("free", "safe"):
            offer(r["scenario"], r["ceiling"], r[f"{kind}_planned"], "planned")
            offer(r["scenario"], r["ceiling"], r[f"{kind}_search"], "search")
            parts = [v for v in (r[f"{kind}_planned"], r[f"{kind}_search"]) if v]
            if (max(parts) if parts else None) != (r[f"{kind}_achieved"] or None):
                raise SystemExit(f"{r['scenario']}: a lower end that neither search explains")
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
            r["gap"] = r["bound"] - r["achieved"]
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
        "SuiteGapMedian": f4(middle_of(gaps)),
        "SuiteGapMax": f4(widest["shown_gap"]),
        "SuiteGapMaxWorld": name_of(widest["scenario"]),
        "SuiteGapMaxCeiling": f"{widest['ceiling']:.2f}",
        "SuitePlannedWins": sum(1 for r in designed if r["source"] == "planned"),
    })
    for ceiling in ceilings:
        here = [r["shown_gap"] for r in designed if r["ceiling"] == ceiling]
        tag = {1.05: "A", 1.1: "B", 1.25: "C", 1.5: "D"}[ceiling]
        macros[f"SuiteGapMedian{tag}"] = f4(middle_of(here))
    # Where two different ways of looking for a trajectory agree. The cup is
    # left out: the local search stays on the wrong side of it, which is its
    # own result and is reported as one.
    tight = [r for r in rows if r["ceiling"] == ceilings[0] and r["planned"] is not None]
    macros["SuiteTightAgree"] = f3(max(abs(r["search"] - r["planned"]) for r in tight))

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
    if middle["source"] != "planned":
        raise SystemExit("the paper says the witness is the lower end in fan_middle")
    macros.update({
        "ExampleAchieved": down(example["achieved"]), "ExampleBound": up(example["bound"]),
        "ExampleThreshold": f"{threshold:.2f}", "ExampleShortest": down(example["shortest"]),
        "MiddleShortest": down(middle["shortest"]), "MiddleSearch": down(middle["search"]),
        "MiddlePlanned": down(middle["achieved"]), "MiddleBound": up(middle["bound"]),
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
        if not all(r["source"] == "planned" for r in cup):
            raise SystemExit("the paper says the witness is the lower end in the cup")

    # Keep-out prices on the designed worlds, from the shared lower ends.
    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{What respecting a keep-out zone costs in the two designed worlds that "
        r"have one. The price lies between \emph{at least}, a free trajectory that "
        r"exists less the bound on safe ones, and \emph{at most}, the bound on free "
        r"ones less a safe trajectory that exists.}",
        r"\label{tab:safety}", r"\setlength{\tabcolsep}{4pt}",
        r"\begin{tabular}{lrrrrr}", r"\toprule",
        r" & & free & safe & \multicolumn{2}{c}{price} \\", r"\cmidrule(lr){5-6}",
        r"world & $c$ & ach & bnd & at least & at most \\", r"\midrule",
    ]
    priced = []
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
        lines.append(
            f"{name_of(r['scenario'])} & {r['ceiling']:.2f} & {free} & "
            f"{up(r['safe_bound']) if r['safe_bound'] is not None else 'none'} & "
            f"{at_least if at_least is not None and at_least > 0 else '0'} & "
            f"{at_most if at_most is not None else 'none'} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    table("safety.tex", lines)
    top_price, top = max(priced, key=lambda item: item[0])
    macros.update({
        "SafetyPairs": len(safety), "SafetyPriced": len(priced),
        "SafetyTopPrice": f4(top_price),
        "SafetyTopWorld": name_of(top["scenario"]), "SafetyTopCeiling": f"{top['ceiling']:.2f}",
    })
    zones, _grid = merged("zones")
    both = [r for r in zones if r["price_at_most"] is not None and r["safe_bound"] is not None]
    zpriced = [r for r in zones if r["price_at_least"]]
    macros.update({
        "ZoneWorlds": len({r["seed"] for r in zones}), "ZonePairs": len(zones),
        "ZonePriced": len(zpriced),
        "ZoneTopPrice": down(max((r["price_at_least"] for r in zpriced), default=0.0)),
        "ZoneWidthMedian": f4(statistics.median(
            r["price_at_most"] - (r["price_at_least"] or 0.0) for r in both
        )),
        "ZoneFreeShare": pct(sum(1 for r in both if r["price_at_most"] <= 0.02) / len(both)),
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

    base_rows, _ = merged("baseline")
    nonc_base_rows, _ = merged("nonconvexbaseline")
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

    def family_rows(records, label):
        out = []
        for ceiling in r_ceilings:
            here = [r for r in records if r["ceiling"] == ceiling]
            if not here:
                continue
            g = [r["gap"] for r in here]
            s = [r["achieved"] - r["search"] for r in here if r["search"] is not None]
            out.append(
                f"{label} & {ceiling:.2f} & {len(here)} & {f4(statistics.median(g))} & "
                f"{f4(quantile(g, 0.9))} & {f4(max(g))} & {f4(statistics.median(s))} & "
                f"{pct(sum(1 for v in s if v >= 0.05) / len(s))}\\% \\\\"
            )
            label = ""
        return out

    lines = [
        r"\begin{table}[t]", r"\centering",
        r"\caption{Random worlds, lattice $h = " + f"{grid:g}" + r"$. \emph{gap} is bound "
        r"less achieved. \emph{search short} is how far the three-waypoint local search "
        r"fell below a trajectory that exists. Non-convex obstacles are unions of "
        r"overlapping convex polygons.}",
        r"\label{tab:random}", r"\setlength{\tabcolsep}{3.5pt}",
        r"\begin{tabular}{lrrrrrrr}", r"\toprule",
        r" & & & \multicolumn{3}{c}{gap} & \multicolumn{2}{c}{search short} \\",
        r"\cmidrule(lr){4-6}\cmidrule(lr){7-8}",
        r"obstacles & $c$ & worlds & median & 90\% & max & median & $\ge 0.05$ \\",
        r"\midrule",
    ]
    lines += family_rows(rand, "convex")
    if nonc:
        lines.append(r"\midrule")
        lines += family_rows(nonc, "non-convex")
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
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
                rankable += a["bound"] < b["achieved"] or b["bound"] < a["achieved"]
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
        "RandSearchNearShare": pct(sum(1 for v in regret if v <= 0.03) / len(regret)),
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
    # The world of the first figure: its numbers are the records' own.
    shown = next(r for r in rand if r["seed"] == 1 and r["ceiling"] == 1.25)
    macros.update({
        "MechCeiling": f"{shown['ceiling']:.2f}",
        "MechShortest": down(shown["shortest"]), "MechSearch": down(shown["search"]),
        "MechWitness": down(shown["achieved"]), "MechBound": up(shown["bound"]),
        # Differences of the figures as printed, so that a reader who
        # subtracts them gets the number in the text.
        "MechFound": down(shown["achieved"]) - down(shown["search"]),
        "MechLeft": up(shown["bound"]) - down(shown["achieved"]),
    })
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
    measured_ends = returned + sum(
        (r["large"] is not None) + (r["large_five"] is not None) for r in budget
    )
    measured_ends += measured_again
    from_audit = sum(r["measured"] for r in audited)
    margins = [r["worst_margin"] for r in rand + nonc] + [
        r["margin"] for r in audited if r["margin"] is not None
    ]
    disagreement = max(r["fast_scorer_disagreement"] for r in audited)
    if disagreement > 1e-9:
        raise SystemExit(f"the fast scorer is off by {disagreement:.3g} from the reference")
    exponent = max(-16, math.ceil(math.log10(disagreement))) if disagreement > 0 else -16
    macros.update({
        "RefMeasured": count(measured_ends + from_audit),
        "RefFromAudit": count(from_audit),
        "RefWorstMargin": f4(min(margins)),
        "RefAgreement": f"10^{{{exponent}}}",
        "RefWorlds": len(seeds) + len({r["seed"] for r in nonc})
        + len({r["seed"] for r in zone_audit}),
    })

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
        # The default observer's row comes from the random-world records.
        orows = orows + [
            dict(seed=r["seed"], condition="geodesic", beta=1.0, ceiling=at, gap=r["gap"])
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
            r"obstacles at $c = " + f"{at:.2f}" + r"$. The geodesic row at $\beta = 1$ "
            r"is that of Table~\ref{tab:random}. In the last row the true goal has half "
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
        macros.update({
            "ObsRuns": count(total_runs),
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

    # Every macro the paper uses must have come from a record.
    import re
    used = set(re.findall(
        r"\\((?:Suite|Rand|Nonc|Ref|Budget|Abl|Obs|Spacing|Cup|Zone|Safety|Mech|Example"
        r"|Middle|AllRandom|Baseline|Prior|Search|Refine|Graph)[A-Za-z]*)",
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
                "SafetyPriced", "ObsDesignedLineWorlds", "RefineSpacings", "GraphRandom"):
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
