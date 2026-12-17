"""Review page for detour-agent runs: one HTML file per run folder, plus an index of all runs.

    .venv/bin/python agent/view_run.py runs/<run folder>     # writes runs/<run folder>/review.html
    .venv/bin/python agent/view_run.py                       # every run's review.html, and runs/index.html
    .venv/bin/python agent/view_run.py --all [runs dir]      # the same, for another runs folder

A runs folder that holds batches (subfolders of run folders, e.g. runs/practice15/2026-12-11_budgets/)
gets an index per batch and one of its own that links to them.

The page is agent/view_run.html with the run's data put in as one JSON blob. Read-only: it reads the
run's files, and city.sqlite for the titles of the evidence it cites and the score labels.
"""

from __future__ import annotations

import html
import json
import math
import sys
from pathlib import Path

AGENT = Path(__file__).resolve().parent
ROOT = AGENT.parent
sys.path.insert(0, str(ROOT))

CHECKS = ["budget", "fixed_times", "places"]           # the answer checks older runs could enforce (agent/checks.py)


def load(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def route_trips(inp, routes, calls):
    """{route id: trip seq}: run.py stores each route's trip in routes.json (None: made for no trip)."""
    return {r["id"]: r["trip_seq"] for r in routes if r.get("trip_seq") is not None}


def lookups(ids):
    """Evidence rows for the cited ids, and the score labels, from city.sqlite (empty if it isn't there)."""
    try:
        from agent.citydb import query
        con = query.connect()
        rows = con.execute("SELECT l.id, l.strength, l.effect, l.dose, l.feature, p.title, p.year FROM evidence_links l "
                           "LEFT JOIN papers p ON p.key = l.paper WHERE l.id IN (SELECT value FROM json_each(?))",
                           [json.dumps(sorted(ids))]).fetchall()
        return {r["id"]: dict(r) for r in rows}, {s["id"]: s for s in query.list_scores(con)}
    except Exception as e:
        print(f"city.sqlite lookups skipped: {e}", file=sys.stderr)
        return {}, {}


def sun(inp, report):
    """Sunrise and sunset for the run's day: from the report, else computed (failed runs have no report)."""
    if report and report.get("sun"):
        return report["sun"]
    try:
        from agent.routing import sun_times
        p = inp["profile"]
        return sun_times(p["date"], p["home"]["lat"], p["home"]["lon"])
    except Exception:
        return None


# ---------- one sentence per tool call: what the agent did and what came back ----------

def _where(p, inp):
    if p in ("home", "work"):
        return p
    try:
        lat, lon = [float(v) for v in (str(p).strip("[] ").split(",") if isinstance(p, str) else p)][:2]
        return f"[{lat:.4f}, {lon:.4f}]"
    except Exception:
        return "a point"


def _n(k, word, plural=None):
    return f"{k} {word if k == 1 else (plural or word + 's')}"


def _names(items, k=3):
    """'6 bench, 2 shelter; named: Mass Ave @ Pearl St, McElroy Park'."""
    from collections import Counter
    kinds = Counter((i.get("subcategory") or i.get("category") or "place").replace("_", " ") for i in items)
    named = list(dict.fromkeys(i["name"] for i in items if i.get("name")))[:k]
    return ", ".join(f"{n} {kind}" for kind, n in kinds.most_common(3)) + (f"; named: {', '.join(named)}" if named else "")


def describe_call(c, inp=None):
    """A plain sentence for one entry of tool_calls.jsonl, made from its arguments and result only."""
    tool, a = c.get("tool"), c.get("args") or {}
    try:
        r = json.loads(c.get("result") or "null")
    except Exception:
        r = c.get("result")
    if c.get("error") or (isinstance(r, dict) and r.get("error") and tool != "final_answer"):
        msg = (r.get("error") if isinstance(r, dict) else None) or str(c.get("error")).strip().splitlines()[-1]
        return f"Called {tool}, which failed: {str(msg)[:160]}"
    trip = f" for trip {a['trip_seq']}" if a.get("trip_seq") is not None else ""
    if tool == "get_profile":
        o = r.get("outcome", {})
        return (f"Read the profile of {r.get('name')}: outcome “{o.get('outcome')}”, "
                f"{_n(len(r.get('trips', [])), 'trip')}, detour budget {r.get('detour_budget_min')} min.")
    if tool == "sun_and_time":
        dark = [t["seq"] for t in r.get("trips", []) if "dark" in (t.get("at_depart"), t.get("at_arrive"))]
        return (f"Checked daylight on {r.get('date')}: sunrise {r.get('sunrise')}, sunset {r.get('sunset')}; "
                + (f"trips {', '.join(map(str, dark))} are partly in the dark." if dark else "every trip is in daylight."))
    if tool == "list_scores":
        return f"Listed the {len(r)} road scores ({', '.join(x['id'] for x in r)})."
    if tool == "evidence_for_outcome":
        ev = r.get("evidence", [])
        strong = sum(e.get("strength") in ("strong", "moderate") for e in ev)
        return (f"Looked up the research for outcome {r.get('outcome', {}).get('id')}: {_n(len(ev), 'finding')}"
                + (f", {strong} of moderate or strong evidence" if ev else "")
                + (f"; first: “{ev[0].get('feature')}” ({ev[0].get('id')})." if ev else "."))
    if tool == "search_evidence":
        if not r:
            return f"Searched the research for “{a.get('text')}” and found nothing."
        return (f"Searched the research for “{a.get('text')}”: {_n(len(r), 'finding')} "
                f"({', '.join(e['id'] for e in r[:5])}); top: “{r[0].get('feature')}”, {r[0].get('strength')} evidence.")
    if tool in ("walk_route", "bike_route"):
        how = []
        if a.get("via"):
            how.append(f"through {_n(len(a['via']), 'chosen point')}")
        if a.get("prefer"):
            how.append("favouring " + ", ".join(("low " if isinstance(w, (int, float)) and w < 0 else "") + k
                                                for k, w in a["prefer"].items()))
        if a.get("avoid"):
            how.append("avoiding low " + ", ".join(a["avoid"]))
        if a.get("avoid_above"):
            how.append("avoiding high " + ", ".join(a["avoid_above"]))
        extra = f", {r['extra_min']:+g} min against the routine" if r.get("extra_min") is not None else ""
        return (f"Made a {'cycling' if tool == 'bike_route' else 'walking'} route{trip}{' ' + ' and '.join(how) if how else ' (shortest path)'}: "
                f"{r.get('id')}, {r.get('minutes')} min, {r.get('metres')} m{extra}.")
    if tool == "transit_route":
        opts = r if isinstance(r, list) else []
        stops = " ".join(x for x in (f"boarding at {a['board_stop']}" if a.get("board_stop") else "",
                                     f"getting off at {a['alight_stop']}" if a.get("alight_stop") else "") if x)
        if not opts:
            return f"Looked for transit{trip}{' ' + stops if stops else ''} and found no option."
        def ride(o):
            lines_ = [l.get("route") for l in o.get("legs", []) if l.get("mode") != "walk" and l.get("route")]
            extra = f", {o['extra_min']:+g}" if o.get("extra_min") is not None else ""
            return f"{o['id']} ({' then '.join(lines_) or 'walk'}, {o['minutes']} min{extra})"
        return f"Looked for transit{trip}{' ' + stops if stops else ''}: {_n(len(opts), 'option')}, " + "; ".join(map(ride, opts)) + "."
    if tool == "find_places":
        what = " ".join(x for x in (a.get("category"), f"“{a['text']}”" if a.get("text") else None) if x) or "places"
        if isinstance(r, dict) and "categories" in r:
            return f"Listed the {len(r['categories'])} place categories."
        where = f" within {a.get('radius_m') or 500} m of {_where(a['near'], inp)}" if a.get("near") else ""
        if not r:
            return f"Searched for {what}{where} and found none."
        near = r[0]
        return (f"Searched for {what}{where}: {_n(len(r), 'place')}; nearest {near.get('name') or near.get('subcategory')}"
                + (f" ({near['dist_m']:g} m)" if near.get("dist_m") is not None else "") + ".")
    if tool == "places_along_route":
        what = a.get("category") or "places"
        if not r:
            return f"Looked for {what} along {a.get('route_id')} and found none."
        return f"Looked for {what} along {a.get('route_id')}: {_n(len(r), 'place')} ({_names(r)})."
    if tool == "score_route":
        parts = [f"{k} {v['mean']:.2f}" for k, v in r.items() if isinstance(v, dict) and v.get("mean") is not None]
        return f"Scored {a.get('route_id')}: " + (", ".join(parts) or "no walking to score") + "."
    if tool == "compare_routes":
        sc = sorted(r.get("scores", {}).items(), key=lambda kv: -abs(kv[1].get("diff") or 0))
        diffs = [f"{k} {v['diff']:+.2f}" for k, v in sc if v.get("diff") is not None and abs(v["diff"]) >= 0.005]
        return (f"Compared {a.get('route_b')} with {a.get('route_a')}: {r.get('extra_min'):+g} min; "
                + (", ".join(diffs[:5]) if diffs else "no score differences") + ".")
    if tool == "segment_scores_near":
        m = r.get("mean", {})
        parts = [f"{k} {v:.2f}" if isinstance(v, (int, float)) else f"{k} {min(v):.2f}-{max(v):.2f} over the day"
                 for k, v in list(m.items())[:6] if v is not None]
        return (f"Looked at the streets within {a.get('radius_m') or 150} m of {_where(a.get('pt'), inp)}: "
                f"{_n(r.get('segments', 0), 'segment')}; " + ", ".join(parts) + ".")
    if tool == "final_answer":
        sug = a.get("suggestions") or []
        trips = ", ".join(str(x.get("trip_seq")) for x in sug if isinstance(x, dict))
        if not isinstance(r, dict):                     # since 12 Dec 2026: "Submitted.", nothing checked
            return f"Submitted {_n(len(sug) if isinstance(sug, list) else 0, 'suggestion')} (trips {trips}); measured after the run."
        if "format_error" in str(r.get("error") or ""):
            return f"Submitted an answer that did not match final_answer's schema (format error): {str(r['error'])[:160]}"
        if r.get("accepted"):
            return f"Submitted {_n(len(sug), 'suggestion')} (trips {trips}); accepted."
        errs = r.get("errors") or [r.get("error")]
        return f"Submitted {_n(len(sug), 'suggestion')} (trips {trips}); refused: " + "; ".join(map(str, errs[:2])) + ("; ..." if len(errs) > 2 else "")
    return f"Called {tool}."


def add_sentences(trace, calls, inp=None):
    """step["said"]: one sentence per tool call of the step. Calls made together finish in any order, so a
    step's call is matched to the logged call with the same tool and arguments (as values: 1.0 == 1)."""
    left = list(calls)
    for step in trace:
        said = []
        for tc in step.get("tool_calls") or []:
            fn = tc.get("function") or {} if isinstance(tc, dict) else {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            k = next((i for i, c in enumerate(left) if c.get("tool") == fn.get("name") and (c.get("args") or {}) == args),
                     next((i for i, c in enumerate(left) if c.get("tool") == fn.get("name")), None))
            if k is None:
                continue
            c = left.pop(k)
            try:
                said.append(describe_call(c, inp))
            except Exception:                           # a sentence never breaks the page
                said.append(f"Called {c.get('tool')}.")
        step["said"] = said


OFF_M = 4      # a stretch of a drawn walking leg this far from every walking segment is off the network


def mark_off_network(routes):
    """For each walking or cycling leg, leg["off"] = indices i of the stretches coords[i] -> coords[i+1] that leave the
    walking network: from an address or a via point to the sidewalk, and straight hops across a street.
    The map draws those thin and dotted. Skipped (all solid) if the segments can't be read."""
    try:
        import numpy as np
        import shapely
        from scores.common import load_segments, seg_lines, to_m
        tree = shapely.STRtree(seg_lines(load_segments()))
    except Exception as e:
        print(f"off-network marking skipped: {e}", file=sys.stderr)
        return
    for r in routes:
        for leg in r.get("legs", []):
            c = np.array(leg.get("coords") or [])
            if leg.get("mode") not in ("walk", "bike") or len(c) < 2:
                continue
            x, y = to_m(c[:, 1], c[:, 0])
            xy = np.column_stack([x, y])
            probe = np.concatenate([xy[:-1], (xy[:-1] + xy[1:]) / 2, xy[1:]])      # each stretch: start, middle, end
            d = tree.query_nearest(shapely.points(probe), return_distance=True, all_matches=False)[1]
            n = len(xy) - 1
            leg["off"] = np.flatnonzero(np.maximum.reduce([d[:n], d[n:2 * n], d[2 * n:]]) > OFF_M).tolist()


def all_tools():
    try:
        from agent.tools import BIKE_ONLY, REGISTRY
        return [t for t in REGISTRY if t not in BIKE_ONLY]
    except Exception:
        return None


def review(run_dir):
    run_dir = Path(run_dir)
    inp, result = load(run_dir / "input.json", {}), load(run_dir / "result.json", {})
    routes, calls = load(run_dir / "routes.json", []), lines(run_dir / "tool_calls.jsonl")
    for r in routes:
        for leg in r.get("legs", []):
            leg.pop("seg_ids", None), leg.pop("seg_m", None)
    mark_off_network(routes)
    trace = lines(run_dir / "trace.jsonl")
    for s in trace:
        s.pop("input_new", None)                       # the system prompt and earlier messages again
    add_sentences(trace, calls, inp)
    cited = {e for s in result.get("suggestions", []) for e in s.get("evidence") or [] if isinstance(e, str)}   # ids; citations from memory are objects
    evidence, scores_meta = lookups(cited)
    report = load(run_dir / "report.json")
    data = {"run": run_dir.name, "input": inp, "result": result, "report": report, "sun": sun(inp, report),
            "routes": routes, "route_trip": route_trips(inp, routes, calls) if inp else {}, "trace": trace,
            "evidence": evidence, "scores_meta": scores_meta, "all_tools": all_tools(), "all_checks": CHECKS}
    blob = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    page = (AGENT / "view_run.html").read_text().replace("/*DATA*/null", blob)
    (run_dir / "review.html").write_text(page)
    return run_dir / "review.html"


def is_run(p):
    return (p / "input.json").exists()


def batches_index(runs_dir):
    """Index each batch folder, and write runs_dir/index.html linking to them."""
    rows = []
    for d in sorted((p for p in Path(runs_dir).iterdir() if p.is_dir() and any(map(is_run, p.iterdir()))), reverse=True):
        index(d)
        runs = [p for p in d.iterdir() if is_run(p)]
        done = sum(load(p / "result.json", {}).get("status") == "submitted" for p in runs)
        cost = sum(load(p / "result.json", {}).get("stats", {}).get("cost_usd") or 0 for p in runs)
        rows.append(f"<tr><td><a href='{html.escape(d.name)}/index.html'>{html.escape(d.name)}</a></td>"
                    f"<td>{len(runs)}</td><td>{done}</td><td>${cost:.2f}</td></tr>")
    (Path(runs_dir) / "index.html").write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Agent run batches</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;background:#f6f7f9;color:#17202b;margin:24px}}
table{{border-collapse:collapse;background:#fff}}td,th{{padding:6px 10px;border-bottom:1px solid #e2e6eb;text-align:left}}
th{{font-size:12px;color:#5b6675}}a{{color:#1f5f8b}}</style>
</head><body><h1>Agent run batches: {html.escape(Path(runs_dir).name)}</h1>
<table><tr><th>Batch</th><th>Runs</th><th>Submitted</th><th>Cost</th></tr>{''.join(rows)}</table></body></html>
""")
    return Path(runs_dir) / "index.html"


def index(runs_dir):
    if not any(map(is_run, Path(runs_dir).iterdir())):
        return batches_index(runs_dir)
    rows = []
    for d in sorted((p for p in Path(runs_dir).iterdir() if (p / "input.json").exists()), reverse=True):
        try:
            review(d)
        except Exception as e:
            print(f"{d.name}: {type(e).__name__}: {e}", file=sys.stderr)
        inp, res = load(d / "input.json", {}), load(d / "result.json", {})
        p, st = inp.get("profile", {}), res.get("stats", {})
        date, time, pid, *tag = d.name.split("_")
        cost = st.get("cost_usd")
        cells = [f"{date} {time[:2]}:{time[2:4]}", f"{p.get('name', '')} ({pid})",
                 f"{p.get('outcome', {}).get('id', '')} {p.get('outcome', {}).get('outcome', '')}", "_".join(tag),
                 f"<span class='st {res.get('status', 'none')}'>{res.get('status', 'no result')}</span>",
                 len(res.get("suggestions") or []), "?" if cost is None else f"${cost:.3f}", st.get("steps", ""),
                 f"<a href='{d.name}/review.html'>review</a>"]
        rows.append("<tr>" + "".join(f"<td>{c if i in (4, 8) else html.escape(str(c))}</td>"
                                     for i, c in enumerate(cells)) + "</tr>")
    head = "".join(f"<th>{h}</th>" for h in ["Date", "Person", "Outcome", "Config", "Status", "Suggestions",
                                              "Cost", "Steps", ""])
    (Path(runs_dir) / "index.html").write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Agent runs</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;background:#f6f7f9;color:#17202b;margin:24px}}
table{{border-collapse:collapse;background:#fff}}td,th{{padding:6px 10px;border-bottom:1px solid #e2e6eb;text-align:left}}
th{{font-size:12px;color:#5b6675}}a{{color:#1f5f8b}}.st{{padding:2px 8px;border-radius:9px;font-size:12px;background:#fde2e1;color:#8a1c14}}
.st.submitted{{background:#dcf2e3;color:#155f2f}}.st.max_steps,.st.cost_limit,.st.interrupted{{background:#fdf0d5;color:#7a4b00}}</style>
</head><body><h1>Agent runs</h1><table><tr>{head}</tr>{''.join(rows)}</table></body></html>
""")
    return Path(runs_dir) / "index.html"


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] == "--all":
        print(index(args[1] if len(args) > 1 else ROOT / "runs"))
    else:
        for a in args:
            print(review(a))
