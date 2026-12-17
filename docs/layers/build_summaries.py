"""Write the Summary tab (plain words + maths) into every data-layer page, next to its Details tab.

Text and formulas live in summaries.py. The block between the summary markers is replaced on each run; everything
after it, the hand-written details, is left alone. Formulas become MathML, which browsers draw themselves.
The last step of each score is also recomputed from the stored values in data/out/scores (see CHECK).

Run from the repository root:  python3 docs/layers/build_summaries.py      (standard library only)
"""
from __future__ import annotations

import html
import json
import math
import re
import sys
from pathlib import Path

from summaries import SUMMARIES

HERE = Path(__file__).resolve().parent
SCORES = HERE.parent.parent / "data/out/scores"
START, END = "<!-- summary:start, written by build_summaries.py -->", "<!-- summary:end -->"
CLOSE = "</section><!-- details:end -->"

# ---------------------------------------------------------------- a small LaTeX subset -> MathML
GREEK = dict(sigma="σ", eta="η", kappa="κ", tau="τ", rho="ρ", pi="π", mu="μ", lambda_="λ", omega="ω", beta="β", delta="δ", ell="ℓ")
GREEK["lambda"] = GREEK.pop("lambda_")
OPS = {"times": "×", "cdot": "·", "le": "≤", "ge": "≥", "in": "∈"}
FUNCS = {"ln", "log", "min", "max", "tan"}
SPACE = {",": "0.17em", ";": "0.28em", "quad": "1em"}
TOKEN = re.compile(r"\\text\{[^}]*\}|\\begin\{cases\}|\\end\{cases\}|\\\\|\\[A-Za-z]+|\\[,;]|\d+(?:\.\d+)?|\s+|.")


class Tex:
    def __init__(self, s):
        self.t = [x for x in TOKEN.findall(s) if not x.isspace()]
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def next(self):
        self.i += 1
        return self.t[self.i - 1]

    def seq(self, *stops):
        out = []
        while self.peek() is not None and self.peek() not in stops:
            out.append(self.scripts())
        return "<mrow>" + "".join(out) + "</mrow>"

    def group(self):
        if self.peek() != "{":
            return self.atom()[0]
        self.next()
        r = self.seq("}")
        self.next()
        return r

    def scripts(self):
        base, limits = self.atom()
        sub = sup = None
        while self.peek() in ("_", "^"):
            if self.next() == "_":
                sub = self.group()
            else:
                sup = self.group()
        kind = ("munder", "mover", "munderover") if limits else ("msub", "msup", "msubsup")
        if sub and sup:
            return f"<{kind[2]}>{base}{sub}{sup}</{kind[2]}>"
        if sub or sup:
            k = kind[0] if sub else kind[1]
            return f"<{k}>{base}{sub or sup}</{k}>"
        return base

    def atom(self):
        x = self.next()
        if x[0].isdigit():
            return f"<mn>{int(x):,}</mn>" if x.isdigit() and len(x) > 4 else f"<mn>{x}</mn>", False
        if x.startswith(r"\text{"):
            return f"<mtext>{html.escape(x[6:-1]).replace(' ', '&#160;')}</mtext>", False
        if x == r"\begin{cases}":
            rows = [[]]
            while True:
                rows[-1].append(self.seq("&", r"\\", r"\end{cases}"))
                y = self.next()
                if y == r"\\":
                    rows.append([])
                elif y != "&":
                    break
            body = "".join("<mtr>" + "".join(f'<mtd style="text-align:left">{c}</mtd>' for c in r) + "</mtr>" for r in rows)
            return f'<mrow><mo stretchy="true">{{</mo><mtable class="cases">{body}</mtable></mrow>', False
        if x[0] == "\\":
            n = x[1:]
            if n == "frac":
                return f"<mfrac>{self.group()}{self.group()}</mfrac>", False
            if n == "sqrt":
                return f"<msqrt>{self.group()}</msqrt>", False
            if n == "bar":
                return f'<mover accent="true">{self.group()}<mo>¯</mo></mover>', False
            if n == "clip":
                return f'<msubsup><mrow><mo stretchy="true">[</mo>{self.group()}<mo stretchy="true">]</mo></mrow><mn>0</mn><mn>1</mn></msubsup>', False
            if n == "left":
                a = self.next()
                body = self.seq(r"\right")
                self.next()
                return f'<mrow><mo stretchy="true">{a}</mo>{body}<mo stretchy="true">{self.next()}</mo></mrow>', False
            if n == "sum":
                return '<mo movablelimits="false">∑</mo>', True
            if n in FUNCS:
                # limits under max only when a subscript follows; log keeps its base at the side
                before = self.t[self.i - 2] if self.i > 1 else "("
                left = "0" if before in "([{=" or before == r"\clip" else "0.17em"
                right = "0" if self.peek() in ("(", r"\left") else "0.17em"
                return f'<mo lspace="{left}" rspace="{right}" movablelimits="false">{n}</mo>', n == "max"
            if n in SPACE:
                return f'<mspace width="{SPACE[n]}"/>', False
            if n in OPS:
                return f"<mo>{OPS[n]}</mo>", False
            if n in GREEK:
                return f"<mi>{GREEK[n]}</mi>", False
            raise ValueError(f"unknown command {x}")
        if x.isalpha():
            if x in "do" and "".join(self.t[self.i - 1:self.i + 2]) in ("day", "old"):      # word subscripts
                word = x + self.next() + self.next()
                return f"<mtext>{word}</mtext>", False
            return f"<mi>{x}</mi>", False
        if x in "()[]|":
            return f'<mo stretchy="false">{x}</mo>', False
        return f"<mo>{html.escape({'-': '−'}.get(x, x))}</mo>", False


def tex(s, display=False):
    p = Tex(s)
    body = p.seq()
    assert p.peek() is None, s
    return f'<math{" display=" + chr(34) + "block" + chr(34) if display else ""}>{body}</math>'


def inline(s):
    return re.sub(r"\$([^$]+)\$", lambda m: tex(m[1]), s)


# ---------------------------------------------------------------- last step, recomputed from stored values
def clip(x):
    return min(max(x, 0), 1)


ACT = [1.0, 0.6, 0.3, 0.3, 0.3, 0.03]
per = lambda f: lambda r: [None if x is None else f(x) for x in r["raw"]]
CHECK = {   # record -> v, or the list of six
    "noise": per(lambda x: clip((70 - x) / 25)),
    "air": per(lambda x: clip(math.log(5 / max(x, 1e-6)) / math.log(25))),
    "people": per(lambda x: clip(math.log10(max(x, 1e-9)) / math.log10(500))),
    "sun": per(lambda x: x / 100),
    "dogs": per(lambda x: 1 - math.exp(-x)),
    "birdsong": lambda r: [min(r["extra"]["hab"] * r["extra"].get("ev", 1), 1) * m / 100 * a for m, a in zip(r["extra"]["aud"], ACT)],
    "lighting": lambda r: None if "unsure" in r["extra"] else r["raw"] / 100,
    "canopy": lambda r: min(r["raw"] / 60, 1),
    "green": lambda r: 1 - (1 - r["extra"]["gs"]) * (1 - 0.7 * r["extra"]["trees"]),
    "safety": lambda r: None if "unsure" in r["extra"] else clip(1 - 0.5 * r["extra"]["crash"] - 0.5 * r["extra"]["street"]),
    "frontage": lambda r: clip(0.5 * r["extra"]["frontage"] + 0.5 * min(math.log1p(r["extra"]["places_100m"]) / math.log(7), 1)
                               - min(0.1 * r["extra"].get("vacant", 0), 0.3)),
    "history": lambda r: 0.6 * min(r["raw"] / 4, 1) + 0.4 * r["extra"]["old"] / 100,
    "culture": lambda r: min(r["raw"] / 4, 1),
    "local": lambda r: min((r["extra"]["indep"] + 2 * r["extra"]["known"]) / 6, 1),
}


def check(sid):
    """(segments, largest difference, segments where one side is unknown and the other isn't)."""
    worst = mismatch = 0
    recs = json.loads((SCORES / f"{sid}.json").read_text())
    for r in recs.values():
        a, b = r["v"], CHECK[sid](r)
        for x, y in zip(a if isinstance(a, list) else [a], b if isinstance(b, list) else [b]):
            if x is None or y is None:
                mismatch += (x is None) != (y is None)
            else:
                worst = max(worst, abs(x - y))
    return len(recs), worst, mismatch


# ---------------------------------------------------------------- the page
CSS = """<style>
/* Summary tab, written by build_summaries.py (the rest of the page look is in build_layout.py) */
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin:30px 0 0}
.tabs button{font:inherit;font-size:14.5px;font-weight:600;color:var(--muted);background:none;border:0;border-bottom:2px solid transparent;padding:10px 14px;margin-bottom:-1px;cursor:pointer}
.tabs button:hover{color:var(--ink)}
.tabs button[aria-selected=true]{color:var(--ink);border-color:var(--accent)}
.sum{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:24px 28px 20px;margin:20px 0;box-shadow:var(--shadow)}
.sum .k{margin:0 0 6px;font-size:13px;font-weight:600;color:var(--muted)}
.sum .idea{font-size:17px;line-height:1.55;margin:0 0 18px;max-width:72ch;color:var(--ink)}
.sum .step{display:grid;grid-template-columns:28px minmax(0,5fr) minmax(0,8fr);gap:8px 22px;padding:20px 0;border-top:1px solid var(--line)}
.sum .num{width:28px;height:28px;border-radius:50%;background:var(--pale);color:var(--accent-ink);font-weight:700;font-size:13px;display:grid;place-items:center}
.sum .step h3{margin:2px 0 4px;font-size:15.5px;color:var(--ink)}
.sum .step p{margin:0;color:var(--body);font-size:14.5px}
.sum .f{overflow-x:auto;overflow-y:hidden;background:#f9fafb;border:1px solid #eef0f2;border-radius:10px;padding:12px 16px}
.sum math{font-size:1.1em;font-family:"STIX Two Math","Cambria Math","Latin Modern Math",math}.sum math[display=block]{font-size:1.2em;text-align:left;margin:4px 0;width:max-content}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.sum .cases mtd{padding:.2em .9em .2em .2em}
.sum .where{font-size:13.5px;color:var(--muted);margin:10px 0 0}
.sum .nums{display:grid;grid-template-columns:1fr 1fr;gap:14px;border-top:1px solid var(--line);padding-top:20px}
.sum .nums>div{background:#f9fafb;border-radius:12px;padding:14px 16px}
.sum .nums h3{margin:0 0 6px;font-size:13px;font-weight:600;color:var(--muted)}
.sum .nums table{font-size:13.5px;background:none;border:0;border-radius:0;margin:0}.sum .nums td{padding:6px 10px 6px 0;border-bottom:1px solid var(--line)}
.sum .nums tr:last-child td{border-bottom:0}.sum .nums td:first-child{width:42%;color:var(--muted)}
.sum .foot{font-size:12.5px;color:var(--muted);margin:16px 0 0;max-width:none}
@media(max-width:820px){.sum .step{grid-template-columns:28px minmax(0,1fr)}.sum .step>div:last-child{grid-column:2}.sum .nums{grid-template-columns:minmax(0,1fr)}.sum{padding:18px 16px}}
</style>"""
JS = """<script>
(function(){
  var tabs=[].slice.call(document.querySelectorAll('.tabs button')),ids=['summary','details'];
  function show(id,focus){ids.forEach(function(x,i){var on=x===id;document.getElementById(x).hidden=!on;
    tabs[i].setAttribute('aria-selected',on);tabs[i].tabIndex=on?0:-1;if(on&&focus)tabs[i].focus()})}
  function fromHash(){var h=location.hash.slice(1),el=h&&document.getElementById(h);
    show(h==='tab=details'||el&&document.getElementById('details').contains(el)?'details':'summary');
    if(el)el.scrollIntoView()}
  tabs.forEach(function(b,i){b.onclick=function(){show(ids[i]);history.replaceState(null,'','#tab='+ids[i])};
    b.onkeydown=function(e){if(e.key==='ArrowLeft'||e.key==='ArrowRight'){show(ids[1-i],true);history.replaceState(null,'','#tab='+ids[1-i])}}});
  window.addEventListener('hashchange',fromHash);fromHash();
})();
</script>"""


def summary(sid, s, checked):
    steps = ""
    for k, (title, words, formulas, where) in enumerate(s["steps"], 1):
        steps += (f'<div class="step"><div class="num" aria-hidden="true">{k}</div><div><h3><span class="sr">{k}. </span>{title}</h3><p>{inline(words)}</p></div><div>'
                  f'<div class="f">{"".join(tex(f, True) for f in formulas)}</div>'
                  + (f'<p class="where">{inline(where)}</p>' if where else "") + "</div></div>\n")
    rows = lambda xs: "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in xs)
    clipped = any(r"\clip" in f for st in s["steps"] for f in st[2])
    foot = (tex(r"\clip{x}") + " means x limited to between 0 and 1. " if clipped else "") + checked
    differs = "".join(f'<div class="caveat" style="margin-top:16px"><b>Description and code disagree.</b> {d}</div>' for d in s.get("differs", []))
    return f"""{START}
{CSS}
<div class="tabs" role="tablist" aria-label="Page view"><button role="tab" id="tab-summary" aria-controls="summary" aria-selected="true">Summary</button><button role="tab" id="tab-details" aria-controls="details" aria-selected="false">Details and code</button></div>
<section id="summary" role="tabpanel" aria-labelledby="tab-summary">
<div class="sum">
<p class="k">How the score is worked out</p>
<p class="idea">{s["idea"]}</p>
{steps}<div class="nums"><div><h3>Numbers we chose</h3><table>{rows(s["hand"])}</table></div><div><h3>What comes from data</h3><table>{rows(s["data"])}</table></div></div>
{differs}<p class="foot">{foot}</p>
</div>
</section>
{END}
"""


def main():
    meta = {m["id"]: m for m in json.loads((SCORES / "scores_meta.json").read_text())["scores"]}
    stale = [f"{i}: summary is for {SUMMARIES[i]['version']}, score is {m['version']}" for i, m in meta.items()
             if i in SUMMARIES and SUMMARIES[i]["version"] != m["version"]]
    missing = set(meta) ^ set(SUMMARIES)
    if stale or missing:
        sys.exit("Update summaries.py first. " + "; ".join(stale + [f"no match for {i}" for i in sorted(missing)]))
    for sid, s in SUMMARIES.items():
        if sid in CHECK:
            n, worst, mismatch = check(sid)
            print(f"{sid:9} {n:,} segments, largest difference {worst:.3f}, unknown mismatches {mismatch}")
            if worst > 0.035 or mismatch:
                sys.exit(f"{sid}: the last step does not reproduce the stored score")
            checked = (f"Checked: redoing the last step from the stored values gives the published score on all {n:,} segments "
                       f"(largest difference {worst:.2f}, from rounding). The earlier steps were copied from the code, not recomputed.")
        else:
            checked = "Copied from the code. The parts of this score aren't stored, so the formula has not been recomputed."
        f = HERE / f"{sid}.html"
        t = f.read_text()
        block = summary(sid, s, checked)
        if START in t:
            a, b = t.index(START), t.index(END) + len(END) + 1
            t = t[:a] + block + t[b:]
            t = t[:t.index(CLOSE)] + CLOSE + "\n" + JS + "\n" + t[t.index("</main>"):]
        else:
            facts = re.search(r'<header class="hero">.*?</header>\n', t, re.S) or re.search(r'<div class="facts">.*?</div>\n', t, re.S)
            t = t[:facts.end()] + block + '<section id="details" role="tabpanel" aria-labelledby="tab-details">\n' + t[facts.end():]
            t = t.replace("</main>", CLOSE + "\n" + JS + "\n</main>")
        f.write_text(t)


if __name__ == "__main__":
    main()
