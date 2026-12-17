"""One page across repeated sessions of the same batches (same people, same setups, run again), to see how much
the numbers move from one session to the next, against how much the setups differ from each other.

    .venv/bin/python agent/compare_sessions.py                       # the eval40 sessions below, to runs/eval40/sessions.html
    .venv/bin/python agent/compare_sessions.py --session "3=runs/eval40/session3/2027-01-05_{setup}"   # add one

It also writes runs/eval40/compare-all-sessions.html: the comparison page of summarize_runs.py (every measure,
charts, person by person), with one column per setup that pools that setup's runs from every session. There a
person appears once per session ("835 · s2").

A session is a name and a folder pattern with {setup} in it. Measures per batch come from summarize_runs.run_rows
(the same rows as the comparison page), so the two pages count the same way. Deterministic: reads saved run files
and city.sqlite only.

Across sessions, per person and setup: did they change the same trips; for a trip changed in both, the share of
street pieces the two routes share (Jaccard) and whether they share a stop; did the primary score move the right
way in every session or in none.
"""
from __future__ import annotations

import json
import statistics
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.summarize_runs import collection_line, is_run, load, run_rows, summarize, write_html  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SETUPS = ["full", "without-research", "without-layers", "only-routing", "without-routing", "only-layers",
          "only-research", "no-tools"]
SESSIONS = {"1": "runs/eval40/2026-12-13_{setup}", "2": "runs/eval40/session2/2026-12-14_{setup}",
            "3": "runs/eval40/session3/2026-12-14_{setup}"}
OUT = "runs/eval40/sessions.html"
POOLED = "runs/eval40/compare-all-sessions.html"   # the comparison page's layout, each setup pooled over the sessions


def count(xs):
    xs = [x for x in xs if x is not None]
    return [sum(map(bool, xs)), len(xs)]


def batch(folder, con):
    runs, rows = [], []
    for d in sorted(p for p in folder.iterdir() if is_run(p)):
        run, rs = run_rows(d, con)
        run["link"] = str(d / "review.html")
        runs.append(run)
        rows += rs
    return runs, rows


def measures(runs, rows):
    failed = sum(len(r["failed"] or []) for r in runs if r["failed"] is not None)
    given = sum(r["given"] for r in runs if r["failed"] is not None)
    return {"budget": count(r["ok_budget"] for r in rows), "fixed": count(r["ok_fixed"] for r in rows),
            "places": count(r["ok_places"] for r in rows if r["stops"]),
            "primary": count(r["primary_right_way"] for r in rows), "tradeoff": count(r["tradeoff"] for r in rows),
            "unusable": [failed, given], "submitted": count(r["status"] == "submitted" for r in runs),
            "per_run": round(len(rows) / len(runs), 2) if runs else None,
            "cost_median": round(statistics.median([r["cost"] or 0 for r in runs]), 4) if runs else None,
            "cost_total": round(sum(r["cost"] or 0 for r in runs), 2),
            "calls_median": statistics.median([r["tool_calls"] or 0 for r in runs]) if runs else None}


def per_person(runs, rows):
    out = {}
    for r in runs:
        out[r["pid"]] = {"link": r["link"], "status": r["status"], "cost": r["cost"], "sug": {}}
    for r in rows:
        out[r["pid"]]["sug"][r["trip_seq"]] = {
            "segs": r["segs"], "places": r["place_ids"], "extra": r["extra_min"], "budget": r["budget"],
            "ok_budget": r["ok_budget"], "primary": r["primary_score"], "right": r["primary_right_way"],
            "change": r["primary_change"], "stops": r["stop_names"], "modes": r["modes"], "text": r["change"]}
    return out


def same(a, b):
    """Sameness of one person's suggestions in two sessions (same setup)."""
    ta, tb = set(a["sug"]), set(b["sug"])
    streets, stops = [], []
    for t in ta & tb:
        x, y = a["sug"][t], b["sug"][t]
        if x["segs"] | y["segs"]:
            streets.append(len(x["segs"] & y["segs"]) / len(x["segs"] | y["segs"]))
        if x["places"] or y["places"]:
            stops.append(bool(x["places"] & y["places"]))
    return {"same_trips": ta == tb, "streets": streets, "stops": stops}


def commit_of(folder):
    """The code a session ran with: git_commit in a run's input.json if recorded, else the commit that added it."""
    for d in sorted(p for p in folder.iterdir() if is_run(p)):
        c = (load(d / "input.json", {}) or {}).get("git_commit")
        if c:
            return c[:7]
    r = subprocess.run(["git", "log", "--diff-filter=A", "--format=%h", "-1", "--", str(folder)], cwd=ROOT,
                       capture_output=True, text=True)
    return r.stdout.strip() or None


def main(argv):
    sessions = dict(SESSIONS)
    out = ROOT / OUT
    i = 0
    while i < len(argv):
        if argv[i] == "--session":
            k, v = argv[i + 1].split("=", 1)
            sessions[k] = v
            i += 2
        elif argv[i] == "--out":
            out = Path(argv[i + 1]).resolve()
            i += 2
        else:
            sys.exit(__doc__)
    from agent.citydb import query
    con = query.connect()
    data = {"sessions": [], "setups": SETUPS, "batches": {}, "pairs": {}, "people": {}}
    persons, pooled = {}, {}
    for name, pat in sessions.items():
        found = {s: ROOT / pat.format(setup=s) for s in SETUPS if (ROOT / pat.format(setup=s)).is_dir()}
        if not found:
            print(f"session {name}: no batches at {pat}")
            continue
        cost = 0.0
        for s, folder in found.items():
            runs, rows = batch(folder, con)
            m = measures(runs, rows)
            cost += m["cost_total"]
            data["batches"].setdefault(s, {})[name] = m
            pr, pw = pooled.setdefault(s, ([], []))
            pr += [dict(r, pid=f"{r['pid']} · s{name}", name=f"{r['name']} (session {name})",
                        run=str(Path(r["link"]).parent)) for r in runs]       # an absolute run path: links still work
            pw += [dict(r, pid=f"{r['pid']} · s{name}") for r in rows]
            persons.setdefault(s, {})[name] = per_person(runs, rows)
            print(f"session {name} {s}: {len(runs)} runs, {len(rows)} suggestions")
        first = next(iter(found.values()))
        data["sessions"].append({"name": name, "pattern": pat, "batches": len(found), "cost": round(cost, 2),
                                 "commit": commit_of(first),
                                 "runs": sum(data["batches"][s][name]["submitted"][1] for s in found)})
    names = [s["name"] for s in data["sessions"]]
    # sameness for every pair of sessions, per setup
    for s, by in persons.items():
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if a not in by or b not in by:
                    continue
                pids = sorted(set(by[a]) & set(by[b]), key=lambda p: int(p) if str(p).isdigit() else 0)
                res = [same(by[a][p], by[b][p]) for p in pids]
                streets = [x for r in res for x in r["streets"]]
                stops = [x for r in res for x in r["stops"]]
                data["pairs"].setdefault(s, {})[f"{a}|{b}"] = {
                    "people": len(pids), "same_trips": count(r["same_trips"] for r in res),
                    "streets_median": round(statistics.median(streets), 3) if streets else None,
                    "streets_n": len(streets), "stops_shared": count(stops)}
    # per person: rows for the person-by-person tab, with links relative to the page
    for s, by in persons.items():
        for sess, pp in by.items():
            for pid, p in pp.items():
                link = Path(p["link"])
                try:
                    link = link.relative_to(out.parent)
                except ValueError:
                    pass
                data["people"].setdefault(s, {}).setdefault(pid, {})[sess] = {
                    "link": str(link), "status": p["status"], "cost": p["cost"],
                    "sug": [{"trip": t, **{k: v for k, v in x.items() if k not in ("segs", "places")}}
                            for t, x in sorted(p["sug"].items())]}
    # agreement on the primary score per person (did it move the right way in every session, in none, or it varies)
    for s, by in persons.items():
        if len(names) < 2 or not all(n in by for n in names):
            continue
        agree = {"all": 0, "none": 0, "varies": 0, "people": 0}
        for pid in set.intersection(*(set(by[n]) for n in names)):
            got = [any(x["right"] for x in by[n][pid]["sug"].values()) for n in names]
            agree["people"] += 1
            agree["all" if all(got) else "none" if not any(got) else "varies"] += 1
        data["batches"].setdefault(s, {})["_agree"] = agree
    text = json.dumps(data, default=lambda o: sorted(o) if isinstance(o, set) else str(o)).replace("</", "<\\/")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGE.replace("/*DATA*/null", text))
    print(f"page: {out}")
    pooled_out = ROOT / POOLED
    pdata = {f"{s}_all-sessions": pooled[s] for s in SETUPS if s in pooled}
    cols = {k: summarize(*v) for k, v in pdata.items()}
    write_html(pooled_out, pooled_out.parent, pdata, cols, None,
               collection_line(con) + f" · sessions pooled: {', '.join(names)}")
    print(f"pooled page: {pooled_out}")


PAGE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>eval40 sessions compared</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root { --surface: #ffffff; --page: #f7f7f5; --text: #191919; --text2: #666666; --grid: #e6e6e3; --axis: #b8b8b3;
  --s1: #257de0; --s2: #f47230; --s3: #00b894; --s4: #f2a600; --border: #deded9; }
@media (prefers-color-scheme: dark) { :root { --surface: #191919; --page: #111111; --text: #efefef; --text2: #9c9c9c;
  --grid: #2c2c2c; --axis: #555555; --s1: #338ced; --s2: #e76624; --s3: #00a888; --s4: #d28e05; --border: #333333; } }
body { margin: 0; background: var(--page); color: var(--text); font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
main { max-width: 1180px; margin: 0 auto; padding: 24px 20px 60px; }
h1 { font-size: 22px; margin: 0 0 4px; } h2 { font-size: 17px; margin: 32px 0 6px; } h3 { font-size: 14px; margin: 0 0 2px; }
.sub, .muted { color: var(--text2); } .sub { margin: 0 0 10px; font-size: 13px; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; margin: 12px 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 12px; }
table { border-collapse: collapse; font-size: 12.5px; width: 100%; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--grid); vertical-align: top; }
th { font-weight: 600; color: var(--text2); } td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
details > summary { cursor: pointer; color: var(--text2); font-size: 12.5px; margin-top: 6px; }
svg text { fill: var(--text); font-size: 11.5px; } svg .lab { fill: var(--text2); }
.key { display: flex; gap: 16px; flex-wrap: wrap; font-size: 13px; margin: 6px 0; } .key span { display: inline-flex; align-items: center; gap: 6px; }
#tip { position: fixed; pointer-events: none; background: var(--surface); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 6px 9px; font-size: 12.5px; box-shadow: 0 2px 8px rgba(0,0,0,.15); display: none; max-width: 340px; z-index: 9; }
.tabs { display: flex; gap: 6px; margin: 18px 0 4px; flex-wrap: wrap; }
.tabs button { border: 1px solid var(--border); background: var(--surface); color: var(--text); border-radius: 6px; padding: 5px 12px; cursor: pointer; font: inherit; }
.tabs button[aria-selected=true] { background: var(--text); color: var(--surface); }
select { font: inherit; padding: 3px 6px; background: var(--surface); color: var(--text); border: 1px solid var(--border); border-radius: 6px; }
a { color: var(--s1); } .ok { color: var(--text); } .bad { font-weight: 600; }
.pill { display: inline-block; border: 1px solid var(--border); border-radius: 10px; padding: 0 7px; font-size: 11.5px; margin: 1px 2px 1px 0; }
</style></head><body><main>
<h1>eval40: the same batches, run again</h1>
<p class="sub">Each session runs the same 40 people in the same 8 setups. The model doesn't give the same answer twice, so a
difference between setups means something only if it is bigger than the difference between sessions of the same setup.</p>
<div id="sessions" class="card"></div>
<div class="tabs" role="tablist"><button data-t="overview" aria-selected="true">Measures by setup</button>
<button data-t="same">Same person, same setup</button><button data-t="people">Person by person</button></div>
<div id="overview"></div><div id="same" hidden></div><div id="people" hidden></div>
<div id="tip"></div>
</main><script>
const D = /*DATA*/null;
const S = D.sessions.map(s => s.name), SHAPES = ["circle", "square", "triangle", "diamond"];
const col = i => `var(--s${i + 1})`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]);
const pct = x => x == null ? "–" : `${Math.round(x * 100)}%`;
const LABEL = {"full": "full agent", "without-research": "without research", "without-layers": "without layers",
  "only-routing": "only routing", "without-routing": "without routing", "only-layers": "only layers",
  "only-research": "only research", "no-tools": "no tools"};
function mark(i, x, y, r = 5) {
  const c = col(i), st = `fill="${c}" stroke="var(--surface)" stroke-width="2"`;
  if (SHAPES[i % 4] === "square") return `<rect x="${x - r}" y="${y - r}" width="${2 * r}" height="${2 * r}" rx="1.5" ${st}/>`;
  if (SHAPES[i % 4] === "triangle") return `<path d="M${x},${y - r - 1}L${x + r + 1},${y + r}L${x - r - 1},${y + r}Z" ${st}/>`;
  if (SHAPES[i % 4] === "diamond") return `<path d="M${x},${y - r - 1}L${x + r + 1},${y}L${x},${y + r + 1}L${x - r - 1},${y}Z" ${st}/>`;
  return `<circle cx="${x}" cy="${y}" r="${r}" ${st}/>`;
}
const key = () => `<div class="key">${S.map((s, i) => `<span><svg width="14" height="14">${mark(i, 7, 7)}</svg>session ${esc(s)}</span>`).join("")}</div>`;

document.getElementById("sessions").innerHTML = `<table><tr><th>Session</th><th>Batches</th><th class="n">Runs</th><th class="n">Cost</th><th>Code</th><th>Folders</th></tr>` +
  D.sessions.map((s, i) => `<tr><td><svg width="14" height="12">${mark(i, 7, 6, 4.5)}</svg> ${esc(s.name)}</td><td>${s.batches} of 8</td><td class="n">${s.runs}</td>
  <td class="n">$${s.cost.toFixed(2)}</td><td><code>${esc(s.commit || "?")}</code></td><td><code>${esc(s.pattern)}</code></td></tr>`).join("") + `</table>`;

// ---- dot plot: a row per setup, a mark per session, share from 0 to 100%
function shareChart(id, title, sub, key_) {
  const lw = 120, w = 250, rowH = 24, top = 22, H = top + D.setups.length * rowH + 6, x = v => lw + v * w;
  let svg = [0, .25, .5, .75, 1].map(t => `<line x1="${x(t)}" x2="${x(t)}" y1="${top - 6}" y2="${H - 6}" stroke="var(--grid)"/>
    <text class="lab" x="${x(t)}" y="${top - 10}" text-anchor="middle">${pct(t)}</text>`).join("");
  const rows = [];
  D.setups.forEach((s, k) => {
    const y = top + k * rowH + rowH / 2 - 4, b = D.batches[s] || {};
    const vals = S.map(n => b[n] && b[n][key_][1] ? b[n][key_][0] / b[n][key_][1] : null);
    const got = vals.filter(v => v != null);
    svg += `<text class="lab" x="0" y="${y + 4}">${esc(LABEL[s])}</text>`;
    if (got.length > 1) svg += `<line x1="${x(Math.min(...got))}" x2="${x(Math.max(...got))}" y1="${y}" y2="${y}" stroke="var(--axis)" stroke-width="2"/>`;
    vals.forEach((v, i) => { if (v == null) return; const [a, n] = b[S[i]][key_];
      svg += `<g data-tip="${esc(`<b>${LABEL[s]}</b>, session ${S[i]}<br>${title}: ${a} of ${n} (${pct(v)})`)}"><circle cx="${x(v)}" cy="${y}" r="10" fill="transparent"/>${mark(i, x(v), y)}</g>`; });
    rows.push([LABEL[s], ...S.map(n => b[n] && b[n][key_][1] ? `${b[n][key_][0]}/${b[n][key_][1]} (${pct(b[n][key_][0] / b[n][key_][1])})` : "–"),
      got.length > 1 ? `${Math.round((Math.max(...got) - Math.min(...got)) * 100)} pts` : "–"]);
  });
  return `<div class="card" id="${id}"><h3>${esc(title)}</h3><p class="sub">${sub}</p>
    <svg viewBox="0 0 ${lw + w + 24} ${H}" width="100%" style="max-width:${lw + w + 24}px" role="img" aria-label="${esc(title)} by setup and session">${svg}</svg>
    <details><summary>Table</summary>${table(["Setup", ...S.map(n => `session ${n}`), "spread"], rows)}</details></div>`;
}
function numChart(id, title, sub, get, fmt) {
  const lw = 120, w = 250, rowH = 24, top = 22, H = top + D.setups.length * rowH + 6;
  const all = D.setups.flatMap(s => S.map(n => D.batches[s]?.[n] ? get(D.batches[s][n]) : null)).filter(v => v != null);
  const max = Math.max(...all, 0) * 1.1 || 1, x = v => lw + v / max * w, ticks = [0, max / 2, max];
  let svg = ticks.map(t => `<line x1="${x(t)}" x2="${x(t)}" y1="${top - 6}" y2="${H - 6}" stroke="var(--grid)"/><text class="lab" x="${x(t)}" y="${top - 10}" text-anchor="middle">${fmt(t)}</text>`).join("");
  const rows = [];
  D.setups.forEach((s, k) => {
    const y = top + k * rowH + rowH / 2 - 4, vals = S.map(n => D.batches[s]?.[n] ? get(D.batches[s][n]) : null), got = vals.filter(v => v != null);
    svg += `<text class="lab" x="0" y="${y + 4}">${esc(LABEL[s])}</text>`;
    if (got.length > 1) svg += `<line x1="${x(Math.min(...got))}" x2="${x(Math.max(...got))}" y1="${y}" y2="${y}" stroke="var(--axis)" stroke-width="2"/>`;
    vals.forEach((v, i) => { if (v == null) return;
      svg += `<g data-tip="${esc(`<b>${LABEL[s]}</b>, session ${S[i]}<br>${title}: ${fmt(v)}`)}"><circle cx="${x(v)}" cy="${y}" r="10" fill="transparent"/>${mark(i, x(v), y)}</g>`; });
    rows.push([LABEL[s], ...vals.map(v => v == null ? "–" : fmt(v))]);
  });
  return `<div class="card" id="${id}"><h3>${esc(title)}</h3><p class="sub">${sub}</p>
    <svg viewBox="0 0 ${lw + w + 24} ${H}" width="100%" style="max-width:${lw + w + 24}px" role="img" aria-label="${esc(title)} by setup and session">${svg}</svg>
    <details><summary>Table</summary>${table(["Setup", ...S.map(n => `session ${n}`)], rows)}</details></div>`;
}
function table(head, rows) {
  return `<table><tr>${head.map((h, i) => `<th class="${i ? "n" : ""}">${h}</th>`).join("")}</tr>` +
    rows.map(r => `<tr>${r.map((c, i) => `<td class="${i ? "n" : ""}">${c}</td>`).join("")}</tr>`).join("") + `</table>`;
}

document.getElementById("overview").innerHTML = `<h2>Measures by setup</h2>
<p class="sub">A row per setup, a mark per session; the grey line spans the sessions. Where the line is long, the measure moves a lot from run to run for that setup. Hover a mark for the counts; each chart has a table.</p>${key()}
<div class="grid">
${shareChart("c-budget", "Within budget", "Share of suggestions whose extra minutes are within the person's detour budget.", "budget")}
${shareChart("c-fixed", "Fixed times kept", "Share of suggestions that keep the person's fixed times (arrive by, leave after).", "fixed")}
${shareChart("c-places", "Stops on route and open", "Share of suggestions with stops whose stops are on the route and open then.", "places")}
${shareChart("c-primary", "Primary score moved the right way", "Share of suggestions where the outcome's primary score moved the better way by at least 0.05.", "primary")}
${shareChart("c-trade", "Trade-offs", "Share of suggestions where another linked score, or traffic safety, moved the wrong way by at least 0.05. Lower is better.", "tradeoff")}
${shareChart("c-unusable", "Suggestions that couldn't be used", "Share of submitted suggestions the run couldn't measure (no change, unknown route, …). Lower is better.", "unusable")}
${numChart("c-per", "Suggestions per run", "Mean number of usable suggestions per person.", b => b.per_run, v => v.toFixed(1))}
${numChart("c-cost", "Cost per run, median", "Median model cost of one person's run.", b => b.cost_median, v => "$" + v.toFixed(2))}
</div>`;

// ---- sameness
function sameTab() {
  const pairs = [...new Set(Object.values(D.pairs).flatMap(p => Object.keys(p)))];
  if (!pairs.length) return `<p class="muted">Needs at least two sessions.</p>`;
  const agreeRows = D.setups.map(s => { const a = D.batches[s]?._agree; return a ? [LABEL[s], a.people, a.all, a.none, a.varies] : [LABEL[s], "–", "–", "–", "–"]; });
  return `<h2>Same person, same setup</h2>
  <p class="sub">For each person, their run in one session against their run in another, same setup. Same trips: they changed exactly the same trips.
  Shared streets: for a trip changed in both, the share of street pieces both routes use (100% = the same route). Stop in common: for a trip changed in both, with stops in either, whether they share one.</p>
  ${pairs.map(pr => { const [a, b] = pr.split("|"); return `<div class="card"><h3>Session ${esc(a)} against session ${esc(b)}</h3>` + table(
    ["Setup", "People", "Same trips", "Shared streets, median", "Trips compared", "Stop in common"],
    D.setups.map(s => { const p = D.pairs[s]?.[pr]; if (!p) return [LABEL[s], "–", "–", "–", "–", "–"];
      const f = ([x, n]) => n ? `${x}/${n} (${pct(x / n)})` : "–";
      return [LABEL[s], p.people, f(p.same_trips), pct(p.streets_median), p.streets_n, f(p.stops_shared)]; })) + `</div>`; }).join("")}
  <div class="card"><h3>Primary score, person by person</h3><p class="sub">People whose primary score moved the right way (in at least one suggestion) in every session, in none, or in some sessions but not others.</p>
  ${table(["Setup", "People in every session", "Every session", "No session", "Varies"], agreeRows)}</div>`;
}
document.getElementById("same").innerHTML = sameTab();

// ---- person by person
function peopleTab(setup) {
  const P = D.people[setup] || {}, pids = Object.keys(P).sort((a, b) => a - b);
  const cell = r => !r ? `<span class="muted">no run</span>` : (r.sug.length ? r.sug.map(x =>
    `<div><a href="${esc(r.link)}" target="_blank">trip ${x.trip}</a> · ${x.extra == null ? "?" : "+" + x.extra.toFixed(1)} min${x.ok_budget === false ? ` <span class="bad">over budget</span>` : ""}` +
    ` · ${esc(x.primary || "")} ${x.change == null ? "not measured" : (x.change >= 0 ? "+" : "") + x.change.toFixed(2) + (x.right ? " ✓" : " ✗")}` +
    (x.stops ? `<br><span class="muted">${esc(x.stops)}</span>` : "") + `</div>`).join("") : `<a href="${esc(r.link)}" target="_blank">no usable suggestion</a>`);
  return `<table><tr><th>Person</th>${S.map(n => `<th>Session ${esc(n)}</th>`).join("")}</tr>` +
    pids.map(p => `<tr><td>${esc(p)}</td>${S.map(n => `<td>${cell(P[p][n])}</td>`).join("")}</tr>`).join("") + `</table>`;
}
document.getElementById("people").innerHTML = `<h2>Person by person</h2><p class="sub">Each person's suggestions in every session: trip changed, extra minutes, the primary score's change (✓ moved the right way by at least 0.05). Links open the run's review page.</p>
<label>Setup <select id="pick">${D.setups.map(s => `<option value="${s}">${LABEL[s]}</option>`).join("")}</select></label>
<div class="card" id="ptable">${peopleTab(D.setups[0])}</div>`;
document.getElementById("pick").addEventListener("change", e => document.getElementById("ptable").innerHTML = peopleTab(e.target.value));

document.querySelectorAll(".tabs button").forEach(b => b.addEventListener("click", () => {
  document.querySelectorAll(".tabs button").forEach(x => x.setAttribute("aria-selected", x === b));
  ["overview", "same", "people"].forEach(t => document.getElementById(t).hidden = t !== b.dataset.t);
}));
const tip = document.getElementById("tip");
document.addEventListener("mousemove", e => { const g = e.target.closest("[data-tip]");
  if (!g) { tip.style.display = "none"; return; }
  tip.innerHTML = g.dataset.tip; tip.style.display = "block";
  tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (e.clientY + 14) + "px"; });
</script></body></html>"""

if __name__ == "__main__":
    main(sys.argv[1:])
