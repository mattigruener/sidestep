"""Check the citations an agent gave from memory (runs without the research tools) against Crossref.

Validation only, after the run: the agent never sees this. run.py calls it once report.json is written;
it can also be run on an earlier run:

    .venv/bin/python agent/verify_citations.py runs/<run folder>

For each evidence object {citation, doi, finding} in report.json it adds "crossref":
  * with a DOI: does the DOI exist, and is it the paper the citation names (its title in the citation)?
    verdict "doi_ok", "doi_other_paper" or "doi_not_found".
  * without a DOI, or one that doesn't match: Crossref's bibliographic search for the citation text;
    "found" if the best hit's title is in the citation (and its year, if the citation gives one),
    else "not_found" with the closest hit for a person to look at.
  * "error" if Crossref could not be reached; the run is never affected.
Only the citation text and DOI are sent to Crossref (public API, no key, no personal data).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import requests

API = "https://api.crossref.org/works"
HEADERS = {"User-Agent": "detour-agent-citation-check/0.1 (research project)"}
MATCH = 0.8          # share of the Crossref title's words that must appear in the citation


def words(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def title_in(title, citation):
    """Share of the title's words (3+ letters) found in the citation; the better of the whole title and the
    title before its subtitle (a citation often leaves out ": A Case-Control Pilot Study")."""
    c = set(words(citation))

    def share(text):
        t = [w for w in words(text) if len(w) > 2]
        return sum(w in c for w in t) / len(t) if t else 0.0
    main = re.split(r"[:?]", title or "", maxsplit=1)[0]
    return max(share(title), share(main) if len([w for w in words(main) if len(w) > 2]) >= 4 else 0.0)


def summary(item):
    title = (item.get("title") or [""])[0]
    year = (item.get("issued", {}).get("date-parts") or [[None]])[0][0]
    authors = ", ".join(a.get("family", "") for a in (item.get("author") or [])[:3])
    return {"doi": item.get("DOI"), "title": title, "year": year, "authors": authors,
            "journal": (item.get("container-title") or [""])[0]}


def check(e: dict) -> dict:
    cite = e.get("citation") or ""
    years = {int(y) for y in re.findall(r"\b(19\d\d|20\d\d)\b", cite)}
    doi = (e.get("doi") or "").strip().lower().removeprefix("https://doi.org/").removeprefix("doi:")
    try:
        if doi:
            r = requests.get(f"{API}/{doi}", headers=HEADERS, timeout=20)
            if r.status_code == 200:
                hit = summary(r.json()["message"])
                share = title_in(hit["title"], cite)
                if share >= MATCH:
                    return {"verdict": "doi_ok", "title_match": round(share, 2), **hit}
                first = {"verdict": "doi_other_paper", "doi_points_to": hit}
            elif r.status_code == 404:
                first = {"verdict": "doi_not_found"}
            else:
                r.raise_for_status()
        r = requests.get(API, params={"query.bibliographic": cite, "rows": 3}, headers=HEADERS, timeout=20)
        r.raise_for_status()
        hits = [summary(i) for i in r.json()["message"]["items"]]
        best = max(hits, key=lambda h: title_in(h["title"], cite), default=None)
        share = title_in(best["title"], cite) if best else 0.0
        found = best and share >= MATCH and (not years or best["year"] in years)
        out = {"verdict": "found" if found else "not_found", "title_match": round(share, 2),
               ("match" if found else "closest"): best}
        return dict(first, search=out) if doi else out
    except Exception as ex:                       # offline, rate-limited, ...: say so, never fail the run
        return {"verdict": "error", "error": f"{type(ex).__name__}: {ex}"}


def verify_report(run_dir: Path) -> int:
    """Add "crossref" to every memory citation in run_dir/report.json. Returns how many were checked."""
    path = Path(run_dir) / "report.json"
    rep = json.loads(path.read_text())
    n = 0
    for s in rep.get("suggestions", []):
        for e in s.get("evidence") or []:
            if isinstance(e, dict) and e.get("citation"):
                e["crossref"] = check(e)
                n += 1
    if n:
        path.write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=str) + "\n")
    return n


if __name__ == "__main__":
    for d in sys.argv[1:]:
        n = verify_report(Path(d))
        print(f"{d}: {n} citations checked")
        for s in json.loads((Path(d) / "report.json").read_text()).get("suggestions", []):
            for e in s.get("evidence") or []:
                if isinstance(e, dict) and "crossref" in e:
                    print(f"  {e['crossref']['verdict']:16s} {e['citation'][:90]}")
