"""Write docs/tools/index.html: every agent tool, what it does, and which setups (ablations) switch it on or off.

    .venv/bin/python docs/tools/build_tools_page.py

Read from the code, so the page follows it: the tool registry, groups and core tools (agent/tools/__init__.py),
each tool's description and arguments (the text the model sees), final_answer's and walk_route's text in each
setup with its strict JSON schema. No setup checks the answer on submission: the agent submits once and everything
is measured afterwards (agent/checks.py). The plain-language notes
(PLAIN, GROUP_NOTES below) are written by hand: update them when a tool changes.
"""
from __future__ import annotations

import html
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from agent.tools import CORE, GROUPS, REGISTRY  # noqa: E402
from agent.tools.walk_route import WalkRouteNoScores  # noqa: E402
from agent.tools.bike_route import BikeRouteNoScores  # noqa: E402

OUT = Path(__file__).resolve().parent / "index.html"
CONFIG = json.loads((ROOT / "agent/configs/default.json").read_text())
SUN = "sun_and_time"
MAIN = ["routing", "layers", "research"]

# What each tool is for, in plain words (the model's own description is shown verbatim below it).
PLAIN = {
    "get_profile": "Reads the person: who they are, their outcome (what they want more of), their 10-minute detour "
                   "budget, what is fixed in their day, and every trip with its usual route (the baseline, already made). "
                   "The agent calls it first.",
    "final_answer": "Submits the suggestions and the message to the person, once: it ends the run and tells the agent "
                    "nothing about the answer. The answer's shape is a strict JSON schema the API enforces (only a wrongly "
                    "shaped answer could ever be sent back); everything else (whether each route can be made and differs "
                    "from the usual one, budget, fixed times, stops, evidence) is measured after the run, and a suggestion "
                    "that can't be used counts as failed. The format changes with the setup (see below).",
    "walk_route": "Makes a walking route for a trip and says how many minutes it adds. It can pass given points "
                  "(a park, a cafe) and, with the data layers on, trade length for either end of a road score (prefer "
                  "greener or less busy streets, avoid unlit or very busy segments): no score is good or bad in itself.",
    "transit_route": "Finds bus and subway options for a trip from the weekday timetable (at most one transfer), "
                     "e.g. getting off a stop early and walking the rest.",
    "bike_route": "Makes a cycling route for a trip the person already makes by bike (only people with such a trip get this "
                  "tool), with the same options as walk_route. It says which streets to ride along; it knows nothing about "
                  "one-way streets, bike lanes or cycling stress.",
    "list_scores": "Lists the road scores (green, noise, air, lighting, people, ...): what each measures, what 1 means, its scale and caveats. No score is good or bad in itself: which way is better depends on the person.",
    "score_route": "Scores a route on the road scores: the average over the minutes spent on it, walking and, if given, stopped at places (a stop counts at the streets within about 40 m of the place), and how much of that time has no data.",
    "compare_routes": "Puts two routes side by side on the road scores only, usually a candidate against the usual route: each score for both and the difference. Stops on the candidate can be counted, as in score_route. Minutes come from the routing tools.",
    "segment_scores_near": "Says what the streets around a point are like on the scores, before routing through them.",
    "find_places": "Finds places near a point (parks, benches, cafes, libraries, the riverside...) with their opening hours.",
    "places_along_route": "Finds the places a route passes, which the person could stop at.",
    "search_evidence": "Searches the research collection by words and returns findings with their strength, dose and a link id to cite.",
    "evidence_for_outcome": "Gives the research findings linked to the person's outcome, which scores and place types stand for each, and per score which end the findings favour (higher, lower, or mixed when they disagree; a mixed score is judged from the person's situation).",
    "sun_and_time": "Gives sunrise, sunset and twilight on the day, and whether each trip is in daylight or in the dark.",
}

# Per group: what it gives the agent, and what the agent does instead when it is off.
GROUP_NOTES = {
    "core": ("Reading the person and submitting the answer.", "Never off: every run has them."),
    "routing": ("Making and timing routes: how long a change takes, when the person arrives.",
                "The agent describes the route instead (points to pass, or where to board and get off); final_answer "
                "builds it after the run with the same router; a route that can't be built counts as a failed "
                "suggestion."),
    "layers": ("Street quality (the road scores) and the places database: what a route is like and where to stop.",
               "Stops are given from memory as a name and [lat, lon], looked up by name afterwards (our places, then "
               "OpenStreetMap); walk_route loses prefer, avoid and avoid_above; the answer has no score numbers."),
    "research": ("The research collection: findings with strength and dose, cited by link id.",
                 "The agent cites studies it knows, with authors, year, title and DOI; each is checked against "
                 "Crossref afterwards."),
    SUN: ("Daylight: whether a trip is in the light or the dark.",
          "The agent judges daylight itself (the date is in the profile). Switched off only in the no-tools setup."),
}

# The setups run so far: (label, batch in runs/practice15, tool groups on, the run.py options used).
SETUPS = [
    ("Full agent", "2026-12-11_whole-trip-check", MAIN + [SUN], ""),
    ("Without routing", "2026-12-11_without-routing", ["layers", "research", SUN], "--without routing"),
    ("Without layers", "2026-12-11_without-layers", ["routing", "research", SUN], "--without layers"),
    ("Without research", "2026-12-11_without-research", ["routing", "layers", SUN], "--without research"),
    ("Only routing", "2026-12-12_only-routing", ["routing", SUN], "--only routing,sun_and_time"),
    ("Only layers", "2026-12-12_only-layers", ["layers", SUN], "--only layers,sun_and_time"),
    ("Only research", "2026-12-12_only-research", ["research", SUN], "--only research,sun_and_time"),
    ("Only sun and time", "2026-12-12_only-sun-and-time", [SUN], "--only sun_and_time"),
    ("No tools", "2026-12-11_no-tools", [], "--without routing,layers,research,sun_and_time"),
]
GROUP_ORDER = ["core", "routing", "layers", "research", SUN]


def group_of(name):
    if name in CORE:
        return "core"
    return next((g for g, ts in GROUPS.items() if name in ts), SUN if name == SUN else "other")


def tools_for(groups_on):
    on = set(CORE) | {t for g in groups_on if g in GROUPS for t in GROUPS[g]} | ({SUN} if SUN in groups_on else set())
    return [t for t in CONFIG["tools"] if t in on] + [t for t in CORE if t not in CONFIG["tools"]]


def ordered_tools():
    return sorted(CONFIG["tools"], key=lambda n: (GROUP_ORDER.index(group_of(n)), CONFIG["tools"].index(n)))


def final_answer_text(groups_on):
    ctx = SimpleNamespace(config={"tools": tools_for(groups_on), "max_suggestions": CONFIG["max_suggestions"]})
    t = REGISTRY["final_answer"](ctx)
    return t.description, json.dumps(t.parameters, indent=1)


e = html.escape


VERSION = "restyle v2"


def gname(g):
    return g.replace("_", " ")


def pill(g):
    return f"<span class='pill g-{e(g)}'><i></i>{e(gname(g))}</span>"


def tools_in(g):
    return CORE if g == "core" else GROUPS.get(g, [SUN])


def inputs_table(tool):
    if not tool.inputs:
        return '<p class="muted small">No arguments.</p>'
    rows = "".join(f"<tr><td><code>{e(k)}</code>{'' if not v.get('nullable') else ' <small class=opt>optional</small>'}</td>"
                   f"<td class='muted'>{e(str(v.get('type')))}</td><td>{e(v.get('description', ''))}</td></tr>"
                   for k, v in tool.inputs.items())
    return (f"<div class='scroll'><table class='args'><thead><tr><th>Argument</th><th>Type</th><th>What it is</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>")


def card(name):
    t = REGISTRY[name]
    g = group_of(name)
    off_in = [lab for lab, _, on, _ in SETUPS if name not in tools_for(on)]
    extra = ""
    if name in ("walk_route", "bike_route"):
        extra = ("<details><summary>Without the data layers: the description the model sees instead</summary>"
                 f"<pre>{e((WalkRouteNoScores if name == 'walk_route' else BikeRouteNoScores).description)}</pre></details>")
    if name == "final_answer":
        variants = {}
        for lab, _, on, _ in SETUPS:
            variants.setdefault(final_answer_text(on), []).append(lab)
        extra = "".join(f"<details><summary>The description the model sees in: {e(', '.join(labs))}</summary><pre>{e(text)}</pre>"
                        f"<details><summary>Its JSON schema (sent with strict: true)</summary><pre>{e(schema)}</pre></details></details>"
                        for (text, schema), labs in variants.items())
    if g == "core":
        avail = "<span class='avail always'>Always on</span>"
    else:
        avail = ("<span class='avail'>Off in " + str(len(off_in)) + " of " + str(len(SETUPS)) + ":</span> "
                 + "".join(f"<span class='chip'>{e(lab)}</span>" for lab in off_in))
    own = '' if name == 'final_answer' else f'<details><summary>The description the model sees</summary><pre>{e(t.description)}</pre></details>'
    return f"""<article class="tool g-{e(g)}" id="{e(name)}"><header><h4><code>{e(name)}</code></h4>{pill(g)}</header>
<p class="plain">{e(PLAIN.get(name, ''))}</p>
<p class="offin">{avail}</p>
{inputs_table(t)}
{own}{extra}</article>"""


def cards_by_group():
    order = ordered_tools()
    out = []
    for g in GROUP_ORDER:
        names = [n for n in order if group_of(n) == g]
        if not names:
            continue
        out.append(f"<div class='tgroup'><h3>{pill(g)}<span class='muted small'>{len(names)} tool{'s' if len(names) != 1 else ''}"
                   f" &middot; {e(GROUP_NOTES[g][0])}</span></h3>" + "".join(card(n) for n in names) + "</div>")
    return "".join(out)


def matrix():
    names = ordered_tools()
    gseq = list(dict.fromkeys(group_of(n) for n in names))
    first_of = {g: next(n for n in names if group_of(n) == g) for g in gseq}
    gstart = lambda n: " gs" if first_of[group_of(n)] == n else ""
    head = "".join(f"<th class='rot g-{e(group_of(n))}{gstart(n)}' scope='col'><a href='#{e(n)}' title='{e(n)}'><span>{e(n)}</span></a></th>"
                   for n in names)
    rows = []
    for lab, batch, on, opts in SETUPS:
        have = set(tools_for(on))
        cells = "".join(f"<td class='{'on' if n in have else 'off'}{gstart(n)}' title='{e(lab)} / {e(n)}: {'on' if n in have else 'off'}'>"
                        f"{'<i aria-label=on></i>' if n in have else '<b aria-label=off></b>'}</td>" for n in names)
        n_on = len([n for n in names if n in have])
        cls = " class='full'" if lab == "Full agent" else ""
        rows.append(f"<tr{cls}><th class='lab' scope='row'><span class='sl'>{e(lab)}</span><small>{e(batch)}</small>"
                    f"<code>{e(('run.py ' + opts).strip()).replace(',', ',<wbr>')}</code></th><td class='num'>{n_on}</td>{cells}</tr>")
    groups = "".join(f"<th colspan='{len([n for n in names if group_of(n) == g])}' class='grp g-{g} gs'>{e(gname(g))}</th>"
                     for g in gseq)
    return (f"<table class='matrix'><thead><tr class='bands'><th class='lab corner'></th><th></th>{groups}"
            f"</tr>"
            f"<tr><th class='lab corner' scope='col'>Setup <small>practice15 batch &middot; command</small></th>"
            f"<th class='num' scope='col'>tools<br>on</th>{head}</tr></thead><tbody>"
            + "".join(rows) + f"</tbody></table>")


def group_cards():
    out = []
    for g in GROUP_ORDER:
        tools = tools_in(g)
        gives, off = GROUP_NOTES[g]
        links = "".join(f"<a href='#{e(t)}'><code>{e(t)}</code></a>" for t in tools)
        out.append(f"<div class='gcard g-{g}'><div class='ghead'>{pill(g)}<span class='gcount'>{len(tools)} tool{'' if len(tools) == 1 else 's'}</span></div>"
                   f"<div class='tlinks'>{links}</div>"
                   f"<dl><dt>What it gives the agent</dt><dd>{e(gives)}</dd><dt>When it is off</dt><dd>{e(off)}</dd></dl></div>")
    return "<div class='gcards'>" + "".join(out) + "</div>"


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Agent tools and ablations</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>
:root{color-scheme:light;--bg:#fafafa;--ink:#111827;--muted:#6b7280;--faint:#9ca3af;--line:#e5e7eb;--fill:#f3f4f6;
  --accent:#1d8bc0;--pale:#eef7fb;--card:#fff;--shadow:0 1px 2px rgba(17,24,39,.06);
  --c-core:#9ca3af;--c-routing:#93b6df;--c-layers:#93cba2;--c-research:#eec872;--c-sun:#eba08c;
  --t-core:#f3f4f6;--t-routing:#edf3fa;--t-layers:#edf6ef;--t-research:#fcf6e6;--t-sun:#fcefeb}
*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 Inter,system-ui,-apple-system,sans-serif}
main{max-width:1240px;margin:0 auto;padding:18px clamp(14px,3vw,32px) 64px}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
code{font:12.5px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace}
.muted{color:var(--muted)}.small{font-size:13px}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
/* header */
.top{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1{font-size:clamp(20px,2.4vw,26px);line-height:1.2;letter-spacing:-.01em;margin:0;font-weight:700}
.ver{font-size:12px;color:var(--faint);white-space:nowrap}
.lede{color:var(--muted);margin:6px 0 0;max-width:80ch;font-size:14.5px}
.facts{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 0}
.facts div{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:7px 12px;box-shadow:var(--shadow)}
.facts b{font-size:19px;letter-spacing:-.01em;margin-right:6px;font-variant-numeric:tabular-nums}.facts span{font-size:13px;color:var(--muted)}
nav.toc{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 4px}
nav.toc a{font-size:13px;color:var(--muted);background:var(--card);border:1px solid var(--line);border-radius:999px;padding:4px 12px}
nav.toc a:hover{color:var(--ink);border-color:var(--accent);text-decoration:none}
/* sections */
section{margin-top:34px}
h2{font-size:19px;letter-spacing:-.01em;margin:0 0 4px}
.sub{color:var(--muted);margin:0 0 14px;max-width:84ch;font-size:14px}
/* group pills */
.pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--ink);background:var(--t);border-radius:999px;padding:2px 10px 2px 8px;white-space:nowrap}
.pill i{width:8px;height:8px;border-radius:50%;background:var(--c)}
.g-core{--c:var(--c-core);--t:var(--t-core)}.g-routing{--c:var(--c-routing);--t:var(--t-routing)}.g-layers{--c:var(--c-layers);--t:var(--t-layers)}
.g-research{--c:var(--c-research);--t:var(--t-research)}.g-sun_and_time{--c:var(--c-sun);--t:var(--t-sun)}
/* group cards */
.gcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,220px),1fr));gap:12px}
.gcard{background:var(--card);border:1px solid var(--line);border-top:4px solid var(--c);border-radius:12px;padding:14px 16px 16px;box-shadow:var(--shadow);display:flex;flex-direction:column;gap:10px}
.ghead{display:flex;justify-content:space-between;align-items:center}
.gcount{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
.tlinks{display:flex;flex-wrap:wrap;gap:4px}
.tlinks a{background:var(--fill);border-radius:6px;padding:1px 6px;color:var(--ink)}.tlinks a:hover{background:var(--pale);color:var(--accent);text-decoration:none}
.tlinks code{font-size:11.5px}
.gcard dl{margin:0;font-size:13px}.gcard dt{font-size:11.5px;color:var(--faint);font-weight:600;margin-top:4px}
.gcard dd{margin:2px 0 6px;color:#374151}
/* matrix */
.mwrap{width:fit-content;max-width:100%;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);overflow-x:auto}
.matrix{border-collapse:separate;border-spacing:0;font-size:13px}
.matrix th,.matrix td{padding:0;border-bottom:1px solid var(--line);text-align:center;vertical-align:middle}
.matrix tbody tr:last-child>*{border-bottom:0}
.matrix thead th{background:var(--card);font-weight:500;color:var(--muted)}
.matrix .bands th{border-bottom:0;padding-top:12px}
.matrix th.grp{background:var(--t);color:var(--ink);font-size:11.5px;font-weight:600;padding:4px 6px;border-radius:6px 6px 0 0;box-shadow:inset 0 3px 0 var(--c);white-space:nowrap}
.matrix .gs{border-left:6px solid var(--card)}
.matrix th.rot{height:132px;vertical-align:bottom;padding:6px 0 8px;width:32px;min-width:32px;background:var(--t)}
.matrix th.rot a{color:var(--ink)}
.matrix th.rot span{writing-mode:vertical-rl;transform:rotate(180deg);font:12px ui-monospace,SFMono-Regular,Menlo,monospace;white-space:nowrap}
.matrix th.lab{text-align:left;padding:9px 14px;width:250px;min-width:250px;max-width:250px;position:sticky;left:0;z-index:2;background:var(--card);box-shadow:1px 0 0 var(--line)}
.matrix th.lab .sl{display:block;font-weight:600;color:var(--ink);font-size:13.5px}
.matrix th.lab small{display:block;color:var(--muted);font-weight:400;font-size:11.5px}
.matrix th.lab code{display:block;color:var(--faint);font-size:11px;margin-top:1px}
.matrix th.corner{vertical-align:bottom;font-weight:600;color:var(--ink)}
.matrix .num{text-align:right;padding:0 12px 0 6px;font-variant-numeric:tabular-nums;color:var(--ink);font-weight:600;width:44px}
.matrix thead .num{font-weight:500;color:var(--muted);vertical-align:bottom;padding-bottom:8px;font-size:11.5px;line-height:1.2}
.matrix td.on i{display:inline-block;width:12px;height:12px;border-radius:50%;background:#374151}
.matrix td.off b{display:inline-block;width:8px;height:2px;border-radius:1px;background:#d1d5db;vertical-align:middle}
.matrix td.on,.matrix td.off{width:32px;min-width:32px}
.matrix tbody tr:hover>*{background:var(--pale)}
.matrix tbody tr.full>th.lab .sl::after{content:"reference";margin-left:8px;font-size:10.5px;font-weight:600;color:var(--accent);background:var(--pale);border-radius:999px;padding:1px 7px;vertical-align:1px}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12.5px;color:var(--muted);margin:10px 2px 0}
.legend span{display:inline-flex;align-items:center;gap:6px}
.legend i{display:inline-block;width:12px;height:12px;border-radius:50%;background:#374151}
.legend b{display:inline-block;width:8px;height:2px;background:#d1d5db}
.hint{display:none;font-size:12px;color:var(--faint);margin:6px 2px 0}
@media(max-width:1100px){.hint{display:block}}
/* what else changes */
.changes{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,270px),1fr));gap:12px;list-style:none;margin:0;padding:0}
.changes li{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;box-shadow:var(--shadow);font-size:13.5px;color:#374151}
.changes li b{display:block;color:var(--ink);font-size:14px;margin-bottom:4px}
.changes code{background:var(--fill);border-radius:4px;padding:0 3px}
/* tool reference */
.tgroup{margin-top:22px}
.tgroup h3{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 10px;font-size:14px;font-weight:500}
.tgroup h3 .pill{font-size:13px;padding:3px 12px 3px 9px}
.tool{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--c);border-radius:12px;padding:14px 18px 14px;margin:0 0 10px;box-shadow:var(--shadow);scroll-margin-top:12px}
.tool:target{border-color:var(--accent);border-left-color:var(--c);box-shadow:0 0 0 3px var(--pale)}
.tool header{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.tool h4{margin:0;font-size:15.5px}.tool h4 code{font-size:15px;font-weight:600}
.tool .plain{margin:6px 0 6px;max-width:92ch}
.offin{margin:0 0 10px;display:flex;flex-wrap:wrap;gap:4px;align-items:center;font-size:12.5px}
.avail{color:var(--muted);margin-right:2px}.avail.always{color:var(--ink);background:var(--fill);border-radius:999px;padding:1px 9px}
.chip{background:var(--fill);border-radius:999px;padding:1px 9px;color:#374151;white-space:nowrap}
.scroll{overflow-x:auto}
.args{border-collapse:collapse;width:100%;font-size:13px}
.args th{font-size:11.5px;color:var(--faint);font-weight:600;text-align:left;padding:4px 10px 4px 0;border-bottom:1px solid var(--line)}
.args td{padding:7px 10px 7px 0;border-bottom:1px solid var(--line);vertical-align:top;color:#374151}
.args tr:last-child td{border-bottom:0}
.args td:first-child{white-space:nowrap;color:var(--ink)}.args td:nth-child(2){white-space:nowrap;width:70px}
.opt{font-size:11px;color:var(--faint);margin-left:4px}
details{margin-top:8px}summary{cursor:pointer;color:var(--accent);font-size:13px;font-weight:500}
pre{white-space:pre-wrap;font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--fill);border-radius:8px;padding:10px 12px;margin:6px 0 0;color:#1f2937}
footer{margin-top:40px;font-size:12px;color:var(--faint)}
@media(max-width:800px){.matrix th.lab{width:190px;min-width:190px;max-width:190px;padding:8px 10px}}
</style></head><body><main>
<div class="top"><h1>Agent tools and ablations</h1><span class="ver">{version}</span></div>
<p class="lede">The detour agent's {n} tools, what each one does, and which setups switch them on or off. Generated from the code
by <code>docs/tools/build_tools_page.py</code> on {today}: descriptions and arguments are the text the model sees.</p>
<div class="facts"><div><b>{n}</b><span>tools</span></div><div><b>{ngroups}</b><span>groups</span></div><div><b>{nsetups}</b><span>setups run</span></div><div><b>{ncore}</b><span>core tools in every run</span></div></div>
<nav class="toc"><a href="#groups">Tool groups</a><a href="#matrix">Which setup has which tool</a><a href="#changes">What else changes</a><a href="#tools">Every tool</a></nav>

<section id="groups">
<h2>Tool groups</h2>
<p class="sub">Ablations switch whole groups off (<code>--without</code>) or keep only some (<code>--only</code>). The two core tools are in every run.</p>
{groups}
</section>

<section id="matrix">
<h2>Which setup has which tool</h2>
<p class="sub">The nine setups run on the practice15 people so far. ● on, &ndash; off; the command is under each setup's name. No setup checks
the answer on submission (since 12 Dec 2026; batches before then enforced budget, fixed times and places where the tools allowed):
the agent submits once and everything is measured afterwards, in every setup the same way.</p>
<div class="mwrap">{matrix}</div>
<div class="legend"><span><i></i>tool on</span><span><b></b>tool off</span></div>
<p class="hint">Scroll the grid sideways to see every tool; the setup names stay put.</p>
</section>

<section id="changes">
<h2>What else changes when a group is off</h2>
<p class="sub">Switching a group off changes more than the tool list.</p>
<ul class="changes">
<li><b>The system prompt</b> (<code>agent/prompts/system.md</code>) is written for the tools present: it names only those tools, and without
routing says the agent describes routes; without layers, that it has no map data; without research, that it cites studies it knows.
It always tells the agent that no score (or street feature) is good or bad in itself: with research, it takes each score's direction from
<code>evidence_for_outcome</code> and judges mixed or conditional directions from the scenario; without, it judges direction from the
scenario. Either way it says in <code>why</code> which way it chose.</li>
<li><b>final_answer's format</b>with routing a suggestion names a route id; without it, the route is described (<code>mode</code>, <code>via</code> points,
<code>board_stop</code>/<code>alight_stop</code>) and built after submission. With layers, stops are place ids and the answer quotes scores; without them, stops are
a name and [lat, lon] and there are no scores. With research, evidence is link ids; without it, citations. The exact text per setup is under
<a href="#final_answer">final_answer</a>.</li>
<li><b>Nothing is checked on submission</b>in any setup: the agent submits once, and final_answer only says "Submitted.". The answer's shape is a
strict JSON schema the API enforces. After the run, a suggestion whose route can't be built, is unknown, covers only part of the trip or is the
trip's usual route (same streets and rides, whatever its id; stops alone are not a change) is recorded as failed with its reason; the others are
measured on budget, fixed times, stops on the route and open, and evidence (<code>agent/checks.py</code>).</li>
<li><b>walk_route and bike_route</b>lose <code>prefer</code>, <code>avoid</code> and <code>avoid_above</code> without the layers (they route by the scores).</li>
<li><b>bike_route</b>is given only to people with a trip recorded as bike, and only those trips can be cycled. Without routing, a
bike route is described by the points to ride through, like a walk. A change that leaves the bike where a later bike trip needs it is recorded as failed; walk_route and transit_route warn about it.</li>
</ul>
</section>

<section id="tools">
<h2>Every tool</h2>
<p class="sub">Grouped as above. Each card gives the plain-language purpose, the setups it is off in, its arguments, and the description the model sees.</p>
{cards}
</section>
<footer>{version} &middot; generated {today}</footer>
</main></body></html>"""


def main():
    OUT.write_text(PAGE.replace("{version}", VERSION).replace("{n}", str(len(REGISTRY))).replace("{today}", f"{date.today():%d %b %Y}")
                   .replace("{ngroups}", str(len(GROUP_ORDER))).replace("{nsetups}", str(len(SETUPS))).replace("{ncore}", str(len(CORE)))
                   .replace("{groups}", group_cards()).replace("{matrix}", matrix()).replace("{cards}", cards_by_group()))
    print(f"{OUT.relative_to(ROOT)}: {len(REGISTRY)} tools, {len(SETUPS)} setups")


if __name__ == "__main__":
    main()
