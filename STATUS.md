# Status

A living document, written as the work happens. Every tick below is
verifiable from this repository; nothing is marked done that cannot be
inspected.

## What changed on 23 December 2026, and why

RA-L returned the August draft without review on 18 September, on scope: one
restricted setting, eight scenarios, four ceilings, one observer. Before
sending it anywhere else the argument and the code were audited end to end
against worlds the suite does not contain. Five things were wrong, two of them
in the proof and one in the geometry code, and all five were invisible on the
committed suite for the same reason: every wall in it is a rectangle lying
along lattice lines.

**The cover was incomplete.** `lattice.build` kept a cell only if its lattice
point was free. That is complete when walls lie along lattice lines and
incomplete otherwise: a trajectory hugging a tilted wall passes through cells
whose centres are inside it, and the bound never looked at them. So the
statement "no trajectory exceeds this" was not proved for a general convex
polygon. `lattice.CellCover` now keeps every cell with a free part and gives
each a representative point that sees all of it: the lattice point, the foot
of its perpendicular on the one edge that cuts the cell, or the obstacle
corner. `tests/test_cover.py` probes thousands of free points beside tilted
walls against the vendored exact geodesic.

**The corner constant is gone.** A corner cell used to be bounded from its
centre by a wrapping argument, `D <= (3 + pi) r`, loose by a factor of six and
written up at length. Bounded from the corner instead, the cell is star
shaped and `D` is the distance to its furthest corner, at most `2 r`, with a
three-line proof. The same argument covers a cell that a sharp corner passes
clean through, which the old precondition refused. `tools/detour_slack.py`
and `tools/detour_lower_bound.py` are retired with the constant they measured.
The August draft also stated the constant as `(3 + 2 pi)` in Section IV and
`(3 + pi)` in Section VI.

**Only the longest trajectory was bounded.** The bound was evaluated at the
largest admissible length, on the grounds that the reachable set grows with
length. It does, at a fixed fraction of the way along. A shorter trajectory is
sampled at different fractions under different weights, so it was not covered.
`reachability_bound` now takes the maximum over every sample count, all read
from one table.

**A trajectory could leave the world, or squeeze past a wall.** The vendored
metric does not check the bounds, and the lattice covers only the bounds.
`scoring.Scorer.admissible` now refuses a trajectory that leaves them. And in
`door_pair` and `narrow_gap` a wall is drawn exactly to the world's edge, which
under open obstacles leaves a passage of zero width along that edge. The lower
ends recorded in August for `door_pair` at 1.25 and 1.50 and for `narrow_gap`
at 1.50 ran through it: the witness went along `y = 10`, between the wall and
the edge of the world. `scoring.sealed` continues such walls beyond the edge.
With that passage closed the bounds in those worlds fall sharply, because the
bound had been allowing for it too.

**The fast visibility test hid corners of tilted obstacles.** This one is a
defect in code, not in the argument, and it is the most serious of the five.
`visibility._enters_interior` decides the special case of a node that sits on
an obstacle corner from the two edges meeting there, and it found those edges
by asking an exact predicate whether the node lies on each edge's line. It
asked about the edge's start vertex and the start vertex plus the edge vector,
and in floating point `v + (w - v)` can miss `w` by one unit in the last
place. When it did, the edge ending at the corner went unrecognised, and every
point inside the other edge's half plane was called blocked, which hid the
corner from a whole wedge of free space. Cost-to-go was then too large there,
the belief field was wrong on both sides of the comparison, and reachable
cells were ruled out. A wall along the axes keeps one coordinate fixed, the
test stays exact, and none of the eight committed worlds has a tilted edge, so
no committed number is touched. Of the first 120 random worlds, 11 had wrong
distances somewhere, by up to 5.5 units. It was found because a witness in
random world 60, measured by the vendored metric, stood 0.09 above its own
bound. The predicate is now asked about the edge's two vertices.
`tests/test_visibility.py` compares the fast test and the fast cost-to-go
with the vendored exact ones in tilted worlds, world 60 among them, and those
tests fail on the old line.

The lesson is recorded because it nearly went unseen. The lattice and the fast
scorer take their distances from the same routine, so every check of one
against the other passed with the routine wrong. Only a measurement that
shares nothing with the bound can see such an error. So
`tools/iros_experiments.py audit` now measures trajectories nobody optimised
with the vendored metric in every random world and compares each with the
bound and with the fast scorer, and the paper counts only trajectories
measured that way as evidence of soundness.

How much the first and third were worth, measured rather than argued
(`tools/iros_experiments.py ablate`): on random worlds, dropping the cells
whose centres are inside an obstacle changes the computed value by less than a
thousandth, and looking only at the longest sample count by less than that.
A neighbouring cell nearly always admits the same belief. So the August
numbers were not materially wrong. The August proof was.

**The lower end was the weak end.** The widest interval in the August draft,
0.0567 in `fan_middle`, was not looseness in the bound. The metric sees a
trajectory only at its samples, so any chain of points a step apart is
realised exactly by a trajectory that retraces to spend the arc left over
(`planned.py`). And the objective is normalised by the trajectory's own
length, so reaching the goal early and spending the budget beside it scores
above arriving late. The straight line in `fan_middle` scores 0.4343; the same
line retimed scores 0.4868 at ceiling 1.25, against a bound of 0.4909. The
search had been reporting its parametrisation.

**What was added.** Random worlds with tilted polygons (`worlds.py`), a fast
scorer held equal to the vendored metric (`scoring.py`), the planned witness
(`planned.py`), and one driver for every experiment in the conference paper
(`tools/iros_experiments.py`), writing to `results/iros/`. The paper is in
`paper_iros/` and types no number by hand.

**What has not been brought up to date.** The README's generated blocks, the
plain-language guide and the August draft under `paper/` still carry the
August numbers and the retired constant. They are consistent with the records
they were built from, which are still committed, and they are out of date.

## What changed on 24 December 2026, and why

A reviewer's reading of the conference draft found overclaims, unexplained
subsets and two things that were wrong. This is what was done about each.

**The cover now has a last case, and obstacles need not be convex.** A cell
that none of the three arguments settled used to fall to the fallback: a
belief of one. Three such cells in one random world were enough to widen its
interval at a budget of 1.25 from 0.030 to 0.138. The cell's square is now cut along the edge lines of the polygons
that meet it into convex pieces of free space, each piece is bounded from its
own centroid, which sees all of it, and the cell takes the worst of its
pieces. `lattice.free_pieces` does the cutting and `CellCover` says what each
kind of cell is. That settles a cell at a reflex corner of a non-convex
obstacle given as convex polygons that overlap, a cell in a passage narrower
than itself, and a cell holding a corner of one polygon beside another. A
corner of one polygon buried inside another is no longer a node of the
visibility sweep, since nothing sees it. What still falls to the fallback is a
cell met by two polygons that touch without overlapping, because the line they
share is free and has no width; `lattice.touching_pairs` finds those.

The draft's scope paragraph had said that pieces of a non-convex obstacle
which touch are covered by the fallback and that this is sound and weak. It
was worse than weak: two pieces sharing an edge leave a passage of no width
between them, and the observer's distances would run through the obstacle.
Pieces have to overlap, and the paper now says so.

None of this moves an earlier number. The bounds of the eight designed
worlds, both keep-out worlds and a sample of the random ones were recomputed
with the new code and agree with the committed records exactly.

**Seven designed worlds, not eight.** `keep_out_shortcut` is `open_pair` with
a zone added, and without the zone respected it is the same problem, so the
two rows of the old table were one result printed twice. It now appears only
where its zone matters. The eighth designed world is new: `cup`, a non-convex
obstacle with the true goal inside it, in `legibility_bounds/worlds.py`.

**One lower end per world.** Two tables had given the same world two slightly
different lower ends, because two runs had each found their own trajectory.
`tools/build_iros_tables.py` now takes the best trajectory any run found for a
world, budget and observer, and uses it in every table.

**Subsets are gone or explained.** The observer sweep and the ablation now
cover every random world with convex obstacles. The lattice table keeps its
three worlds and says why those three.

**New runs.** `tools/iros_experiments.py` gained `observers` in slices,
`spacing` (both ends at three sample spacings), `budget` (the local search
with ten times the evaluations, and with five waypoints), `cup`, `nonconvex`
(random worlds whose polygons overlap) and `audit --overlap`.

**The local search had been run too small.** It was given 300 evaluations on
the random worlds and 500 on the designed ones, where the package it comes
from defaults to 2000, and most of those runs used every evaluation they had.
`tools/iros_experiments.py baseline` reruns it at the default everywhere, and
the tables take the better of the two runs as what the local search found. At
that size no run reaches its limit. One claim of the earlier draft did not
survive: that in `fan_middle` a search over shapes returns only the straight
line. With enough evaluations it finds most of what the witness finds there,
and the sentence is gone. The share of random cases in which the search falls
at least 0.05 short did not move.

**The paper's claims were tightened.** It no longer says the question becomes
decidable, since an interval that straddles a threshold decides nothing. It
says the objective is the sampled form and that the spacing is part of the
problem. It says a retracing trajectory attains every score, not that the best
trajectory must retrace, and reports how much the witnesses do retrace. It
says the keep-out price has two sides only where a safe trajectory was found.
It names the search it compares against for what it is. And it states the
setting once, in one paragraph: a point robot, a known planar map, polygonal
obstacles, fixed goals, an observer model not validated against people.

**A second reading the same day found six more things, all of them right.**
A share in the random-world table was 2 of 19 and printed as 11 per cent,
because a world where the search returned nothing had been left out of the
share; such a run is now credited with the shortest path, as the designed
worlds always were. In `cup` the draft said the search does not find the
legible route. The truth is plainer: a path round that obstacle turns at four
corners and three waypoints cannot represent one, so there the search is now
given five (`cupfive`). Every observer setting had a uniform prior, so there is
now one that does not (`prior`). The paper says how the search is defined, how
many of its runs reached their limit, which worlds the larger search was rerun
on, and that the 120 random worlds are the convex ones.

One point in that reading was wrong in its geometry and right in its worry. It
said the visibility graph of a union needs a node wherever two pieces cross.
It does not: the union has a reflex corner there, and no shortest path turns
at one. But the bound and the reference metric share that graph, so a mistake
in how it is built would cancel between them like the visibility defect did.
`tests/test_scoring.py` now compares the vendored distances round non-convex
obstacles with a separate router that shares no code with it and is given the
crossing points as extra nodes. They agree.

**A last full reading of the paper against its records, the same day.** It
found things no outside reader had, because they could only be seen from the
records.

`results/iros/safety.json` did not come from the code as it stands. It had
been written a few minutes before the lower end's construction last changed,
and was never rerun. Its bounds were right and its lower ends were valid, since
any measured trajectory is a valid lower end, but running the command again
gave slightly better ones. It has been rerun. Every other record was then
tested the same way: the designed worlds in full, and a sample of the random
worlds, the keep-out worlds, the cup, the observer sweep and the skewed prior.
All of those came back identical to the last digit.

A trajectory that keeps out of a zone is admissible without the zone, so a
safe lower end is a free one too. The builder now offers it as one, and in
`pillar_aisle` at two budgets it is the best free trajectory known. The
record says which of the two ways of looking found each lower end, so the
count of rows the witness supplies is still read from records.

Printed figures now round outward: a lower end down, a bound up. A difference
printed beside two figures is the difference of those figures. Before, the
price of a zone could be printed a ten-thousandth above what the record
certifies, and a gap in the text could differ from the gap a reader gets by
subtracting two columns of the table beside it.

Five sentences said more than the records do, or something other than what
was run, and have been corrected.
- The median gap was said to stay below a figure "in every setting" that was
  computed over eight settings, and the ninth, the skewed prior, is above it.
- The count of measured trajectories was called a count "across all
  experiments". It is the count in the random worlds.
- The straight-line observer was said to be run on the eight designed worlds.
  It is run on the five that have obstacles, since elsewhere it is the
  geodesic observer.
- Worlds were said to be 12 by 10. Two of the designed ones are 14 by 10.
- The gap was said to level off as the lattice is refined. It converges at
  first order, each halving removing about half of what the last did, and the
  paper now says that and gives the last step.

In the designed worlds the best route is refined by a short local search over
its corners before it is measured. The paper did not say so and now does.

Case (d) of the cover lemma claimed slightly too much as stated. A part of
zero area was said to lie in the others, which fails for a cell whose side
lies along an obstacle's edge, and at a point where three overlapping pieces
meet. The code never relied on it: it cuts a square slightly larger than the
cell and drops only what has no area. The lemma now says what the code does.

The first figure had drifted above the abstract when it was made smaller. It
is now declared where it cannot fit there.

**Three last checks from a reader, all taken.** The test of the shared
visibility graph is now also a record, `graphcheck`: in the cup and all 20
random worlds with non-convex obstacles, a router that shares no code with the
vendored graph is built with and without a node wherever two pieces cross, and
its distances are compared with the vendored ones between every two of the
start, the goals, every corner of the obstacles' outline, every crossing point
and ten random free points. The paper gives the count and the sign of the
difference. The router's paths clear the real obstacles, so it can never be
shorter than the true distance, and it is not: it is longer by a few
hundred-thousandths at most, which is what turning a few millionths wide of
each corner costs. The builder refuses to run if the router ever comes out
shorter, since that would mean the shared graph had missed a way through.
The first version of this record silently skipped every pair that involved a
crossing point, because those points were passed to the exact predicates as
numpy numbers and the error was caught as if the points were walled in. The
count of violations gave it away. Only the vendored geometry error is caught
now. The paper now says how
the local search is started: how the shortest path becomes three waypoints,
the scale of the shifts and perturbations, the first step, that there are ten
starts, and that the four refined are the most legible admissible ones. And the count
of its runs was four too many. The world that is `open_pair` under a second
name had been searched twice and counted twice. The count is now one run for
each row of the two tables, with the five-waypoint run in the cup, and the
builder refuses any other total.

The number builder now refuses to run if the paper quotes a number that no
record supplies, and `tests/test_worlds.py` fingerprints the seeded worlds so
that a change to a generator cannot leave the records describing worlds that
no longer exist.

## Stronger searches, doubling back and busier worlds, 24 December 2026

Three objections were left standing after the readings above, and none of
them was about the bound. The search it was compared with was a compass search
over three waypoints, which proves little by losing. The trajectory at the
lower end doubles back. And every world was small. This is what was done
about each, and what it showed.

**Two searches a reader would call fair.** `legibility_bounds/baselines.py`
holds the gradient method of Dragan and Srinivasa (RSS 2013), written for a
budget on path length and for obstacles, and CMA-ES over eight waypoints,
started from the shortest path and from the shortest routes through obstacle
corners. Both search on a table of the observer's belief, because the exact
scorer takes 5 to 30 ms for one trajectory in a simple world and seconds in a
busy one. Nothing is reported from the table. Whatever a search returns is
checked with exact predicates and measured by the vendored metric, like every
other lower end, and the table agrees with the exact scorer to about five
millionths on the test polylines.

The first CMA-ES made no progress at tight corners. In `wall_choice` it
returned the shortest path at three budgets, because almost every joint move
of the waypoints was inadmissible and an inadmissible candidate was pulled
back whole. It now puts back only the waypoints whose own move is
inadmissible, and charges a candidate for how far it had to be pulled. The
records were all made after that.

**What the comparison shows.** On the 360 convex random cases the gradient
method is certified within 0.03 of the optimum in 61% and falls at least 0.05
short of a trajectory that exists in 21%, by up to 0.1838. CMA-ES is within
0.03 in 98% and is never 0.05 short. In the cup and in `wall_choice` at 1.50
the gradient method stays on the shortest path's side of the obstacle and
CMA-ES goes round the other, which was checked by winding number and not
read off the scores. So the bound does what it was built for: it separates a
search that is stuck from a world that is hard, for a method people use.

**The witness is no longer the best lower end, and the paper says so.** The
lower end of an interval is now the best trajectory any run found. CMA-ES
supplies it in 325 of the 360 convex cases, the witness in 27 and the
gradient method in 8; in the designed worlds the split is 23, 8 and 1. CMA-ES
beats the witness by small amounts, so the intervals narrow a little: the
median gap on the convex worlds goes from 0.0162 to 0.0143 and the widest from
0.0402 to 0.0324. The witness is still what shows the bound is nearly tight
without a search, and at 1.05 in the convex designed worlds it and CMA-ES end
within 0.008 of one another, which is the best evidence so far that what is
left of the gap is in the bound. But the paper's contribution reads as the
certificate now, and the construction as one of two ways to a lower end.

**A rule for doubling back.** A trajectory doubles back if two of its points
that see each other are joined by a stretch of it more than root two times as
long as the straight line between them. A right-angle turn in the open is the
limit, a loop or a return counts, and no part of a shortest path does. The
first rule tried was that two samples three steps apart along the trajectory
lie within one step of each other in plain sight. It refused only turns
sharper than about 141 degrees, and a plain zigzag in random world 73 passed
it, which a picture showed and the numbers had not. A figure of 89% reported
from that rule was withdrawn.

Under the rule that replaced it, what CMA-ES returns doubles back in 12%, 22%
and 98% of the convex cases at budgets of 1.10, 1.25 and 1.50. With half the
path to spare, the best use of it is to wait where the belief is high. The
best trajectory found that never doubles back gives up nothing at the median
at the two tighter budgets and 0.0081 at 1.50, at most 0.0798, and is within
0.03 of the bound in 97%, 92% and 73% of cases. Two cautions. That trajectory
is the best a search found under the rule, so the true cost of the rule can
only be smaller. And the rule still allows a zigzag of right angles, which is
how the constrained search spends spare budget; root two is a line drawn at
a natural place, not the only place.

**Busier worlds.** `worlds.cluttered_world` draws worlds with ten to sixteen
small polygons and five to eight goals, and `worlds.floor_plan` is a corridor
with rooms on both sides, fourteen walls and six goals. Over the 30 cluttered
cases the median gap is 0.0130 and the widest 0.0426; in the floor plan the
gap is between 0.0087 and 0.0126. No cell of either falls to the fallback.
The geometry takes a median of 33 s for a cluttered world against one second
for the others, and a bound after that a quarter of a second. The witness is
not run in these worlds, because its route search uses the exact scorer, so
their lower ends are the optimisers' alone.

**What was not done.** The optimisers were not run under the other observers,
so the table of observers keeps the witness alone as its lower end in every
row, the default observer's included, and says so. The comparison without
doubling back was not made in the busier worlds. And the observer model is
still not checked against people.

**Records.** `strong_*` for the two searches in the random and designed
worlds, `cluttered_*` and `floor` for the busier ones. The convex random
worlds are in three records, 0 to 59, 60 to 104 and 105 to 119, because a run
was interrupted and the rest was run separately. The seeds CMA-ES is given
depend on a world's place in its run, so those three ranges are the ones to
run to reproduce them. CMA-ES needs the `cma` package, named as the optional
dependency `experiments`; the tests that use it are skipped without it.

The paper is eight pages, which is all it may be.

## Claims at the scope they were tested, 26 December 2026

An outside reading of the paper of 24 December raised five points: claims
wider than what was run, a comparison of searches that did not say how their
starts and effort differed, numerical margins scattered over three sections,
a rule on doubling back defined one way and tested another, and totals that
could not be added up. Each was checked against the text, the code and the
records. All but part of one stood. This is what changed.

**The same starts for both optimisers.** The gradient method starts from the
shortest path and CMA-ES from up to four routes on different sides of the
obstacles, so the gap between them could have been a matter of starts.
`tools/iros_experiments.py sameroutes` runs gradient ascent from every route
CMA-ES is given, in all 360 convex cases. From the shortest path alone it is
within 0.03 of the bound in 61% of cases and at least 0.05 short of a
trajectory that exists in 21%. From every route it is within 0.03 in 88% and
0.05 short in 3 cases, under 1%, by at most 0.0970. So most of what the
gradient method left unfound was a matter of where it started, and the paper
now says so in the abstract and beside the headline figures. CMA-ES is still
ahead, at 98% and never 0.05 short, for six times the candidates: a median of
19,204 against 3,202, and 881 for the single start. Gradient ascent from
another route beats CMA-ES in 12 cases and improves a lower end in 4, by at
most 0.0002, so the lower end now comes from CMA-ES in 321 convex cases, the
witness in 27 and gradient ascent in 12.

**Times.** The same run times each optimiser apart, on one core. Before a
time is kept, the gradient method and CMA-ES are run as the earlier record
ran them and must return what is on record to twelve places, which all 360
cases did. A world takes a median of 0.6 s for the belief table both read. A
case then takes 0.05 s for the gradient method, 0.2 s for gradient ascent
from every route and 4.7 s for CMA-ES, beside 0.08 s for a bound and 4.9 s
for the witness.

**Trajectories counted once.** The paper said 7,798 trajectories had been
measured against their bounds. That was a count of measurements. A search
run twice often returns the same trajectory, a CMA-ES route handed to the
witness's timing usually comes back unchanged, and the best trajectory that
never doubles back is often one already measured: 1,023 of the 7,798 were
repeats. The builder now keeps a ledger of every measurement and counts a
trajectory once, under the first search that produced it, taking two
measurements in one world at one budget that agree to twelve places to be one
trajectory. With the 941 new trajectories of the run above there are 8,739
measurements and 7,716 distinct trajectories: 420 witnesses, 533 from the
local search, 1,361 from gradient ascent, 422 from CMA-ES, 180 more found
under the rule against doubling back and 4,800 along random routes. None
exceeds its bound. The paper gives the distinct count and the breakdown.

**Scope.** The abstract now says the search figures are for the convex
worlds, names the observer model and says the optimum is that of the sampled
objective. The contribution on the lower end says it is the best measured
trajectory of the witness and the optimisers. The contribution on the
evaluation says what was run where: three searches in the designed worlds and
the 140 convex and non-convex random ones, nine observer settings in the 120
convex ones. The abstract no longer calls the gradient method the one first
proposed. It is gradient ascent from the shortest path after that method, as
the Setup already said.

**Numerical margins in one place.** Section IV has a paragraph on numerical
soundness that gathers what was in three sections and adds two things the
paper had not said: a cell is admitted to an entry of the table when its
distance bounds fit to within a billionth of a step, and a witness is built a
part in a billion shorter than the budget. The fallback is now named where it
is first needed: a belief of one and the straight-line distance less the cell
radius. `tools/iros_experiments.py fallback` counts the cells given it in the
keep-out worlds, which no record held: 161 in `pillar_aisle` with the zone
closed, where the zone touches the pillar, and none in the other designed
keep-out world or in any of the twenty random ones, open or closed. With the
records of the other worlds, that makes those 161 the only cells given the
fallback at the lattices of the Setup, and the builder refuses the build if
that stops being so.

**Doubling back, on the samples.** Section V defined doubling back for any
two points of a trajectory, and the search enforced it at the samples, so a
sharp turn between two samples would have passed. The definition is now on
the samples, which is all the objective sees. "Retraced" is defined where the
lemma introduces the back and forth.

**Details a reader needs.** The cluttered worlds and the floor plan are said
to be bounded on the lattice of the random worlds, and the keep-out worlds on
that of the designed ones; the builder checks both. The 1,132 observer rows
are given as 1,080 on the random worlds and 52 on the designed. The keep-out
table prints both ends of both intervals, so each price can be checked by
subtraction.

**What made room.** The paper was at its eight pages. The discussion's
restatement of the contributions went, the local search is described in fewer
words with every setting kept, the note on complexity is two sentences and
keeps its caveat that it is no hardness proof for the planar problem, and
three figures are a little narrower. In the bibliography, proceedings are
abbreviated in the IEEE manner and cities are left out; no reference was
dropped.

**What was not done.** Gradient ascent from every route was run in the
convex random worlds only. The length of a trajectory an optimiser returns is
compared with the budget in double precision with no margin of its own. The
cells given the fallback were not counted at the other lattices of the
refinement table or for the designed worlds at the coarser lattice the
observer sweep uses. The timed batches ran two at a time on a two-core
machine, each on its own core.

**Records.** `sameroutes_random_*`, in the same three batches as the
`strong_random_*` records and for the same reason, and `fallback.json`.

## The count, the pool and what rounding is certified, 26 December 2026

A second outside reading the same day raised five more points. All five held.

**The count covers every random world.** The abstract and the conclusion said
the trajectories were measured "in the random worlds", and Section VII said
in the 160 that are not cluttered. The count now takes in all 170. It gains
the witnesses of the 20 random worlds with a keep-out zone, one with the zone
open and one with it closed, 120 measurements of 76 distinct trajectories,
and the 60 trajectories the two optimisers returned in the cluttered worlds.
That makes 8,919 measurements of 7,852 distinct trajectories: 496 witnesses,
533 from the local search, 1,391 from gradient ascent, 452 from CMA-ES, 180
more under the rule against doubling back and 4,800 along random routes. The
closest still comes within 0.0041 of its bound. The builder refuses a build
in which the worlds counted are not all the random worlds.

**Which searches can supply a lower end.** The Setup said three searches are
set against the bound "and the last also supplies lower ends". That was
wrong: the gradient method supplies one lower end in the designed worlds and
twelve in the convex ones. It now says a lower end is the best trajectory
that the witness or any search run in that world found, and that the local
search supplies none of those reported, which the builder checks in the
designed, convex and non-convex worlds and for the safe problems of the
designed keep-out worlds. The paper also says now that in the random worlds
with a zone both lower ends are witnesses.

**The equal-starts run is in the Setup.** One sentence: each of CMA-ES's
routes is resampled to the gradient method's 16 waypoints and run with the
same steps and stopping rule, in the convex random worlds, and the best
result is kept.

**What rounding is certified.** The paragraph on numerical soundness said
that where rounding could decide an outcome the choice made cannot lower the
bound. That is a statement about decisions, and it now says so, and says the
rest: distances, exponentials and sums are rounded to nearest, with no
interval arithmetic, so a bound is certified up to that rounding. To measure
it, `tools/iros_experiments.py shift` computes every bound under the default
observer twice, once for the world as drawn and once with the whole world
moved by (0.1, 0.3). The lattice is anchored to the world's rectangle, so
the cover is the same and every rounding is different. Of 618 bounds the two
differ by at most 1.6e-13, and all but two by less than 2e-15. No cell
changes its case. The builder also requires the first of each pair to equal
the bound on record to twelve places, so every bound on record under the
default observer has been reproduced by the code as it now stands.

**What the first run of it found.** In one non-convex world, `nonc_009`, the
moved world's bound was higher by 0.022 to 0.039, because one cell had gone
to the fallback. Two overlapping polygons leave a free triangle about twenty
millionths across at the corner of that cell. The centroid of a piece was
computed by the usual formula in world coordinates, where a piece that small,
some units from the origin, loses most of its figures to cancellation: the
point that came out was five millionths off. In the world as drawn it was
still inside the triangle. In the moved world it was outside, the test that a
piece contains its point caught it, and the cell took the fallback. So the
decision went the safe way and both bounds are valid, but one cell cost up to
0.04 of tightness for no reason. `free_pieces` now takes the centroid about
one of the piece's own corners when the first attempt fails that test, and
only then, so that no cell that already had a point gets another and no
bound on record changes. That is checked three ways: the run above reproduces
every recorded bound; the three worlds of the refinement table at its five
lattices and the nine designed worlds at the lattice of the observer sweep,
which that run does not reach, have no fallback cell and never use the second
attempt, by a count made for the purpose; and a test in `tests/test_cover.py`
holds the triangle, in four positions, and fails on the code as it was. That
count also settles what the entry above left open: there is no fallback cell
at any lattice of the refinement table or in the designed worlds at 0.025.

**The four uses, in one sentence.** The conclusion says again what the
interval certifies: that a world is hard for every planner, how far a
planner is from the optimum, which of two worlds admits the more legible
motion, and the least a constraint costs.

**What made room.** The paper has no line to spare at eight pages. The
abstract went from about 280 words to about 250: it no longer names the
gradient method as the one first proposed, and the sentence on the optimum
is folded into the one before. The local search is described in less detail.
What the paper no longer says, and the code does: the first start keeps the
corners of the shortest path and halves its longest leg until it has three
waypoints, or takes three evenly spaced if it has more corners; the three
perturbations are of the first admissible of the seven starts before them,
with standard deviation d, widened until admissible; and a run that returns
nothing admissible is credited with the shortest path like one that returns
less. The captions of Table II and Fig. 3 are shorter, Fig. 3 is a tenth
narrower, venues in the bibliography are abbreviated in full, and a dozen
sentences lost a few words each. Three phrases went with them: "by the
triangle inequality" in the proof of Lemma 1, "for the narrower problem"
after the intervals without doubling back, and the note that CMA-ES is given
routes on both sides, which the Setup now covers.

**What was not done.** The worlds were moved by one offset only, and under
the default observer only. Gradient ascent from every route is still for the
convex random worlds alone.

**Records.** `shift_*.json`, one for each family of worlds.

## A margin on every bound, and where the count comes from, 26 December 2026

Two points from a third reading the same day.

**Where the categories of the count come from.** The reading had CMA-ES at
252 trajectories. The paper says 452, and the total is only right with 452.
What lay behind the question stood, though: the witnesses had risen from 420
to 496 and nothing said where the 76 came from, when the witness is not run
in the cluttered worlds. They are the witnesses of the 20 random worlds with
a keep-out zone, measured with the zone open and with it closed: 120
measurements, of which 44 are the same trajectory twice. The sentence now
says so, says that 30 each of the gradient method's and CMA-ES's are from
the cluttered worlds, and gives the rule of the count: measurements in one
world at one budget that agree to twelve places are one trajectory, counted
under the first source in the list to return it. The builder checks that the
witness is the only source in the worlds with a zone and the two optimisers
the only ones in the cluttered worlds.

**A margin in place of a qualification.** The paper said a bound is
"certified up to that rounding". It now says every bound is reported with
1e-9 added. The builder adds it wherever a bound is printed, and wherever a
bound decides a claim: the shares certified within 0.03, the pairs of worlds
that can be ranked, the cases where a zone is certified to cost something and
the least it costs, and the share where it costs at most 0.02. No figure in
the paper changed: every generated table and number is the same with the
margin as without it, and a statistic that the margin would move in its
fourth place now stops the build.

The margin has to exceed what rounding can do to a bound, and the experiment
with the worlds moved measures that without bounding it. So here is the
bound. A shortest path with k legs is a sum of k lengths, each correct to one
unit in the last place, added one at a time, so its error is at most
(k + 1) u d for a path of length d, with u = 1.1e-16. No world has more than
67 obstacle corners, so k is at most 68. The longest shortest path from a
start to a goal in any world is 15.6, a cell is admitted only if its two
distances fit within one and a half times such a length, and its distance to
another goal is at most that plus the other goal's distance from the start,
so no distance used is over 75, and that is generous. That gives 6e-13 for
one distance. The exponent of the observer for one goal takes four distances,
2.5e-12, times a rationality coefficient of at most 4: 1e-11. The log of the
odds is a weighted mean of those exponentials in effect, so it is off by no
more, and the belief bound of a cell, a logistic of it with slope at most a
quarter, by 2.6e-12. The largest of the cell bounds is one of them. The sum
over at most 750 samples adds 1e-13. So a bound is within 3e-12 of what
exact arithmetic would give, the paper says 1e-11, and the margin is a
hundred times that. The cells let into each entry of the table are not
affected: that decision has its own margin of a billionth of a step, 5e-11
in distance, against 6e-13. With the paths as they are, half a dozen legs
at most and under 40 long, the same argument gives 2e-13, and the largest difference
measured between a world and the same world moved is 1.6e-13. The builder
checks the two assumptions it can from the records, the corners and the
rationality coefficient.

The margin is added when a bound is reported. `reachability_bound` returns
the value as computed and the records hold that value, so that every record
still agrees with the code that made it.

**What made room.** The first sample "has" no weight, the arc is bounded
"likewise onwards", and Fig. 3 is cited at the example it shows instead of
in a sentence of its own. The paper has about two lines of references to
spare on its last page.

**The gradient result as a finding.** The abstract gave the gradient
method's shortfall from the shortest path in one sentence and, in the next,
what it is from the other routes, which read as a claim and then a
correction. The two are now one sentence with what they show at the end of
it: most of the shortfall lay in the start. In the results the lead-in "The
starts differ, though" became "The same measure finds the cause". No number
changed.

## More worlds, and a way to run them on every core, 26 December 2026

The evaluation has 170 random worlds: 120 convex, 20 non-convex, 20 with a
keep-out zone and 10 cluttered. The plan is to take those to 300, 60, 60 and
60. The convex worlds alone would have been easier to triple, but a reader
who doubts the evaluation will point at the families of twenty and ten, not
at the one of a hundred and twenty.

The first 170 took about three minutes of one core for each convex world,
everything included, and were run a few at a time on two cores. The 310 more
are about sixteen hours of one core. `tools/run_more_worlds.py` makes the
same runs for the new seeds, several at once, each on one thread, and can be
stopped and started: a finished run leaves a marker under `runs/more_worlds/`
and is not made again, and an interrupted one starts over. It checks first
that the machine draws the known worlds and has the pinned geometry, by the
tests that hold those. At the end it gathers the new records into one file.

The batches are fixed, ten worlds to a run and five in the cluttered family,
because the seeds CMA-ES is given follow a world's place in its run. They are
written with the versions of Python, NumPy and cma into
`results/iros/environment_more_worlds.json`. The records before this were
made on Linux with Python 3.13, NumPy 2.5 and cma 4.6.

`strong` and `sameroutes` read the bounds on record before they search. They
read every record of the family, which is unsafe when another run is writing
one of those a world at a time, so they can now be told the one record to
read, `--bounds-from`.

A trial of the script on five new worlds, in a copy of the repository, made
all nineteen of its runs with no bound broken, and the builder accepted those
records beside the old ones. Those trial records were thrown away: the real
ones will be made in batches of ten.

Not yet done: the run itself, and after it every number in the paper.

## Current status

- [x] The geometry is vendored rather than copied. `legible-motion-bench` is
  a git submodule under `vendor/`, pinned to `a376ab2`, and
  `legibility_bounds/vendored.py` is the only module that knows where it is.
  Five tests, three of which hold the two facts about the objective that the
  bounding argument rests on.
- [x] A first upper bound, from reachability alone, in worlds with no
  obstacles. `legibility_bounds/reachability.py`, eight tests, reproduced by
  `tools/open_pair_probe.py` into `results/open_pair_probe.json`. It is the
  loosest useful member of the family and it is here because it decides
  whether the idea is alive. It is not the instrument the project is for.
- [x] Worlds with obstacles. `legibility_bounds/lattice.py`, seven tests. The
  exact geodesic comes from the vendored visibility-graph index, and cells
  too close to an obstacle for that argument to cover are handled separately
  and their cost is reported rather than argued. All eight worlds of the
  suite now carry a bound at four ceilings.
- [x] A bound that constrains the trajectory to pass through somewhere, rather
  than letting every sample sit where it likes. `legibility_bounds/anchored.py`,
  eight tests. **It does not pay**, and the measurement is below. It is kept as
  evidence for that decision, not as a tool anything runs.
- [x] The lower bound as a construction rather than the best value a search
  happened to reach. `legibility_bounds/witness.py`, eleven tests. It beat the
  vendored optimiser in 12 of the suite's 32 world and ceiling pairs, by up to
  0.1485.
- [x] A bound for the safety-constrained problem, and with it a certified
  lower bound on what safety costs. `tools/safety_price.py`, six tests.
- [x] Two searches to set the bound against, the gradient method and CMA-ES,
  and a rule for when a trajectory doubles back.
  `legibility_bounds/baselines.py`, thirteen tests, two of which need the
  `cma` package and are skipped without it.
- [x] Gradient ascent from every route CMA-ES is given, with each optimiser
  timed apart, and a count of the cells given the fallback in the keep-out
  worlds.
- [x] Every bound under the default observer computed again with its world
  moved, and the centroid of a very small piece made reliable.
- [x] Worlds with many obstacles and goals, and one floor of a building, in
  `legibility_bounds/worlds.py`, fingerprinted with the other seeded worlds.

## The kill criterion, run 6 August 2026

The question was whether a crude upper bound sits so far above what the local
optimiser reaches that tightening it would need a different idea rather than
more cells. On `open_pair` at cost ceiling 1.25, under the geodesic observer,
against `legible-motion-bench` at `a376ab2`:

    achieved   0.8374   optimiser, 12 free waypoints tried, 4000 evaluations
    bound      0.8449   reachability, lattice 0.01
    gap        0.0075
    crude      1.0000   the bound that ignores reachability

Those two bound figures are as they stand today. When this was first run the
bound was 0.8470 and the gap 0.0096; the belief bound has been sharpened since
and the numbers below move with it.

The crude bound is the one the plan expected to be useless and it is: the
largest belief anywhere in the admissible ellipse is the belief at the goal
itself, and rounded to four places that is 1.0000. It says nothing.

The reachability bound is not useless. At normalised arc length `s` the robot
has spent `s L` of its path and must still reach the goal on what is left, so
it lies in the lens `d(S, x) <= s L` and `d(x, G) <= (1 - s) L`. Both radii
grow with `L`, so evaluating at the largest admissible length covers every
shorter one in a single pass and the bound does not have to range over path
lengths at all.

The gap is small enough to be suspicious, so the result was attacked rather
than reported.

- At a ceiling of exactly one the true optimum is known without searching: in
  a world with no obstacles the only path no longer than the optimal path is
  the straight line. Its legibility is exactly 0.6968 and the bound there is
  0.7219, so the bound is above the exact answer by 0.0251 in the one place
  the exact answer exists.
- Four optimiser configurations at 3, 5, 8 and 12 free waypoints, 4000
  evaluations each, reached 0.8353, 0.8372, 0.8374 and 0.8340. All four sit
  under the bound, and all four sit on the cost ceiling, so the constraint
  binds.
- 5333 admissible random polylines, drawn in the scratch probe rather than by
  the committed tool, reached 0.8349. Also under.

Nothing exceeded it.

The bound is not converged. Refining the lattice tightens it monotonically in
what has been run, 0.8503 at grid 0.04, 0.8468 at 0.02, and 0.8449 at 0.01,
which is the tool's default and the figure quoted above. The remaining
looseness is therefore partly the lattice and partly the relaxation, and the
two have not been separated.

What this does not establish. `open_pair` is the easiest world in the suite:
no obstacles, two goals placed symmetrically, and a belief field whose
maximisers over successive lenses happen to trace something a path can very
nearly follow. The relaxation throws away every constraint linking one sample
to the next, so a world where those maximisers jump would loosen it, and
nothing here says how much. One world, one ceiling, one observer.

## The whole suite, 6 August 2026

`tools/suite_bounds.py` at lattice 0.0125, geodesic observer, search budget
500, written to `results/suite_bounds.json`. Eight worlds at four cost
ceilings, 32 pairs, and in every one of them the bound sits above what the
search reached. Nothing here is a trend: it is one lattice, one observer and
one search budget.

    world                obstacles   worst gap   best gap   worst band
    door_pair            yes            0.0270     0.0067         0.09
    fan_middle           no             0.0567     0.0144         0.00
    fan_outer            no             0.0282     0.0162         0.00
    keep_out_shortcut    no             0.0198     0.0067         0.00
    narrow_gap           yes            0.0462     0.0275         0.26
    open_pair            no             0.0198     0.0067         0.00
    pillar_aisle         yes            0.0184     0.0071         0.00
    wall_choice          yes            0.0144     0.0065         0.12

Over the four worlds with obstacles the gap runs 0.0065 to 0.0462, and over
the four without it runs 0.0067 to 0.0567. The widest gap in the suite is now
in a world with no obstacles at all. The `achieved` column is the better of
the vendored search and a witness built from the bound, and which of the two
produced it is recorded on every row; the witness won 13 of the 32.

What this buys is the statement the sibling benchmark could not make about
its own worlds. In `wall_choice` at a 25 per cent cost budget the bound is
0.6299, so no trajectory within that budget reaches legibility 0.63, whatever
search anyone runs. The local optimiser reached 0.6084 there, so the property
is not vacuous either: the true optimum lies in an interval of width 0.0215,
and both of its ends are now stated rather than one.

## Building the lower end instead of searching for it, 6 August 2026

`legibility_bounds/witness.py`. The upper bound already knows, for every
fraction of the way along, which reachable cells hold a high belief. A witness
takes the best of those as anchors and threads a trajectory through them.

Two properties make the result trustworthy without any argument about the
construction. The anchors are joined by exact geodesics, so the trajectory
cannot pass through an obstacle however badly they are placed. And the result
is scored by the vendored metric, so the number is a measurement of a real
trajectory rather than an estimate of one. Anchors that overshoot the budget
are pulled back towards the shortest path until it holds, which is a search on
one scalar rather than an optimisation over waypoints.

Against the vendored optimiser at 500 evaluations, over the suite's 32 world
and ceiling pairs, the witness won 12 of them by up to 0.1485. The largest
single case is `wall_choice` at ceiling 1.50, where the search reached 0.6519
and the witness reaches 0.8004 against a bound of 0.8072.

It does not always win, and it is not meant to: in `fan_middle` and at tight
ceilings in `wall_choice` the search is better. Both are reported and the
larger is taken, with `achieved_source` recording which produced it.

The effect on the interval is the point. The worst gap anywhere in the suite
falls from 0.1553 to 0.0681, and every pair where the bound was previously
limited by the search has closed:

    world             ceiling   search   witness    bound   was     now
    wall_choice          1.50   0.6519    0.8004   0.8072  0.1553  0.0068
    narrow_gap           1.50   0.6989    0.7584   0.8048  0.1059  0.0464
    door_pair            1.50   0.8221    0.8507   0.8777  0.0556  0.0270
    door_pair            1.25   0.8062    0.8505   0.8572  0.0510  0.0067

## A catch-all that turned a bug into a finding

Worth recording because it is the pattern this project inherited from next
door. The first version of the pullback search wrapped its geodesic join in
`except Exception`, meaning to treat a waypoint landing inside an obstacle as
a fact about the geometry.

`_point_at` returned numpy scalars, which the vendored exact predicate cannot
take: it branches on comparisons and builds a sign by subtracting them, and a
numpy boolean refuses subtraction. So every attempt raised `TypeError`, the
catch-all swallowed it, and the tool reported that no admissible trajectory
could be built in any world with an obstacle. A defect, presenting as a
geometric fact about five worlds.

The catch is now narrowed to the geometry error alone, and
`test_a_geometry_failure_is_not_read_as_infeasibility` drives a foreign
exception through the same path and requires it to escape.

## At loose ceilings the weak end was the search, and that is what was fixed

Recorded because it is what motivated the witness, and because the diagnosis
came from the table rather than from a hunch.

Before the witness existed, two rows did not fit the pattern. `wall_choice` at
ceiling 1.50 had a gap of 0.1553 where the same world at 1.25 had 0.0215, and
`narrow_gap` at 1.50 had 0.1059 against 0.0681 at 1.25. The upper bound rises
with the ceiling because it must, a looser budget admitting more trajectories.
What failed to rise with it was the achieved value: between ceilings 1.25 and
1.50 in `wall_choice` the search gained 0.0435 while the bound gained 0.1773.
The interval was widening at the bottom.

So at tight ceilings the certificate limited the result and at loose ones the
search did. Building the lower end rather than searching for it closed exactly
those rows: `wall_choice` at 1.50 is now 0.0068 and `narrow_gap` at 1.50 is
0.0464.

What remains is the reverse. The widest gap left is `narrow_gap` at 1.25,
0.0681, where the witness does worse than the search and the band decides 0.37
of the bound. That one is the upper end again.

## Where the tool spends its time, and the flag that fixes it

Almost all of it goes on 32 searches at 500 evaluations, not on bounds. The
optimiser never sees the lattice, so re-running at a new lattice cannot change
a single achieved value, and repeating those searches to confirm that took
half an hour of the day.

`--reuse` takes achieved values from a previous results file, which brings a
re-run down to about three minutes. It refuses unless the geometry commit,
observer, search budget and waypoint count all match, re-checks every reused
row against a freshly computed shortest path in that world, and records
`achieved_source` on each row with `reused_from` and `reused_rows` on the
file. The committed record above was produced without it, so it stands alone;
the flag exists for the iteration in between.

## The lattice is 450 times faster, 6 August 2026

`legibility_bounds/visibility.py`. Building a lattice used to ask the vendored
predicate one call at a time: 40.9 seconds for `pillar_aisle` at grid 0.05 and
49.8 for `wall_choice`. Both are now 0.12 seconds, and the bounds are
unchanged at 0.8781 and 0.7559.

The fast path is floating point and does not trust itself. Every decision is
taken with a tolerance scaled to the magnitudes in it, and any point whose
decision falls inside that tolerance is handed to the vendored predicate.
`tests/test_visibility.py` compares the two at every point of a lattice over
three worlds with obstacles, against the fully rational implementation rather
than the guarded one, so a defect in the guard could not hide behind it.
Cost-to-go agrees with the vendored index to 1.776e-15 over sampled points.

Two things had to be got right and only one was obvious.

The clip is degenerate when the segment ends on a vertex of the polygon being
tested, which is the common case, since most nodes of the visibility graph are
obstacle corners: the segment touches the boundary at t = 1 and floating point
cannot say which side it arrived from. Two thirds of points fell back on the
first attempt. That case needs no clip at all. The polygon is convex, so if
the query point lies in the closed outer half plane of either edge meeting the
node, the whole segment lies in that half plane and never reaches the
interior; and if it lies strictly inside both, the points just before the
corner are interior. The two adjacent edges settle it.

The first version of that shortcut fired on the wrong condition and was caught
by the differential test, with 4205 disagreements in `narrow_gap`. It keyed on
the node lying on an edge's *line*, which a node can do while sitting far
outside the polygon, and in `narrow_gap` a corner of one obstacle is exactly
collinear with an edge of the other. The argument needs the node on the
boundary itself.

## The band, bounded properly, 6 August 2026

The cells too close to an obstacle to cover with the straight-line argument
were capped at a belief of one. That cap was the dominant looseness in every
world with obstacles, and refining the lattice did not touch it: an earlier
run of `tools/refinement.py` moved the bound in `wall_choice` by 0.0127 across
an eightfold refinement while the band's share stayed at 0.37. The reason was
structural. A slice is decided by the band whenever its reachable set touches
an obstacle at all, and a thinner band is still touched, so more cells could
never help while each band cell was worth nothing.

The cap was standing in for the wrong quantity. Written as odds against the
true goal,

    b = 1 / (1 + sum over the other goals of
                  (p_G / p_A) exp(beta[(C_G - g_G) - (C_A - g_A)]))

bounding the belief from above needs a lower bound on the difference between
two cost-to-go values, not an upper bound on either. That matters because an
obstacle makes the second impossible and leaves the first available. Every
cost-to-go is 1-Lipschitz in the geodesic metric, so moving a distance D
inside a cell shifts the difference by at most 2D, and

    b(x) <= 1 / (1 + odds(p) exp(-2 beta D))

holds over the whole cell. The obstacle problem is then one scalar per cell:
the largest geodesic distance between two of its points.

**No universal D exists, and none is claimed.** A wall thinner than a cell
puts two neighbouring points a wall's length apart geodesically. What exists
is a bound under a precondition that can be checked: if no obstacle is thinner
than a cell and no two obstacles are closer together than a cell, then a
cell's free part is in one piece and meets at most one obstacle. Under that,
a path between two free points of a cell runs inside the cell, going straight
where it can and following the obstacle boundary where it cannot, which costs
at most 2r of straight travel plus a convex arc inside a disc of radius r, so

    D <= 2 (1 + pi) r

`minimum_width` and `minimum_separation` compute the precondition per
scenario, and it is reported as `detour_certified` rather than assumed. Where
it fails the detour is infinite and everything falls back to what holds
unconditionally, which is the cap of one.

The geometric claim is not left as an argument.
`test_the_detour_bound_holds_against_real_geodesics` samples point pairs
inside real band cells and measures the true geodesic with the vendored
implementation, and `test_the_precondition_is_reported_and_can_fail` builds a
deliberately too-coarse lattice and checks that it refuses to certify.

Same tool, same three worlds, after the change:

    world           grid 0.05 to 0.00625      bound moved   band moved
    wall_choice     0.6540 to 0.6180               0.0360       0.0777
    narrow_gap      0.7855 to 0.7228               0.0627       0.0232
    pillar_aisle    0.8614 to 0.8540               0.0074       0.0000

Two things changed together. The bounds are much lower: `wall_choice` at grid
0.05 falls from 0.7559 to 0.6969, and at the finest lattice to 0.6220 against
an achieved 0.6084, so a gap of 0.1475 becomes 0.0136. And refinement now
works, moving the bound six times as far as it did before, because D scales
with the lattice. In `pillar_aisle` the band no longer decides a single slice.

The earlier conclusion, that refining cannot fix the band, was true of the cap
and is not true of the bound that replaced it. It is recorded here rather than
removed, because the reasoning that led to it is what produced this.

## Three versions of the constant, and a precondition that was not sufficient

The constant went through three forms in one day and the history is kept
because two of them were wrong in different ways.

`2(1 + pi) r` was **not a bound**. It counted one diameter of straight travel
where the construction needs two, and was twenty-four per cent too small.

`(4 + 2 pi) r` was sound but answered a harder question than anything here
asks: the distance between two arbitrary points of a cell. What the belief
bound and the reachability test both need is only the distance from a cell
point to the lattice point at its centre, and the centre being free shortens
the argument. From a point outside a convex body, the ray heading directly
away from that body's nearest point never re-enters it, so the centre reaches
the circle in exactly `r` and any other cell point in at most `2r`; the free
part of the circle is a single arc, so the two arrivals join along it in at
most `2 pi r`. Hence

    D <= r + 2r + 2 pi r = (3 + 2 pi) r

which is what the code now uses. The correction is worth little on its own:
`wall_choice` at grid 0.05 moved from 0.6998 to 0.6969.

**The precondition was the real defect.** It tested
`minimum_width(obstacle) > 2r` once per world. Minimum width is a global
property, and a convex polygon with a sharp vertex can be far wider than a
cell overall while its tip is thinner than one and passes clean through a
cell, splitting its free part in two and putting the halves an obstacle apart
rather than a cell apart. That is precisely the case the precondition exists
to exclude and it did not exclude it.

`cells_certified` now decides it per cell, by counting where each obstacle's
boundary crosses the cell's circle: four crossings means the obstacle passes
through. It also refuses a cell that two obstacles touch, since the argument
follows one boundary. Deciding per cell is better as well as correct, because
a failing cell loses the bound instead of the whole world losing it.

Every obstacle in the vendored suite is a rectangle, so no committed number
ever depended on the difference. The condition was stated as though general
and was not, which is the part that mattered.
`test_a_sharp_vertex_defeats_the_global_width_test_but_not_this_one` holds it
with a long acute triangle a global test would wave through.

Neither error was found by a failing test. The test that should have caught
the first sampled point pairs in one world with one seed and asserted only
that nothing exceeded the claim, which a too-small constant passes, because
random pairs inside a cell are almost never separated by an obstacle. It now
runs over four worlds, deliberately samples cells beside obstacle corners,
counts the pairs the obstacle actually separated, and fails if there are none.
Across `wall_choice`, `narrow_gap`, `pillar_aisle` and `door_pair` it measures
5, 16, 11 and 21 separated pairs.

Those same measurements say the constant is still loose. The worst detour
observed anywhere is about 2.2 cell radii against a claimed 9.28. It is not
tuned to that and must not be, since a bound fitted to samples is not a bound.

## The constant was not what needed fixing, 6 August 2026

Sharpening it turned out to be the wrong target. Almost no band cell wraps at
all.

Take a band cell the obstacle does not pass through, which is already checked.
If it also holds no obstacle vertex, then the obstacle's boundary inside it
lies within a single edge: two edges of a convex polygon meet at a vertex, so
a cell crossed by two of them without their shared vertex would cross the
cell's circle four times and be refused. A single straight boundary cuts the
cell with a half plane, leaving a convex free part, so the segment from the
centre to any free point of the cell is itself free and

    D = |x - p| <= r

exactly as for a cell nowhere near an obstacle. Corners are O(1) per obstacle
while boundary cells are O(1/h) of them, so this covers all but a handful.

    world           band share      bound at grid 0.0125
    wall_choice     0.34 to 0.11    0.6299 to 0.6218
    narrow_gap      0.37 to 0.26    0.7579 to 0.7271
    pillar_aisle    0.00 to 0.00    0.8551 to 0.8551

Across the suite the worst gap fell from 0.0681 to 0.0567, and the widest one
is now in `fan_middle`, which has no obstacles at all. `narrow_gap` keeps a
band share of 0.26 because its two obstacles put four corners either side of a
gap the admissible corridor runs straight through, so its corner cells sit
exactly where the trajectory has to go. Sharpening the constant would pay off
there and almost nowhere else.

Two tests hold the claim. One requires every cell still wrapping to have a
corner within its own radius, and plain band cells to outnumber them. The
other samples points inside plain band cells and checks the true geodesic to
the centre never exceeds the straight line, which is what convexity asserts.

## Where the bound is weak, stated in its own column

Every bound reports `weight_from_band`, the share of the result decided by
cells too close to an obstacle for the straight-line argument to cover. Those
cells are capped at a belief of one, which is true and nearly useless, so a
world with a high band share has a weak bound and the column says so.

It reaches 0.51 in `narrow_gap` at ceiling 1.5 and 0.46 in `wall_choice` at
the same ceiling, and it is zero in every world without obstacles. The two
worlds with the largest gaps are exactly the two with the largest band
shares, which is what the column is for: the looseness is located rather than
merely present. Refining the lattice narrows the band, since its width is
half a cell diagonal, and that has not been run yet at a finer lattice
because a lattice build is currently tens of seconds per world.

## Two worlds return identical numbers, and it is not a defect

`open_pair` and `keep_out_shortcut` agree to four decimals in all four rows,
which is the shape of a bug rather than a result and was checked before being
reported. The two scenarios have the same bounds, the same start at (1, 5),
the same goals at (11, 8) and (11, 2), and both declare no obstacles.
`keep_out_shortcut` is `open_pair` with a keep-out zone added.

Keep-out zones do not block motion, by the sibling project's explicit
decision, so they enter neither the geodesic cost, nor the belief, nor this
bound. The unconstrained optimiser ignores them too. Identical numbers are
therefore forced rather than surprising.

The consequence is a limitation that has to be stated wherever this is
reported. **This bound is blind to safety.** It bounds legibility alone, so
two worlds differing only in a safety constraint receive the same bound.
It also points straight at the next piece: marking keep-out cells unusable in
the lattice would bound the safety-constrained problem, which is a different
and lower quantity, and that is the frontier the sibling project exists to
measure.

## The certified price of safety, 6 August 2026

`tools/safety_price.py` at lattice 0.025, written to
`results/safety_price.json`. Two worlds in the suite carry keep-out zones.

    world                ceiling   free ach   safe ach   safe bound    price
    keep_out_shortcut       1.05     0.7870     0.7509       0.7911     none
    keep_out_shortcut       1.10     0.8079     0.7737       0.8009   0.0070
    keep_out_shortcut       1.25     0.8353     0.7890       0.8225   0.0128
    keep_out_shortcut       1.50     0.8594     0.8170       0.8661     none
    pillar_aisle            1.05     0.8022     0.7274       0.7558   0.0464
    pillar_aisle            1.10     0.8208     0.7407       0.8370     none
    pillar_aisle            1.25     0.8456     0.8446       0.8572     none
    pillar_aisle            1.50     0.8682     0.8663       0.8772     none

Two of those columns are of different kinds and putting them together is the
point. `free ach` is a trajectory that exists, scored by the vendored metric,
which may cross a keep-out zone. `safe bound` is an upper bound no trajectory
within the budget can pass if it never enters one. Where the first exceeds the
second, the difference is a certified lower bound on what the constraint
costs: something is achievable and nothing safe can match it.

Three of the eight pairs certify a positive price, the largest 0.0464 in
`pillar_aisle` at ceiling 1.05. The rest certify nothing and say so rather
than reporting a negative number as though it were a finding.

`keep_out_shortcut` at ceiling 1.25 is the case worked in full in the paper,
because that world was built to ask exactly this question. Its cheapest route
scores 0.6968 and is already safe, so the constraint costs nothing to a robot
that does not try to be understood. A trajectory scoring 0.8353 exists within
the budget and crosses the zone, and nothing within the budget that stays out
of it reaches 0.8225. So being understood there costs at least 0.0128.

Reported the other way round, as the difference between two searches, the same
world would have appeared to cost 0.8353 against 0.7890, a larger number with
nothing behind it.

This is the statement the sibling benchmark cannot make. Comparing two
searches cannot show a constraint costs anything, because a search that did
worse under a constraint may simply have been a worse search. Comparing an
achieved trajectory against a bound over all trajectories can.

The jump in `pillar_aisle` between ceilings 1.05 and 1.10, where the safe
bound moves from 0.7632 to 0.8370, was checked rather than reported. It agrees
with what the sibling's own status file records about that world, that its
interesting structure sits between those two ceilings, so it corroborates
rather than surprises.

## Two detours, because they bound two different things

Building the constrained lattice turned up an error that had been latent in
the unconstrained one. The first version treated keep-out zones as ordinary
blockers throughout, and the constrained bound in `keep_out_shortcut` came out
**above** the unconstrained one, 0.8551 against 0.8519, with the band's share
of the result jumping to 0.58.

A smaller feasible set cannot admit a more legible trajectory, so the number
was impossible as a bound on the constrained optimum and had to be a defect.
It was: a keep-out zone constrains the robot and not the watcher. The belief
is a function of the observer's cost-to-go, which is defined over obstacles
alone, so a keep-out boundary cannot make the belief harder to bound inside a
cell. Treating it as a blocker manufactured band cells for a quantity it has
no bearing on.

The lattice now carries two detours: one against obstacles, which bounds how
much the belief can move inside a cell, and one against everything that blocks
the robot, which bounds how much its cost-to-go can. They are the same array
whenever keep-out zones are not being respected.
`test_the_observer_does_not_see_the_keep_out_zone` holds the belief field
identical between the two lattices while requiring the reachability side to
have moved.

## Anchoring the trajectory does not pay, 6 August 2026

The relaxation lets every sample sit wherever its own lens allows,
independently of every other sample, and the standing assumption here was that
this discarded coupling held most of the remaining looseness. Adding one
anchor puts a piece of it back: the trajectory passes through a point at a
stated fraction of the way along, so every sample at fraction `s` obeys
`d(y, x) <= |s - f| L`. The anchor is unknown, so the bound is the largest
value over every anchor it could have had.

Evaluating one candidate anchor costs as much as the whole plain bound, and
there are as many candidates as lattice points. What makes it affordable is
that the value at every candidate at once, for one slice, is a maximum over a
window around each point, so one sweep per slice serves every candidate.

At the lattice the suite reports:

    world           ceiling    plain   anchored   tighter   anchor cost
    narrow_gap         1.25   0.7271     0.7202    0.0068          136s
    wall_choice        1.25   0.6218     0.6217    0.0001           94s
    door_pair          1.50   0.8777     0.8762    0.0014          293s

Set against the alternative, refining the lattice from 0.025 to 0.0125
tightens `narrow_gap` by 0.026 and costs 5.5 seconds, where one anchor at
0.0125 tightens it by 0.0068 and costs 136. Refinement buys roughly twenty
times more per second, so the multi-anchor version was not built: it would
cost a full dynamic program over anchor placements to beat a baseline a
lattice refinement already beats.

The standing assumption is therefore wrong at one anchor. Whatever is left in
these gaps, it is not mostly the coupling between samples.

Three things were checked before believing that, because a negative result
caused by slack in its own instrument is worth nothing.

- The window was rounded up to a power of two, which is sound but can nearly
  double it, and a window twice as wide weakens exactly the constraint being
  measured. Making it exact roughly doubled the measured tightening.
- A candidate anchor with no reachable sample at some fraction was being
  scored at one, as though its value were unknown. It is not unknown, it is
  infeasible, and scoring it at one let impossible anchors win a maximum taken
  over anchors. `test_an_anchor_can_only_tighten` is the regression.
- The exact window maximum is held to brute force over 40 random cases,
  including at the edges, where an earlier version returned minus infinity for
  every window overhanging one.

## What the bound throws away, and what would tighten it

The relaxation bounds a trajectory that need not be a trajectory: the point
may jump anywhere inside the next lens. Adding the constraint that
consecutive samples lie within `L / N` of each other turns the problem into a
resource-constrained shortest path over position and path spent, which is a
dynamic program rather than a per-slice maximum. That is the obvious next
piece, and it is also where a certified lower bound would come from, since
any path the dynamic program returns is realisable. It is not built.

## Target venue, decided 6 August 2026

IEEE Robotics and Automation Letters. Terms read from the calls on 6 August
2026 rather than assumed, because the handoff carried RA-L as a working guess
and one of the two candidates turned out to be closed.

- Rolling submission, no deadline. A final decision within six months of
  submission, and about four months from submission to early access.
- Six pages, with at most two more at an overlength charge.
- Double-anonymous review, which matters for an author with no affiliation.
- An accepted paper may be presented at a RAS conference within 270 days of
  acceptance.

**WAFR is closed and was the better fit for the algorithmic framing.** The
17th symposium ran 15 to 17 June 2026 in Oulu, and its submission deadline was
1 February 2026, extended from 15 January. Its site still looks live because
camera-ready is due 17 August 2026. WAFR is biennial, so the next edition is
most likely 2028 and no call exists for it. That removes it from the decision
for about two years rather than making it a choice.

**The ICRA 2027 transfer is not being chased.** ICRA 2027 is in Seoul, 24 to
28 May 2027. An accepted RA-L paper can be transferred into it until 31
December 2026, but that requires acceptance by then, which in turn requires
clearing review with no substantive revision from a submission made now. A
first-round accept is not the normal outcome and planning around one would
mean writing to a deadline that probably does not pay out. The presentation
route stays open later through IROS 2027 or ICRA 2028.

Direct submission to ICRA 2027 by 15 September 2026, at eight pages, was the
alternative and was declined. It buys a hard date in exchange for a venue that
suits an instrument paper less well, and a rejection in January would cost
four and a half months with nothing archival.

## Building the paper

From the TeX distribution, which on this machine is the one inside WSL:

    cd paper && make
    cd paper && make check

The distribution is TeX Live 2025 on Debian and it does not ship `IEEEtran`,
the same problem the sibling project has with the ACM class and solved the
same way. `texlive-publishers` would supply it through apt but needs root and
is a machine-wide change, and `tlmgr --usermode` would put it in `~/texmf` but
would leave a fresh clone unable to build. So both files are vendored beside
the paper, taken from CTAN on 6 August 2026:

    IEEEtran.cls   281957 bytes   version V1.8b, 2015/08/26
      sha256 da751920a317ed318b7b5cd7fa585a6cc7d28502d457856382e9be24b10a3bd7
    IEEEtran.bst    57748 bytes
      sha256 314f0ece704568faf827011bac498650691b2b5ee06320720830e782416d5a5f

`make check` fails on the two things that otherwise pass silently and matter
at submission. An undefined reference, which a build reports and then carries
on from. And a Type 3 font, which IEEE refuses and which matplotlib writes
into a PDF unless told not to; the sibling project shipped one without
noticing and caught it only by running `pdffonts`. As of 6 August 2026 the
skeleton builds to one page with no undefined references and five fonts, all
Type 1, embedded and subset.

The document carries no number by hand. `tools/build_paper_tables.py` writes
everything under `paper/generated/` from the committed results: the suite
table, the safety price table, and a file of macros for the quantities that
appear in prose, so that a sentence quoting the worst gap writes
`\suiteWorstGap` and cannot disagree with the record it came from. The
Makefile rebuilds them whenever a results file is newer, so a paper cannot be
built from a table older than the numbers it reports.

Two refusals are built into that tool rather than left to care. It will not
write anything if the records were produced against a different geometry from
the one this repository is pinned to, because a paper built from a table
describing another version of the world is wrong in a way proofreading cannot
catch. And it will not write anything if the suite records any bound
violation.

As of 6 August 2026 the skeleton builds to two pages with no undefined
references, seven fonts all Type 1 and embedded, and four font warnings. The
warnings are all `OT1/ptm/m/scit`, the small caps italic that IEEEtran asks
for and the Nimbus clone of Times does not carry. They are cosmetic and are
recorded here so they are not rediscovered later.

The suite table is folded to one row per world: the ceiling where that world's
interval is widest, with both ends of it, and the world's narrowest gap over
all four ceilings. The full eight by four grid is still written, to
`generated/suite_full.tex`, and is simply not part of a six page paper.

Three checks were wrong when first written and all three would have been worse
than having none.

- Searching the log for `undefined` also matches `Font shape ... undefined`,
  a benign substitution, so the check failed on a clean build. A check that
  cries wolf gets ignored, and then misses the real thing.
- Counting `Font shape` counted 44 where only 4 were warnings, the rest being
  routine bold-extended substitution in Times.
- The overfull box check was added last and immediately found a real one, 12.94
  points, which took four wrong guesses to place. It was not the cmidrules, not
  the running head, and not the font size: IEEEtran already sets table bodies in
  `\footnotesize` and sets the size itself around the caption, so asking for a
  smaller size before the caption did nothing at all and asking again after it
  did nothing either. The cause was the world names being set in typewriter,
  which is wider. They are set in the body font now and the table fits at the
  class's own size, which is a better fix than shrinking the type.

Two rule breaches of mine were in the generator and are fixed there. A missing
value was written as `--`, which LaTeX renders as an en dash, and an absent
safety price as `\textemdash`. Both now write the word `none`. The rule against
dashes applies to generated output as much as to prose.

## The draft, 6 August 2026

A first draft builds to three pages against a limit of six, with no undefined
references and no overfull boxes. It is a draft in the sense that every
section carries real content and real numbers, not in the sense that it is
finished.

What the paper is, decided 6 August 2026: the instrument and the certificate.
The safety price gets half a page as a results subsection. The witness is a
subsection of the bound rather than a section of its own, since it exists to
make the interval two-sided rather than as a contribution in itself.

## The literature pass, 6 August 2026

Both founding papers were read in the body, not the abstract, and
`paper/verification_log.md` records what was checked and what each check
changed. Seven claims across the two, all seven supported, with the wording
quoted in the log.

What it settles, and each of these had been asserted somewhere in this project
before it was checked:

- The legibility functional is equation (9) of the HRI paper, averaging the
  posterior under a weight favouring early motion and dividing by that
  weight's integral. `f(t) = T - t` is that paper's own example.
- Legibility cannot be driven to one with more than one goal, in the paper's
  own words, so a value near one is not a proportion of anything attainable.
- The cost bound is theirs. The HRI paper adds a regulariser immediately after
  that sentence, to stop the robot departing too far from expectation, and the
  RSS paper makes it a hard constraint and calls it a trust region.
- "The legibility model can only be trusted inside this trust region" is a
  direct quotation. Reporting only at stated ceilings is their requirement
  rather than our caution.
- Legibility carries motion towards obstacles. The HRI paper identifies it,
  captions a figure "Legibility is not obstacle avoidance", and does not
  measure it. That is the gap the safety-constrained bound fills.
- Observers do form a belief that the robot is pursuing none of the declared
  goals, once motion becomes strange enough, and the RSS follow-up study
  measures it directly.

That last one matters procedurally. It was carried into this project from the
sibling repository's notes and was written into a draft here before it had
been checked. It holds, but the order was wrong, and the log says so.

## Two builds of the same paper, 6 August 2026

RA-L is double-anonymous, so the submission build carries no author. A signed
copy for circulation is a build option rather than an edit:

    cd paper && make named        writes paper-named.pdf

Nothing differs between them but the author block and the running head. It is
done this way because a file that has to be edited by hand before submitting is
a file that will eventually be submitted unedited, and a de-anonymisation is
the kind of mistake that is caught by a desk reject rather than by a reviewer.

The named build is checked rather than assumed: it contains "Munawar Kazmi" and
zero occurrences of "Anonymous", and the anonymous build still contains the
latter. `paper-named.*` is gitignored, since it is derived from the same source
and is never the artefact of record.

## The README explains itself now, 6 August 2026

Rewritten so a visitor understands the project before deciding whether to read
any of it. Three figures under `docs/img/`, all generated:

- **`intervals.png`**, the one that does the work. Every world's certified
  interval as a range: a circle for a trajectory that exists, a diamond for a
  wall nothing crosses, a tick for the shortest path. The whole result readable
  in one glance, which no table achieves.
- **`mechanism.png`**, the paper's figure rendered for the web.
- **`refinement.png`**, gap against lattice spacing.

Drawn as ranges rather than bars, because a bar would encode the achieved value
as length from zero and what matters is the pair of endpoints and the distance
between them. Marks are separated by shape as well as colour, so the figures
survive being printed or read by someone who cannot separate the hues. White
backgrounds on purpose: GitHub serves both light and dark themes, and a
transparent background puts dark ink on a dark page.

**No number in the README is typed by hand.** `tools/build_readme.py` rewrites
every block between a `<!-- generated:name -->` marker and its close, from
`results/`. It has a `--check` mode that fails if the file has gone stale.

That tool exists because the rule was already broken once. When
`safety_price.json` was regenerated this morning, three tables in the README
and STATUS silently kept the old figures, and I only noticed because I happened
to be editing nearby. Prose is still edited by hand; numbers no longer are.

One em dash of my own got into the new prose and was caught by the check that
exists for exactly that.

## Acting on outside feedback, 6 August 2026

A colleague read the draft. Four of their points were worth taking, two were
half right, two were wrong, and the two wrong ones were wrong for the same
reason: they read a text extraction rather than the PDF, so Table I looked
garbled and a section heading looked orphaned. Both render correctly and were
checked before being dismissed.

**Where the residual width lives is now measured rather than declined.** The
draft said "not established here", which was honest and unsatisfying.
`tools/refinement.py` now reports the gap at each lattice against a fixed
achieved value, and the answer is the lattice: refining from 0.05 to 0.00625
closes between 55 and 79 per cent of the gap across the three worlds tested.
The paper carries that as its own table and says outright that the reported
numbers are conservative by roughly that margin.

**The loose constant is in the paper now.** `tools/detour_slack.py` samples
real point pairs in real cells beside obstacle corners and measures a worst
detour of 2.53 cell radii against a claimed 9.28, a factor of 3.7. Hiding a
factor of four in the one place the argument is weakest was exactly the wrong
thing for a paper that sells itself on saying what it does not prove.

**The conclusion now situates the result.** What a benchmark can assert about
itself changes: a suite can currently record that its own search found nothing
better, and with a bound it can carry the property outright.

**And one prose fix.** "The interval excludes essentially everything" was not
a claim that could be defended. It now says which thresholds are decided and
which are left open.

Six pages, which is RA-L's limit without overlength charges.

## Two ways to break a bibliography, 6 August 2026

Both found in ten minutes, both taking every citation in the paper down at
once, and neither obvious from the failure. A build that reports 47 undefined
references does not look like a punctuation problem.

- A percent sign inside an entry is an ordinary character, not a comment.
  BibTeX has no comment syntax.
- Text between entries is ignored only because it contains no at sign. Writing
  one in a comment, as in a sentence mentioning a misc entry, starts an entry
  and breaks the parse. This is what actually happened, and the first fix did
  not address it.

Recorded because the second is genuinely surprising and the log points at the
line without explaining why.

## Read cold again, 6 August 2026

Nothing factually wrong this time. Two things about shape, which is what a
third reading is for.

**Related work had turned defensive.** Adding each earned qualification one at
a time left seven short paragraphs in a row, four of them telling the reader
what the paper does not claim. Every one was justified and the accumulation was
not: a column and a half of pre-emptive concession reads as a paper apologising
for itself. The two scoping points are now one paragraph, and the two
meta-sentences introducing and closing them are gone.

**Two sentences used a bare citation number as their subject**, rendering as
"[1] observes that..." and "[3] reports that...". They now name the authors.
A small thing, and the sort a reviewer registers as carelessness.

The lesson from three readings: the first found stale and duplicated content,
the second found a number that could not be looked up, and the third found
nothing wrong at all and something wrong with the arrangement. Correctness,
verifiability, then shape, in that order, and none of them visible to the
build.

## The last of the literature, 6 August 2026

Eight bodies read in total. The two the earlier draft admitted to ignoring
both qualified a claim, which is why the admission was not good enough on its
own.

**Liu et al., arXiv 2024, learning-based.** It gives a convergence and
completeness analysis for its multi-agent legibility algorithm. The paper had
said nothing about guarantees existing elsewhere in this literature, which left
"certified" reading as though nothing in legibility is guaranteed. False. A
convergence result guarantees an algorithm reaches what it converges to; the
bound here guarantees what any trajectory could achieve. Two different objects,
and the paper now says which one it means.

**Shi et al., arXiv 2025, generative.** It produces motion across a
controllable range of intent expressiveness rather than one most legible
trajectory, and scores it with a potential field of its own construction. The
second half matters more: there is no single legibility in this literature, and
a bound on one formulation says nothing about another. The paper now states
that it bounds the objective of Dragan et al. and nothing else, a scoping the
draft had left implicit.

**Not read and therefore not cited:** PoLMDP and the wider sequential-decision
legibility line, which is paywalled. It is described in a paper that was read,
and a second-hand account is not a check, so it stays out.

**Four of the eight papers changed a claim rather than supporting one.** The
hardness result reframed the contribution, the safety paper narrowed it, the
learning-based paper forced "certified" to be qualified, and the generative
paper forced the objective to be scoped. Every one of those corrections made
the paper narrower and more defensible, and not one of them could have come
from reading abstracts.

## Read cold, 6 August 2026

Read again as printed pages rather than as source, which is a different act
and found three things the first pass did not.

**The worked example's numbers were not findable in its own table.** The
example is `wall_choice` at ceiling 1.50, and Table I shows each world at the
ceiling where its interval is *widest*, which for `wall_choice` is 1.10. A
reader checking 0.8069 against the table would not have found it. The numbers
were there all along, as that row's narrowest-gap entry, and nothing said so.
One sentence now points at it. This is the one a reviewer would have caught,
and it would have looked like the paper quoting figures from nowhere.

**The introduction and the related work argued the same point twice.** Both ran
hardness, then what an optimiser reports, then why a search cannot settle a
negative claim, then the scenario designer who needs one. Nearly the same
paragraph a column apart. The related work now draws the consequence in two
sentences and leaves the argument to the introduction.

**The limitations contradicted the worked example.** Limitations said model
error grows with the cost ratio, "which is a further reason the tightest
ceilings are the ones worth reading", while the headline example sits at the
loosest ceiling in the suite. Both statements were true and they could not both
stand as written. The example now says outright that its ceiling is the loosest
reported and carries the most model risk, and the limitations states the trade
rather than a preference.

The pattern across both readings: every defect was a correct sentence in the
wrong relation to another correct sentence, and no check in the build can see
that.

## Read end to end, 6 August 2026

The draft had been written in pieces over a day and never read as a whole.
Doing that found six things, none of which any check would have caught, since
all of them were correct sentences in the wrong relation to each other.

- The header comment still said the literature pass had not happened. It had,
  twice over.
- The largest certified safety price was stated twice in one subsection, three
  paragraphs apart, in nearly the same words.
- The word "anchor" carried two meanings. In the witness subsection it is a
  waypoint the constructed trajectory passes through; in the limitations it
  was a constraint point in a tightened bound. Different ideas, same word, one
  page apart. The limitations paragraph now describes the thing rather than
  naming it.
- "Two further findings bear directly on sections below" was followed by three
  paragraphs, because a citation to subsequent work had been inserted between
  them without adjusting the sentence that counted them.
- The abstract still opened with "Legible motion is optimised, not decided",
  which the introduction now immediately qualifies: it is optimised because
  the optimum is intractable. A reader meeting the abstract and then the
  introduction would have seen the paper correct itself in the first column.
- **There was no conclusion.** The paper ended on its limitations and went
  straight to the bibliography, which left it stopping on its weakest note and
  never restating what the reader had been shown.

The last one is the one that mattered. The other five are the kind of drift a
document accumulates when it is edited in place and never read from the top.

The paper's whole point was left implicit in a table: a reader had to work out
for themselves what a row licensed. Section V-A now states it in words for one
world, as a displayed quotation, and separates the three things that make it
worth having. It is negative and quantifies over every trajectory, so no
further searching can overturn it. It is not vacuous, since the two ends sit
0.0065 apart and a threshold anywhere outside that band is decided. And it is
conditional on the observer, the coefficient and the ceiling, which have to
travel with it.

Every figure in that subsection is a macro from the results, including the
quotable threshold. That last one is computed rather than chosen: the bound
says nothing exceeds it, so any strictly larger value may be stated as
unreachable, and the tool rounds up to two places and then checks the result
is strictly above the bound. A threshold equal to the bound would claim more
than is proved.

The worked example and the figure were on different ceilings, 1.25 against
1.50, which would have put the same world's different numbers a page apart.
They are both 1.50 now, which is also the tightest interval in the suite and
the case where the witness beats the search by the largest margin.

## Sections III and IV rewritten, 6 August 2026

Both described the objective and the bound in words without stating either,
which for a paper whose contribution is the bound is the wrong way round. The
objective is now equation (2), the reachability conditions are (3), and the
bound itself is (4), so a reader can check the argument rather than take it.

Three things that were asserted are now shown. The cancellation of duration is
visible in the second equality of (2) rather than claimed in a sentence. The
detour argument, which was one sentence carrying a four step proof, is broken
into the three facts that compose. And the reason the precondition is decided
per cell rather than per world is given as the failure it prevents, that a
polygon with a sharp vertex can be many cells wide overall while its tip is
thinner than one, so a whole-world test would certify cells the argument does
not cover.

Still four pages. The sections got clearer rather than longer, which is what
was wanted, and the two pages that remain are for whatever a reader turns out
to need rather than for filling.

## The figure, 6 August 2026

`tools/build_paper_figures.py`, written to `paper/generated/mechanism.pdf`.
`wall_choice` at ceiling 1.5, drawn from the same lattice, the same reachable
sets and the same witness the bound is computed from, so the figure and the
tables cannot disagree.

It shows the belief field as shading, the reachable set at the half way point
as an outline, the shortest path, and the witness. The set has two parts,
because the wall can be passed on either side, and that turned out to be the
most informative thing in the picture: the shortest path takes the upper one
and reads ambiguously for most of its length, while the witness takes the
lower one.

Three decisions worth recording, since a figure has constraints prose does
not.

- The belief is a magnitude, so it takes one hue running light to dark with a
  scale legend. A multi-hue ramp would put magnitude in a channel that does
  not order.
- Identity never rests on colour. IEEE is read in print and in greyscale as
  often as on a screen, so the three curves separate by line style and weight
  first and survive with every colour removed.
- Fonts are embedded as TrueType. Matplotlib writes Type 3 into a PDF unless
  told otherwise and publishers commonly refuse it, which is why `make check`
  fails on a Type 3 font.

**The figure carries a check.** The witness is an admissible trajectory, so
its own half way point has to lie inside the set drawn as reachable at half
way. The tool computes that point, tests it against the set, and refuses to
draw anything if it fails. A figure that would have shown the witness escaping
its own bound now stops the build instead.

That marker was added because the first version looked wrong. The witness
leaves the outlined region for most of its length, which is correct, since the
region constrains only where a trajectory may be at one moment. Drawn without
the marker it read as a contradiction. Two earlier versions were worse: three
reachable sets at once, which rendered as overlapping circles with no legible
shape, and a legend sitting directly on top of the witness.

## The survey changed the paper's claim, 6 August 2026

Four papers read in the body, four in the log. The one that mattered is Miura
and Zilberstein, UAI 2021, which unifies legibility with explicability and
predictability as observer-aware MDPs and establishes the complexity of the
result: PSPACE-complete for a Bayesian observer, and NP-hard even restricted
to stationary policies or deterministic environments.

The draft had argued that the field optimises and nobody decides, which reads
as though computing the optimum had not been attempted. That is wrong, and a
reviewer in this area would know it on sight. The optimum is intractable, and
that is exactly why a two-sided bound is worth having. The introduction and
the related work were rewritten around the hardness result rather than around
an absence, and the paper is stronger for it: the contribution is no longer
"nobody tried" but "the optimum is out of reach, so bracket it".

It also narrows what may be claimed. Optimality is computable in discretised
stochastic formulations, up to the discretisation, so the claim here is
specifically about the continuous trajectory setting with exact cost-to-go and
a stated path cost budget. The paper now says that.

This is the second time today that a search for prior work changed a claim
rather than decorating it, and it is the argument for doing the reading before
the writing rather than after.

## The survey narrowed the safety claim too, 6 August 2026

Two more bodies read, six in total, and the second of them corrected the other
headline claim.

**Bastarache, Nielsen and Smith, ICRA 2023.** They plan for legibility among
moving agents and report minimum pairwise distance alongside it, plus minimum
time-to-collision, which in their own words they use "as a proxy for legibility
and safety". The draft had implied that safety goes unreported beside
legibility, resting on the founding paper's observation that the interaction is
identified and not measured. True of that paper, false of the literature, and a
reviewer working on social navigation would have spotted it at once.

The claim is now the narrower thing it actually is, and all three parts of it
survive: the safety quantity here is satisfaction of a stated static constraint
rather than proximity to a moving agent, it is bounded over all admissible
trajectories rather than measured on the ones a planner produced, and the two
together give a price that is certified rather than compared.

That narrowing was recorded in the sibling repository's notes and has now been
verified here independently rather than inherited, which is the second time
today that order has mattered.

**Amirian, Abrini and Chetouani, RO-MAN 2024.** Cited for one thing: legibility
built into cost-based local motion planning for real-time use. It is evidence
that the continuous setting still reaches for local optimisers, which is the
right instrument for driving a robot and not one that can decide a negative
statement about a world.

**Two of the six papers changed a claim rather than supporting one.** That is
the whole argument for reading bodies before writing prose rather than after.

**What is still not covered**, and the paper says so in its own text:
learning-based legibility, recent generative methods, and legibility in
sequential decision tasks beyond the observer-aware line. A scoping review of
motion intent communication was fetched and deliberately not cited, since it
covers signalling modalities such as projection and light rather than the
motion objective bounded here.

**One dash survives and it needs a decision.** `references.bib` carries the
page range `301--308`, which is the BibTeX convention and which `IEEEtran.bst`
typesets as an en dash. It is the only one left anywhere in `paper/` or in the
generating tool. The standing rule against dashes is unambiguous, and IEEE's
own style expects a range dash in a bibliography, so the two are in conflict
in exactly one place. It is left as the convention until decided, and it is
recorded here rather than passed over.

## Decisions taken

- 6 August 2026. The exact geometry is imported from `legible-motion-bench`
  as a pinned submodule rather than copied into this repository. The whole
  claim rests on the cost-to-go being exact, and two copies of that code
  would be two things to keep correct. A bound is only worth stating about
  the objective it is actually bounding, so the bound and the benchmark
  share one implementation and cannot drift apart. The pin is recorded in
  `vendored.PINNED_COMMIT` as well as in the git index, and a test fails if
  the submodule is moved to another commit.

## Two facts about the objective, checked before anything was built

Both were read out of the vendored implementation and then asserted against
it in `tests/test_vendored.py`. Neither is obvious from the definition of
legibility, and the whole approach depends on both.

**The observer's belief is a static field over the plane.** The posterior
scores each goal by `C*(S -> G) - C(travelled) - C*(x -> G)`. The travelled
term is identical for every goal, so it cancels when the scores are
normalised. Belief therefore depends only on where the robot is, not on how
it got there. Over 200 random point-and-detour pairs the largest difference
was 4.441e-16.

This is what makes legibility a weighted average of a fixed scalar field
along a path, and it is what any per-point bound needs.

**Legibility does not depend on duration.** The weights are `f(t) = T - t`
with `t_i = T i / N`, so they are `T(1 - i/N)`, and they are divided by their
own sum. `T` cancels exactly. The same path scored at speed 1.0 and speed 3.7
returns bit-identical `0.8070692299607565`.

This matters because the normalisation was expected to be the hardest part:
the objective divides by the trajectory's own duration, so it looked as
though a bound would have to range over the whole interval of durations the
cost budget allows. It does not. What survives is that the path's length
still sets the sample count `N`, and the weighting is over normalised arc
length rather than absolute time.

One consequence for the write-up, and it is a limitation rather than a
convenience. Weighting by normalised arc length means "early" stretches with
the trajectory: a path twice as long spreads the same weight over twice the
distance. The sibling repository already records this tension, and says that
a claim about a fixed hesitation window has to be made with time to
confidence and not with legibility. That still holds here.

## What is deliberately not in this repository

No copy of the cost-to-go, the observer, the metrics or the scenarios. They
are imported. A test asserts that the vendored cost-to-go reproduces the
optimal cost that `open_pair` carries as a machine-checked property, so the
import path itself is checked rather than assumed.
