"""Crossref facts about papers (citation count, year), cached in agent/citydb/crossref_counts.json.

    .venv/bin/python agent/paper_stats.py fetch runs/practice15 [runs ...]   # fill the cache: collection + cited papers
    .venv/bin/python agent/paper_stats.py show                               # what is cached

`fetch` is the only step that goes online: it looks up every DOI of the research collection (city.sqlite
papers) and every paper the runs in the given folders cite (the collection's papers through their evidence
links; citations from memory through the DOI Crossref confirmed or found), and only those not cached yet. So a
bigger run (eval40) adds its new papers and leaves the rest as they are. Only DOIs are sent, to Crossref's
public API. agent/summarize_runs.py reads the cache and never goes online, so its numbers stay repeatable;
citation counts grow over time, so each entry keeps the date it was fetched.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CACHE = ROOT / "agent/citydb/crossref_counts.json"
API = "https://api.crossref.org/works/"
HEADERS = {"User-Agent": "synthetic-paths-research/1.0 (citation counts for a study; no personal data)"}


def load():
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def norm_doi(doi):
    d = (doi or "").strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "doi:"):
        d = d.removeprefix(p)
    return d or None


def memory_doi(e):
    """The DOI of the paper a citation from memory really is: the agent's DOI if Crossref confirmed it, else
    the one Crossref found by title. None if neither."""
    cr = e.get("crossref") or {}
    if cr.get("verdict") == "doi_ok":
        return norm_doi(cr.get("doi") or e.get("doi"))
    hit = (cr.get("search") or {}).get("match") or (cr.get("match") if cr.get("verdict") == "found" else None) or {}
    return norm_doi(hit.get("doi"))


def dois_in_runs(folder, con):
    out = set()
    for rep in Path(folder).rglob("report.json"):
        for s in json.loads(rep.read_text()).get("suggestions", []):
            for e in s.get("evidence", []):
                if isinstance(e, str):
                    row = con.execute("SELECT p.doi FROM evidence_links l JOIN papers p ON p.key = l.paper "
                                      "WHERE l.id = ?", [e]).fetchone()
                    d = norm_doi(row[0]) if row else None
                else:
                    d = memory_doi(e)
                if d:
                    out.add(d)
    return out


def fetch(folders):
    import requests
    from agent.citydb import query
    con = query.connect()
    cache = load()
    want = {norm_doi(r[0]) for r in con.execute("SELECT doi FROM papers WHERE doi IS NOT NULL")}
    for f in folders:
        want |= dois_in_runs(f, con)
    todo = sorted(d for d in want if d and d not in cache)
    print(f"{len(want)} DOIs, {len(todo)} not cached yet")
    for i, d in enumerate(todo, 1):
        try:
            r = requests.get(API + d, headers=HEADERS, timeout=20)
            if r.status_code == 404:
                cache[d] = {"found": False, "fetched": f"{date.today()}"}
            else:
                r.raise_for_status()
                m = r.json()["message"]
                year = (m.get("issued", {}).get("date-parts") or [[None]])[0][0]
                cache[d] = {"cited_by": m.get("is-referenced-by-count"), "year": year,
                            "title": (m.get("title") or [None])[0], "fetched": f"{date.today()}"}
        except Exception as ex:                       # leave it out; the next fetch tries again
            print(f"  {d}: {type(ex).__name__}: {ex}")
        if i % 20 == 0:
            print(f"  {i}/{len(todo)}")
            CACHE.write_text(json.dumps(dict(sorted(cache.items())), indent=1, ensure_ascii=False) + "\n")
        time.sleep(0.2)
    CACHE.write_text(json.dumps(dict(sorted(cache.items())), indent=1, ensure_ascii=False) + "\n")
    print(f"{CACHE.relative_to(ROOT)}: {len(cache)} papers")


def main(argv):
    if argv[:1] == ["fetch"] and argv[1:]:
        fetch(argv[1:])
    elif argv[:1] == ["show"]:
        c = load()
        for d, v in c.items():
            print(d, v.get("cited_by"), v.get("year"), (v.get("title") or "")[:70])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
