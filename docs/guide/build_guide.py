"""Write docs/guide/index.html: one front door to Sidestep for someone new to it.

Tabs: Start here (what it is, how a suggestion is made), People & routes (the eval map), Goals & scenarios
(the outcomes viewer), The agent (architecture + tools), Street data (layer pages), Research, Results
(ablation comparison on the practice set), Results: 40 people (the eval40 comparison over three sessions, with
extra charts), Findings (docs/results/), Assumptions. Most tabs show an existing page of the repo in a frame, with a short
plain-words intro above it, so the guide stays current as those pages are rebuilt.

Usage: python3 -I docs/guide/build_guide.py  -> docs/guide/index.html
"""
import html
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
VERSION = "v2.4"

# (id, tab label, title, intro html, page path relative to the repo, how to build it if missing)
TABS = [
    ("people", "People & routes", "Forty Cambridge commuters and their weekday",
     "<p>Each of the 40 evaluation people is synthetic: a realistic Cambridge resident built from census and "
     "travel-survey data, who lives and works in Cambridge and walks, bikes or takes transit. Click <b>All "
     "routes</b>, pick someone, and press <b>Play</b> to watch their day. Their card shows the goal and scenario "
     "the agent will work on.</p>",
     "data/out/eval40/map_eval40.html", ".venv/bin/python -I eval40/build_map40.py"),
    ("goals", "Goals & scenarios", "What a detour is meant to improve",
     "<p>Goals come from the WHO's quality-of-life survey (WHOQOL-Combi): 5 areas, 27 subareas, 41 personal "
     "outcomes. Each outcome has a <b>scenario</b>: a person, what they want, and what stands in the way. Browse "
     "like ImpactBench: area, then subarea, then outcome; click a scenario to see who it is matched to.</p>",
     "docs/outcomes/viewer.html", "python3 -I docs/outcomes/build_viewer.py"),
    ("outcomes", "Outcome list", "Every outcome on one page",
     "<p>The full list of 41 personal outcomes as a reference table: area, subarea, the outcome, what its source "
     "question asks about, and where it comes from (a WHOQOL-Combi question, an added part of the same facet, or a "
     "replacement). Below them, every scenario with who it is matched to, and the questions that were cut.</p>",
     "docs/outcomes/personal-outcomes.html", "python3 -I docs/outcomes/build_outcomes_html.py"),
    ("agent", "The agent", "How a suggestion gets made",
     "<p>The detour agent is a language model with tools. It reads one person's profile, looks up research on "
     "their goal, makes candidate routes, scores them on the street data, and submits at most a few small "
     "changes. After the run, code measures every suggestion: "
     "does it keep the 10-minute budget, arrive on time, and stop only at places that are open? The diagram below shows the parts; the <b>Tools</b> tab lists every tool and which experiments "
     "switch it off.</p>",
     "docs/agent-architecture.html", None),
    ("tools", "Tools & ablations", "Every tool the agent can call",
     "<p>14 tools in five groups: <b>core</b> (read the profile, submit), <b>routing</b> (make and time "
     "walking, transit and bike routes), <b>layers</b> (street scores and places), <b>research</b> (the evidence collection) and "
     "<b>sun and time</b>. The ablations rerun the agent with groups switched off, to see what each one "
     "contributes.</p>",
     "docs/tools/index.html", "python3 -I docs/tools/build_tools_page.py"),
    ("data", "Street data", "What every street is scored on",
     "<p>Cambridge's walkable network is cut into ~50 m pieces, and each piece gets 15 scores from 0 to 1: "
     "quietness, lighting, tree canopy, shopfronts, green, traffic safety, sun, water, people, birdsong, air, "
     "history, dogs, culture and local businesses. Each is modelled from city and open data; each page explains "
     "how, with its caveats.</p>",
     "docs/layers/index.html", None),
    ("research", "Research", "Why a feature should help a goal",
     "<p>A review of 125 papers links city features (parks, the river, quiet streets, talking to strangers, "
     "...) to the 41 outcomes, with how strong the evidence is and what dose was studied. The agent cites these "
     "links.</p>",
     "docs/review/feature_map.html", None),
    ("results", "Results", "What the practice runs show",
     "<p>The agent was run on 15 practice people (kept apart from the 40) in nine setups: the full agent; "
     "without routing, without layers, without research; only routing, only layers, only research, only sun and "
     "time; and no tools. All nine use the current agent (12 Dec). Compare rule-keeping, places, citations and cost; "
     "click a dot to open that suggestion's review page. With 15 people and one run each, only large differences "
     "mean anything.</p>",
     "runs/practice15/compare-2026-12-12.html", ".venv/bin/python agent/summarize_runs.py runs/practice15 --ref 2026-12-12_full-agent --html runs/practice15/compare-2026-12-12.html"),
    ("results40", "Results: 40 people", "The evaluation runs: 40 people, 8 setups, three sessions",
     "<p>The real evaluation: the 40 people of the <b>People &amp; routes</b> tab, in eight setups (the full agent; "
     "without routing, layers or research; only routing, layers or research; no tools), each run three times "
     "(960 runs). Each setup is pooled over the three sessions. Two extra tabs "
     "show <b>More charts</b> (primary scores, every score on a common footing, what the agent asked the "
     "router for, trade-offs, papers) and <b>Findings</b>.</p>",
     "runs/eval40/compare-all-sessions-plus.html", "<python with scipy> docs/results/build_eval40_extra.py"),
    ("findings", "Findings", "What the runs show, stated simply",
     "<p>Everything the 960 evaluation runs tell us about the system, the routes, the ablations and how much "
     "results move between sessions, one plain statement at a time. Each is tagged <b>Solid</b>, <b>Likely</b>, "
     "<b>Tentative</b> or <b>By design</b>, and the last section lists what we cannot claim.</p>",
     "docs/results/findings.html", "<python with scipy> docs/results/build_eval40_extra.py"),
    ("pipeline", "How the data was built", "From census tables to a synthetic city",
     "<p>How the 300 synthetic people, their days and their routes were produced, step by step, and which "
     "public datasets each step uses.</p>",
     "docs/pipeline_diagrams.html", None),
]

START = """
<section class="hero">
  <div class="hero-text">
    <div class="eyebrow"><svg class="mark" viewBox="0 0 40 60" aria-hidden="true"><path d="M20 54V6" class="m1"/><path d="M20 36C20 26 34 26 34 18C34 10 20 10 20 6" class="m2"/><circle cx="20" cy="6" r="3.4"/><circle cx="20" cy="54" r="3.4"/></svg>Sidestep</div>
    <h1>One small detour,<br>a slightly better day.</h1>
    <p class="lede">An AI agent that looks at someone's everyday commute in Cambridge and suggests one small change, a few minutes at most: a street under trees, a pause by the river, a walk past a café where they might see the same faces each week.</p>
    <div class="stats">
      <div><b>40</b><span>commuters</span></div><div><b>41</b><span>wellbeing outcomes</span></div>
      <div><b>15</b><span>street scores</span></div><div><b>14</b><span>agent tools</span></div><div><b>125</b><span>research papers</span></div>
    </div>
  </div>
  <svg class="route" viewBox="0 0 420 360" aria-hidden="true">
    <defs><linearGradient id="fadeL" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#cfd5dc"/><stop offset="1" stop-color="#cfd5dc" stop-opacity=".3"/></linearGradient></defs>
    <circle cx="300" cy="150" r="62" fill="#93cba2" opacity=".45"/><circle cx="318" cy="132" r="30" fill="#93cba2" opacity=".55"/>
    <path d="M250 250 C300 240 360 270 410 255 L410 300 C360 312 300 290 250 300Z" fill="#93b6df" opacity=".55"/>
    <circle cx="130" cy="110" r="16" fill="#eec872" opacity=".8"/>
    <path d="M200 340 V20" stroke="#d3d9e0" stroke-width="10" stroke-linecap="round" fill="none"/>
    <path d="M200 285 C200 255 285 245 300 205 C315 165 290 120 250 100 C220 85 200 75 200 45" stroke="#1d8bc0" stroke-width="7" stroke-linecap="round" fill="none" stroke-dasharray="1 0"/>
    <circle cx="200" cy="320" r="11" fill="#46566b"/><text x="222" y="325" class="rl">Home</text>
    <circle cx="200" cy="30" r="11" fill="#46566b"/><text x="222" y="35" class="rl">Work</text>
    <text x="345" y="172" class="rl small">park</text><text x="345" y="292" class="rl small">river</text><text x="150" y="114" class="rl small">café</text>
    <text x="228" y="206" class="rl small blue">+6 min</text>
  </svg>
</section>

<section class="block film">
  <h2>Watch the demo</h2>
  <video controls playsinline preload="metadata" poster="../../media/sidestep-demo-poster.jpg">
    <source src="../../media/sidestep-demo.mp4" type="video/mp4">
    <a href="https://sidestep.life/">Watch the demo at sidestep.life</a>
  </video>
  <p class="filmnote">1 min 38 s · Also at <a href="https://sidestep.life/">sidestep.life</a> · <a href="https://docs.google.com/forms/d/e/1FAIpQLScfbYk5HilOb_c48KoT1BLojRXbfjHZQZgsackn2aex9VzfsQ/viewform">Sign up for the user study →</a></p>
</section>

<section class="block">
  <h2>How a suggestion is made</h2>
  <ol class="steps">
    <li style="--c:#46566b"><i>1</i><b>A person</b><span>A synthetic Cambridge commuter and their weekday of trips</span></li>
    <li style="--c:#bba7da"><i>2</i><b>A goal</b><span>One wellbeing outcome and scenario, like "feel less alone"</span></li>
    <li style="--c:#eec872"><i>3</i><b>Evidence</b><span>What research says helps that goal, and at what dose</span></li>
    <li style="--c:#93b6df"><i>4</i><b>Candidates</b><span>Routes, stops and timings on real streets and timetables</span></li>
    <li style="--c:#93cba2"><i>5</i><b>Scores</b><span>Each candidate measured on 15 street scores</span></li>
    <li style="--c:#eba08c"><i>6</i><b>Checks</b><span>Within 10 minutes, on time, stops open and on the way</span></li>
    <li style="--c:#1d8bc0"><i>7</i><b>Suggestion</b><span>A short, warm message with its reasoning and caveats</span></li>
  </ol>
</section>

<section class="block">
  <h2>Explore</h2>
  <div class="cards">
    <a class="card" href="#people" style="--c:#93b6df"><b>People &amp; routes</b><span>40 commuters, their weekday on a map, and the goal each one is matched to</span><em>Open map →</em></a>
    <a class="card" href="#goals" style="--c:#bba7da"><b>Goals &amp; scenarios</b><span>5 areas, 27 subareas and 41 outcomes, each with a scenario</span><em>Browse goals →</em></a>
    <a class="card" href="#agent" style="--c:#93cba2"><b>The agent</b><span>How it reasons, which tools it calls, and how its answers are measured</span><em>See how it works →</em></a>
    <a class="card" href="#results" style="--c:#eba08c"><b>Results</b><span>Practice runs and ablations: what each group of tools contributes</span><em>Read results →</em></a>
  </div>
</section>

<section class="block glossary">
  <h2>Words you'll see</h2>
  <dl>
    <dt>Synthetic person</dt><dd>A made-up but statistically realistic resident, built from census data (ACS, LODES) and the national travel survey (NHTS). No real person is modelled.</dd>
    <dt>Evaluation 40 · practice 15</dt><dd>The 40 people the agent was evaluated on, and 15 others used to try the agent without looking at the 40.</dd>
    <dt>Outcome</dt><dd>One part of quality of life, from the WHO's WHOQOL-Combi survey, written as what a person experiences: "Sleeps well and feels rested".</dd>
    <dt>Scenario · sub-goal</dt><dd>A two-sentence situation for a person, and what they'd say they want, in their own words.</dd>
    <dt>Detour budget</dt><dd>How many extra minutes a change may cost: 10 minutes for everyone, for now.</dd>
    <dt>Road score</dt><dd>A 0–1 value for each ~50 m of street on one quality (quietness, tree canopy, ...). Modelled, not measured.</dd>
    <dt>Ablation</dt><dd>Rerunning the agent with some tools switched off, to see what those tools contribute.</dd>
  </dl>
  <p class="note">The other tabs show each page in a frame. Each has an "Open on its own" link.</p>
</section>
"""


def md_to_html(text):
    """Enough Markdown for ASSUMPTIONS.md: headings, bullets (with continuation lines), bold, code, links, paragraphs."""
    def inline(s):
        s = html.escape(s, quote=False)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
        return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    out, para, items = [], [], []

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>"); para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items) + "</ul>"); items.clear()
    for line in text.splitlines():
        if m := re.match(r"(#{1,3}) (.*)", line):
            flush(); n = len(m.group(1)) + 1; out.append(f"<h{n}>{inline(m.group(2))}</h{n}>")
        elif line.startswith("- "):
            if para: flush()
            items.append(line[2:])
        elif line.startswith("  ") and items:
            items[-1] += " " + line.strip()
        elif not line.strip():
            flush()
        else:
            if items: flush()
            para.append(line.strip())
    flush()
    return "\n".join(out)


def main():
    rel = lambda p: "../../" + p
    nav = ['<a href="#start" data-tab="start">Start here</a>'] + \
          [f'<a href="#{t[0]}" data-tab="{t[0]}">{t[1]}</a>' for t in TABS] + \
          ['<a href="#assumptions" data-tab="assumptions">Assumptions</a>']
    panes = [f'<section class="pane" id="pane-start">{START}</section>']
    for tid, label, title, intro, path, build in TABS:
        exists = (REPO / path).exists()
        missing = "" if exists else (f'<p class="warn">This page isn\'t built on this computer yet. From the repo folder run '
                                     f'<code>{html.escape(build or "(see the README)")}</code>.</p>')
        panes.append(f'''<section class="pane framed" id="pane-{tid}">
  <header class="intro"><div><h2>{title}</h2>{intro}{missing}</div>
    <a class="open" href="{rel(path)}" target="_blank" rel="noopener">Open on its own ↗</a></header>
  <iframe data-src="{rel(path)}" title="{html.escape(label)}"></iframe>
</section>''')
    amd = REPO / "docs/ASSUMPTIONS.md"
    panes.append(f'<section class="pane" id="pane-assumptions"><div class="prose">'
                 f'{md_to_html(amd.read_text()) if amd.exists() else "<p>docs/ASSUMPTIONS.md not found.</p>"}</div></section>')
    page = TEMPLATE.replace("__NAV__", "".join(nav)).replace("__PANES__", "\n".join(panes)).replace("__VERSION__", VERSION)
    (HERE / "index.html").write_text(page)
    print(f"{len(TABS) + 2} tabs -> docs/guide/index.html ({VERSION}); missing pages: "
          f"{[t[4] for t in TABS if not (REPO / t[4]).exists()] or 'none'}")


TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sidestep Guide</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>
:root{color-scheme:light;--bg:#f6f7f9;--panel:#fff;--ink:#17202b;--muted:#5b6675;--line:#dde2e8;--soft:#eef1f4;--accent:#1f5f8b}
*{box-sizing:border-box;min-width:0}
html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);font:15px/1.55 Inter,system-ui,sans-serif}
.top{position:sticky;top:0;z-index:5;background:var(--panel);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:18px;padding:0 20px;height:56px}
.brand{font-weight:700;font-size:17px;white-space:nowrap}
nav{display:flex;gap:1px;overflow-x:auto;scrollbar-width:none;flex:1;min-width:0}
nav a{padding:8px 9px;border-radius:8px;color:var(--muted);text-decoration:none;white-space:nowrap;font-size:13.5px;flex:none}
nav a:hover{background:var(--soft);color:var(--ink)}
nav a[aria-current=page]{background:var(--ink);color:#fff}
.ver{font-size:12px;color:var(--muted)}
.pane{display:none}.pane.on{display:block}
.pane.framed.on{display:flex;flex-direction:column;height:calc(100vh - 56px)}
.intro{display:flex;justify-content:space-between;gap:20px;align-items:flex-start;padding:14px 20px;background:var(--panel);border-bottom:1px solid var(--line)}
.intro h2{margin:0 0 4px;font-size:18px}.intro p{margin:0;color:var(--muted);max-width:90ch}
.open{white-space:nowrap;font-size:13px;color:var(--accent);text-decoration:none;padding-top:2px}
.warn{color:#8a5a06!important;margin-top:6px!important}
iframe{flex:1;width:100%;border:0;background:#fff}
.hero,.block,.prose{max-width:1120px;margin:0 auto;padding:0 28px}
#pane-start{background:#fafafa;min-height:calc(100vh - 56px);padding-bottom:56px}
.hero{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr);gap:40px;align-items:center;padding-top:56px;padding-bottom:28px}
.eyebrow{display:flex;align-items:center;gap:10px;font-weight:600;font-size:15px;color:var(--muted)}
.mark{width:18px;height:27px}.mark .m1{stroke:#46566b;stroke-width:5;stroke-linecap:round;fill:none}.mark .m2{stroke:#1d8bc0;stroke-width:5;stroke-linecap:round;fill:none}.mark circle{fill:#46566b}
.hero h1{font-size:clamp(34px,4.4vw,52px);line-height:1.06;letter-spacing:-.025em;margin:16px 0 16px;text-wrap:balance}
.lede{font-size:17.5px;color:var(--muted);max-width:58ch;margin:0}
.stats{display:grid;grid-template-columns:repeat(5,auto);justify-content:start;gap:8px;margin-top:28px}
.stats div{background:#fff;border:1px solid var(--line);border-radius:12px;padding:9px 13px;display:flex;flex-direction:column}
.stats b{font-size:24px;letter-spacing:-.02em;line-height:1.1}.stats span{font-size:12.5px;color:var(--muted);white-space:nowrap}
.route{width:100%;max-width:420px;justify-self:center}
.route .rl{font:600 15px Inter,system-ui,sans-serif;fill:#46566b}.route .rl.small{font-size:12.5px;font-weight:500;fill:#5b6675}.route .rl.blue{fill:#1d8bc0;font-weight:600}
.block{margin-top:36px}.block h2{font-size:20px;letter-spacing:-.01em;margin:0 0 14px}
.steps{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:10px;position:relative}
.steps::before{content:"";position:absolute;left:24px;right:24px;top:22px;height:2px;background:linear-gradient(90deg,#cfd5dc,#1d8bc0)}
.steps li{position:relative;display:flex;flex-direction:column;gap:4px}
.steps i{font-style:normal;width:44px;height:44px;border-radius:50%;background:#fff;border:3px solid var(--c);display:grid;place-items:center;font-weight:700;font-size:15px;margin-bottom:8px;position:relative}
.steps b{font-size:15px}.steps span{font-size:13px;color:var(--muted);line-height:1.45}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
.card{display:flex;flex-direction:column;gap:6px;padding:18px 18px 16px;border-radius:14px;background:#fff;border:1px solid var(--line);text-decoration:none;color:var(--ink);box-shadow:0 1px 2px rgba(17,24,39,.05);border-top:5px solid var(--c);transition:transform .2s,box-shadow .2s}
.card:hover{transform:translateY(-2px);box-shadow:0 8px 20px rgba(17,24,39,.08)}
.card b{font-size:16px}.card span{font-size:13.5px;color:var(--muted);flex:1}.card em{font-style:normal;font-size:13px;font-weight:600;color:var(--accent);margin-top:6px}
.glossary dl{display:grid;grid-template-columns:minmax(150px,230px) 1fr;gap:10px 22px;margin:0;background:#fff;border:1px solid var(--line);border-radius:14px;padding:20px 22px}
.glossary dt{font-weight:600}.glossary dd{margin:0;color:var(--muted)}
.prose{padding-bottom:48px}.prose h2{font-size:20px;margin:28px 0 8px}.prose h3{font-size:16px;margin:20px 0 6px}
.prose li{margin:4px 0}.prose code{font-size:13px;background:var(--soft);padding:1px 4px;border-radius:4px}
.note{color:var(--muted);font-size:13.5px;margin-top:14px}
.film video{display:block;width:100%;aspect-ratio:16/9;border-radius:14px;border:1px solid var(--line);background:#e9ecef}
.filmnote{margin:10px 0 0;font-size:13.5px;color:var(--muted)}.filmnote a{color:var(--accent);text-decoration:none;font-weight:500}.filmnote a:hover{text-decoration:underline}
@media(max-width:980px){.steps{grid-template-columns:repeat(2,minmax(0,1fr))}.steps::before{display:none}.cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:720px){.stats{grid-template-columns:repeat(3,auto)}.hero{grid-template-columns:1fr}.route{max-width:280px}.cards{grid-template-columns:1fr}.glossary dl{grid-template-columns:1fr}}
#pane-assumptions .prose{padding-top:28px}
@media(max-width:700px){.prose dl{grid-template-columns:1fr}.intro{flex-direction:column}.brand{display:none}}
</style></head><body>
<header class="top"><span class="brand">Sidestep</span><nav aria-label="Sections">__NAV__</nav><span class="ver">__VERSION__</span></header>
<main>__PANES__</main>
<script>
{
const show=()=>{
  const id=(location.hash.slice(1)||'start');
  const pane=document.getElementById('pane-'+id)||document.getElementById('pane-start');
  document.querySelectorAll('.pane').forEach(p=>p.classList.toggle('on',p===pane));
  document.querySelectorAll('nav a').forEach(a=>{ if(a.dataset.tab===pane.id.slice(5)) a.setAttribute('aria-current','page'); else a.removeAttribute('aria-current'); });
  const f=pane.querySelector('iframe[data-src]'); if(f&&!f.src) f.src=f.dataset.src;   // load each page on first visit
  if(id) document.querySelector('nav a[aria-current]')?.scrollIntoView({inline:'nearest',block:'nearest'});
  window.scrollTo(0,0);
};
addEventListener('hashchange',show); show();
}
</script></body></html>
"""

if __name__ == "__main__":
    main()
