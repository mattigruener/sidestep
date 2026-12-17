"""Build docs/review/feature_map.html: agent/citydb/feature_map.csv as a page for reviewing.

For each evidence group it shows the mapping rules, which research findings (evidence_links in
city.sqlite) each rule actually receives, and flags: score ids that don't exist, place categories with
no places, rules whose feature_match catches no finding, and findings that fall through to no rule.

How the agent uses a rule (agent/citydb/query.py, _mapping): for a finding, the rules of its group whose
feature_match is a substring of the finding's feature apply; only if none does, the group's rules with
an empty feature_match apply. A specific match replaces the defaults, it doesn't add to them.

Each finding also shows the paper reviewers' verdicts and notes (docs/sweep/notes-<name>.json), and is marked when
the reviewed citation's title differs from the paper the database has for that key (a DOI that points elsewhere).

    .venv/bin/python docs/review/build_feature_map.py      # needs data/out/city.sqlite (agent/citydb/build.py)
"""
import csv
import html
import json
import sqlite3
from collections import Counter
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CSV = REPO / "agent/citydb/feature_map.csv"
DB = REPO / "data/out/city.sqlite"
META = REPO / "data/out/scores/scores_meta.json"
OUT = Path(__file__).with_name("feature_map.html")


def split(s):
    return [x for x in (s or "").split(";") if x]


def main():
    rows = list(csv.DictReader(open(CSV)))
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    meta = json.loads(META.read_text())
    scores = {s["id"]: {"label": s["label"], "high_means": s.get("high_means", ""),
                        "kind": s.get("kind", "")} for s in meta["scores"]}
    cats = Counter()
    for c, sub, n in con.execute("SELECT category, subcategory, count(*) FROM places GROUP BY 1, 2"):
        cats[c] += n
        if sub:
            cats[f"{c}:{sub}"] += n
    links = [dict(r) for r in con.execute(
        "SELECT l.id, l.paper, l.grp, l.feature, l.effect, l.strength, l.design, l.small_dose, p.title, p.year "
        "FROM evidence_links l LEFT JOIN papers p ON p.key = l.paper ORDER BY l.id")]
    reviews = {}                                   # paper key -> [{reviewer, verdict, note, title}]
    for f in sorted((REPO / "docs/sweep").glob("notes-*.json")):
        name = f.stem.removeprefix("notes-")
        for key, n in json.loads(f.read_text()).items():
            if n.get("verdict") or n.get("note"):
                reviews.setdefault(key, []).append({"reviewer": name, "verdict": n.get("verdict") or "",
                                                    "note": n.get("note") or "", "title": n.get("title") or ""})
    norm = lambda t: " ".join((t or "").lower().split())  # noqa: E731
    for l in links:
        l["reviews"] = reviews.get(l["paper"], [])
        cited = next((v["title"] for v in l["reviews"] if v["title"]), "")
        l["cited"] = cited if cited and norm(cited) != norm(l["title"]) else ""

    # Which rule(s) each finding lands on, exactly as query._mapping does it.
    for i, r in enumerate(rows):
        r["i"], r["links"] = i, []
    unmapped = []
    for l in links:
        g = [r for r in rows if r["group"] == l["grp"]]
        hits = [r for r in g if r["feature_match"] and r["feature_match"] in l["feature"]] or \
               [r for r in g if not r["feature_match"]]
        for r in hits:
            r["links"].append(l["id"])
        if not hits:
            unmapped.append(l["id"])
        l["rules"] = [r["i"] for r in hits]

    for r in rows:
        r["scores"], r["cats"] = split(r["score_ids"]), split(r["place_categories"])
        r["better"] = dict(x.split(":", 1) for x in split(r.get("score_direction")))
        flags = []
        flags += [f"score_direction names '{s}', not in score_ids" for s in r["better"] if s not in r["scores"]]
        flags += [f"score_direction '{s}:{d}' is not higher or lower" for s, d in r["better"].items()
                  if d not in ("higher", "lower")]
        flags += [f"no score_direction for '{s}'" for s in r["scores"] if s not in r["better"]]
        flags += [f"unknown score '{s}'" for s in r["scores"] if s not in scores]
        flags += [f"no places in '{c}'" for c in r["cats"] if not cats.get(c)]
        if r["feature_match"] and not r["links"]:
            flags.append(f"feature_match '{r['feature_match']}' catches no finding")
        if not r["feature_match"] and not r["links"] and any(x["grp"] == r["group"] for x in links):
            flags.append("default rule never used: every finding in the group hits a specific rule")
        if not any(x["grp"] == r["group"] for x in links):
            flags.append("no finding has this group")
        dropped = [i for i in r["links"] if any(v["verdict"] == "drop" for v in next(x for x in links if x["id"] == i)["reviews"])]
        if r["links"] and len(dropped) == len(r["links"]):
            flags.append("every finding it receives was dropped by a reviewer")
        if not r["scores"] and not r["cats"]:
            flags.append("no score and no place category: only the note guides the agent")
        r["flags"] = flags
    groups_without_rule = sorted({l["grp"] for l in links} - {r["group"] for r in rows})
    used = Counter(s for r in rows for s in r["scores"])
    data = {"rows": [{k: r[k] for k in ("i", "group", "feature_match", "scores", "better", "direction", "cats", "notes", "links", "flags")}
                     for r in rows],
            "links": {l["id"]: {k: l[k] for k in ("grp", "feature", "effect", "strength", "design", "title", "year", "rules", "reviews", "cited")}
                      for l in links},
            "scores": scores, "cats": dict(cats), "unused_scores": [s for s in scores if not used[s]],
            "unmapped": unmapped, "groups_without_rule": groups_without_rule,
            "built": date.today().isoformat()}
    page = TEMPLATE.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    OUT.write_text(page)
    print(f"wrote {OUT.relative_to(REPO)}: {len(rows)} rules, {len(links)} findings, "
          f"{sum(1 for r in rows if r['flags'])} rules flagged, {len(unmapped)} findings with no rule")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Feature map · research findings to scores and places</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>
/* Restyle v1: the guide's look (Inter, cool greys, white cards, one blue). Hierarchy: the headline finding and
   counts first, then how strong the evidence behind each group is, then which scores each group uses, then the rules. */
:root{color-scheme:light;--bg:#fafafa;--card:#fff;--ink:#111827;--mute:#6b7280;--faint:#9ca3af;--line:#e5e7eb;--band:#f3f4f6;
  --acc:#1d8bc0;--pale:#eef7fb;--accdk:#14648b;--shadow:0 1px 2px rgba(17,24,39,.06);
  --s-strong:#0b4f71;--s-moderate:#1d8bc0;--s-weak:#a5d3ea;--s-mixed:#cdd2d9;
  --ok:#1f7a3d;--okbg:#e3f6e8;--warn:#8a5a06;--warnbg:#fdf3dc;--bad:#b42318;--badbg:#fdecea;--chip:#f3f4f6}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 Inter,system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased}
button,select,input{font-family:inherit}
:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
a{color:var(--acc)}
.band{background:var(--band);border-bottom:1px solid var(--line)}
.band>div{max-width:1180px;margin:0 auto;padding:12px clamp(14px,3vw,24px);display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.band small{font-size:12.5px;color:var(--mute)}
.band .ver{margin-left:auto;font-size:11.5px;color:var(--faint)}
main{max-width:1180px;margin:0 auto;padding:20px clamp(14px,3vw,24px) 80px}
h1{font-size:clamp(20px,2.6vw,26px);line-height:1.2;margin:0 0 6px;font-weight:700;letter-spacing:-.015em}
.lead{color:var(--mute);max-width:78ch;margin:0 0 14px;font-size:14.5px}
code{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--band);border-radius:4px;padding:1px 5px}
.headline{font-size:16px;font-weight:500;margin:0 0 12px;max-width:80ch;line-height:1.45}
.headline b{font-weight:700}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:10px;margin:0 0 14px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);padding:10px 14px}
.stat b{display:block;font-size:22px;font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.stat span{font-size:12.5px;color:var(--mute)}
.stat.w{border-color:#f3e1b5;background:#fffcf3}.stat.w b{color:var(--warn)}
.how{background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);padding:12px 16px;font-size:14px;color:#374151;max-width:900px}
.how .fm{background:#fdf3dc;border-radius:4px;padding:0 4px}
.ctl{position:sticky;top:0;z-index:4;background:rgba(250,250,250,.94);backdrop-filter:blur(8px);padding:10px 0;margin-top:18px;border-bottom:1px solid var(--line);display:flex;gap:8px 10px;flex-wrap:wrap;align-items:center}
.ctl input[type=search],.ctl input#q,.ctl select{border:1px solid var(--line);border-radius:10px;padding:6px 10px;font-size:13.5px;background:#fff;color:var(--ink)}
.ctl input#q{flex:1 1 240px}
.ctl label{font-size:13px;color:var(--mute);display:flex;gap:5px;align-items:center;white-space:nowrap}
.ctl input[type=checkbox]{accent-color:var(--acc)}
h2{font-size:17px;font-weight:700;letter-spacing:-.01em;margin:28px 0 2px}
.sub{color:var(--mute);font-size:13px;margin:0 0 10px;max-width:80ch}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow)}
/* strength chart: one row per group, bars on a shared scale */
.key{display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px;color:var(--mute);margin:0 0 8px;align-items:center}
.key i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.sc{padding:10px 16px 12px}
.sc .hd,.sc .r{display:grid;grid-template-columns:minmax(120px,240px) minmax(80px,1fr) 44px 56px;gap:12px;align-items:center}
.sc .hd{font-size:11.5px;color:var(--faint);padding:2px 0 6px;border-bottom:1px solid var(--line);margin-bottom:4px}
.sc .hd span:nth-child(n+3){text-align:right}
.sc .r{font-size:13px;padding:3px 0;cursor:pointer;border-radius:6px;text-decoration:none;color:var(--ink)}
.sc .r:hover{background:var(--band)}
.sc .r .g{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sc .r .num{text-align:right;font-variant-numeric:tabular-nums}
.sc .r .dr{text-align:right;font-variant-numeric:tabular-nums;color:var(--mute)}
.sc .r .dr.z{color:#d1d5db}
.bars{display:flex;height:14px;gap:2px}
.bars span{height:100%;flex:none}
.bars span:first-child{border-radius:3px 0 0 3px}.bars span:last-child{border-radius:0 4px 4px 0}.bars span:only-child{border-radius:3px 4px 4px 3px}
.tip{position:fixed;z-index:9;pointer-events:none;background:#111827;color:#fff;font-size:12px;line-height:1.45;border-radius:8px;padding:7px 10px;box-shadow:0 4px 14px rgba(17,24,39,.2);display:none;max-width:260px}
.tip b{font-weight:600}.tip .t{display:flex;justify-content:space-between;gap:14px;font-variant-numeric:tabular-nums}
/* matrix: group x score */
.matrix{overflow:auto}
.matrix table{border-collapse:separate;border-spacing:0;font-size:12.5px;width:100%}
.matrix th,.matrix td{border-bottom:1px solid var(--line);padding:4px 6px;text-align:center;white-space:nowrap}
.matrix tr:last-child td{border-bottom:0}
.matrix th.g,.matrix td.g{text-align:left;position:sticky;left:0;background:#fff;max-width:240px;overflow:hidden;text-overflow:ellipsis;border-right:1px solid var(--line);z-index:1}
.matrix td.g a{color:inherit;text-decoration:none}.matrix td.g a:hover{color:var(--acc)}
.matrix td.g .c{color:var(--faint);font-variant-numeric:tabular-nums;margin-left:4px}
.matrix thead th{background:var(--band);color:var(--mute);writing-mode:vertical-rl;transform:rotate(180deg);height:104px;font-weight:600;cursor:pointer;font-size:12px;text-align:left;padding:8px 4px}
.matrix thead th:hover{color:var(--acc)}
.matrix thead th.g{writing-mode:horizontal-tb;transform:none;height:auto;vertical-align:bottom;background:var(--band);cursor:default}
.matrix thead th.unused{color:var(--bad)}
.matrix td.on{color:var(--acc);font-size:11px}
.matrix tbody tr:hover td{background:var(--pale)}
/* rule cards */
.group{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);margin:14px 0;overflow:hidden;scroll-margin-top:70px}
.gh{display:flex;gap:10px;align-items:baseline;padding:11px 16px;background:var(--band);border-bottom:1px solid var(--line);flex-wrap:wrap}
.gh b{font-size:15.5px;font-weight:650}.gh span{color:var(--mute);font-size:12.5px;font-variant-numeric:tabular-nums}
.gh .bars{flex:0 0 auto;height:8px;align-self:center;margin-left:auto}
.rule{display:grid;grid-template-columns:180px minmax(0,1fr);gap:4px 16px;padding:12px 16px;border-top:1px solid var(--line)}
.rule:first-of-type{border-top:0}
.when{font-size:12.5px;color:var(--mute)}
.when .m{display:inline-block;margin-top:3px;color:var(--ink);font:12px ui-monospace,Menlo,monospace;background:#fdf3dc;border:1px solid #f3e1b5;border-radius:6px;padding:1px 6px;overflow-wrap:anywhere}
.when .d{display:inline-block;margin-top:3px;color:var(--mute);background:var(--band);border-radius:99px;padding:1px 9px;font-size:12px}
.when .cnt{margin-top:6px;font-variant-numeric:tabular-nums}
.row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:3px 0}
.lab{font-size:11.5px;color:var(--faint);width:64px;flex:0 0 64px}
.chip{font-size:12px;border-radius:99px;padding:1px 9px;background:var(--pale);color:var(--accdk);cursor:pointer;border:1px solid #d3e9f4}
.chip:hover{border-color:var(--acc)}
.chip.neu{background:#f4f1fa;color:#5b4a8b;border-color:#e3dcf1}
.chip.cat{background:#fff;color:#374151;border-color:var(--line);cursor:default}
.chip.bad{background:var(--badbg);color:var(--bad);border-color:#f3c3bd}
.chip .n{color:var(--faint);margin-left:4px;font-variant-numeric:tabular-nums}
.dir{font-size:14px;flex:1 1 240px}.note{font-size:14px;color:#374151;flex:1 1 240px}
.flag{font-size:12px;color:var(--bad);background:var(--badbg);border-radius:8px;padding:2px 8px;display:inline-block;margin:4px 4px 0 0}
details.ev{margin-top:6px}details.ev summary{cursor:pointer;font-size:13px;color:var(--acc);font-weight:500}
.ev ul{margin:6px 0 2px;padding-left:0;list-style:none}
.ev li{font-size:13px;padding:7px 10px;border:1px solid var(--line);border-radius:10px;margin:6px 0;background:#fcfcfd}
.ev li .s{font-size:11px;border-radius:99px;padding:1px 8px;margin-right:6px;font-weight:600;background:var(--band);color:var(--mute)}
.s.strong{background:var(--s-strong);color:#fff}.s.moderate{background:var(--s-moderate);color:#fff}.s.weak{background:var(--s-weak);color:#0b3f5a}.s.mixed{background:var(--s-mixed);color:#374151}
.ev li .t{color:var(--mute);font-size:12.5px}
.rv{display:block;margin-top:5px;font-size:12.5px;color:#374151}
.vd{font-size:10.5px;border-radius:99px;padding:1px 7px;margin-right:5px;text-transform:uppercase;letter-spacing:.04em;font-weight:600;background:var(--band);color:var(--mute)}
.vd.keep{background:var(--okbg);color:var(--ok)}.vd.unsure{background:var(--warnbg);color:var(--warn)}.vd.drop{background:var(--badbg);color:var(--bad)}
.mis{display:block;margin-top:4px;font-size:12px;color:var(--bad)}
.hide{display:none!important}
.footer{color:var(--mute);font-size:12.5px;margin-top:30px;line-height:1.6}
@media (max-width:760px){.rule{grid-template-columns:1fr}.sc .hd,.sc .r{grid-template-columns:minmax(100px,170px) minmax(60px,1fr) 52px 54px;gap:8px}.stat b{font-size:19px}}
</style>
</head>
<body>
<div class="band"><div><small>Research review · feature map</small><span class="ver">restyle v1.1</span></div></div>
<main>
<h1>Feature map: research findings → scores and places</h1>
<p class="lead">A view of <code>agent/citydb/feature_map.csv</code>, the hand-made link between what the research found (an evidence <i>group</i> such as "Parks &amp; green space") and what the agent can act on: road scores to prefer, and place categories to visit. When the agent reads evidence, each finding arrives with the scores, direction and places from its rule. <i>Better end</i> is the <code>score_direction</code> column (which end of each score the rule's findings favour; the agent sees it per finding and summed up per outcome as <code>directions</code>); <i>Direction</i> is the free-text note it was parsed from.</p>
<p class="headline" id="headline"></p>
<div class="stats" id="stats"></div>
<div class="how"><b>How a rule applies</b> (<code>_mapping</code> in <code>agent/citydb/query.py</code>): a finding belongs to one group. The group's rules with a <span class="fm">feature_match</span> apply when that text appears in the finding's feature. Only if none does, the group's <b>default</b> rules (empty feature_match) apply. A specific match <b>replaces</b> the defaults rather than adding to them. Several matching rules are merged.</div>
<div class="ctl">
  <input id="q" placeholder="Search groups, scores, notes, findings…">
  <select id="score"><option value="">Any score</option></select>
  <label><input type="checkbox" id="flagged"> Flagged only</label>
  <label><input type="checkbox" id="openall"> Show findings</label>
  <select id="verdict"><option value="">Any review</option><option value="drop">Has a dropped finding</option><option value="unsure">Has an unsure finding</option><option value="none">Has an unreviewed finding</option></select>
</div>
<h2>How much evidence each group has, and how strong</h2>
<p class="sub">One bar per evidence group, all on the same scale: its length is the number of findings, split by the strength the sweep gave each one. "Dropped" counts findings a reviewer marked drop. Click a row to jump to its rules.</p>
<div class="key" id="key"></div>
<div class="card sc" id="strength"></div>
<h2>Which scores each group uses</h2>
<p class="sub">A dot means at least one of the group's rules sends that score to the agent. Click a score name to filter the rules below.</p>
<div class="card matrix" id="matrix"></div>
<h2>Rules by group</h2>
<div id="groups"></div>
<div class="footer" id="foot"></div>
</main>
<div class="tip" id="tip"></div>
<script>
const D = /*DATA*/null;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const groups = [...new Set(D.rows.map(r => r.group))];
const nLinks = g => Object.values(D.links).filter(l => l.grp === g).length;
groups.sort((a, b) => nLinks(b) - nLinks(a) || a.localeCompare(b));
const SC = Object.keys(D.scores);
const LINKS = Object.values(D.links);
const STR = ["strong", "moderate", "weak", "mixed"];
const STR_KNOWN = new Set(STR);
const strOf = l => STR_KNOWN.has(l.strength) ? l.strength : "other";
const isDropped = l => l.reviews.some(v => v.verdict === "drop");

const flagged = D.rows.filter(r => r.flags.length).length;
const sCount = s => LINKS.filter(l => strOf(l) === s).length;
const nDropped = LINKS.filter(isDropped).length;
document.getElementById("headline").innerHTML =
  `Of ${LINKS.length} findings, <b>${sCount("moderate")} are moderate</b> and ${sCount("weak")} weak; only <b>${sCount("strong")} are strong</b> (${sCount("mixed")} mixed). ` +
  `Reviewers dropped ${nDropped}. <b>${flagged} of ${D.rows.length} rules</b> are flagged for a problem` +
  (D.unmapped.length ? `, and ${D.unmapped.length} findings reach no rule.` : `; every finding reaches a rule.`);
document.getElementById("stats").innerHTML = [
  [D.rows.length, "rules"], [groups.length, "evidence groups"], [Object.keys(D.links).length, "findings (links)"],
  [SC.length - D.unused_scores.length + " / " + SC.length, "scores used"],
  [flagged, "rules flagged", flagged], [D.unmapped.length, "findings with no rule", D.unmapped.length]]
  .map(([v, l, w]) => `<div class="stat ${w ? "w" : ""}"><b>${v}</b><span>${l}</span></div>`).join("");
document.getElementById("score").innerHTML += SC.map(s => `<option value="${s}">${esc(D.scores[s].label)} (${s})</option>`).join("");

// Strength chart: findings per group, stacked by strength, shared scale
const others = LINKS.some(l => strOf(l) === "other");
const KEYS = others ? [...STR, "other"] : STR;
const COL = {strong: "var(--s-strong)", moderate: "var(--s-moderate)", weak: "var(--s-weak)", mixed: "var(--s-mixed)", other: "#e5e7eb"};
document.getElementById("key").innerHTML = KEYS.map(s => `<span><i style="background:${COL[s]}"></i>${s} <span style="color:var(--faint)">${sCount(s)}</span></span>`).join("");
const maxN = Math.max(...groups.map(nLinks), 1);
function barsHTML(g, scale) {
  const ls = LINKS.filter(l => l.grp === g);
  return `<div class="bars" data-g="${esc(g)}">${KEYS.map(s => { const n = ls.filter(l => strOf(l) === s).length;
    return n ? `<span style="width:calc(${(100 * n / scale).toFixed(3)}% - 2px);background:${COL[s]}"></span>` : ""; }).join("")}</div>`;
}
document.getElementById("strength").innerHTML = `<div class="hd"><span>Evidence group</span><span>Findings by strength</span><span>Findings</span><span>Dropped</span></div>` +
  groups.map((g, gi) => { const ls = LINKS.filter(l => l.grp === g), dr = ls.filter(isDropped).length;
    return `<a class="r" href="#g-${gi}" data-g="${esc(g)}"><span class="g" title="${esc(g)}">${esc(g)}</span>${barsHTML(g, maxN)}<span class="num">${ls.length}</span><span class="dr ${dr ? "" : "z"}">${dr}</span></a>`; }).join("");
const tip = document.getElementById("tip");
document.getElementById("strength").addEventListener("mousemove", e => {
  const r = e.target.closest(".r"); if (!r) { tip.style.display = "none"; return; }
  const g = r.dataset.g, ls = LINKS.filter(l => l.grp === g);
  tip.innerHTML = `<b>${esc(g)}</b>` + KEYS.map(s => `<div class="t"><span>${s}</span><span>${ls.filter(l => strOf(l) === s).length}</span></div>`).join("") +
    `<div class="t" style="border-top:1px solid #374151;margin-top:3px;padding-top:3px"><span>dropped by a reviewer</span><span>${ls.filter(isDropped).length}</span></div>`;
  tip.style.display = "block";
  const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8), y = Math.min(e.clientY + 14, innerHeight - tip.offsetHeight - 8);
  tip.style.left = x + "px"; tip.style.top = y + "px";
});
document.getElementById("strength").addEventListener("mouseleave", () => tip.style.display = "none");

// Matrix: group x score
document.getElementById("matrix").innerHTML = `<table><thead><tr><th class="g">Group <span style="font-weight:400">(findings)</span></th>${SC.map(s =>
  `<th class="${D.unused_scores.includes(s) ? "unused" : ""}" data-s="${s}" title="${esc(D.scores[s].label)}${D.unused_scores.includes(s) ? " · used by no rule" : ""}">${s}</th>`).join("")}</tr></thead><tbody>` +
  groups.map(g => {
    const used = new Set(D.rows.filter(r => r.group === g).flatMap(r => r.scores));
    return `<tr><td class="g"><a href="#g-${groups.indexOf(g)}">${esc(g)}</a><span class="c">${nLinks(g)}</span></td>${SC.map(s => `<td class="${used.has(s) ? "on" : ""}" title="${used.has(s) ? esc(g + " uses " + D.scores[s].label) : ""}">${used.has(s) ? "●" : ""}</td>`).join("")}</tr>`;
  }).join("") + `</tbody></table>`;
function ruleHTML(r) {
  const sc = r.scores.map(s => { const m = D.scores[s];
    return `<span class="chip ${!m ? "bad" : ""}" data-s="${s}" title="${m ? esc(m.label + " · 1 = " + m.high_means) : "not a score"}">${esc(s)}</span>`; }).join("");
  const ca = r.cats.map(c => `<span class="chip cat ${D.cats[c] ? "" : "bad"}" title="${D.cats[c] || 0} places">${esc(c)}<span class="n">${D.cats[c] || 0}</span></span>`).join("");
  const ls = r.links.map(id => { const l = D.links[id];
    return `<li><span class="s ${l.strength}">${esc(l.strength)}</span><b>${esc(l.feature)}</b><br>${esc(l.effect)}<br><span class="t">${esc(l.cited || l.title || "")}${l.year ? " (" + l.year + ")" : ""} · ${esc(l.design || "")} · ${id}</span>${l.cited ? `<span class="mis">⚑ the reviewed citation and the database title differ, check the DOI: database has “${esc(l.title)}”</span>` : ""}${l.reviews.map(v => `<span class="rv"><span class="vd ${v.verdict}">${esc(v.verdict || "note")}</span><b>${esc(v.reviewer)}</b>: ${esc(v.note)}</span>`).join("")}</li>`; }).join("");
  return `<div class="rule" data-i="${r.i}">
    <div class="when">${r.feature_match ? `When the finding's feature contains<br><span class="m">${esc(r.feature_match)}</span>` : `<span class="d">default</span><br>for the group's other findings`}
      <div class="cnt">${r.links.length} finding${r.links.length === 1 ? "" : "s"}</div></div>
    <div>
      <div class="row"><span class="lab">Scores</span>${sc || '<span class="when">none</span>'}</div>
      ${Object.keys(r.better).length ? `<div class="row"><span class="lab">Better end</span>${Object.entries(r.better).map(([s, d]) => `<span class="chip cat" title="score_direction">${esc(s)} ${d === "lower" ? "↓ lower" : "↑ higher"}</span>`).join("")}</div>` : ""}
      ${r.direction ? `<div class="row"><span class="lab">Direction</span><span class="dir">${esc(r.direction)}</span></div>` : ""}
      <div class="row"><span class="lab">Places</span>${ca || '<span class="when">none</span>'}</div>
      ${r.notes ? `<div class="row"><span class="lab">Note</span><span class="note">${esc(r.notes)}</span></div>` : ""}
      ${r.flags.map(f => `<span class="flag">⚑ ${esc(f)}</span>`).join("")}
      ${r.links.length ? `<details class="ev"><summary>Findings this rule receives (${r.links.length})</summary><ul>${ls}</ul></details>` : ""}
    </div></div>`;
}
document.getElementById("groups").innerHTML = groups.map((g, gi) => {
  const rs = D.rows.filter(r => r.group === g);
  rs.sort((a, b) => (a.feature_match ? 1 : 0) - (b.feature_match ? 1 : 0));
  return `<section class="group" id="g-${gi}" data-g="${esc(g)}"><div class="gh"><b>${esc(g)}</b><span>${nLinks(g)} findings · ${rs.length} rule${rs.length === 1 ? "" : "s"}</span>${nLinks(g) ? `<div style="width:min(180px,30%);margin-left:auto;align-self:center">${barsHTML(g, nLinks(g)).replace('class="bars"', 'class="bars" style="height:8px" title="' + esc(KEYS.map(s => s + " " + LINKS.filter(l => l.grp === g && strOf(l) === s).length).join(" · ")) + '"')}</div>` : ""}</div>${rs.map(ruleHTML).join("")}</section>`;
}).join("");
const extra = [];
if (D.unmapped.length) extra.push(`Findings with no rule: ${D.unmapped.join(", ")}.`);
if (D.groups_without_rule.length) extra.push(`Evidence groups with no rule: ${D.groups_without_rule.map(esc).join(", ")}.`);
if (D.unused_scores.length) extra.push(`Scores no rule uses: ${D.unused_scores.join(", ")} (red in the matrix).`);
document.getElementById("foot").innerHTML = extra.join("<br>") + `<br>Built ${D.built} by <code>docs/review/build_feature_map.py</code> from feature_map.csv and data/out/city.sqlite. Rebuild after editing the CSV (and rebuilding the database).`;

function filter() {
  const q = document.getElementById("q").value.trim().toLowerCase(), s = document.getElementById("score").value,
        fo = document.getElementById("flagged").checked;
  for (const sec of document.querySelectorAll(".group")) {
    let any = false;
    for (const el of sec.querySelectorAll(".rule")) {
      const r = D.rows[+el.dataset.i];
      const text = [r.group, r.feature_match, r.scores.join(" "), r.direction, r.cats.join(" "), r.notes,
                    ...r.links.map(id => { const l = D.links[id]; return [l.feature, l.effect, l.title, l.cited, ...l.reviews.map(v => v.note)].join(" "); })].join(" ").toLowerCase();
      const vd = document.getElementById("verdict").value;
      const vOk = !vd || r.links.some(id => { const rv = D.links[id].reviews; return vd === "none" ? !rv.some(v => v.verdict) : rv.some(v => v.verdict === vd); });
      const ok = (!q || text.includes(q)) && (!s || r.scores.includes(s)) && (!fo || r.flags.length) && vOk;
      el.classList.toggle("hide", !ok); any = any || ok;
    }
    sec.classList.toggle("hide", !any);
  }
}
for (const id of ["q", "score", "flagged", "verdict"]) document.getElementById(id).addEventListener("input", filter);
document.getElementById("openall").addEventListener("change", e => document.querySelectorAll("details.ev").forEach(d => d.open = e.target.checked));
document.addEventListener("click", e => {
  const s = e.target.closest("[data-s]"); if (!s) return;
  const sel = document.getElementById("score"); sel.value = sel.value === s.dataset.s ? "" : s.dataset.s; filter();
  document.querySelector(".ctl").scrollIntoView({behavior: "smooth"});
});
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
