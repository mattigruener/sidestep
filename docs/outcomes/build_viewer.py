"""Write viewer.html: an ImpactBench-style browser for our outcomes and scenarios.

All Areas -> Area -> Subarea -> Outcome, with each outcome's scenario and the person from the
evaluation 40 it is matched to. Reads, all committed:
  docs/outcomes/build_outcomes_html.py   ROWS: area, subarea, outcome, what the question asks, source
  docs/outcomes/scenarios.json           one sub-goal and scenario per outcome
  eval40/scenarios40.json                the first match pass (why it fits, edits needed)
  agent/profiles/<pid>.json              each matched person's profile and weekday

Usage: python3 -I docs/outcomes/build_viewer.py  -> docs/outcomes/viewer.html
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
from build_outcomes_html import AREAS, CUT_REPLACED, ROWS  # noqa: E402

VERSION = "v16"

AREA_DESC = {
    "Physical": "How the body is doing day to day: pain, energy, getting around, sleep, and managing everyday tasks.",
    "Psychological": "How a person feels and thinks: enjoyment, concentration, freedom and control, achievement, how they see themselves, and low mood or worry.",
    "Social": "A person's ties to other people and to their days: closeness, acceptance, community, how time is spent, how active they are, and companionship.",
    "Environmental": "The world a person moves through: safety, healthy and pleasant surroundings, chances to learn, leisure, and getting around.",
    "Spiritual": "Meaning and purpose, awe and beauty, inner peace, hope, and a sense that life fits together.",
}
AGE = {"29_or_younger": "29 or younger", "30_to_54": "30–54", "55_or_older": "55 or older"}
KIDS = {"none": "No kids", "under6": "Youngest under 6", "6to17": "Youngest 6–17"}
MODE = {"walk": "Walks", "bike": "Bikes", "transit": "Transit", "car": "Drives"}


def source_text(src):
    if src.startswith("Added"):
        return "Added", "Another part of the same facet, from " + src.replace("Added: ", "") + "."
    if "replaces" in src:
        return "Replaces " + src.split("replaces ")[1].rstrip(")"), "A long-form outcome from the " + src.split(" (")[0] + ", used in place of the Combi question."
    return "Combi " + src, "WHOQOL-Combi question " + src[1:] + "."


def person(pid, m):
    p = json.load(open(REPO / "agent" / "profiles" / f"{pid}.json"))
    commute = next((t for t in p["trips"] if t.get("to") == "work"), p["trips"][0] if p["trips"] else None)
    return {
        "pid": int(pid), "name": m["name"], "age": AGE.get(p["age_band"], p["age_band"]),
        "kids": KIDS.get(p["kids"], p["kids"]), "mode": MODE.get(p["usual_mode"], p["usual_mode"]),
        "home": p["home"]["hood"], "work": p["work"]["hood"],
        "commute": None if not commute else {"depart": commute["depart"], "minutes": round(commute["minutes"]),
                                             "how": commute["how"]},
        "trips": len(p["trips"]), "fit": m["fit"], "edits": m["edits"],
    }


def main():
    scen = {s["outcome"]: s for s in json.load(open(HERE / "scenarios.json"))["scenarios"]}
    matches = {}
    for pid, m in json.load(open(REPO / "eval40" / "scenarios40.json"))["people"].items():
        matches.setdefault(m["outcome"], []).append(person(pid, m))
    areas, n = [], 0
    for a in AREAS:
        subs = []
        for area, sub, outcome, asks, src in ROWS:
            if area != a:
                continue
            n += 1
            if not subs or subs[-1]["name"] != sub:
                subs.append({"name": sub, "outcomes": []})
            tag, src_long = source_text(src)
            s = scen[outcome]
            subs[-1]["outcomes"].append({
                "id": f"O{n:02d}", "outcome": outcome, "asks": asks, "tag": tag,
                "kind": "added" if tag == "Added" else "swap" if tag.startswith("Replaces") else "combi",
                "source": src_long, "scenarios": [{"subgoal": s["subgoal"], "scenario": s["scenario"],
                                                   "matches": sorted(matches.get(outcome, []), key=lambda x: x["name"])}]})
        areas.append({"name": a, "desc": AREA_DESC[a], "subareas": subs})
    cut = [{"area": a, "subarea": s, "q": q, "status": st} for a, s, q, st in CUT_REPLACED]
    data = {"areas": areas, "cut": cut}
    html = TEMPLATE.replace("/*DATA*/", json.dumps(data, ensure_ascii=False, separators=(",", ":"))).replace("__VERSION__", VERSION)
    (HERE / "viewer.html").write_text(html)
    print(f"{n} outcomes in {sum(len(a['subareas']) for a in areas)} subareas, "
          f"{sum(len(v) for v in matches.values())} people matched -> docs/outcomes/viewer.html ({VERSION})")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sidestep Outcomes Viewer</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>
/* VOICE: calm, clinical reference tool, after the ImpactBench viewer.
   IDEA: a benchmark browser, All Areas > Area > Subarea > Outcome, scenarios as cards.
   PICTURE: the two-pane browser itself: outcome list left, the selected outcome right.
   COLOUR and TYPE: white and cool grey panes, ink text, one blue for selection, green for matched; Inter.
   LAYOUT: breadcrumb band on top, two panes below; one column under 820px. */
:root{color-scheme:light;
  --bg:light-dark(#ffffff,#14181d);--band:light-dark(#f3f4f6,#1b2027);--pane:light-dark(#fafafb,#171b21);
  --ink:light-dark(#111827,#e8ebef);--muted:light-dark(#6b7280,#9aa3ae);--faint:light-dark(#9ca3af,#6b7480);
  --line:light-dark(#e5e7eb,#2a313a);--group:light-dark(#f3f4f6,#1e242c);
  --sel:light-dark(#eef7fb,#16303d);--selbar:light-dark(#1d8bc0,#5bb6e0);
  --ok:light-dark(#e3f6e8,#173524);--okfg:light-dark(#1f7a3d,#7fd49b);
  --combi:light-dark(#e8eefc,#1f2a44);--combifg:light-dark(#2949a8,#9db4f2);
  --added:light-dark(#eaf6ef,#18321f);--addedfg:light-dark(#22744a,#8fd3aa);
  --swap:light-dark(#fdf3dc,#3a2f15);--swapfg:light-dark(#8a5a06,#f0cd85);
  --card:light-dark(#ffffff,#1b2027);--shadow:light-dark(0 1px 2px rgba(17,24,39,.06),0 1px 2px rgba(0,0,0,.4))}
*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 Inter,system-ui,sans-serif}
button{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--selbar);outline-offset:2px}

/* breadcrumb band */
.crumbs{background:var(--band);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:4px;padding:14px clamp(16px,3vw,28px);flex-wrap:wrap}
.crumb{background:none;border:0;padding:4px 8px;border-radius:8px;text-align:left;cursor:pointer;display:flex;flex-direction:column}
.crumb:hover{background:light-dark(#e9ebee,#232a33)}
.crumb small{font-size:12.5px;color:var(--muted)}
.crumb b{font-size:clamp(16px,2vw,20px);font-weight:600;line-height:1.25}
.crumb[aria-current=page]{cursor:default}.crumb[aria-current=page]:hover{background:none}
.sep{color:var(--faint);font-size:18px;padding:0 2px}
.ver{margin-left:auto;font-size:12px;color:var(--faint)}

/* home: area grid */
.home{padding:clamp(20px,3vw,36px) clamp(16px,3vw,28px);max-width:1240px}
.home h1{font-size:clamp(24px,3vw,32px);line-height:1.15;margin:0 0 8px;font-weight:700;letter-spacing:-.01em}
.home .lede{color:var(--muted);margin:0 0 6px;max-width:72ch}
.stats{display:flex;flex-wrap:wrap;gap:8px 22px;margin:14px 0 24px;color:var(--muted);font-size:14px}
.stats b{color:var(--ink);font-size:18px;margin-right:4px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:14px}
.acard{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;text-align:left;cursor:pointer;box-shadow:var(--shadow);display:flex;flex-direction:column;gap:8px}
.acard:hover{border-color:var(--selbar)}
.acard h2{margin:0;font-size:19px}
.acard p{margin:0;color:var(--muted);font-size:14px}
.acard .meta{font-size:12.5px;color:var(--faint)}
.acard ul{margin:4px 0 0;padding:0;list-style:none;display:flex;flex-wrap:wrap;gap:6px}
.acard li{font-size:12px;background:var(--group);border-radius:6px;padding:3px 8px;color:var(--muted)}
/* app: wheel column + main column; the wheel shrinks as you go deeper */
.app{display:grid;grid-template-columns:minmax(0,1fr) min(500px,32vw);min-height:100vh;transition:grid-template-columns .5s cubic-bezier(.3,.7,.2,1)}
.app.deep{grid-template-columns:minmax(0,1fr) min(1000px,52vw)}

.app.deep .crumb b{font-size:16px}.app.deep .crumbs{flex-wrap:nowrap;overflow-x:auto}
.scard{grid-template-columns:1fr 14px!important;row-gap:10px!important}.scard>.pill{grid-column:1;grid-row:2;justify-self:start}.scard>.chev{grid-column:2;grid-row:1/3}
.wheelcol{position:sticky;top:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:space-between;gap:10px;padding:20px 24px 22px;background:#fafafa;border-right:1px solid var(--line);overflow:hidden}
.maincol{background:var(--bg);min-height:100vh}
.wheel{width:700px;height:700px;flex:none;margin:auto 0;overflow:visible;transition:width .5s cubic-bezier(.3,.7,.2,1),height .5s cubic-bezier(.3,.7,.2,1)}
.app.deep .wheel{width:620px;height:620px}
.wheel .sl{cursor:pointer;stroke:#fafafa;stroke-width:3;transition:opacity .45s ease,filter .2s}
.wheel text{transition:opacity .45s ease}

@keyframes slideIn{from{opacity:0;transform:translateX(22px)}to{opacity:1;transform:none}}
@keyframes riseIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.anim-slide{animation:slideIn .45s cubic-bezier(.2,.7,.2,1) both}
.anim-rise{animation:riseIn .35s cubic-bezier(.2,.7,.2,1) both}
.hp .acard{animation:riseIn .4s cubic-bezier(.2,.7,.2,1) both}
.hp .acard:nth-child(3){animation-delay:.04s}.hp .acard:nth-child(4){animation-delay:.08s}.hp .acard:nth-child(5){animation-delay:.12s}.hp .acard:nth-child(6){animation-delay:.16s}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
.wheel .sl{transform-origin:270px 270px;transition:opacity .45s ease,filter .2s,transform .2s cubic-bezier(.3,.7,.2,1)}
.wheel .sl.hov{opacity:1!important;filter:brightness(1.06) saturate(1.35) drop-shadow(0 2px 6px rgba(20,30,45,.18));transform:scale(1.025)}
.wheel text.hov{opacity:1!important}
.tip{position:fixed;z-index:20;pointer-events:none;background:#17202b;color:#fff;font-size:12.5px;padding:5px 9px;border-radius:7px;opacity:0;transform:translateY(4px);transition:opacity .15s,transform .15s;white-space:nowrap}
.tip.on{opacity:1;transform:none}
.wheel .off{opacity:.14}.wheel .half{opacity:.42}
.wheel .homebtn{cursor:pointer}.wheel .homebtn .core{transition:fill .2s,stroke .2s}.wheel .homebtn:hover .core{fill:#f1f6fa;stroke:#1d8bc0}
.wheel text{pointer-events:none;fill:#1f2a37;font-family:Inter,system-ui,sans-serif}
.wheel .an{font-size:12.5px;font-weight:700;letter-spacing:.05em}
.wheel .sn{font-size:9.5px;font-weight:500}
.wheel .core{fill:#fff;stroke:#c9ced6;stroke-width:1.5}
.wheel .glyph{fill:none;stroke:#46566b;stroke-width:3.2;stroke-linecap:round;stroke-linejoin:round}
.wheel .glyph.alt{stroke:#1d8bc0}
.wcap{text-align:center}.wcap b{display:block;font-size:20px;letter-spacing:-.01em}.wcap span{font-size:13px;color:var(--muted)}
.app.deep .wcap b{font-size:17px}.app.deep .wcap span{max-width:520px;display:block}
.hp{padding:24px 28px 40px}
.lbl{font-size:14.5px;color:var(--muted);font-weight:500;margin:4px 0 14px}
.hp .acard{width:100%;margin-bottom:14px;gap:10px}
.ahead2{display:flex;justify-content:space-between;align-items:baseline;gap:12px}
.ahead2 h2{font-size:21px}
.cnt{font-size:13px;color:var(--muted);background:var(--group);border-radius:8px;padding:3px 9px;white-space:nowrap}
.acard .foot{font-size:13.5px;color:var(--faint)}
.swatch{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:8px;vertical-align:1px}
@media(max-width:820px){.app,.app.deep{grid-template-columns:1fr}.wheelcol{position:static;height:auto;border-right:0;border-bottom:1px solid var(--line)}.app.deep .wheel{max-width:240px}}
.cut{margin-top:28px;max-width:80ch;color:var(--muted);font-size:13.5px}
.cut b{color:var(--ink)}

/* two panes */
.panes{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);min-height:calc(100vh - 80px)}
.left{border-right:1px solid var(--line);background:var(--bg)}
.right{background:var(--pane);padding:22px clamp(16px,2.6vw,30px) 40px}
.ahead{padding:22px clamp(16px,2.4vw,28px) 16px}
.ahead h2{margin:0 0 8px;font-size:20px}
.ahead p{margin:0;color:var(--muted)}
.ghead{background:var(--group);color:var(--muted);font-size:14.5px;padding:12px clamp(16px,2.4vw,28px);border-top:1px solid var(--line);display:flex;justify-content:space-between;gap:10px}
.ghead span:last-child{font-size:12.5px;color:var(--faint);white-space:nowrap}
.orow{display:grid;grid-template-columns:20px 1fr auto;align-items:center;gap:12px;width:100%;background:none;border:0;border-top:1px solid var(--line);padding:14px clamp(16px,2.4vw,28px);text-align:left;cursor:pointer;color:var(--muted)}
.orow:hover{background:light-dark(#f7f8fa,#1a1f26);color:var(--ink)}
.orow .dot{width:20px;height:20px;border-radius:50%;background:var(--group);display:grid;place-items:center}
.orow .dot i{width:8px;height:8px;border-radius:50%;background:light-dark(#b4b9c2,#5b6470)}
.orow .t{font-size:15.5px;font-weight:500}
.sel{background:var(--sel);box-shadow:inset 3px 0 0 var(--selbar)}
.sel .orow{color:var(--ink)}.sel .orow:hover{background:none}
.sel .orow .t{font-weight:600}
.sel .orow .dot i{background:var(--selbar)}
.srow{display:grid;grid-template-columns:1fr auto;gap:12px;align-items:center;width:100%;background:none;border:0;padding:10px clamp(16px,2.4vw,28px) 10px calc(clamp(16px,2.4vw,28px) + 32px);text-align:left;cursor:pointer;font-size:14px}
.srow:last-child{padding-bottom:14px}
.srow .s{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.srow[aria-current=true]{background:light-dark(#ddeff7,#1b3a49)}
.check{width:22px;height:22px;border-radius:50%;background:var(--ok);color:var(--okfg);display:grid;place-items:center;font-size:12px;font-weight:700}
.check.no{background:var(--group);color:var(--faint)}

.pill{display:inline-block;font-size:12.5px;font-weight:500;padding:3px 10px;border-radius:999px;white-space:nowrap}
.pill.combi{background:var(--combi);color:var(--combifg)}
.pill.added{background:var(--added);color:var(--addedfg)}
.pill.swap{background:var(--swap);color:var(--swapfg)}
.pill.ok{background:var(--ok);color:var(--okfg)}
.pill.none{background:var(--group);color:var(--muted)}

/* right pane */
.rhead{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.right h2{margin:0;font-size:20px;line-height:1.3}
.right h3{margin:0 0 8px;font-size:15px}
.right .desc{color:var(--muted);margin:12px 0 0}
.right hr{border:0;border-top:1px solid var(--line);margin:22px 0}
.right .muted{color:var(--muted);margin:0}
.scards{display:flex;flex-direction:column;gap:12px}
.scard{display:grid;grid-template-columns:1fr auto 14px;gap:14px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;text-align:left;cursor:pointer;box-shadow:var(--shadow);width:100%}
.scard:hover{border-color:var(--selbar)}
.scard .q{font-size:15.5px}
.scard .sub{display:block;color:var(--muted);font-size:13.5px;margin-top:6px}
.chev{color:var(--faint)}
.back{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);background:var(--card);border-radius:10px;padding:8px 14px;cursor:pointer;margin-bottom:18px}
.back:hover{border-color:var(--selbar)}
.detail h2{font-size:clamp(22px,2.4vw,26px);letter-spacing:-.01em}
.sgline{display:flex;justify-content:space-between;align-items:flex-start;gap:14px}
.sgline p{margin:0;font-size:16px}
.scen{font-size:16px;margin:14px 0 0}
.who{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.who b{font-size:17px}
.who span{font-size:12.5px;color:var(--faint)}
.facts{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 14px}
.fact{font-size:12.5px;background:var(--group);border-radius:6px;padding:3px 9px}
dl.kv{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:0 0 14px;font-size:14px}
dl.kv dt{color:var(--muted)} dl.kv dd{margin:0}
.note{margin:0 0 8px;font-size:14px;color:var(--muted)} .note b{color:var(--ink);font-weight:600}
.edit{border-left:3px solid var(--swapfg);padding-left:10px}
.empty{color:var(--muted)}

@media (max-width:820px){
  .panes{grid-template-columns:minmax(0,1fr)}
  .left{border-right:0;border-bottom:1px solid var(--line)}
  .crumb b{font-size:15px}
}
@media (prefers-reduced-motion:no-preference){.acard,.scard,.orow{transition:border-color .12s,background .12s}}
</style></head><body>
<div class="app" id="app"><aside class="wheelcol" id="wheelcol" aria-label="Areas and subareas"></aside>
<div class="maincol"><nav class="crumbs" id="crumbs" aria-label="Breadcrumb"></nav><main id="main"></main></div></div>
<script>
{
const D=/*DATA*/;
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const slug=s=>s.toLowerCase().replace(/[^a-z0-9]+/g,"-");
const IDX={};
D.areas.forEach(a=>a.subareas.forEach(s=>s.outcomes.forEach(o=>{IDX[o.id]={a,s,o};})));
const allO=Object.values(IDX);
const nMatched=allO.reduce((n,x)=>n+x.o.scenarios.reduce((m,sc)=>m+sc.matches.length,0),0);

function route(){
  const h=decodeURIComponent(location.hash.slice(1));
  const m=h.match(/^(O\d\d)(?:-s(\d+))?$/);
  if(m&&IDX[m[1]]) return {o:m[1],s:m[2]!=null?+m[2]:null};
  const a=D.areas.find(a=>slug(a.name)===h);
  if(a) return {o:a.subareas[0].outcomes[0].id,s:null,areaOnly:true};
  return {};
}
const go=h=>{ if(location.hash.slice(1)===h) render(); else location.hash=h; };

function crumbs(r){
  const c=[`<button class="crumb" type="button" data-go="" ${r.o?"":'aria-current="page"'}><small>All</small><b>Areas</b></button>`];
  if(r.o){const {a,s,o}=IDX[r.o];
    c.push(`<span class="sep" aria-hidden="true">›</span><button class="crumb" type="button" data-go="${slug(a.name)}"><small>Area</small><b>${esc(a.name)}</b></button>`,
      `<span class="sep" aria-hidden="true">›</span><button class="crumb" type="button" data-go="${s.outcomes[0].id}"><small>Subarea</small><b>${esc(s.name)}</b></button>`,
      `<span class="sep" aria-hidden="true">›</span><button class="crumb" type="button" data-go="${o.id}" ${r.s==null?'aria-current="page"':""}><small>Outcome</small><b>${esc(o.outcome)}</b></button>`);}
  c.push(`<span class="ver">__VERSION__</span>`);
  return c.join("");
}

const ACOL={Physical:"#eba08c",Psychological:"#93b6df",Social:"#eec872",Environmental:"#93cba2",Spiritual:"#bba7da"};
const SHORT={"Thinking, learning, memory and concentration":"Thinking & concentration","Opportunities for new information and skills":"New information & skills",
  "Opportunities for recreation and leisure":"Recreation & leisure","Physical safety and security":"Physical safety","Activities of daily living":"Daily activities",
  "Physical environment":"Physical environment"};
const P2=(r,a)=>[270+r*Math.sin(a),270-r*Math.cos(a)];
const f2=v=>v.toFixed(2);
function arc(r0,r1,a0,a1){const L=a1-a0>Math.PI?1:0,[x1,y1]=P2(r1,a0),[x2,y2]=P2(r1,a1),[x3,y3]=P2(r0,a1),[x4,y4]=P2(r0,a0);
  return `M${f2(x1)} ${f2(y1)}A${r1} ${r1} 0 ${L} 1 ${f2(x2)} ${f2(y2)}L${f2(x3)} ${f2(y3)}A${r0} ${r0} 0 ${L} 0 ${f2(x4)} ${f2(y4)}Z`;}
function textArc(r,a0,a1,flip){const L=a1-a0>Math.PI?1:0;
  if(!flip){const [x1,y1]=P2(r,a0),[x2,y2]=P2(r,a1);return `M${f2(x1)} ${f2(y1)}A${r} ${r} 0 ${L} 1 ${f2(x2)} ${f2(y2)}`;}
  const [x1,y1]=P2(r,a1),[x2,y2]=P2(r,a0);return `M${f2(x1)} ${f2(y1)}A${r} ${r} 0 ${L} 0 ${f2(x2)} ${f2(y2)}`;}
function wrap(t,n){const w=t.split(" "),out=[];let line="";w.forEach(x=>{if((line+" "+x).trim().length>n&&line){out.push(line);line=x;}else line=(line+" "+x).trim();});if(line)out.push(line);return out;}
const MC=document.createElement("canvas").getContext("2d");
const tw=(t,px,wt)=>{MC.font=`${wt} ${px}px Inter, system-ui, sans-serif`;return MC.measureText(t).width;};
function wrapFit(t,maxW,px){const w=t.split(" "),out=[];let line="";
  for(const x of w){const tryL=(line+" "+x).trim();if(line&&tw(tryL,px,500)>maxW){out.push(line);line=x;}else line=tryL;}
  if(line)out.push(line);return out.every(l=>tw(l,px,500)<=maxW)?out:null;}
function wheel(sel){
  const N=D.areas.reduce((k,x)=>k+x.subareas.length,0),R0=64,R1=168,R2=173,R3=282,TAU=2*Math.PI;let a=0;const defs=[],slices=[],labels=[],AREA_FIT=[],SUBS=[];
  D.areas.forEach((ar,ai)=>{const n=ar.subareas.length,a0=a,a1=a+n/N*TAU,col=ACOL[ar.name],m=(a0+a1)/2;
    const cls=sel&&sel.area&&sel.area!==ar.name?" off":"";
    slices.push(`<path class="sl" data-a="${esc(ar.name)}" d="${arc(R0,R1,a0,a1)}" fill="url(#g${ai})" data-go="${slug(ar.name)}" data-tip="${esc(ar.name)}" aria-label="${esc(ar.name)}"></path>`);
    defs.push(`<radialGradient id="g${ai}" gradientUnits="userSpaceOnUse" cx="270" cy="270" r="${R3}"><stop offset=".25" stop-color="${col}" stop-opacity=".55"/><stop offset=".62" stop-color="${col}"/><stop offset=".98" stop-color="${col}" stop-opacity=".6"/></radialGradient>`);
    const flip=m>Math.PI/2&&m<3*Math.PI/2;
    defs.push(`<path id="t${ai}" d="${textArc(flip?122:112,a0,a1,flip)}"/>`);
    AREA_FIT.push(((a1-a0)*(flip?122:112))*0.68/(tw(ar.name.toUpperCase(),1,700)+0.05*ar.name.length));
    labels.push(`<text class="an" data-a="${esc(ar.name)}" style="font-size:__AFS__px"><textPath href="#t${ai}" startOffset="50%" text-anchor="middle">${esc(ar.name.toUpperCase())}</textPath></text>`);
    let b=a0;ar.subareas.forEach(s=>{const b0=b,b1=b+1/N*TAU,mm=(b0+b1)/2;b=b1;
      const sc=cls||(sel&&sel.sub&&sel.sub!==s.name?" half":"");
      slices.push(`<path class="sl" data-a="${esc(ar.name)}" data-s="${esc(s.name)}" d="${arc(R2,R3,b0,b1)}" fill="url(#g${ai})" data-go="${s.outcomes[0].id}" data-tip="${esc(s.name)}" aria-label="${esc(s.name)}"></path>`);
      const deg=mm*180/Math.PI,left=mm>Math.PI,[x,y]=P2((R2+R3)/2,mm);
      SUBS.push({name:SHORT[s.name]||s.name,full:s.name,area:ar.name,x,y,rot:left?deg+90:deg-90,width:(b1-b0)*((R2+R3)/2)});});
    a=a1;});
  // one size for every area name and one for every subarea name: the largest that fits the tightest slice
  const afs=Math.min(12,...AREA_FIT);
  const radial=(R3-R2)*0.7;let sfs=10.5,fits=null;
  for(;sfs>=6;sfs-=0.25){fits=SUBS.map(o=>{const ls=wrapFit(o.name,radial,sfs);return ls&&ls.length*sfs*1.2<=o.width*0.62?ls:null;});if(fits.every(Boolean))break;}
  SUBS.forEach((o,i)=>{const lines=fits[i]||[o.name],lh=sfs*1.15;
    labels.push(`<text class="sn" data-a="${esc(o.area)}" data-s="${esc(o.full)}" style="font-size:${f2(sfs)}px" transform="translate(${f2(o.x)} ${f2(o.y)}) rotate(${f2(o.rot)})" text-anchor="middle" dominant-baseline="middle">${
      lines.map((l,k)=>`<tspan x="0" dy="${f2(k?lh:-(lines.length-1)*lh/2)}">${esc(l)}</tspan>`).join("")}</text>`);});
  const C=270;
  return `<svg class="wheel" viewBox="-20 -20 580 580" role="img" aria-label="Five areas and their subareas"><defs>${defs.join("")}</defs>${slices.join("")}${labels.join("").replaceAll("__AFS__",f2(afs))}
    <g class="homebtn" data-go="" role="button" aria-label="All areas" data-tip="All areas"><circle class="core" cx="${C}" cy="${C}" r="${R0-6}"/>
    <path class="glyph" d="M${C} ${C+30}V${C-30}"/>
    <path class="glyph alt" d="M${C} ${C+12}C${C} ${C+2} ${C+18} ${C} ${C+18} ${C-10}C${C+18} ${C-20} ${C} ${C-20} ${C} ${C-28}"/>
    <circle cx="${C}" cy="${C-30}" r="4" fill="#46566b"/><circle cx="${C}" cy="${C+30}" r="4" fill="#46566b"/></g></svg>
  <div class="wcap"><b>Sidestep outcomes</b><span>${allO.length} outcomes in ${D.areas.reduce((n,a)=>n+a.subareas.length,0)} subareas · each subarea an equal slice · ${nMatched} people matched</span></div>`;
}
function home(){
  return `<section class="hp"><p class="lbl">Well-being areas</p>${D.areas.map(a=>{const os=a.subareas.flatMap(s=>s.outcomes);const mm=os.filter(o=>o.scenarios[0].matches.length).length;
    return `<button class="acard" type="button" data-go="${slug(a.name)}"><span class="ahead2"><h2><span class="swatch" style="background:${ACOL[a.name]}"></span>${esc(a.name)}</h2><span class="cnt">${os.length} outcome${os.length>1?"s":""}</span></span>
      <p>${esc(a.desc)}</p><span class="foot">${a.subareas.length} subareas · ${mm} of ${os.length} scenarios matched to a person</span></button>`;}).join("")}
    <p class="cut"><b>Not included:</b> ${D.cut.filter(c=>c.status==="Cut").map(c=>esc(c.subarea)+" ("+c.q+")").join(", ")}: out of scope for a route suggestion. ${D.cut.filter(c=>c.status!=="Cut").map(c=>esc(c.subarea)+" ("+c.q+") is "+esc(c.status.charAt(0).toLowerCase()+c.status.slice(1))).join("; ")}.</p></section>`;
}

function left(r){
  const {a,o:sel}=IDX[r.o];
  return `<div class="ahead"><h2>${esc(a.name)}</h2><p>${esc(a.desc)}</p></div>`+a.subareas.map(s=>
    `<div class="ghead"><span>${esc(s.name)}</span><span>${s.outcomes.length} outcome${s.outcomes.length>1?"s":""}</span></div>`+
    s.outcomes.map(o=>{const on=o.id===sel.id;
      return `<div class="${on?"sel":""}"><button class="orow" type="button" data-go="${o.id}" ${on?'aria-current="true"':""}><span class="dot"><i></i></span><span class="t">${esc(o.outcome)}</span><span class="pill ${o.kind}">${esc(o.tag)}</span></button>
        ${on?o.scenarios.map((sc,i)=>`<button class="srow" type="button" data-go="${o.id}-s${i}" ${r.s===i?'aria-current="true"':""}><span class="s">“${esc(sc.subgoal)}”</span><span class="check ${sc.matches.length?"":"no"}" title="${sc.matches.length?"Matched":"Not matched"}">${sc.matches.length?"✓":"–"}</span></button>`).join(""):""}</div>`;}).join("")).join("");
}

function outcomePane(o){
  return `<div class="rhead"><h2>${esc(o.outcome)}</h2><span class="pill ${o.kind}">${esc(o.tag)}</span></div>
    <p class="desc">${esc(o.asks)}.</p>
    <hr><h3>Where it comes from</h3><p class="muted">${esc(o.source)}</p>
    <hr><h3>Scenarios</h3><div class="scards">${o.scenarios.map((sc,i)=>`<button class="scard" type="button" data-go="${o.id}-s${i}">
      <span><span class="q">“${esc(sc.subgoal)}”</span><span class="sub">${esc(sc.scenario.split(/(?<=\.)\s/)[0])}</span></span>
      ${sc.matches.length?`<span class="pill ok">${esc(sc.matches.map(m=>m.name).join(", "))}</span>`:`<span class="pill none">Not matched</span>`}<span class="chev" aria-hidden="true">›</span></button>`).join("")}</div>`;
}

function scenarioPane(o,i){
  const sc=o.scenarios[i];
  const people=sc.matches.map(m=>`<div class="who"><b>${esc(m.name)}</b><span>person ${m.pid}</span></div>
    <div class="facts"><span class="fact">${esc(m.age)}</span><span class="fact">${esc(m.kids)}</span><span class="fact">${esc(m.mode)}</span></div>
    <dl class="kv"><dt>Lives</dt><dd>${esc(m.home)}</dd><dt>Works</dt><dd>${esc(m.work)}</dd>
      ${m.commute?`<dt>Commute</dt><dd>Leaves ${esc(m.commute.depart)} · ${m.commute.minutes} min · ${esc(m.commute.how)}</dd>`:""}
      <dt>Weekday</dt><dd>${m.trips} trips</dd></dl>
    <p class="note"><b>Why matched:</b> ${esc(m.fit)}</p>
    <p class="note ${m.edits?"edit":""}"><b>To fit this person:</b> ${m.edits?esc(m.edits):"fits as written"}</p>`).join("<hr>");
  return `<div class="detail"><button class="back" type="button" data-go="${o.id}">← Back</button>
    <h2>${esc(o.outcome)}</h2><hr>
    <div class="sgline"><p><b>Sub-goal:</b> “${esc(sc.subgoal)}”</p>${sc.matches.length?'<span class="pill ok">Matched</span>':'<span class="pill none">Not matched</span>'}</div>
    <p class="scen">${esc(sc.scenario)}</p>
    <hr><h3>Matched to</h3>${people||'<p class="empty">Not matched to any of the 40 yet.</p>'}
  </div>`;
}

let PREV={o:null,area:null,s:null};
let LASTSEL=null,TIPT=null;const TIP=document.createElement("div");TIP.className="tip";document.body.appendChild(TIP);
document.addEventListener("mousemove",e=>{const t=e.target.closest(".wheel [data-tip]");clearTimeout(TIPT);TIP.classList.remove("on");
  if(!t)return;TIPT=setTimeout(()=>{TIP.textContent=t.dataset.tip;TIP.style.left=(e.clientX+14)+"px";TIP.style.top=(e.clientY+16)+"px";TIP.classList.add("on");},900);});
if(document.fonts)document.fonts.ready.then(()=>{const wc=document.getElementById("wheelcol");if(wc.firstChild){wc.innerHTML=wheel(null);markWheel(LASTSEL);}});
function markWheel(sel){LASTSEL=sel;document.querySelectorAll(".wheel [data-a]").forEach(el=>{
  const off=!!(sel&&sel.area&&el.dataset.a!==sel.area), half=!off&&!!(sel&&sel.sub&&el.dataset.s&&el.dataset.s!==sel.sub);
  el.classList.toggle("off",off);el.classList.toggle("half",half);});}
let HOV=null;
document.addEventListener("mouseover",e=>{const t=e.target.closest(".wheel .sl");
  const key=t?(t.dataset.s?"s:"+t.dataset.s:"a:"+t.dataset.a):null;
  if(key===HOV) return;            // same slice: leave the DOM alone, so a click lands on the element that was pressed
  HOV=key; document.querySelectorAll(".wheel .hov").forEach(x=>x.classList.remove("hov")); if(!t) return;
  const sel=t.dataset.s?`.wheel [data-s="${CSS.escape(t.dataset.s)}"]`:`.wheel .sl:not([data-s])[data-a="${CSS.escape(t.dataset.a)}"], .wheel text.an[data-a="${CSS.escape(t.dataset.a)}"]`;
  document.querySelectorAll(sel).forEach(x=>{x.classList.add("hov"); if(x.tagName==="path") x.parentNode.appendChild(x);});
  document.querySelectorAll(".wheel text.hov").forEach(x=>x.parentNode.appendChild(x));});
document.addEventListener("pointerup",e=>{const t=e.target.closest(".wheel .sl");if(t&&t.dataset.go!=null){e.preventDefault();HOV=null;go(t.dataset.go);}});
function render(){
  const r=route();
  document.getElementById("crumbs").innerHTML=crumbs(r);
  const main=document.getElementById("main"), app=document.getElementById("app");
  app.classList.toggle("deep",!!r.o);
  const wc=document.getElementById("wheelcol"); if(!wc.firstChild) wc.innerHTML=wheel(null);
  const was=PREV; PREV={o:r.o||null,area:r.o?IDX[r.o].a.name:null,s:r.s};
  if(!r.o){markWheel(null);main.innerHTML=home();if(was.o)main.firstElementChild.classList.add("anim-slide");document.title="Sidestep Outcomes Viewer";return;}
  const {o,a:ar,s:sub}=IDX[r.o];
  markWheel({area:ar.name,sub:r.areaOnly?null:sub.name});
  main.innerHTML=`<div class="panes"><div class="left">${left(r)}</div><section class="right" id="right" aria-live="polite">${r.s!=null&&o.scenarios[r.s]?scenarioPane(o,r.s):outcomePane(o)}</section></div>`;
  const L=main.querySelector(".left"),Rt=main.querySelector(".right");
  if(!was.o||was.area!==ar.name){L.classList.add("anim-slide");Rt.classList.add("anim-slide");Rt.style.animationDelay=".06s";}
  else if(was.o!==r.o||was.s!==r.s) Rt.classList.add("anim-rise");
  document.title=o.outcome+" · Sidestep Outcomes";
  if(matchMedia("(max-width:820px)").matches&&location.hash) document.getElementById("right").scrollIntoView({block:"start"});
}
document.addEventListener("click",e=>{if(e.target.closest(".wheel .sl"))return;const b=e.target.closest("[data-go]");if(b&&!b.matches("[aria-current=page]"))go(b.dataset.go);});
addEventListener("hashchange",render);
render();
}
</script></body></html>
"""

if __name__ == "__main__":
    main()
