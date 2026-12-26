# Verification log, conference version

What was checked for each reference added on 23 December 2026, and what was
not. The eight references carried over from the August draft are recorded in
`paper/verification_log.md` and were read in the body there.

The standard here is lower than in that log and is stated plainly: for the ten
entries below the bibliographic record was confirmed against a public source,
and the specific statement the paper attributes to each was checked against
the paper's abstract or the cited passage. **None of the ten has been read
end to end.** Each should be before submission, and the two marked with a
star carry a claim the paper leans on.

| key | record confirmed against | what the paper attributes to it | checked how |
| :--- | :--- | :--- | :--- |
| `dragan2014integrating` | Springer front matter: Auton Robot 37:351-368, DOI 10.1007/s10514-014-9408-x | cited beside the two 2013 papers as their journal version | front matter says it combines them |
| `ramirez2010probabilistic` | DBLP: AAAI 2010, pp. 1121-1126 | the observer is a cost-based goal recogniser in this sense | abstract: probability defined from a cost difference |
| `masters2017cost` * | DBLP and proceedings PDF: AAMAS 2017, pp. 750-758 | goal probabilities in path planning obtainable from start and current location alone | Section 5, Theorem 5: a distribution ranking goals identically from the current location only. Note the theorem is about ranking, and the paper's wording was chosen to claim no more |
| `masters2017deceptive` | IJCAI proceedings: 2017, pp. 4368-4375, DOI 10.24963/ijcai.2017/610 | deceptive path planning as the adversarial mirror of legibility | title and introduction only |
| `keren2014goal` * | publisher record: ICAPS 2014, pp. 154-162 | worst case distinctiveness: the longest an agent can act before its goal is revealed, a property of the environment | abstract and introduction |
| `keren2015goal` | AAAI record: DOI 10.1609/aaai.v29i1.9645, page numbers not confirmed | the same for some suboptimal agents | abstract: "two special cases of sub-optimal agents" |
| `chakraborti2019explicability` | ICAPS vol. 29, pp. 86-96, DOI 10.1609/icaps.v29i1.3463 | legibility is one of several overlapping notions | abstract |
| `wallkotter2022new` | arXiv 2201.05765 | legibility frameworks differ and are compared empirically | abstract: ten frameworks compared |
| `yammanuru2026legible` | arXiv 2602.09227, PDF front matter | legible planning for several observers with limited views; no bound on what is achievable | summary of the PDF; the submission date was not confirmed |
| `lozano1979algorithm` | DBLP: CACM 22(10):560-570, DOI 10.1145/359156.359164 | shortest paths among polygons through the visibility graph | classical; not re-read |

Two entries were added on 24 December 2026, when the gradient method and
CMA-ES became the searches the bound is compared with.

| key | record confirmed against | what the paper attributes to it | checked how |
| :--- | :--- | :--- | :--- |
| `hansen2001completely` | the authors' copy of the article and two indexes: Evolutionary Computation 9(2):159-195, 2001 | CMA-ES is the method of this paper | title and abstract: covariance matrix adaptation is introduced there by that name. Not read end to end |
| `dragan2013generating` | already confirmed in `paper/verification_log.md` | the gradient method: ascent on legibility from the minimum-cost trajectory, the step preconditioned by a metric, the trust region kept by projecting the step | a summary of the proceedings PDF, asked for these three points: the update of its Eq. 7 applies the inverse of a metric M to the gradient, the start is the minimiser of the cost, and the constrained update of its Eq. 21 projects the gradient orthogonal to the cost's. The equations themselves were not re-read by eye |

What `baselines.climb` runs is that method adapted, and the paper says
"follows": the gradient is taken by central differences over waypoints, the
budget is on path length, and obstacles are kept out by holding waypoints,
none of which is in the cited paper.

Two statements in the related work are about the literature as a whole and
no single citation carries them: that none of the cited planners bounds what
any trajectory could achieve, and that the complexity results of
`miura2021unifying` are for discrete sequential models and are not a hardness
proof for the planar problem. The second replaces the August draft's opening,
which called the optimum intractable on the strength of that result. A
reviewer in planning would have objected: the paper never proves hardness for
its own problem, and now says so.

## 26 December 2026

No reference was added or removed. Proceedings titles were abbreviated in the
IEEE manner, and the cities of three conferences and the series name of one
were left out. None of this changes which paper an entry points to.

The related work now cites `miura2021unifying` and `lepers2025observer` in
two sentences. It still says their results are for discrete models and are no
hardness proof for the planar problem, and it claims no hardness result of
the second paper.

The abstract no longer calls the gradient method the one first proposed for
generating legible motion. It says gradient ascent from the shortest path,
after that method, which is what the note on "follows" above allows.

Later the same day the venues were abbreviated in full, as IEEE does:
"Robot. Autom.", "Artif. Intell.", "Auton. Agents Multiagent Syst.",
"Autom. Plan. Sched.", "Commun. ACM", "Evol. Comput." and the like, and
ordinals written as numbers. The UAI entry gained its acronym. No entry
points to another paper than before, and none was added or removed.
