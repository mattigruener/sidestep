"""Rebuild report.json (and the review page) of finished runs from their saved files, after the checks change.

    .venv/bin/python agent/rereport.py runs/practice15/<batch>/<run> [...]
    .venv/bin/python agent/rereport.py runs/practice15/<batch>          # every run in the batch

No model: the agent's answer (result.json) and routes (routes.json) are read back and checked again with the
current agent/checks.py and city.sqlite, exactly as at the end of a run. result.json is left as the agent
submitted it. The previous report is kept as report.before-<date>.json, so nothing is lost.
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def rereport(run_dir):
    from agent import routing
    from agent.checks import report
    from agent.citydb import query as db
    from agent.routing.routes import Route, RouteStore
    from agent.verify_citations import verify_report
    from agent.view_run import review

    run_dir = Path(run_dir)
    inp = json.loads((run_dir / "input.json").read_text())
    res = json.loads((run_dir / "result.json").read_text())
    if not res.get("suggestions"):
        return None
    store, route_trip = RouteStore(), {}
    for r in json.loads((run_dir / "routes.json").read_text()):
        seq = r.pop("trip_seq", None)
        route = Route(**r)
        store.routes[route.id] = route
        if seq is not None:
            route_trip[route.id] = seq
    ctx = SimpleNamespace(profile=inp["profile"], config=inp["config"], db=db, con=db.connect(), routing=routing,
                          store=store, baselines={int(k): v for k, v in inp["baselines"].items()},
                          route_trip=route_trip, result=res, cost=[0.0, False], log=None)
    old = run_dir / "report.json"
    if old.exists():
        keep = run_dir / f"report.before-{date.today():%Y-%m-%d}.json"
        if not keep.exists():
            shutil.copy(old, keep)
    old.write_text(json.dumps(report(ctx, res["suggestions"], failed=res.get("failed_suggestions")), indent=2, ensure_ascii=False, default=str) + "\n")
    verify_report(run_dir)
    review(run_dir)
    return old


def main(argv):
    if not argv:
        sys.exit(__doc__)
    for a in argv:
        p = Path(a)
        runs = [p] if (p / "input.json").exists() else sorted(d for d in p.iterdir() if (d / "input.json").exists())
        for d in runs:
            print(f"{d.name}: {rereport(d) or 'no suggestions'}")


if __name__ == "__main__":
    main(sys.argv[1:])
