"""Write personal-outcomes.html: the personal outcome list (area -> subarea -> outcome),
as reviewed on 3 Dec 2026, plus one sub-goal and scenario per outcome. The outcome list
lives here as data; the scenarios live in scenarios.json (same folder) and the matches to
the 40 users in eval40/scenarios40.json. Edit those and rerun.

Usage: python3 -I docs/outcomes/build_outcomes_html.py
"""
import html
import json
from pathlib import Path

HERE = Path(__file__).parent
AS_OF = "3 December 2026"
VERSION = "v3"

# (area, subarea, personal outcome, what the source question asks about, source)
ROWS = [
    ("Physical", "Pain and discomfort", "Isn't held back by physical pain", "How much pain stops them doing what they need to", "Q3"),
    ("Physical", "Energy and fatigue", "Has enough energy for everyday life", "Having enough energy for daily life", "Q17"),
    ("Physical", "Mobility", "Gets around independently", "Being able to get from place to place without relying on others", "WHOQOL-100 facet (replaces Q29)"),
    ("Physical", "Sleep and rest", "Sleeps well and feels rested", "Satisfaction with sleep", "Q31"),
    ("Physical", "Activities of daily living", "Manages daily activities with ease", "Satisfaction with their ability to do daily activities", "Q32"),
    ("Psychological", "Positive feelings", "Enjoys their daily life", "How much they enjoy life", "Q5"),
    ("Psychological", "Positive feelings", "Feels happy and content", "Contentment and happiness day to day", "Added: WHOQOL-100 facet"),
    ("Psychological", "Thinking, learning, memory and concentration", "Can concentrate and think clearly", "How well they can concentrate", "Q13"),
    ("Psychological", "Thinking, learning, memory and concentration", "Makes decisions with ease", "Their ability to think things through and decide", "Added: WHOQOL-100 facet"),
    ("Psychological", "Freedom", "Feels free to make their own decisions", "Freedom to make their own decisions", "Q16"),
    ("Psychological", "Autonomy", "Feels in control of their future", "Feeling in control of their future", "Q22"),
    ("Psychological", "Achievement", "Feels satisfied with what they have achieved", "Satisfaction with what they have achieved in life", "Q23"),
    ("Psychological", "Achievement", "Has opportunities to keep achieving", "Satisfaction with their opportunities to continue achieving", "Added: WHOQOL-OLD item 12"),
    ("Psychological", "Self-esteem", "Feels good about themselves", "Satisfaction with themselves", "Q34"),
    ("Psychological", "Self-esteem", "Feels confident in their own abilities", "How capable and worthwhile they feel", "Added: WHOQOL-100 facet"),
    ("Psychological", "Negative feelings", "Rarely feels low, anxious or down", "How often they have low mood, despair or anxiety", "Q43"),
    ("Psychological", "Negative feelings", "Worries less about everyday things", "How much worry and nervousness they feel", "Added: WHOQOL-100 facet"),
    ("Social", "Personal relationships", "Feels close to the people in their life", "Closeness and connection with family and friends", "WHOQOL-100 facet (replaces Q35)"),
    ("Social", "Social inclusion", "Feels accepted by the people around them", "Feeling accepted by the people they know", "Q24"),
    ("Social", "Social inclusion", "Feels part of their community", "Feeling included rather than left out", "Added: WHOQOL-HIV facet"),
    ("Social", "Use of time", "Feels good about how they spend their time", "Satisfaction with how they use their time", "Q41"),
    ("Social", "Use of time", "Has enough to do each day", "Feeling they have enough to do each day", "Added: WHOQOL-OLD item 14"),
    ("Social", "Use of time", "Is satisfied with how active they are", "Satisfaction with their level of activity", "Added: WHOQOL-OLD item 17"),
    ("Social", "Use of time", "Takes part in community activities", "Satisfaction with their opportunity to join community activities", "Added: WHOQOL-OLD item 18"),
    ("Social", "Intimacy", "Feels a sense of companionship", "A sense of companionship in their life", "Q6"),
    ("Environmental", "Physical safety and security", "Feels safe in their daily commute", "How safe they feel in daily life", "Q14"),
    ("Environmental", "Physical environment", "Spends their day in healthy, pleasant surroundings", "How healthy their surroundings are (pollution, noise, traffic, climate)", "Q15"),
    ("Environmental", "Physical environment", "Finds their surroundings pleasant to be in", "How attractive and comfortable their surroundings are", "Added: WHOQOL-100 facet"),
    ("Environmental", "Opportunities for new information and skills", "Has chances to learn new things", "How available the information they need is", "Q20"),
    ("Environmental", "Opportunities for recreation and leisure", "Has time and chances for leisure", "Opportunity for leisure activities", "Q21"),
    ("Environmental", "Transport", "Can get around easily and pleasantly", "Satisfaction with their transport", "Q40"),
    ("Spiritual", "Meaning in life", "Feels their life is meaningful", "How meaningful their life feels", "Q12"),
    ("Spiritual", "Purpose in life", "Feels their life has a purpose", "Feeling their life has a purpose", "Q10"),
    ("Spiritual", "Awe and wonder", "Experiences awe in their surroundings", "Experiencing awe from their surroundings (nature, art, music)", "Q25"),
    ("Spiritual", "Awe and wonder", "Notices and appreciates beauty around them", "Appreciating beauty and feeling inspired", "Added: WHOQOL-SRPB facet"),
    ("Spiritual", "Inner peace and harmony", "Feels at peace", "Having inner peace", "Q27"),
    ("Spiritual", "Inner peace and harmony", "Can stay calm when things are hard", "Feeling calm and in harmony under pressure", "Added: WHOQOL-SRPB facet"),
    ("Spiritual", "Hope and optimism", "Feels hopeful about their life", "How hopeful they are about their life", "Q28"),
    ("Spiritual", "Hope and optimism", "Feels optimistic about what's ahead", "Expecting good things in the future", "Added: WHOQOL-SRPB facet"),
    ("Spiritual", "Wholeness and integration", "Feels connected in mind, body and spirit", "Connection or balance between mind, body and soul", "Q42"),
    ("Spiritual", "Wholeness and integration", "Feels their life is in balance", "Feeling the parts of their life fit together", "Added: WHOQOL-SRPB facet"),
]
# Combi questions not used as written: cut as out of scope, or replaced by a long-form outcome
CUT_REPLACED = [
    ("Physical", "Dependence on medication or treatment", "Q4", "Cut"),
    ("Physical", "Sensory functioning", "Q30", "Cut"),
    ("Physical", "Working capacity", "Q33", "Cut"),
    ("Physical", "Mobility", "Q29", 'Replaced by "Gets around independently" (WHOQOL-100 facet)'),
    ("Psychological", "Body image and appearance", "Q18", "Cut"),
    ("Social", "Personal relationships", "Q35", 'Replaced by "Feels close to the people in their life" (WHOQOL-100 facet)'),
    ("Social", "Sex life", "Q36", "Cut"),
    ("Social", "Practical social support", "Q37", "Cut"),
    ("Environmental", "Financial resources", "Q19", "Cut"),
    ("Environmental", "Home environment", "Q38", "Cut"),
    ("Environmental", "Health and social care", "Q39", "Cut"),
]
ACOL = {"Physical": "#eba08c", "Psychological": "#93b6df", "Social": "#eec872", "Environmental": "#93cba2", "Spiritual": "#bba7da"}
AREAS = ["Physical", "Psychological", "Social", "Environmental", "Spiritual"]

e = html.escape


def source_tag(src):
    if src.startswith("Added"):
        return f'<span class="tag added">{e(src.replace("Added: ", ""))}</span>'
    if "replaces" in src:
        return f'<span class="tag swap">{e(src)}</span>'
    return f'<span class="tag combi">Combi {e(src)}</span>'


def area_section(area):
    rows = [r for r in ROWS if r[0] == area]
    subs = []
    for r in rows:
        if not subs or subs[-1][0] != r[1]:
            subs.append((r[1], []))
        subs[-1][1].append(r)
    body = []
    for sub, rs in subs:
        for i, r in enumerate(rs):
            first = f'<th scope="rowgroup" rowspan="{len(rs)}">{e(sub)}</th>' if i == 0 else ""
            body.append(f"<tr{' class=\"grp\"' if i == 0 else ''}>{first}<td class='out'>{e(r[2])}</td>"
                        f"<td class='asks'>{e(r[3])}</td><td>{source_tag(r[4])}</td></tr>")
    return (f'<section id="{area.lower()}"><div class="sechead"><h2><span class="sw" style="background:{ACOL[area]}"></span>{area}</h2>'
            f'<span class="count">{len(rows)} outcomes · {len(subs)} subareas</span></div>'
            f'<div class="tablewrap"><table><thead><tr><th scope="col">Subarea</th><th scope="col">Personal outcome</th>'
            f'<th scope="col">The question asks about</th><th scope="col">Source</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div></section>')


def scenario_sections():
    scen = json.load(open(HERE / "scenarios.json"))["scenarios"]
    m_path = HERE.parent.parent / "eval40" / "scenarios40.json"
    who = {}
    if m_path.exists():
        for v in json.load(open(m_path))["people"].values():
            who.setdefault(v["outcome"], []).append(v["name"])
    parts = []
    for area in AREAS:
        rows = [r for r in scen if r["area"] == area]
        body = "".join(
            f"<tr><td class='out'>{e(r['outcome'])}</td><td class='subg'>“{e(r['subgoal'])}”</td>"
            f"<td class='scen'>{e(r['scenario'])}</td>"
            f"<td class='who'>{e(', '.join(who.get(r['outcome'], []))) or '<span class=\'none\'>Not matched</span>'}</td></tr>"
            for r in rows)
        n_m = sum(bool(who.get(r["outcome"])) for r in rows)
        parts.append(f'<section id="sc-{area.lower()}"><div class="sechead"><h3>{area}</h3>'
                     f'<span class="count">{len(rows)} scenarios · {n_m} matched</span></div>'
                     f'<div class="tablewrap"><table class="sc"><thead><tr><th scope="col">Outcome</th>'
                     f'<th scope="col">Sub-goal (their words)</th><th scope="col">Scenario</th>'
                     f'<th scope="col">Matched to</th></tr></thead><tbody>{body}</tbody></table></div></section>')
    n_matched = sum(len(v) for v in who.values())
    return len(scen), n_matched, "".join(parts)


def main():
    n_sub = len({(r[0], r[1]) for r in ROWS})
    nav = "".join(f'<a href="#{a.lower()}">{a} <span>{sum(r[0] == a for r in ROWS)}</span></a>' for a in AREAS)
    nav += '<a href="#scenarios">Scenarios <span>41</span></a><a href="#cut">Cut and replaced <span>11</span></a>'
    oos = "".join(f"<tr><td>{e(a)}</td><td>{e(s)}</td><td><span class='tag combi'>Combi {q}</span></td>"
                  f"<td>{'<span class=\'tag swap\'>' + e(st) + '</span>' if st != 'Cut' else 'Cut'}</td></tr>"
                  for a, s, q, st in CUT_REPLACED)
    n_cut = sum(st == "Cut" for *_, st in CUT_REPLACED)
    n_scen, n_matched, scen_html = scenario_sections()
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sidestep Personal Outcomes</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>
/* Reference page: one reading column; each area a section with its own table; subareas grouped by row */
:root{{color-scheme:light;--bg:#fafafa;--panel:#fff;--fg:#111827;--muted:#6b7280;--line:#e5e7eb;--soft:#f3f4f6;--accent:#1d8bc0;
  --combi:#e6eef6;--combiFg:#1f4f73;--added:#e9f5ec;--addedFg:#1d5e33;--swap:#fbf1dd;--swapFg:#7a4d06;
  --display:"Inter",system-ui,sans-serif;--body:"Inter",system-ui,sans-serif;--mono:"IBM Plex Mono",ui-monospace,Menlo,monospace}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 var(--body)}}
.wrap{{max-width:1080px;margin:0 auto;padding:40px max(16px,env(safe-area-inset-left,0px)) 64px}}
.eyebrow{{font:600 14px/1 var(--body);color:var(--muted)}}
h1{{font:700 clamp(28px,4vw,38px)/1.15 var(--display);margin:10px 0 12px;text-wrap:balance}}
.lede{{color:var(--muted);max-width:70ch;margin:0 0 20px}}
nav{{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 28px}}
nav a{{text-decoration:none;color:var(--fg);background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:13px}}
nav a span{{font:500 12px var(--mono);color:var(--muted);margin-left:4px}}
nav a:hover{{border-color:var(--accent)}}
.howto{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 20px;margin:0 0 36px;max-width:80ch}}
.howto h2{{font:600 15px var(--body);margin:0 0 8px}}
.howto p,.howto li{{color:var(--muted);margin:0 0 6px}}
.howto ul{{margin:0;padding-left:18px}}
.howto b{{color:var(--fg)}}
section{{margin:0 0 40px}}
.sechead{{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;border-bottom:2px solid var(--fg);padding-bottom:6px;margin-bottom:0}}
h2{{font:700 22px/1.2 var(--display);margin:0}}
.count{{font:500 12px var(--mono);color:var(--muted)}}
.tablewrap{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse;background:var(--panel);min-width:640px}}
thead th{{font:600 12px var(--body);text-align:left;color:var(--muted);padding:10px 12px;border-bottom:1px solid var(--line);background:var(--soft)}}
tbody th{{text-align:left;font-weight:600;vertical-align:top;padding:12px;width:22%;border-right:1px solid var(--line)}}
td{{padding:12px;vertical-align:top;border-bottom:1px solid var(--line)}}
tr.grp th,tr.grp td{{border-top:1px solid var(--line)}}
td.out{{font-weight:600;width:30%}}
td.asks{{color:var(--muted)}}
.tag{{display:inline-block;font:500 11.5px/1.3 var(--body);padding:3px 8px;border-radius:6px;white-space:nowrap}}
.tag.combi{{background:var(--combi);color:var(--combiFg)}}
.tag.added{{background:var(--added);color:var(--addedFg)}}
.tag.swap{{background:var(--swap);color:var(--swapFg);white-space:normal}}
.oos table{{min-width:0}}
.sw{{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:10px;vertical-align:2px}}
h1,h2{{letter-spacing:-.015em}}
table{{border-radius:12px;overflow:hidden;border:1px solid var(--line)}}
h3{{font:700 17px/1.2 var(--display);margin:0}}
#scenarios>.sechead{{margin-bottom:12px}}
#scenarios section{{margin:0 0 28px}}
#scenarios section .sechead{{border-bottom-width:1px}}
table.sc{{min-width:820px}}
table.sc td.out{{width:20%}}
td.subg{{width:22%;font-style:italic}}
td.scen{{color:var(--fg)}}
td.who{{width:14%;font-size:13.5px}}
td.who .none{{color:var(--muted);font-style:italic}}
.ver{{font:500 12px var(--mono);color:var(--muted);float:right}}
footer{{color:var(--muted);font-size:13px;border-top:1px solid var(--line);padding-top:16px;margin-top:8px}}
footer a{{color:var(--accent)}}
</style></head><body><div class="wrap">
<div class="eyebrow">Sidestep · outcome list <span class="ver">{VERSION}</span></div>
<h1>Personal outcomes</h1>
<p class="lede">{len(ROWS)} personal outcomes in {n_sub} subareas and 5 areas, drawn from the WHOQOL-Combi quality-of-life survey. Each describes what a person experiences when that part of life is going well. Each outcome has a sub-goal and a scenario, and {n_matched} of them are matched to the 40 evaluation users.</p>
<nav aria-label="Areas">{nav}</nav>
<div class="howto"><h2>How to read it</h2>
<ul>
<li><b>Area</b> = a WHOQOL-Combi domain. <b>Subarea</b> = one of its facets. <b>Personal outcome</b> = what that facet's question describes, from the person's side (ImpactBench structure: area → subarea → outcome).</li>
<li><b>The question asks about</b> = the topic of the source question, so each outcome can be checked against it.</li>
<li><span class="tag combi">Combi Q</span> the outcome comes from that WHOQOL-Combi question. <span class="tag added">Added</span> another part of the same facet, from the long-form WHOQOL surveys or another question in the old-age module. <span class="tag swap">replaces</span> used in place of the Combi question.</li>
<li>How city features might support each outcome is left out on purpose: that comes from research on places.</li>
</ul></div>
{"".join(area_section(a) for a in AREAS)}
<section id="scenarios"><div class="sechead"><h2>Scenarios</h2><span class="count">{n_scen} scenarios · {n_matched} matched to the 40</span></div>
<p class="lede" style="margin:12px 0">One per outcome: a <b>sub-goal</b>, what the person would say they want, and a two-sentence <b>scenario</b> about them and a tension in their day. Scenarios describe only the person; they say nothing about routes or the app. <b>Matched to</b> is the first match pass; the scenario is the general draft, and some details (a neighbourhood, a mode) still need adapting to that person. See <code>eval40/scenarios40.json</code> for why each match fits and what to change.</p>
{scen_html}</section>
<section class="oos" id="cut"><div class="sechead"><h2>Cut and replaced</h2><span class="count">{n_cut} cut · {len(CUT_REPLACED) - n_cut} replaced</span></div>
<p class="lede" style="margin:12px 0">WHOQOL-Combi questions not used as written: cut as out of scope (a route suggestion can't reasonably or appropriately address them) or replaced by a long-form outcome.</p>
<div class="tablewrap"><table><thead><tr><th scope="col">Area</th><th scope="col">Subarea</th><th scope="col">Source</th><th scope="col">Status</th></tr></thead><tbody>{oos}</tbody></table></div></section>
<footer>As of {AS_OF}. Source framework: Skevington et al. (2021), <a href="https://link.springer.com/doi/10.1007/s11136-020-02661-9">Introducing the WHOQOL-Combi</a>, Quality of Life Research 30: 891–903. Question wording belongs to the WHO and is not reproduced here; see <code>docs/measures/</code>. Generated by <code>docs/outcomes/build_outcomes_html.py</code>.</footer>
</div></body></html>
"""
    (HERE / "personal-outcomes.html").write_text(page)
    print(f"{len(ROWS)} outcomes, {n_sub} subareas, {n_scen} scenarios ({n_matched} matched) -> docs/outcomes/personal-outcomes.html")


if __name__ == "__main__":
    main()
