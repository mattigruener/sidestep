"""Shared look and layout of the data-layer pages: docs/layers/index.html, the 15 score pages and _template.html.

What it writes (everything else on the pages is hand-written and left alone):
  * the shared CSS in <head>, between the layers-style markers (identical in every page)
  * the top bar with the breadcrumb and the visible version stamp (STAMP)
  * the "How to read the score" card in each page header: the map colour ramp, its end words and ticks, and the
    scale sentence, all from data/out/scores/scores_meta.json
  * the small "on this tab" contents row at the top of the Details tab, and ids on its section headings
  * the whole of index.html (the overview of the 15 scores), from scores_meta.json plus the short texts below

The first run also converted the old header (<nav> + <h1> with <small>) into the new hero markup and wrapped the
dataset cards in a grid; later runs find the new markup and only refresh the generated parts.
The Summary tab is written by build_summaries.py; run both after changing anything:

    python3 docs/layers/build_layout.py && python3 docs/layers/build_summaries.py      (standard library only)
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCORES = HERE.parent.parent / "data/out/scores"
STAMP = "restyle v1.1"
FONT = "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"

# ---------------------------------------------------------------- short texts for the overview (index.html)
MEASURES = {
    "noise": "How loud traffic and rail noise is at the sidewalk on a weekday.",
    "lighting": "Whether the sidewalk is within reach of a street or park light after dark.",
    "canopy": "How much of a 20 m band around the walk is under tree crowns (2024 canopy map).",
    "frontage": "What you walk past: shopfronts and restaurants, or homes, parking and blank walls.",
    "green": "Walking in green (parks, open space, leafy streets) rather than next to it.",
    "safety": "How exposed you are to motor traffic: the crash record and the type of street.",
    "sun": "How much direct sunlight reaches the segment on a clear day.",
    "water": "How close the river or a pond is, and whether you can see it.",
    "people": "How many people walk past each hour on a weekday.",
    "birdsong": "How much songbird song you are likely to hear in spring and early summer.",
    "air": "How much NO2 nearby traffic, buses and diesel trains add to the air.",
    "history": "Named historic sites beside the sidewalk, and the share of old buildings.",
    "dogs": "The chance of meeting at least one dog in 5 minutes of walking.",
    "culture": "Public art, libraries, venues and other cultural places you pass.",
    "local": "Independent, locally owned shops, cafés and restaurants you pass.",
}

CSS = """
/* Shared look of the data-layer pages, written by build_layout.py: edit it there, not here.
   Matches docs/guide and docs/outcomes/viewer.html: Inter, #fafafa ground, white cards, one blue. Light only. */
:root{color-scheme:light;--bg:#fafafa;--panel:#fff;--fg:#111827;--ink:#111827;--body:#374151;--muted:#6b7280;--faint:#9ca3af;
  --line:#e5e7eb;--band:#f3f4f6;--soft:#f3f4f6;--accent:#1d8bc0;--accent-ink:#0f6a96;--pale:#eef7fb;
  --shadow:0 1px 2px rgba(17,24,39,.06);--mono:ui-monospace,SFMono-Regular,Menlo,monospace}
*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;-webkit-font-smoothing:antialiased}
a{color:var(--accent-ink);text-underline-offset:2px}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
/* top bar: breadcrumb and version stamp */
.bar{position:sticky;top:0;z-index:5;background:var(--band);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:2px;
  padding:8px clamp(12px,3vw,28px);font-size:13.5px;flex-wrap:wrap}
.bar a{color:var(--muted);text-decoration:none;padding:3px 8px;border-radius:8px}.bar a:hover{background:#e7e9ec;color:var(--ink)}
.bar .sep{color:var(--faint);padding:0 1px}.bar b{font-weight:600;padding:3px 8px}
.bar .ver{margin-left:auto;font-size:12px;color:var(--faint);white-space:nowrap}
main{max-width:1120px;margin:0 auto;padding:clamp(18px,3vw,32px) clamp(16px,3vw,28px) 72px}
/* page header: meaning first, how to read the scale beside it */
.hero{display:grid;grid-template-columns:minmax(0,1fr) 330px;gap:20px 32px;align-items:start}
.eyebrow{margin:0 0 6px;font-size:13px;font-weight:500;color:var(--muted)}
.eyebrow code{background:none;padding:0}
h1{font-size:clamp(26px,3.2vw,34px);line-height:1.12;letter-spacing:-.02em;margin:0 0 10px;font-weight:700}
h1 small{font-size:15px;color:var(--muted);font-weight:400;letter-spacing:0}
.lede{font-size:16.5px;line-height:1.6;color:var(--body);max-width:70ch;margin:0}
.lede b{color:var(--ink);font-weight:600}
.facts{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 0}
.fact{background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:2px 11px;font-size:12.5px;color:var(--body)}
.fact:first-child{background:var(--pale);border-color:#d3e9f4;color:var(--accent-ink);font-weight:500}
.scale{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;box-shadow:var(--shadow)}
.scale h2{font-size:13px;font-weight:600;color:var(--muted);margin:0 0 10px;letter-spacing:0}
.ends{display:flex;justify-content:space-between;gap:12px;font-size:14px;font-weight:600;margin-bottom:6px}
.ends span:last-child{text-align:right}.ends small{font-weight:500;color:var(--muted);font-size:12px}
.ramp{height:12px;border-radius:4px}
.ticks{position:relative;height:18px;margin-top:4px;font-size:12px;color:var(--muted)}
.ticks span{position:absolute;top:0;white-space:nowrap;transform:translateX(-50%)}
.ticks span.l{transform:none}.ticks span.r{transform:translateX(-100%)}
.scale p{font-size:13.5px;line-height:1.5;margin:10px 0 0;color:var(--body)}
.scale .when{font-size:12.5px;color:var(--muted);border-top:1px solid var(--line);padding-top:10px;margin-top:12px}
.when b{color:var(--ink);font-weight:600}
@media(max-width:860px){.hero{grid-template-columns:minmax(0,1fr)}
  .scale{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0 22px;align-items:start;padding:14px 16px}
  .scale h2{grid-column:1/-1}.scale>p{grid-column:2;grid-row:2/4;margin:0}.scale>p.when{grid-row:4/6;align-self:end;border:0;padding:0;margin-top:8px}
  .scale>.ends,.scale>.ramp,.scale>.ticks{grid-column:1}}
@media(max-width:560px){.scale{display:block}.scale>p{margin:10px 0 0}.scale>p.when{border-top:1px solid var(--line);padding-top:10px}}
/* common type */
h2{font-size:20px;letter-spacing:-.01em;margin:40px 0 14px;font-weight:700;scroll-margin-top:64px}
h3{font-size:15.5px;margin:26px 0 6px;color:var(--ink);font-weight:600}
p{max-width:75ch}
.muted{color:var(--muted)}
.mono,code{font-family:var(--mono);font-size:.86em}
code{background:var(--band);border-radius:5px;padding:1px 5px}
pre code{background:none;padding:0}
/* details tab */
.toc{display:flex;flex-wrap:wrap;gap:6px;margin:18px 0 0;font-size:13px}
.toc a{color:var(--body);text-decoration:none;background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:3px 11px}
.toc a:hover{border-color:var(--accent);color:var(--accent-ink)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,400px),1fr));gap:14px;margin:0 0 8px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:0 0 14px;box-shadow:var(--shadow)}
.cards .card{margin:0}
.card h4{margin:0 0 3px;font-size:15.5px;font-weight:600;line-height:1.35}
.card .who{font-size:12.5px;color:var(--muted);line-height:1.45}
.card p{font-size:14px;margin:10px 0 0;color:var(--body)}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 20px;margin:12px 0;box-shadow:var(--shadow)}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:13.5px;background:var(--panel);border:1px solid var(--line);
  border-radius:12px;overflow:hidden;margin:12px 0}
th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);vertical-align:top}
tr:last-child td{border-bottom:0}
th{background:var(--band);font-size:12.5px;color:var(--muted);font-weight:600}
details.code{margin:10px 0;background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden}
details.code>summary{cursor:pointer;padding:9px 14px;color:var(--accent-ink);font-size:13.5px;font-weight:500}
details.code>summary:hover{background:var(--pale)}
details.code pre{margin:0;padding:12px 16px;overflow:auto;font:12.5px/1.55 var(--mono);background:#f9fafb;border-top:1px solid var(--line)}
.caveat{background:#fdf6e7;border:1px solid #f1e0b5;border-left:4px solid #c98a12;border-radius:12px;padding:14px 18px;color:#3d3420;max-width:none}
.caveat li{margin:4px 0}.caveat b{color:#5f4106}
/* pipeline diagrams: drawn white-on-black, shown here as ink on a white card */
.diagram{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0;overflow-x:auto;box-shadow:var(--shadow)}
.diagram svg{display:block;width:100%;height:auto;min-width:900px}
.diagram svg>rect[fill="#000"]{fill:#fff}
.diagram svg text{fill:#111827}
.diagram svg .e,.diagram svg .h{fill:#6b7280}
.diagram svg .box{fill:#fff;stroke:#4b5563}
.diagram svg .ln,.diagram svg .bus{stroke:#4b5563}
.diagram svg .dash,.diagram svg [stroke="#b5b5b5"]{stroke:#9ca3af}
.diagram svg [fill="#fff"]{fill:#4b5563}
.diagram svg a text{fill:#0f6a96}
"""

INDEX_CSS = """
/* overview page */
.intro h1{margin-bottom:8px}
.stats{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0 6px}
.stats div{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:8px 13px;display:flex;flex-direction:column;box-shadow:var(--shadow)}
.stats b{font-size:21px;letter-spacing:-.02em;line-height:1.15}.stats span{font-size:12.5px;color:var(--muted);white-space:nowrap}
.group{margin-top:34px}
.ghead{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:0 0 4px}
.ghead h2{margin:0}.ghead .cnt{font-size:13px;color:var(--muted);background:var(--band);border-radius:8px;padding:2px 9px}
.gsub{color:var(--muted);font-size:14px;margin:0 0 14px}
.periods{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 16px;padding:0;list-style:none}
.periods li{font-size:12.5px;background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:3px 9px;color:var(--body)}
.periods li span{color:var(--muted)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:14px}
.lcard{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;box-shadow:var(--shadow);
  text-decoration:none;color:var(--ink);display:flex;flex-direction:column;gap:9px;transition:border-color .15s,box-shadow .15s}
.lcard:hover{border-color:var(--accent);box-shadow:0 6px 16px rgba(17,24,39,.07)}
.lc-top{display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.lc-top b{font-size:16.5px;letter-spacing:-.01em}
.pill{font-size:12px;color:var(--muted);background:var(--band);border-radius:999px;padding:1px 8px;white-space:nowrap}
.lc-id{font-size:12px;color:var(--muted);margin-top:-8px}
.lc-what{margin:0;font-size:14px;color:var(--body)}
.mini .ends{font-size:12.5px;font-weight:500;color:var(--muted);margin-bottom:4px}
.mini .ramp{height:8px}
.lcard dl{display:grid;grid-template-columns:auto 1fr;gap:3px 12px;margin:0;font-size:13px}
.lcard dt{color:var(--muted)}.lcard dd{margin:0;color:var(--body)}
.lc-cav{margin:0;font-size:12.5px;line-height:1.5;color:var(--muted);border-top:1px solid var(--line);padding-top:9px}
.lc-go{font-size:13px;font-weight:600;color:var(--accent-ink);margin-top:auto}
"""


def style_block(extra=""):
    return (f'<!-- layers-style:start, written by build_layout.py -->\n<link rel="stylesheet" href="{FONT}">\n'
            f"<style>{CSS}{extra}</style>\n<!-- layers-style:end -->")


def bar(label=None):
    crumbs = '<a href="../agent-architecture.html">Agent architecture</a><span class="sep">/</span>'
    crumbs += (f'<a href="index.html">Data layers</a><span class="sep">/</span><b>{label}</b>' if label else "<b>Data layers</b>")
    return (f'<!-- layers-bar:start -->\n<header class="bar"><nav aria-label="Breadcrumb">{crumbs}</nav>'
            f'<span class="ver">{STAMP}</span></header>\n<!-- layers-bar:end -->')


def ramp_css(m):
    cs = m["ramp"]
    return "linear-gradient(90deg," + ",".join(f"{c} {round(100 * i / (len(cs) - 1))}%" for i, c in enumerate(cs)) + ")"


def ends(m, words_only=False):
    lo, hi = (html.escape(e) for e in m["ends"])
    if words_only:
        return f'<div class="ends"><span>{lo}</span><span>{hi}</span></div>'
    return f'<div class="ends"><span><small>0 ·</small> {lo}</span><span>{hi} <small>· 1</small></span></div>'


def ticks(m):
    out = []
    for x, lab in m.get("ticks", []):
        cls = ' class="l"' if x == 0 else ' class="r"' if x == 1 else ""
        out.append(f'<span{cls} style="left:{x * 100:g}%">{html.escape(lab)}</span>')
    return f'<div class="ticks" aria-hidden="true">{"".join(out)}</div>' if out else ""


def periods_text(periods):
    return " · ".join(f"{p['label'].lower()} {p['hours'][0]}–{p['hours'][1]}" for p in periods)


def scale_card(m, periods):
    if m["kind"] == "time_of_day":
        when = f'<b>Six values a day</b>, one per weekday period: {periods_text(periods)}.'
    else:
        when = "<b>One value per segment</b>, the same all day."
    return (f'<!-- layers-scale:start -->\n<aside class="scale" aria-label="How to read the score">'
            f'<h2>How to read the score</h2>{ends(m)}<div class="ramp" style="background:{ramp_css(m)}" '
            f'role="img" aria-label="Map colours from {html.escape(m["ends"][0])} (0) to {html.escape(m["ends"][1])} (1)"></div>'
            f'{ticks(m)}<p>{html.escape(m["scale"])}</p><p class="when">{when}</p></aside>\n<!-- layers-scale:end -->')


def replace_marked(t, name, block):
    a, b = f"<!-- {name}:start", f"<!-- {name}:end -->"
    i, j = t.index(a), t.index(b) + len(b)
    return t[:i] + block + t[j:]


def slug(s):
    return "d-" + re.sub(r"[^a-z0-9]+", "-", re.sub(r"<[^>]+>", "", html.unescape(s)).lower()).strip("-")


def wrap_cards(t):
    """Put the run of dataset cards in the Datasets section into one grid (once)."""
    m = re.search(r"<h2[^>]*>Datasets</h2>\n", t)
    if not m:
        return t
    stop = t.find("<h2", m.end())
    i = t.find('<div class="card">', m.end(), stop)
    if i < 0 or '<div class="cards">' in t[m.end():stop]:
        return t
    end = i
    while True:
        k = end
        while k < stop and t[k] in " \n":
            k += 1
        if not t.startswith('<div class="card">', k):
            break
        depth = 0
        for tag in re.finditer(r"<(/?)div\b[^>]*>", t[k:]):
            depth += -1 if tag[1] else 1
            if depth == 0:
                end = k + tag.end()
                break
    return t[:i] + '<div class="cards">\n' + t[i:end] + "\n</div>" + t[end:]


def page(path, m, periods):
    t = path.read_text()
    # head: shared style (replacing the old shared block on the first run), no sidestep theme
    t = re.sub(r"\n?<!-- sidestep-theme -->.*?<!-- /sidestep-theme -->", "", t, flags=re.S)
    if 'name="viewport"' not in t:
        t = t.replace('<meta charset="utf-8">\n', '<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n', 1)
    if "<!-- layers-style:start" in t:
        t = replace_marked(t, "layers-style", style_block())
    else:
        t = re.sub(r"<style>\n/\* Shared look.*?</style>", lambda _: style_block(), t, count=1, flags=re.S)
    # header: old <nav> + <h1><small> -> bar + hero (first run only)
    old = re.search(r'<main>\n<nav>.*?</nav>\n<h1>(.*?) <small>(.*?)</small></h1>\n(<p class="lede">.*?</p>\n<div class="facts">.*?</div>\n)', t, re.S)
    if old:
        label, eyebrow, rest = old.groups()
        new = (f'<!-- layers-bar:start --><!-- layers-bar:end -->\n<main>\n<header class="hero"><div class="hero-main">\n'
               f'<p class="eyebrow">Data layer · {eyebrow}</p>\n<h1>{label}</h1>\n{rest}</div>\n'
               f'<!-- layers-scale:start --><!-- layers-scale:end -->\n</header>\n')
        t = t[:old.start()] + new + t[old.end():]
    label = m["label"] if m else "{{Layer label}}"
    t = replace_marked(t, "layers-bar", bar(label))
    t = replace_marked(t, "layers-scale", scale_card(m, periods) if m else
                       "<!-- layers-scale:start --><!-- the 'How to read the score' card: written by build_layout.py "
                       "from scores_meta.json once the score exists --><!-- layers-scale:end -->")
    # details tab: ids on the section headings, a contents row, dataset cards in a grid
    det = '<section id="details" role="tabpanel" aria-labelledby="tab-details">\n'
    if det in t:
        t = wrap_cards(t)
        a = t.index(det) + len(det)
        b = t.index("</section><!-- details:end -->")
        body = re.sub(r"<!-- layers-toc:start.*?<!-- layers-toc:end -->\n", "", t[a:b], flags=re.S)
        body = re.sub(r"<h2>(.*?)</h2>", lambda h: f'<h2 id="{slug(h[1])}">{h[1]}</h2>', body)
        links = "".join(f'<a href="#{i}">{x}</a>' for i, x in re.findall(r'<h2 id="([^"]+)">(.*?)</h2>', body))
        toc = f'<!-- layers-toc:start -->\n<nav class="toc" aria-label="On this tab">{links}</nav>\n<!-- layers-toc:end -->\n'
        t = t[:a] + toc + body + t[b:]
    path.write_text(t)


def index(meta, periods, n_segments):
    def card(m):
        sid = m["id"]
        return (f'<a class="lcard" href="{sid}.html"><div class="lc-top"><b>{html.escape(m["label"])}</b>'
                f'<span class="pill">v{m["version"]}</span></div><div class="lc-id"><code>{sid}</code></div>'
                f'<p class="lc-what">{MEASURES[sid]}</p>'
                f'<div class="mini">{ends(m, True)}<div class="ramp" style="background:{ramp_css(m)}" role="img" '
                f'aria-label="Map colours from {html.escape(m["ends"][0])} (0) to {html.escape(m["ends"][1])} (1)"></div></div>'
                f'<dl><dt>Unit</dt><dd>{html.escape(m["unit"])}</dd><dt>1 means</dt><dd>{html.escape(m["high_means"])}</dd>'
                f'<dt>Datasets</dt><dd>{len(m["datasets"])}</dd></dl>'
                f'<p class="lc-cav">{html.escape(m["caveat"])}</p><span class="lc-go">Open the page →</span></a>')

    tod = [m for m in meta if m["kind"] == "time_of_day"]
    static = [m for m in meta if m["kind"] != "time_of_day"]
    plist = "".join(f'<li>{p["label"]} <span>{p["hours"][0]}–{p["hours"][1]}</span></li>' for p in periods)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Data layers</title>
<!-- Written by build_layout.py from data/out/scores/scores_meta.json: edit the script, not this file. -->
{style_block(INDEX_CSS)}
</head>
<body>
{bar()}
<main>
<header class="intro">
<p class="eyebrow">Data layers</p>
<h1>15 road scores</h1>
<p class="lede">Every walkable segment in Cambridge (sidewalks and paths, cut into pieces of about 50 m) has a score from 0 to 1 on each layer.
The agent reads them to compare routes; the map shows them. Each page opens on a one-card summary with the maths; its second tab has the datasets, the diagram and the code.</p>
<div class="stats"><div><b>15</b><span>scores</span></div><div><b>{len(tod)}</b><span>change by time of day</span></div><div><b>{len(static)}</b><span>static</span></div><div><b>{n_segments:,}</b><span>segments scored</span></div><div><b>0–1</b><span>on every score</span></div></div>
<p class="muted" style="font-size:13.5px;margin:10px 0 0">Every score is informational: 1 is not "better", it only says what is more; the agent picks the direction per person. The colour bar on each card is the map's colour scale, 0 on the left, 1 on the right.</p>
</header>

<section class="group">
<div class="ghead"><h2>Change by time of day</h2><span class="cnt">{len(tod)} scores</span></div>
<p class="gsub">Six values per segment, one for each weekday period:</p>
<ul class="periods">{plist}</ul>
<div class="grid">
{chr(10).join(card(m) for m in tod)}
</div>
</section>

<section class="group">
<div class="ghead"><h2>Static</h2><span class="cnt">{len(static)} scores</span></div>
<p class="gsub">One value per segment, the same all day.</p>
<div class="grid">
{chr(10).join(card(m) for m in static)}
</div>
</section>

<p class="muted" style="margin-top:36px;font-size:13.5px">Generated from <code>data/out/scores/scores_meta.json</code> by <code>docs/layers/build_layout.py</code>. Build scripts in <code>scores/</code>.</p>
</main>
</body>
</html>
"""


def main():
    raw = json.loads((SCORES / "scores_meta.json").read_text())
    meta, periods = raw["scores"], raw["periods"]
    n_segments = len(json.loads((SCORES / f"{meta[0]['id']}.json").read_text()))
    for m in meta:
        page(HERE / f"{m['id']}.html", m, periods)
    page(HERE / "_template.html", None, periods)
    (HERE / "index.html").write_text(index(meta, periods, n_segments))
    print(f"styled {len(meta)} score pages, the template and index.html ({STAMP})")


if __name__ == "__main__":
    main()
