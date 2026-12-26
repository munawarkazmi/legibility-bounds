"""Run the paper's experiments on more worlds, on every core, and resumably.

The records behind the paper were made a few worlds at a time on two cores.
This makes the same runs for more seeds of the four families of random worlds,
several at once, and can be stopped and started again:

    python tools/run_more_worlds.py

Each family is cut into batches of a fixed size and every batch is one run of
`tools/iros_experiments.py` writing one record under `results/iros/`. The
batches are part of what is run and not only how it is scheduled: the seeds
CMA-ES is given follow a world's place in its batch, so the same batches are
the ones to run to reproduce a record. They are written to
`results/iros/environment_more_worlds.json` with the versions of Python,
NumPy and cma that made the records.

A run that has finished leaves a marker under `runs/more_worlds/`, beside its
log, and is not made again. A run that was interrupted starts over, which
costs at most one batch. When everything is done the new records are gathered
into `more_worlds_results.zip` at the top of the repository.

Every run is given one thread. Several runs at once on a NumPy that also
threads would fight over the same cores, and a result must not depend on how
many threads a library happened to use.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import platform
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "iros"
RUNS = ROOT / "runs" / "more_worlds"
TOOL = ROOT / "tools" / "iros_experiments.py"
ARCHIVE = ROOT / "more_worlds_results.zip"

# Seconds of one core for one world, measured on the first 170 worlds. Used
# only to say how long is left.
COST = {
    "random": 60, "baseline": 42, "strong": 41, "observers": 40, "sameroutes": 15,
    "prior": 6, "audit": 5, "ablate": 3, "shift": 4,
    "nonconvex": 70, "zones": 30, "cluttered": 160, "shift_cluttered": 70,
    "fallback": 4, "graphcheck": 10,
}


@dataclasses.dataclass
class Job:
    name: str
    command: list
    output: str
    after: tuple = ()
    cost: float = 1.0
    process: object = None
    log: object = None
    started: float = 0.0


def spans(first, last, size):
    return [(a, min(a + size, last)) for a in range(first, last, size)]


def window(text):
    first, last = (int(v) for v in text.split(":"))
    if last < first:
        raise SystemExit(f"a range of seeds runs forwards, found {text}")
    return first, last


def plan(args):
    jobs = []

    def add(kind, options, output, worlds, after=(), cost=None):
        name = output[:-len(".json")]
        jobs.append(Job(
            name=name, command=[kind, *options], output=output, after=tuple(after),
            cost=COST[cost or kind] * worlds,
        ))
        return name

    first, last = window(args.convex)
    for a, b in spans(first, last, args.batch):
        tag, seeds, n = f"{a:03d}_{b:03d}", ["--seeds", f"{a}:{b}"], b - a
        base = add("random", seeds, f"random_{tag}.json", n)
        strong = add(
            "strong", ["--family", "random", *seeds, "--bounds-from", f"random_{tag}.json"],
            f"strong_random_{tag}.json", n, after=[base],
        )
        add(
            "sameroutes", ["--family", "random", *seeds, "--bounds-from", f"random_{tag}.json"],
            f"sameroutes_random_{tag}.json", n, after=[base, strong],
        )
        add("baseline", seeds, f"baseline_{tag}.json", n)
        add("observers", seeds, f"observers_{tag}.json", n)
        add("prior", seeds, f"prior_{tag}.json", n)
        add("audit", seeds, f"audit_{tag}.json", n)
        add("ablate", seeds, f"ablate_{tag}.json", n)
        add("shift", ["--family", "random", *seeds], f"shift_random_{tag}.json", n)

    first, last = window(args.nonconvex)
    for a, b in spans(first, last, args.batch):
        tag, seeds, n = f"{a:03d}_{b:03d}", ["--seeds", f"{a}:{b}"], b - a
        base = add("nonconvex", seeds, f"nonconvex_{tag}.json", n)
        add(
            "strong", ["--family", "nonconvex", *seeds, "--bounds-from", f"nonconvex_{tag}.json"],
            f"strong_nonconvex_{tag}.json", n, after=[base],
        )
        add("baseline", ["--overlap", *seeds], f"nonconvexbaseline_{tag}.json", n)
        add("audit", ["--overlap", *seeds], f"nonconvexaudit_{tag}.json", n)
        add("shift", ["--family", "nonconvex", *seeds], f"shift_nonconvex_{tag}.json", n)
    if last > first and not args.skip_whole:
        # One record for every non-convex world, the first ones included.
        add("graphcheck", ["--seeds", f"0:{last}"], "graphcheck.json", last + 1)

    first, last = window(args.zones)
    for a, b in spans(first, last, args.batch):
        tag, seeds, n = f"{a:03d}_{b:03d}", ["--seeds", f"{a}:{b}"], b - a
        add("zones", seeds, f"zones_{tag}.json", n)
        add("audit", ["--zones", *seeds], f"zoneaudit_{tag}.json", n)
        add("shift", ["--family", "zones", *seeds], f"shift_zones_{tag}.json", n, cost="shift")
    if last > first and not args.skip_whole:
        # One record for every world with a keep-out zone, the first ones included.
        add("fallback", ["--seeds", f"0:{last}"], "fallback.json", last + 60)

    first, last = window(args.cluttered)
    for a, b in spans(first, last, args.cluttered_batch):
        tag, seeds, n = f"{a:03d}_{b:03d}", ["--seeds", f"{a}:{b}"], b - a
        add("cluttered", seeds, f"cluttered_{tag}.json", n)
        add(
            "shift", ["--family", "cluttered", *seeds], f"shift_cluttered_{tag}.json", n,
            cost="shift_cluttered",
        )

    names = [job.name for job in jobs]
    if len(set(names)) != len(names):
        raise SystemExit("two runs would write the same record")
    # The long runs first, so that the short ones fill in around them.
    jobs.sort(key=lambda job: -job.cost)
    return jobs


def environment(args):
    versions = {"python": platform.python_version(), "platform": platform.platform(),
                "machine": platform.machine(), "processor": platform.processor(),
                "logical_processors": os.cpu_count()}
    for module in ("numpy", "cma"):
        try:
            versions[module] = __import__(module).__version__
        except Exception as error:
            raise SystemExit(
                f"{module} is not installed in this Python ({error}). "
                f"Install it with: {Path(sys.executable).name} -m pip install numpy cma pytest"
            )
    try:
        versions["commit"] = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
            check=True,
        ).stdout.strip()
    except Exception:
        versions["commit"] = None
    return {
        **versions,
        "convex_seeds": args.convex, "nonconvex_seeds": args.nonconvex,
        "zones_seeds": args.zones, "cluttered_seeds": args.cluttered,
        "batch": args.batch, "cluttered_batch": args.cluttered_batch,
        "threads_per_run": 1,
    }


def child_environment():
    env = dict(os.environ)
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                 "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        env[name] = "1"
    # Windows would otherwise read and print in the local code page.
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def preflight(args):
    if sys.version_info < (3, 10):
        raise SystemExit(f"Python 3.10 or later is needed, this is {platform.python_version()}")
    if not (ROOT / "vendor" / "legible-motion-bench" / "legible_motion_bench").is_dir():
        raise SystemExit(
            "the vendored geometry is missing. In the repository, run:\n"
            "    git submodule update --init"
        )
    found = environment(args)
    print(f"Python {found['python']}, NumPy {found['numpy']}, cma {found['cma']}, "
          f"{found['logical_processors']} logical processors", flush=True)
    if args.skip_tests:
        return found
    try:
        import pytest  # noqa: F401
    except ImportError:
        print("pytest is not installed, so the check that this machine draws the same "
              "worlds is skipped.", flush=True)
        return found
    print("Checking that this machine draws the same worlds and has the same geometry "
          "(about a minute)...", flush=True)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "tests/test_worlds.py",
         "tests/test_vendored.py"],
        cwd=ROOT, env=child_environment(), capture_output=True, text=True,
    )
    if done.returncode != 0:
        print(done.stdout[-3000:])
        print(done.stderr[-2000:])
        raise SystemExit(
            "the check failed, so nothing was run. Send the lines above and do not "
            "pass --skip-tests to get round it."
        )
    print("  " + done.stdout.strip().splitlines()[-1], flush=True)
    return found


def marker(job):
    return RUNS / f"{job.name}.done"


def finished(job):
    return marker(job).is_file() and (RESULTS / job.output).is_file()


def clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def tail(path, lines=15):
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def run(args, jobs):
    RUNS.mkdir(parents=True, exist_ok=True)
    env = child_environment()
    done = {job.name for job in jobs if finished(job)}
    failed = {}
    waiting = [job for job in jobs if job.name not in done]
    running = []
    total = sum(job.cost for job in jobs)
    spent_before = sum(job.cost for job in jobs if job.name in done)
    began = time.time()
    last_report = 0.0
    if done:
        print(f"{len(done)} of {len(jobs)} runs were finished already.", flush=True)

    def report(force=False):
        nonlocal last_report
        now = time.time()
        if not force and now - last_report < args.report:
            return
        last_report = now
        spent = sum(job.cost for job in jobs if job.name in done)
        fresh = spent - spent_before
        left = total - spent
        if fresh > 0:
            ahead = "about " + clock(left * (now - began) / fresh) + " left"
        else:
            ahead = "about " + clock(left / max(1, args.workers)) + " left at a guess"
        print(
            f"[{clock(now - began)}] {len(done)}/{len(jobs)} runs done, {len(running)} running, "
            f"{len(failed)} failed, {ahead}", flush=True,
        )

    try:
        while waiting or running:
            for job in list(running):
                code = job.process.poll()
                if code is None:
                    continue
                running.remove(job)
                job.log.close()
                took = time.time() - job.started
                if code == 0 and (RESULTS / job.output).is_file():
                    marker(job).write_text(
                        json.dumps({"seconds": round(took, 1), "command": job.command}) + "\n",
                        encoding="utf-8",
                    )
                    done.add(job.name)
                else:
                    failed[job.name] = code
                    print(f"\nFAILED: {job.name} ended with code {code}. Its log ends:\n"
                          f"{tail(RUNS / (job.name + '.log'))}\n", flush=True)
            for job in list(waiting):
                if len(running) >= args.workers:
                    break
                if any(name in failed for name in job.after):
                    waiting.remove(job)
                    failed[job.name] = "not run: a run it needs failed"
                    continue
                if not all(name in done for name in job.after):
                    continue
                waiting.remove(job)
                marker(job).unlink(missing_ok=True)
                job.log = open(RUNS / f"{job.name}.log", "w", encoding="utf-8")
                job.started = time.time()
                job.process = subprocess.Popen(
                    [sys.executable, str(TOOL), *job.command],
                    cwd=ROOT, env=env, stdout=job.log, stderr=subprocess.STDOUT,
                )
                running.append(job)
            if waiting and not running:
                # Nothing can start: every run left needs one that failed.
                for job in waiting:
                    failed[job.name] = "not run: a run it needs did not finish"
                waiting = []
            report()
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nStopping. The runs under way are ended and will start over next time.",
              flush=True)
        for job in running:
            job.process.terminate()
        for job in running:
            try:
                job.process.wait(timeout=20)
            except Exception:
                job.process.kill()
            job.log.close()
        print("Run the same command again to carry on from here.", flush=True)
        return 130
    report(force=True)
    return failed


def gather(jobs, found):
    """Every finished record, its log and marker, in one file to send."""
    with zipfile.ZipFile(ARCHIVE, "w", zipfile.ZIP_DEFLATED) as archive:
        for job in jobs:
            if not finished(job):
                continue
            archive.write(RESULTS / job.output, f"results/iros/{job.output}")
            for extra in (marker(job), RUNS / f"{job.name}.log"):
                if extra.is_file():
                    archive.write(extra, f"runs/more_worlds/{extra.name}")
        archive.writestr("results/iros/environment_more_worlds.json",
                         json.dumps(found, indent=1) + "\n")
    return ARCHIVE


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--convex", default="120:300", help="seeds of convex worlds, first:last")
    parser.add_argument("--nonconvex", default="20:60")
    parser.add_argument("--zones", default="20:60")
    parser.add_argument("--cluttered", default="10:60")
    parser.add_argument("--batch", type=int, default=10, help="worlds in one run")
    parser.add_argument("--cluttered-batch", type=int, default=5)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                        help="runs at once, by default half the logical processors")
    parser.add_argument("--report", type=float, default=60.0, help="seconds between reports")
    parser.add_argument("--list", action="store_true", help="show the runs and stop")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--skip-whole", action="store_true",
                        help="leave out the two records made for every world of a family")
    args = parser.parse_args(argv)

    jobs = plan(args)
    if args.list:
        for job in jobs:
            state = "done" if finished(job) else "to do"
            print(f"{state:<6} {job.name:<34} {' '.join(job.command)}")
        print(f"{len(jobs)} runs, about {clock(sum(j.cost for j in jobs))} of one core")
        return 0

    found = preflight(args)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "environment_more_worlds.json").write_text(
        json.dumps(found, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{len(jobs)} runs, {args.workers} at a time, about "
          f"{clock(sum(j.cost for j in jobs) / args.workers)} in all on this machine "
          f"if it is as fast as the one the first worlds were run on.\n"
          f"Stop with Ctrl+C at any time and run the same command to carry on.", flush=True)
    failed = run(args, jobs)
    if failed == 130:
        return 130
    archive = gather(jobs, found)
    finished_count = sum(1 for job in jobs if finished(job))
    print(f"\n{finished_count} of {len(jobs)} runs finished.")
    if failed:
        print(f"{len(failed)} did not:")
        for name, why in sorted(failed.items()):
            print(f"  {name}: {why}")
        print("Their logs are under runs/more_worlds/. Running the same command again "
              "tries them again.")
    print(f"\nSend this file: {archive}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
