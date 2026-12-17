"""Run every person of a set in several setups (the full agent and ablations), a few runs at a time.

    .venv/bin/python agent/run_batches.py --set eval40 --setups full,without-routing --parallel 6 --max-cost 60
    .venv/bin/python agent/run_batches.py --set eval40 --dry-run --people 2      # free: scripted model, 2 people

Each setup is one batch folder, runs/<set>/<date>_<setup>/. A person who already has a finished run in that
folder is skipped, so an interrupted launch can be started again with the same --date. It stops starting new
runs once the money spent (result.json stats) passes --max-cost. Afterwards it re-checks, one at a time, the
memory citations whose Crossref check failed (Crossref refuses many requests at once); only citation text and
DOIs are sent. Then fetch citation counts and build the comparison page:

    .venv/bin/python agent/paper_stats.py fetch runs/<set>
    .venv/bin/python agent/summarize_runs.py runs/<set> --ref <date>_full --html runs/<set>/compare.html
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# setup name: run.py options. The only-one-group setups keep sun_and_time, as in practice15.
SETUPS = {
    "full": [],
    "without-routing": ["--without", "routing"],
    "without-layers": ["--without", "layers"],
    "without-research": ["--without", "research"],
    "only-routing": ["--only", "routing,sun_and_time"],
    "only-layers": ["--only", "layers,sun_and_time"],
    "only-research": ["--only", "research,sun_and_time"],
    "no-tools": ["--without", "routing,layers,research,sun_and_time"],
}


def finished(batch_dir: Path, pid: str) -> bool:
    for d in batch_dir.glob(f"*_{pid}_*"):
        r = d / "result.json"
        if r.exists() and json.loads(r.read_text()).get("status") == "submitted":
            return True
    return False


def spent(run_dirs) -> float:
    total = 0.0
    for d in run_dirs:
        r = d / "result.json"
        if r.exists():
            total += (json.loads(r.read_text()).get("stats") or {}).get("cost_usd") or 0.0
    return total


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", default="eval40", choices=["eval40", "practice15"])
    ap.add_argument("--setups", default=",".join(SETUPS), help="comma-separated, from: " + ", ".join(SETUPS))
    ap.add_argument("--date", default=f"{date.today()}", help="batch folder prefix; reuse it to resume")
    ap.add_argument("--parallel", type=int, default=6)
    ap.add_argument("--max-cost", type=float, default=60.0, help="USD; no new runs start once passed")
    ap.add_argument("--people", type=int, help="only the first N people (for a test)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    profiles = ROOT / "agent" / ("profiles" if a.set == "eval40" else f"profiles_{a.set}")
    pids = sorted((p.stem for p in profiles.glob("*.json")), key=int)[: a.people]
    setups = [s for s in a.setups.split(",") if s]
    unknown = set(setups) - set(SETUPS)
    if unknown:
        sys.exit(f"unknown setups {sorted(unknown)}; choose from {', '.join(SETUPS)}")

    jobs = []
    for s in setups:
        batch = f"{a.date}_{s}" + ("_dry" if a.dry_run else "")
        bdir = ROOT / "runs" / a.set / batch
        for pid in pids:
            if not finished(bdir, pid):
                jobs.append((s, batch, bdir, pid))
    print(f"{len(jobs)} runs to do ({len(setups)} setups x {len(pids)} people, finished ones skipped)")

    lock, done, stop = Lock(), [], [False]
    t0 = time.time()

    def one(job):
        s, batch, bdir, pid = job
        if stop[0]:
            return job, "skipped (cost limit)"
        cmd = [sys.executable, str(ROOT / "agent" / "run.py"), "--set", a.set, "--person", pid, "--batch", batch,
               "--quiet", *SETUPS[s]] + (["--dry-run"] if a.dry_run else [])
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        last = (p.stdout.strip().splitlines() or [p.stderr.strip()[-300:]])[-1]
        with lock:
            done.append(bdir)
            cost = spent({d for b in set(done) for d in b.glob("*")})
            if cost > a.max_cost:
                stop[0] = True
            print(f"[{len(done)}/{len(jobs)} {time.time() - t0:5.0f}s ${cost:.2f}] {s} {pid}: {last[:160]}", flush=True)
        return job, last

    with ThreadPoolExecutor(a.parallel) as ex:
        for f in as_completed([ex.submit(one, j) for j in jobs]):
            f.result()

    # Crossref checks that failed while many runs ran at once: again, one at a time.
    from agent.verify_citations import verify_report
    redo = []
    for s in setups:
        for d in sorted((ROOT / "runs" / a.set / (f"{a.date}_{s}" + ("_dry" if a.dry_run else ""))).glob("*")):
            rep = d / "report.json"
            if rep.exists() and '"verdict": "error"' in rep.read_text():
                redo.append(d)
    for d in redo:
        verify_report(d)
        time.sleep(1)
    total = spent({d for s in setups for d in (ROOT / "runs" / a.set / (f"{a.date}_{s}" + ("_dry" if a.dry_run else ""))).glob("*")})
    print(f"done: {len(jobs)} runs, citations re-checked in {len(redo)} runs, spent ${total:.2f}"
          + (" (stopped at the cost limit)" if stop[0] else ""))


if __name__ == "__main__":
    main()
