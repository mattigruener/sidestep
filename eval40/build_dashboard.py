"""The card dashboard: one card per person for the 248, with an "Evaluation 40" switch.

Reads data/out/eval40/people.json (build_people.py) and eval40/sample40.csv (pick40.py),
and eval40/scenarios40.json (each of the 40's matched goal, optional),
fills eval40/dashboard_template.html, and writes data/out/eval40/dashboard.html.
A copy is also published as a private claude.ai artifact ("Sidestep People").

Usage: python3 -I eval40/build_dashboard.py
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python3 -I leaves the script folder off the path
from paths import HERE, OUT  # noqa: E402

people = json.load(open(OUT / "people.json"))
e40 = {r["pid"] for r in csv.DictReader(open(HERE / "sample40.csv"))}
goals_path = HERE / "scenarios40.json"
goals = json.load(open(goals_path))["people"] if goals_path.exists() else {}
for p in people:
    p["e40"] = str(p["id"]) in e40
    g = goals.get(str(p["id"]))
    if g:
        p["goal"] = {k: g[k] for k in ("area", "outcome", "source", "subgoal", "scenario", "fit", "edits")}
html = (HERE / "dashboard_template.html").read_text()
assert html.count("/*DATA*/") == 1
(OUT / "dashboard.html").write_text(html.replace("/*DATA*/", json.dumps(people, separators=(",", ":"))))
print(f"{len(people)} people ({sum(p['e40'] for p in people)} in the evaluation 40) -> data/out/eval40/dashboard.html")
