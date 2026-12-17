"""Exercise every query function on real examples and time them.

    .venv/bin/python agent/citydb/selftest.py
"""
import json
import time

import query as q
from hours import is_open

HARVARD_SQ = (42.3732, -71.1189)


def run(label, fn, *args, **kw):
    t = time.perf_counter()
    out = fn(*args, **kw)
    ms = (time.perf_counter() - t) * 1000
    json.dumps(out)                                     # must be JSON-serialisable
    print(f"\n== {label}  ({ms:.1f} ms)")
    return out


def show(rows, keys, n=5):
    for r in rows[:n]:
        print("  ", {k: r.get(k) for k in keys})


con = q.connect()

assert is_open("Mo-Fr 08:00-18:00; Sa,Su 10:00-16:00", 2, 7 * 60 + 30) is False
assert is_open("Mo-Sa 11:00-02:00", 6, 60) is True
assert is_open("24/7", 3, 0) is True and is_open("by appointment", 3, 600) is None

scores = run("list_scores", q.list_scores, con)
print("  ", [(s["id"], s["kind"]) for s in scores])

segs = run("segments_near Harvard Square, 60 m", q.segments_near, con, *HARVARD_SQ, 60)
show(segs, ["id", "dist_m", "kind"], 3)
ids = [s["id"] for s in segs[:8]]

ss = run("seg_scores, all scores", q.seg_scores, con, ids[:2])
print("  ", json.dumps(ss)[:400])
run("seg_scores, noise and green", q.seg_scores, con, ids, ["noise", "green"])

b = run("benches within 150 m of Harvard Square", q.find_places, con, "rest:bench", near=HARVARD_SQ, radius_m=150)
print(f"   {len(b)} benches;", [x["dist_m"] for x in b[:8]])
assert b and b[0]["dist_m"] < 150

route = [s["id"] for s in q.segments_near(con, 42.3656, -71.1040, 400)]     # around Central Square
t = run(f"toilets along {len(route)} segments near Central Square", q.find_places, con, "toilets", seg_ids=route,
        buffer_m=100)
show(t, ["name", "dist_m", "seg_id", "hours", "hours_source"])

c = run("cafes open Wednesday 7:30 within 800 m of Harvard Square", q.find_places, con, "food:cafe",
        near=HARVARD_SQ, radius_m=800, open_at=(2, 450), limit=10)
show(c, ["name", "dist_m", "hours", "hours_source", "open"], 10)
assert all(x["open"] in (True, None) for x in c)

p = run("parks within 400 m of Central Square", q.find_places, con, "park", near=(42.3656, -71.1040), radius_m=400)
show(p, ["name", "dist_m", "hours"], 5)
print("   entrances of the first:", p[0].get("entrances"))

fp = run("text search 'Fresh Pond'", q.find_places, con, text="Fresh Pond", limit=5)
show(fp, ["name", "category", "subcategory", "hours", "hours_source"])

all_route = run("everything along the same segments (buffer 30 m)", q.find_places, con, seg_ids=route, buffer_m=30,
                limit=200)
print("  ", sorted({x["category"] for x in all_route}))

cats = run("categories", q.categories, con)
print("  ", [(c["category"], c["n"]) for c in cats if not c["subcategory"]])

for oid in ("O01", "O17"):
    o = run(f"outcome {oid}", q.outcome, con, oid)
    print("  ", o["outcome"], "|", o["n_links"], "links")
    ev = run(f"evidence_for_outcome {oid}", q.evidence_for_outcome, con, oid)
    print("   directions:", {k: v["better"] for k, v in ev["directions"].items()})
    for e in ev["links"][:4]:
        print(f"   {e['id']} [{e['strength']}] {e['feature']} -> scores {e['score_ids']} places "
              f"{e['place_categories']}; reviews {[(v['reviewer'], v['verdict']) for v in e['reviews']]}")

s = run("search_evidence 'birdsong quiet'", q.search_evidence, con, "birdsong quiet", limit=5)
show(s, ["id", "feature", "strength", "score_ids", "score_direction"])
print("\nall queries ran")
