"""The figures of the conference paper, drawn from the code and the records.

    python tools/build_iros_figures.py

Four figures under paper_iros/generated/. Nothing in them is drawn by hand:
the mechanism figure is computed from the same lattice, bound and searches the
tables use, the cover figure is the output of the cell classification itself,
and the gap figure is read from the committed records. A trajectory drawn
beside a number is searched for again here, with the seeds of the run that
made the record, and the figure is refused if it does not score what the
record says. Fonts are embedded as
TrueType, and no series is told apart by colour alone.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
matplotlib.rcParams.update({
    "pdf.fonttype": 42, "ps.fonttype": 42, "font.family": "serif",
    "font.serif": ["Times New Roman", "Nimbus Roman", "DejaVu Serif"],
    "font.size": 7.5, "axes.linewidth": 0.5, "mathtext.fontset": "stix",
})
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Polygon  # noqa: E402

from legibility_bounds import lattice as lattice_module  # noqa: E402
from legibility_bounds import baselines, planned, vendored, worlds  # noqa: E402
from legibility_bounds.reachability import reachability_bound  # noqa: E402
from legibility_bounds.scoring import Router, Scorer  # noqa: E402

OUT = ROOT / "paper_iros" / "generated"
RESULTS = ROOT / "results" / "iros"
WIDTH = 3.4
INK, MID, PALE = "#1a1a1a", "#6b6b6b", "#c9c9c9"


def searched(scenario, observer, ceiling, number, record, scorer=None):
    """The gradient method's trajectory and the best of CMA-ES, as the record has them.

    `number` is the place the world had in the run that made the record, which
    the seeds of that run depend on. Both trajectories are measured again by
    the reference metric and must score what the record says.
    """
    scorer = scorer or Scorer(scenario, observer)
    arena = baselines.Arena(scenario, observer, ceiling, scorer=scorer)
    climbed = baselines.climb(arena)[1]
    evolved = [
        baselines.evolve(arena, route, generations=300, seed=1000 * number + 10 * n)
        for n, route in enumerate(baselines.starts(arena, most=4))
    ]
    best = max(evolved, key=lambda found: found[0])[1]
    for name, line in (("climb", climbed), ("evolve", best)):
        measured = vendored.metrics.evaluate(scenario, observer, baselines.tidy(line)).legibility
        if abs(measured - record[name]) > 5e-5:
            raise SystemExit(f"{scenario.id}: the figure's {name} trajectory is not the record's")
    return climbed, best


def mechanism(seed=1, ceiling=1.25, grid=0.025):
    scenario, _document = worlds.random_world(seed)
    observer = vendored.Observer()
    built = lattice_module.build(scenario, observer, grid)
    bound = reachability_bound(scenario, observer, ceiling, grid=grid, built=built)
    shortest = Router(scenario, False).path(scenario.start, scenario.true_goal_position)
    # The numbers quoted beside this figure are the records' own and are
    # written by build_iros_tables.py. What is drawn here must be the same
    # world at the same budget, and the same trajectories to four places.
    record = strong = None
    for path in sorted(RESULTS.glob("random_*.json")):
        for row in json.loads(path.read_text(encoding="utf-8"))["rows"]:
            if row["seed"] == seed and row["ceiling"] == ceiling:
                record = row
    for path in sorted(RESULTS.glob("strong_random_*.json")):
        rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
        for row in rows:
            if row["seed"] == seed and row["ceiling"] == ceiling:
                strong, number = row, seed - rows[0]["seed"]
    if record is None or strong is None or abs(record["bound"] - bound.bound) > 1e-9:
        raise SystemExit("the figure's world is not the one in the records")
    climbed, best = searched(scenario, observer, ceiling, number, strong)

    fig, ax = plt.subplots(figsize=(WIDTH, WIDTH * 0.78))
    field = np.where(built.usable & np.isfinite(built.detour), built.belief, np.nan)
    image = ax.imshow(
        field, origin="lower", cmap="Blues", vmin=0.0, vmax=1.0, alpha=0.85,
        extent=(built.x.min() - grid / 2, built.x.max() + grid / 2,
                built.y.min() - grid / 2, built.y.max() + grid / 2),
        interpolation="nearest", rasterized=True,
    )
    for obstacle in scenario.obstacles:
        ax.add_patch(Polygon(obstacle.vertices, closed=True, fc="#8a8a8a", ec=INK, lw=0.5, zorder=3))
    ax.plot(*zip(*shortest), ls=":", color=INK, lw=1.1, zorder=4, label="shortest path")
    ax.plot(climbed[:, 0], climbed[:, 1], ls="--", color=INK, lw=1.0, zorder=4,
            label="gradient method")
    ax.plot(best[:, 0], best[:, 1], ls="-", color=INK, lw=1.4, zorder=5,
            label="best trajectory found")
    ax.plot(*scenario.start, marker="o", ms=4, mfc="white", mec=INK, mew=0.8, zorder=6)
    for goal in scenario.goals:
        true = goal.id == scenario.true_goal
        ax.plot(*goal.position, marker="*" if true else "s", ms=8 if true else 4,
                mfc="white", mec=INK, mew=0.8, zorder=6)
    ax.set_xlim(scenario.bounds.xmin, scenario.bounds.xmax)
    ax.set_ylim(scenario.bounds.ymin, scenario.bounds.ymax)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc="upper right", frameon=True, framealpha=0.92, edgecolor=PALE, fontsize=6.5,
              handlelength=2.2, borderpad=0.4)
    bar = fig.colorbar(image, ax=ax, orientation="horizontal", fraction=0.045, pad=0.03, aspect=40)
    bar.set_label("belief in the true goal", fontsize=6.5)
    bar.ax.tick_params(labelsize=6, width=0.4, length=2)
    fig.savefig(OUT / "mechanism.pdf", bbox_inches="tight", pad_inches=0.01, dpi=300)
    plt.close(fig)


def cover(grid=0.2):
    from legible_motion_bench.world import from_dict

    scenario = from_dict({
        "schema_version": 1, "id": "cover", "description": "for a figure",
        "bounds": {"xmin": 0.0, "ymin": 0.0, "xmax": 4.4, "ymax": 3.0},
        "start": [0.2, 0.2], "goals": [{"id": "A", "position": [4.2, 2.8]}, {"id": "B", "position": [4.2, 0.2]}],
        "true_goal": "A",
        "obstacles": [
            {"id": "o", "vertices": [[0.93, 0.52], [3.31, 1.07], [1.52, 2.61]]},
            {"id": "p", "vertices": [[2.36, 1.33], [3.87, 1.62], [3.71, 2.48], [2.61, 2.57]]},
        ],
        "keep_out_zones": [], "properties": [],
    })
    xs = np.arange(0.0, 4.4 + grid, grid)
    ys = np.arange(0.0, 3.0 + grid, grid)
    mx, my = np.meshgrid(xs, ys)
    found = lattice_module.classify_cells(mx, my, scenario.obstacles, grid)
    shade = {lattice_module.CLEAR: "#ffffff", lattice_module.EDGE: "#cfe0f1",
             lattice_module.STAR: "#f3c99a", lattice_module.DEAD: "#9a9a9a",
             lattice_module.PIECES: "#bfe3c0", lattice_module.UNCERTIFIED: "#e9a3a3"}
    hatch = {lattice_module.EDGE: "", lattice_module.STAR: "////", lattice_module.DEAD: "",
             lattice_module.CLEAR: "", lattice_module.PIECES: "....",
             lattice_module.UNCERTIFIED: "xx"}
    fig, ax = plt.subplots(figsize=(WIDTH, WIDTH * 0.66))
    for r in range(mx.shape[0]):
        for c in range(mx.shape[1]):
            k = int(found.kind[r, c])
            ax.add_patch(plt.Rectangle(
                (mx[r, c] - grid / 2, my[r, c] - grid / 2), grid, grid,
                fc=shade[k], ec=PALE, lw=0.3, hatch=hatch[k], zorder=1,
            ))
            if k in (lattice_module.EDGE, lattice_module.STAR):
                ax.plot([mx[r, c], found.rep_x[r, c]], [my[r, c], found.rep_y[r, c]],
                        color=INK, lw=0.5, zorder=4)
                ax.plot(found.rep_x[r, c], found.rep_y[r, c], marker="o", ms=1.8,
                        mfc=INK, mec=INK, zorder=5)
            if k == lattice_module.PIECES:
                for x, y, _reach in found.pieces[(r, c)]:
                    ax.plot(x, y, marker="o", ms=1.8, mfc=INK, mec=INK, zorder=5)
    for obstacle in scenario.obstacles:
        ax.add_patch(Polygon(obstacle.vertices, closed=True, fc="none", ec=INK, lw=1.0, zorder=3))
    handles = [
        plt.Rectangle((0, 0), 1, 1, fc=shade[lattice_module.EDGE], ec=PALE, label="(b) one edge"),
        plt.Rectangle((0, 0), 1, 1, fc=shade[lattice_module.STAR], ec=PALE, hatch="////", label="(c) a corner"),
        plt.Rectangle((0, 0), 1, 1, fc=shade[lattice_module.PIECES], ec=PALE, hatch="....", label="(d) in pieces"),
        plt.Rectangle((0, 0), 1, 1, fc=shade[lattice_module.DEAD], ec=PALE, label="no free part"),
        plt.Line2D([], [], marker="o", ms=2.5, color=INK, lw=0.5, label="point used"),
    ]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=3,
              fontsize=6.2, frameon=False, handlelength=1.6, columnspacing=1.2)
    ax.set_xlim(0.3, 4.3)
    ax.set_ylim(0.1, 2.95)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    fig.savefig(OUT / "cover.pdf", bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)


def _world(ax, scenario, built, title):
    """One world under the observer's belief, with its obstacles, start and goals."""
    field = np.where(built.usable & np.isfinite(built.detour), built.belief, np.nan)
    thin = max(1, field.shape[0] // 500)
    ax.imshow(
        field[::thin, ::thin], origin="lower", cmap="Blues", vmin=0.0, vmax=1.0, alpha=0.85,
        extent=(built.x.min(), built.x.max(), built.y.min(), built.y.max()),
        interpolation="nearest", rasterized=True,
    )
    b = scenario.bounds
    # Outlines first and fills over them, so that pieces of one obstacle
    # that overlap are drawn as the one shape they make.
    shapes = [
        [(min(max(x, b.xmin), b.xmax), min(max(y, b.ymin), b.ymax))
         for x, y in obstacle.vertices]
        for obstacle in scenario.obstacles
    ]
    for shape in shapes:
        ax.add_patch(Polygon(shape, closed=True, fc="#8a8a8a", ec=INK, lw=1.0, zorder=3))
    for shape in shapes:
        ax.add_patch(Polygon(shape, closed=True, fc="#8a8a8a", ec="none", zorder=3.1))
    ax.plot(*scenario.start, marker="o", ms=3.5, mfc="white", mec=INK, mew=0.8, zorder=7)
    for goal in scenario.goals:
        true = goal.id == scenario.true_goal
        ax.plot(*goal.position, marker="*" if true else "s", ms=7.5 if true else 3.5,
                mfc="white", mec=INK, mew=0.8, zorder=7)
    ax.set_xlim(b.xmin, b.xmax)
    ax.set_ylim(b.ymin, b.ymax)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=6.8, pad=3)


def panels(grid=0.0125, floor_grid=0.025, floor_ceiling=1.5):
    """Three designed worlds with their witnesses, and the floor of a building."""
    import iros_experiments

    cases = [("wall_choice", 1.5), ("fan_middle", 1.25), ("cup", 1.25)]
    observer = vendored.Observer()
    scenarios = [
        iros_experiments.sealed(worlds.cup_world()[0]) if name == "cup"
        else iros_experiments.designed(name)
        for name, _ceiling in cases
    ]
    floor = iros_experiments.sealed(worlds.floor_plan()[0])
    shape = lambda sc: (sc.bounds.xmax - sc.bounds.xmin) / (sc.bounds.ymax - sc.bounds.ymin)
    fig, axes = plt.subplots(
        1, 4, figsize=(7.0, 1.62),
        gridspec_kw={"width_ratios": [shape(sc) for sc in scenarios + [floor]]},
    )
    for ax, scenario, (name, ceiling) in zip(axes, scenarios, cases):
        built = lattice_module.build(scenario, observer, grid)
        found = planned.best(scenario, observer, ceiling, built, polish_evaluations=300)
        shortest = Router(scenario, False).path(scenario.start, scenario.true_goal_position)
        _world(ax, scenario, built, f"{name}, c = {ceiling:.2f}")
        ax.plot(*zip(*shortest), ls=":", color=INK, lw=1.0, zorder=4)
        chain = np.array(found.chain)
        ax.plot(chain[:, 0], chain[:, 1], ls="-", color=INK, lw=1.3, zorder=5)
        # Where the witness waits: stretches of samples that do not advance.
        moved = np.hypot(*np.diff(chain, axis=0).T)
        still = np.flatnonzero(moved < 1e-3)
        if len(still) > 3:
            ax.plot(chain[still, 0], chain[still, 1], ls="none", marker="o", ms=5.5,
                    mfc="none", mec=INK, mew=0.7, zorder=6)
    # The floor plan, with what the two optimisers found there.
    record = next(
        r for r in json.loads((RESULTS / "floor.json").read_text(encoding="utf-8"))["rows"]
        if abs(r["ceiling"] - floor_ceiling) < 1e-9
    )
    built = lattice_module.build(floor, observer, floor_grid)
    climbed, best = searched(floor, observer, floor_ceiling, 0, record)
    shortest = Router(floor, False).path(floor.start, floor.true_goal_position)
    _world(axes[3], floor, built, f"floor plan, c = {floor_ceiling:.2f}")
    axes[3].plot(*zip(*shortest), ls=":", color=INK, lw=1.0, zorder=4)
    axes[3].plot(climbed[:, 0], climbed[:, 1], ls="--", color=INK, lw=0.9, zorder=4)
    axes[3].plot(best[:, 0], best[:, 1], ls="-", color=INK, lw=1.3, zorder=5)
    fig.subplots_adjust(wspace=0.04)
    fig.savefig(OUT / "panels.pdf", bbox_inches="tight", pad_inches=0.01, dpi=300)
    plt.close(fig)


def gaps():
    rows = []
    for path in sorted(RESULTS.glob("random_*.json")):
        rows.extend(json.loads(path.read_text(encoding="utf-8"))["rows"])
    # The same lower ends as the tables: the best trajectory any run found.
    larger = {}
    for path in sorted(RESULTS.glob("budget_*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["rows"]:
            larger[(r["seed"], r["ceiling"])] = max(
                v for v in (r["large"], r["large_five"], 0.0) if v is not None
            )
    again = {}
    for path in sorted(RESULTS.glob("baseline_[0-9]*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["rows"]:
            again[(r["seed"], r["ceiling"])] = r["search"]
    strong = {}
    for path in sorted(RESULTS.glob("strong_random_*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["rows"]:
            strong[(r["seed"], r["ceiling"])] = r
    for r in rows:
        key = (r["seed"], r["ceiling"])
        mine = strong[key]
        r["search"] = max(v for v in (r["search"], again.get(key), r["shortest"]) if v is not None)
        r["climb"], r["evolve"] = mine["climb"], mine["evolve"]
        found = max(
            v for v in (r["achieved"], r["search"], larger.get(key), mine["climb"], mine["evolve"],
                        mine["evolve_retimed"], mine["steady"]) if v is not None
        )
        r["achieved"], r["gap"] = found, r["bound"] - found
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 1.45), sharey=True)
    styles = {1.1: (":", "c = 1.10"), 1.25: ("--", "c = 1.25"), 1.5: ("-", "c = 1.50")}
    for ceiling, (style, label) in styles.items():
        gap = np.sort([r["gap"] for r in rows if r["ceiling"] == ceiling])
        axes[0].plot(gap, np.arange(1, len(gap) + 1) / len(gap), ls=style, color=INK, lw=1.0, label=label)
    searches = {"search": (":", "local search"), "climb": ("--", "gradient method"),
                "evolve": ("-", "CMA-ES")}
    for key, (style, label) in searches.items():
        short = np.sort([r["achieved"] - max(r["shortest"], r[key]) for r in rows])
        axes[1].plot(short, np.arange(1, len(short) + 1) / len(short), ls=style, color=INK,
                     lw=1.0, label=label)
    axes[0].set_xlabel("width of the interval")
    axes[1].set_xlabel("search short by")
    axes[0].set_ylabel("share of cases")
    axes[0].set_xlim(0, 0.06)
    axes[0].set_xticks([0, 0.02, 0.04, 0.06])
    axes[0].set_xticklabels(["0", "0.02", "0.04", ""])
    axes[1].set_xlim(0, 0.2)
    axes[1].set_xticks([0, 0.05, 0.1, 0.15, 0.2])
    axes[1].set_xticklabels(["0", "0.05", "0.10", "0.15", "0.20"])
    for ax in axes:
        ax.set_ylim(0, 1)
        ax.tick_params(width=0.4, length=2, labelsize=6.5)
        ax.grid(True, lw=0.3, color=PALE)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    axes[0].legend(loc="lower right", fontsize=6.5, frameon=False, handlelength=2.2)
    axes[1].legend(loc="lower right", fontsize=6.5, frameon=False, handlelength=2.2)
    fig.subplots_adjust(wspace=0.12)
    fig.savefig(OUT / "gaps.pdf", bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[1:] or ["mechanism", "cover", "gaps", "panels"]
    for name in wanted:
        globals()[name]()
        print(f"drew {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
