"""Build data/out/city.sqlite from the road scores, the places and the research sweep.

    .venv/bin/python agent/citydb/places.py    # only when the raw place data changed
    .venv/bin/python agent/citydb/build.py

Rebuilt from scratch every run (written to a temp file, then renamed).
"""
import csv
import glob
import json
import os
import sqlite3
import sys
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, Point

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scores.common import OUT as SCORES, PERIODS, REPO, load_segments, read_geojson, to_m  # noqa: E402
from agent.citydb.query import map_rules, rules_direction  # noqa: E402

HERE = Path(__file__).resolve().parent
PLACES = REPO / "data/out/places"
SWEEP = REPO / "docs/sweep"
DB = REPO / "data/out/city.sqlite"

SCHEMA = """
CREATE TABLE segments (rid INTEGER PRIMARY KEY, id TEXT UNIQUE, src TEXT, kind TEXT, len_m REAL,
                       lon REAL, lat REAL, coords TEXT);
CREATE VIRTUAL TABLE segments_rtree USING rtree(rid, min_lon, max_lon, min_lat, max_lat);
CREATE TABLE scores_meta (id TEXT PRIMARY KEY, label TEXT, kind TEXT, unit TEXT, high_means TEXT,
                          applies TEXT, caveat TEXT, ends TEXT, json TEXT);
CREATE TABLE periods (id TEXT PRIMARY KEY, ord INTEGER, label TEXT, start_h INTEGER, end_h INTEGER);
CREATE TABLE segment_scores (seg_id TEXT, score_id TEXT, period TEXT, v REAL, raw REAL, extra TEXT,
                             PRIMARY KEY (seg_id, score_id, period)) WITHOUT ROWID;
CREATE TABLE places (rid INTEGER PRIMARY KEY, id TEXT UNIQUE, name TEXT, category TEXT, subcategory TEXT,
                     lon REAL, lat REAL, source TEXT, source_id TEXT, opening_hours TEXT, hours_source TEXT,
                     attrs TEXT, seg_id TEXT, seg_dist_m REAL, area TEXT);
CREATE VIRTUAL TABLE places_rtree USING rtree(rid, min_lon, max_lon, min_lat, max_lat);
CREATE TABLE place_entrances (place_id TEXT, lon REAL, lat REAL, seg_id TEXT);
CREATE TABLE osm_names (name TEXT, kind TEXT, min_lon REAL, max_lon REAL, min_lat REAL, max_lat REAL,
                        geom TEXT);
CREATE TABLE categories (category TEXT, subcategory TEXT, label TEXT, description TEXT,
                         typical_hours TEXT, hours_basis TEXT);
CREATE TABLE outcomes (id TEXT PRIMARY KEY, area TEXT, outcome TEXT, subgoal TEXT, scenario TEXT);
CREATE TABLE papers (key TEXT PRIMARY KEY, doi TEXT, title TEXT, authors TEXT, year INTEGER, venue TEXT,
                     abstract TEXT, status TEXT);
CREATE TABLE evidence_links (id TEXT PRIMARY KEY, paper TEXT, outcome_ids TEXT, feature TEXT, grp TEXT,
                             group_kind TEXT, effect TEXT, dose TEXT, small_dose INTEGER, design TEXT, n TEXT,
                             effect_size TEXT, strength TEXT, note TEXT, agent TEXT, score_direction TEXT);
CREATE TABLE link_outcomes (link_id TEXT, outcome_id TEXT);
CREATE TABLE paper_reviews (paper TEXT, reviewer TEXT, verdict TEXT, note TEXT, outcomes TEXT, updated TEXT);
CREATE TABLE feature_map (grp TEXT, feature_match TEXT, score_ids TEXT, direction TEXT, place_categories TEXT,
                          notes TEXT);
CREATE VIRTUAL TABLE evidence_fts USING fts5(link_id UNINDEXED, feature, grp, effect, note, title);
"""
INDEXES = """
CREATE INDEX seg_scores_score ON segment_scores(score_id, period);
CREATE INDEX places_cat ON places(category, subcategory);
CREATE INDEX entrances_place ON place_entrances(place_id);
CREATE INDEX link_outcomes_o ON link_outcomes(outcome_id);
CREATE INDEX reviews_paper ON paper_reviews(paper);
"""


def build_segments(con):
    feats = load_segments()
    rows, boxes = [], []
    for i, f in enumerate(feats, 1):
        p, xy = f["properties"], np.array(f["geometry"]["coordinates"])
        mid = LineString(xy).interpolate(0.5, normalized=True)
        rows.append((i, p["id"], p["src"], p["kind"], p["len_m"], mid.x, mid.y, json.dumps(xy.tolist())))
        boxes.append((i, xy[:, 0].min(), xy[:, 0].max(), xy[:, 1].min(), xy[:, 1].max()))
    con.executemany("INSERT INTO segments VALUES (?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO segments_rtree VALUES (?,?,?,?,?)", boxes)
    return feats


def build_scores(con):
    meta = json.loads((SCORES / "scores_meta.json").read_text())
    con.executemany("INSERT INTO periods VALUES (?,?,?,?,?)",
                    [(p["id"], i, p["label"], *p["hours"]) for i, p in enumerate(PERIODS)])
    for s in meta["scores"]:
        con.execute("INSERT INTO scores_meta VALUES (?,?,?,?,?,?,?,?,?)",
                    (s["id"], s["label"], s["kind"], s["unit"], s["high_means"],
                     s.get("applies"), s.get("caveat"), json.dumps(s.get("ends")), json.dumps(s)))
        data = json.loads((SCORES / s["file"]).read_text())
        rows = []
        for seg, d in data.items():
            extra = json.dumps(d["extra"]) if d.get("extra") else None
            if s["kind"] == "time_of_day":
                raw = d.get("raw") or [None] * len(PERIODS)
                rows += [(seg, s["id"], p["id"], v, r, None) for p, v, r in zip(PERIODS, d["v"], raw)]
                if extra:
                    rows.append((seg, s["id"], "extra", None, None, extra))
            else:
                rows.append((seg, s["id"], "all", d["v"], d.get("raw"), extra))
        con.executemany("INSERT INTO segment_scores VALUES (?,?,?,?,?,?)", rows)


def build_places(con, feats):
    segs = [LineString(np.column_stack(to_m(*np.array(f["geometry"]["coordinates"]).T))) for f in feats]
    tree = shapely.STRtree(segs)
    areas = {f["properties"]["place_id"]: f["geometry"] for f in read_geojson(PLACES / "areas.geojson")}
    places = read_geojson(PLACES / "places.geojson")
    pts = [Point(*to_m(*f["geometry"]["coordinates"])) for f in places]
    near, dist = tree.query_nearest(pts, return_distance=True, all_matches=False)
    rows, boxes = [], []
    for k, (f, i, d) in enumerate(zip(places, near[1], dist), 1):
        p, (lon, lat) = f["properties"], f["geometry"]["coordinates"]
        area = areas.get(p["id"])
        rows.append((k, p["id"], p["name"], p["category"], p["subcategory"], lon, lat, p["source"], p["source_id"],
                     p["opening_hours"], p["hours_source"], json.dumps(p["attrs"]), feats[i]["properties"]["id"],
                     round(float(d), 1), json.dumps(area) if area else None))
        b = shapely.geometry.shape(area).bounds if area else (lon, lat, lon, lat)
        boxes.append((k, b[0], b[2], b[1], b[3]))
    con.executemany("INSERT INTO places VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO places_rtree VALUES (?,?,?,?,?)", boxes)
    con.executemany("INSERT INTO place_entrances VALUES (?,?,?,?)",
                    [(e["properties"]["place_id"], *e["geometry"]["coordinates"], e["properties"]["seg_id"])
                     for e in read_geojson(PLACES / "entrances.geojson")])
    # Every named OSM feature: only for checking places the agent names from memory (agent/checks.py).
    names = []
    for f in read_geojson(PLACES / "osm_names.geojson"):
        b = shapely.geometry.shape(f["geometry"]).bounds
        names.append((f["properties"]["name"], f["properties"]["kind"], b[0], b[2], b[1], b[3],
                      json.dumps(f["geometry"], separators=(",", ":"))))
    con.executemany("INSERT INTO osm_names VALUES (?,?,?,?,?,?,?)", names)
    with open(HERE / "categories.csv") as f:
        con.executemany("INSERT INTO categories VALUES (:category,:subcategory,:label,:description,"
                        ":typical_hours,:hours_basis)", list(csv.DictReader(f)))


def build_evidence(con):
    d = json.loads((SWEEP / "data.json").read_text())
    con.executemany("INSERT INTO outcomes VALUES (:id,:area,:outcome,:subgoal,:scenario)", d["outcomes"])
    con.executemany("INSERT INTO papers VALUES (?,?,?,?,?,?,?,?)",
                    [(p["key"], p.get("doi"), p.get("title"), ", ".join(p.get("authors") or []), p.get("year"),
                      p.get("venue"), p.get("abstract"), p.get("status")) for p in d["papers"]])
    titles = {p["key"]: p.get("title") or "" for p in d["papers"]}
    with open(HERE / "feature_map.csv") as f:
        fmap = list(csv.DictReader(f))
    rules = {}
    for r in fmap:
        rules.setdefault(r["group"], []).append(r)
    for l in d["links"]:
        if l["id"].startswith("gaps-"):              # gaps-00 repeats across the three gaps agents
            l["id"] = l["agent"].replace("_", "-") + l["id"][4:]
        # Which end of each mapped score the finding favours: from the score_direction column of the
        # feature_map rules that apply to it (query.map_rules, as the agent's tools see the mapping).
        direction = rules_direction(map_rules(rules.get(l["group"], []), l["feature"]))
        con.execute("INSERT INTO evidence_links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (l["id"], l["paper"], json.dumps(l["outcome_ids"]), l["feature"], l["group"], l["group_kind"],
                     l["effect"], l["dose"], int(bool(l["small_dose"])), l["design"], l["n"], l["effect_size"],
                     l["strength"], l["note"], l["agent"], json.dumps(direction)))
        con.executemany("INSERT INTO link_outcomes VALUES (?,?)", [(l["id"], o) for o in l["outcome_ids"]])
        con.execute("INSERT INTO evidence_fts VALUES (?,?,?,?,?,?)",
                    (l["id"], l["feature"], l["group"], l["effect"], l["note"], titles.get(l["paper"], "")))
    for path in sorted(glob.glob(str(SWEEP / "notes-*.json"))):
        reviewer = Path(path).stem.removeprefix("notes-")
        for key, n in json.loads(Path(path).read_text()).items():
            con.execute("INSERT INTO paper_reviews VALUES (?,?,?,?,?,?)",
                        (key, reviewer, n.get("verdict"), n.get("note"), json.dumps(n.get("outcomes") or []),
                         n.get("updatedAt")))
    con.executemany("INSERT INTO feature_map VALUES (:group,:feature_match,:score_ids,:direction,"
                    ":place_categories,:notes)", fmap)


def main():
    tmp = DB.with_suffix(".sqlite.tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    feats = build_segments(con)
    build_scores(con)
    build_places(con, feats)
    build_evidence(con)
    con.executescript(INDEXES)
    con.commit()
    con.execute("VACUUM")
    for t in ("segments", "scores_meta", "periods", "segment_scores", "places", "place_entrances", "osm_names", "categories",
              "outcomes", "papers", "evidence_links", "link_outcomes", "paper_reviews", "feature_map"):
        print(f"{t:16s} {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]:>8,}")
    con.close()
    os.replace(tmp, DB)
    print(f"{DB.relative_to(REPO)}: {DB.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
