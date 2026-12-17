"""Extract places from OSM and the city's layers into data/out/places/.

    .venv/bin/python agent/citydb/places.py

Writes places.geojson (one point per place), areas.geojson (outlines of parks, gardens, playgrounds,
cemeteries, nature areas and waterfronts) and entrances.geojson (where the walking segments meet
those areas, at most 8 per area). Only places within 150 m of a walking segment are kept. Also
osm_names.geojson: every named OSM feature, only for checking places the agent names from memory.
"""
import csv
import hashlib
import json
import re
import sys
import zipfile
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio
import shapely
import shapely.ops
from shapely.geometry import LineString, Point, mapping, shape

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scores.common import RAW, REPO, load_segments, to_ll, to_m  # noqa: E402
from hours import city_hours  # noqa: E402

OSM = REPO / "data/raw/osm/cambridge.osm.pbf"
GTFS = REPO / "data/raw/transit/MBTA_GTFS.zip"
OUT = REPO / "data/out/places"
HERE = Path(__file__).resolve().parent
AREAS = {"park", "playground", "garden", "cemetery", "nature", "waterfront"}
KEEP_TAGS = ["cuisine", "artwork_type", "wheelchair", "fee", "backrest", "covered", "operator", "seasonal"]

# OSM tag -> (category, subcategory); the first rule that matches wins.
RULES = [
    ("amenity", "bench", "rest", "bench"), ("amenity", "lounger", "rest", "bench"),
    ("leisure", "picnic_table", "rest", "picnic_table"), ("tourism", "picnic_site", "rest", "picnic_table"),
    ("amenity", "shelter", "rest", "shelter"),
    ("amenity", "drinking_water", "water", "drinking_water"), ("amenity", "toilets", "toilets", "toilets"),
    ("amenity", "cafe", "food", "cafe"), ("shop", "coffee", "food", "cafe"), ("shop", "tea", "food", "cafe"),
    ("shop", "bakery", "food", "bakery"), ("shop", "pastry", "food", "bakery"),
    ("amenity", "restaurant", "food", "restaurant"), ("amenity", "food_court", "food", "restaurant"),
    ("amenity", "fast_food", "food", "fast_food"), ("amenity", "ice_cream", "food", "ice_cream"),
    ("shop", "supermarket", "groceries", "supermarket"), ("shop", "convenience", "groceries", "convenience"),
    ("shop", "greengrocer", "groceries", "greengrocer"), ("shop", "grocery", "groceries", "greengrocer"),
    ("shop", "deli", "groceries", "greengrocer"), ("shop", "butcher", "groceries", "greengrocer"),
    ("shop", "seafood", "groceries", "greengrocer"), ("shop", "health_food", "groceries", "greengrocer"),
    ("amenity", "marketplace", "groceries", "market"),
    ("amenity", "library", "culture", "library"), ("tourism", "museum", "culture", "museum"),
    ("tourism", "gallery", "culture", "gallery"), ("amenity", "arts_centre", "culture", "gallery"),
    ("tourism", "artwork", "culture", "artwork"), ("amenity", "public_bookcase", "culture", "public_bookcase"),
    ("amenity", "theatre", "culture", "theatre"), ("amenity", "cinema", "culture", "theatre"),
    ("historic", "memorial", "culture", "historic"), ("historic", "monument", "culture", "historic"),
    ("historic", "building", "culture", "historic"), ("historic", "house", "culture", "historic"),
    ("shop", "books", "culture", "bookshop"), ("amenity", "fountain", "culture", "fountain"),
    ("amenity", "community_centre", "social", "community_centre"),
    ("amenity", "social_centre", "social", "community_centre"),
    ("amenity", "place_of_worship", "social", "place_of_worship"), ("amenity", "pub", "social", "pub"),
    ("amenity", "bar", "social", "pub"), ("amenity", "biergarten", "social", "pub"),
    ("leisure", "fitness_centre", "exercise", "gym"), ("leisure", "sports_centre", "exercise", "gym"),
    ("leisure", "pitch", "exercise", "field"), ("leisure", "track", "exercise", "track"),
    ("leisure", "fitness_station", "exercise", "fitness_station"),
    ("leisure", "swimming_pool", "exercise", "pool"), ("leisure", "ice_rink", "exercise", "pool"),
    ("amenity", "pharmacy", "health", "pharmacy"), ("amenity", "clinic", "health", "clinic"),
    ("amenity", "doctors", "health", "clinic"), ("amenity", "hospital", "health", "hospital"),
    ("amenity", "post_office", "errands", "post_office"), ("amenity", "bank", "errands", "bank"),
    ("tourism", "viewpoint", "viewpoint", "viewpoint"),
    ("leisure", "park", "park", "park"), ("leisure", "common", "park", "park"),
    ("landuse", "recreation_ground", "park", "park"), ("leisure", "dog_park", "park", "dog_park"),
    ("leisure", "playground", "playground", "playground"),
    ("leisure", "garden", "garden", "garden"), ("landuse", "allotments", "garden", "community"),
    ("landuse", "cemetery", "cemetery", "cemetery"), ("amenity", "grave_yard", "cemetery", "cemetery"),
    ("leisure", "nature_reserve", "nature", "nature_reserve"), ("natural", "wood", "nature", "woods"),
    ("landuse", "forest", "nature", "woods"), ("natural", "wetland", "nature", "wetland"),
    ("man_made", "pier", "waterfront", "dock"), ("leisure", "slipway", "waterfront", "dock"),
    ("leisure", "marina", "waterfront", "dock"),
]
TAG_KEYS = sorted({r[0] for r in RULES})

# City open space type (FCODE) -> (category, subcategory); others (schools, private fields, medians,
# walkways, water, golf) are left out.
OPEN_SPACE = {1: ("park", "park"), 14: ("park", "park"), 21: ("park", "park"), 22: ("park", "park"),
              24: ("park", "park"), 27: ("park", "park"), 6: ("park", "plaza"), 41: ("park", "plaza"),
              42: ("park", "plaza"), 43: ("garden", "garden"), 5: ("cemetery", "cemetery"),
              13: ("garden", "community"), 45: ("waterfront", "dock"), 8: ("culture", "historic"),
              15: ("exercise", "pool"), 28: ("exercise", "pool")}


def pid(source, source_id):
    return "p_" + hashlib.sha1(f"{source}:{source_id}".encode()).hexdigest()[:10]


def place(geom, name, cat, sub, source, source_id, hours=None, attrs=None):
    name = name.strip() if isinstance(name, str) else ""
    return {"geom": geom, "name": "" if name.lower() in ("nan", "none") else name, "category": cat,
            "subcategory": sub, "source": source, "source_id": str(source_id), "opening_hours": hours,
            "hours_source": "osm" if hours else None,
            "attrs": {k: v for k, v in (attrs or {}).items() if v is not None and v == v and v != ""}}


def to_metres(geom):
    return shapely.transform(geom, lambda xy: np.column_stack(to_m(xy[:, 0], xy[:, 1])))


def to_lonlat(geom):
    return shapely.transform(geom, lambda xy: np.column_stack(to_ll(xy[:, 0], xy[:, 1])))


def hstore(text):
    pairs = re.findall(r'"((?:[^"\\]|\\.)*)"=>"((?:[^"\\]|\\.)*)"', text if isinstance(text, str) else "")
    return {k: v.replace('\\"', '"') for k, v in pairs}


# ---------------------------------------------------------------- sources

def from_osm():
    out = []
    for layer in ("points", "multipolygons"):
        df = pyogrio.read_dataframe(OSM, layer=layer)
        geoms = shapely.from_wkb(shapely.to_wkb(df.geometry.values))
        for i, row in enumerate(df.itertuples(index=False)):
            t = hstore(row.other_tags)
            for k in TAG_KEYS:
                if isinstance(getattr(row, k, None), str):
                    t[k] = getattr(row, k)
            hit = next(((c, s) for k, v, c, s in RULES if t.get(k) == v), None)
            if not hit or t.get("access") in ("private", "no", "customers") or t.get("garden:type") == "residential":
                continue
            cat, sub = hit
            if sub == "artwork" and t.get("artwork_type") in ("mural", "graffiti"):
                sub = "mural"
            if cat == "rest" and t.get("shelter_type") == "public_transport":
                attrs = {"bus_shelter": True}
            else:
                attrs = {}
            g = to_metres(geoms[i])
            if layer == "multipolygons" and cat not in AREAS:
                g = g.representative_point()
            if layer == "points":
                sid = f"node/{row.osm_id}"
            else:
                sid = f"way/{row.osm_way_id}" if isinstance(row.osm_way_id, str) else f"relation/{row.osm_id}"
            attrs.update({k: t[k] for k in KEEP_TAGS if k in t})
            out.append(place(g, row.name, cat, sub, "osm", sid, t.get("opening_hours"), attrs))
    return out


def water_edges():
    """Named rivers, ponds and canals over 5000 m2 as waterfront areas."""
    w = pyogrio.read_dataframe(OSM, layer="multipolygons", columns=["name", "natural", "other_tags"],
                               where="natural='water'")
    lines = pyogrio.read_dataframe(OSM, layer="lines", columns=["name", "waterway"],
                                   where="waterway IN ('river','canal','stream') AND name IS NOT NULL")
    lines = lines.to_crs(26986)
    out = []
    for row, g in zip(w.itertuples(index=False), w.geometry.values):
        g = to_metres(g)
        if g.area < 5000:
            continue
        name = row.name or hstore(row.other_tags).get("waterway:name")
        if not name:
            near = lines[lines.distance(g) < 5]
            name = near.name.iloc[0] if len(near) else None
        if name:
            out.append(place(g, name, "waterfront", "water_edge", "osm", f"water/{name}",
                             attrs={"area_m2": round(g.area)}))
    return out


def gj(name):
    with open(RAW / name) as f:
        return [(defaultdict(lambda: None, f["properties"]), to_metres(shape(f["geometry"])))
                for f in json.load(f)["features"] if f["geometry"]]


def from_city():
    out = []
    for p, g in gj("open_space.geojson"):
        cat, sub = OPEN_SPACE.get(p["FCODE"], (None, None))
        name = (p["NAME"] or "").strip()
        if not cat or (p["FCODE"] == 41 and name in ("", "Easement")):
            continue
        name = name or ("DCR parkland" if p["OWNER"] == "State" else "")
        if cat not in AREAS:
            g = g.representative_point()
        out.append(place(g, name, cat, sub, "open_space", p["GlobalID"],
                         attrs={"owner": (p["OWNER"] or "").strip(), "area_m2": round(g.area) or None}))
    for p, g in gj("cemeteries.geojson"):
        out.append(place(g, p["NAME"], "cemetery", "cemetery", "cemeteries", p["NAME"]))
    for p, g in gj("wetlands.geojson"):
        out.append(place(g, p.get("NAMELOCATI"), "nature", "wetland", "wetlands", p.get("GlobalID"),
                         attrs={"type": p.get("WTSYSTEM"), "plants": (p.get("COMPLANTS1") or "").strip('"')}))
    for i, (p, g) in enumerate(gj("docks.geojson")):
        out.append(place(g.representative_point(), "Dock", "waterfront", "dock", "docks", i))
    for p, g in gj("community_gardens.geojson"):
        out.append(place(g, p["PARK"], "garden", "community", "community_gardens", p["GlobalID"]))
    for p, g in gj("waterplay.geojson"):
        out.append(place(g, f"{p['PARK']} spray deck", "playground", "spray_deck", "waterplay", f"{p['JOIN_ID']}/{p['PARK']}",
                         attrs={"spray_deck": True, "status": p["Status"]}))
    for i, (p, g) in enumerate(gj("park_benches.geojson")):
        out.append(place(g.centroid, "", "rest", "bench", "park_benches", i))
    for p, g in gj("bus_shelters.geojson"):
        out.append(place(g.centroid, p.get("STOP_NAME"), "rest", "shelter", "bus_shelters", p["GlobalID"],
                         attrs={"bus_shelter": True}))
    for p, g in gj("public_art_points.geojson"):
        if p["Interior_Exterior"] != "Exterior":
            continue
        sub = "mural" if p["Website_Category"] == "Mural" else "artwork"
        out.append(place(g, p["Title"], "culture", sub, "public_art_points", p.get("GlobalID") or p["Google_Map_URL"],
                         attrs={"artist": p["Artist_Full_Name"], "type": p["Website_Category"], "year": p["Art_Year"],
                                "where": p["Location"]}))
    for p, g in gj("historical_markers.geojson"):
        out.append(place(g, p["Name"], "culture", "historic", "historical_markers", p["GlobalID"],
                         attrs={"marker": p.get("Marker_Number"), "address": p.get("Address")}))
    for p, g in gj("mhc_historic_inventory.geojson"):      # named, standing buildings from the state survey
        if (p["HISTORIC_N"] or "").strip() and (p["DEMOLISHED"] or "").strip().lower() != "y":
            out.append(place(g, p["HISTORIC_N"], "culture", "historic", "mhc_historic_inventory", p["MHCN"],
                             attrs={"year": (p["CONSTRUCTI"] or "").strip(), "style": (p["ARCHITECTU"] or "").strip("; "),
                                    "designation": p["LEGEND"], "address": p["ADDRESS"]}))
    clf = pd.read_csv(REPO / "place_data/curated/cambridge_local_first_locations.csv").dropna(subset=["lat", "lon"])
    for r in clf.itertuples(index=False):
        out.append(place(Point(*to_m(r.lon, r.lat)), r.name, "local", "independent", "cambridge_local_first", r.name,
                         attrs={"type": r.category, "address": r.location_address, "about": r.description}))
    bdd = pd.read_csv(RAW / "business_diversity_directory.csv").dropna(subset=["Latitude", "Longitude"])
    for r in bdd[bdd["Business Type"].str.contains("Brick", na=False)].itertuples(index=False):
        out.append(place(Point(*to_m(r.Longitude, r.Latitude)), r.Name, "local", "independent",
                         "business_diversity_directory", r.Name,
                         attrs={"type": r.Category, "address": r._1, "owner": r._7, "about": r.Description}))
    for p, g in gj("athletic_facilities.dat"):
        out.append(place(g, f"{p['NAME']} {p['Athletics']}", "exercise", "track" if "Track" in p["Athletics"] else "field",
                         "athletic_facilities", p["UseID"], attrs={"sport": p["Athletics"]}))
    lib = pd.read_csv(RAW / "libraries.csv")
    for r in lib.itertuples(index=False):
        out.append(place(to_metres(shapely.from_wkt(r.Geometry)), r._1, "culture", "library", "libraries", r._1,
                         attrs={"address": r.Address}))
    return out


def from_gtfs():
    stops = pd.read_csv(zipfile.ZipFile(GTFS).open("stops.txt"), dtype=str)
    out = []
    for r in stops.itertuples(index=False):
        if r.location_type == "1":
            sub = "station"
        elif r.location_type == "0" and pd.isna(r.parent_station) and r.vehicle_type == "3":
            sub = "bus_stop"
        else:
            continue
        g = Point(*to_m(float(r.stop_lon), float(r.stop_lat)))
        out.append(place(g, r.stop_name, "transit", sub, "mbta_gtfs", r.stop_id))
    return out


# ---------------------------------------------------------------- dedup

def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def same_name(a, b):
    a, b = norm(a), norm(b)
    return not a or not b or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.6


def merge(keep, other):
    keep["name"] = keep["name"] or other["name"]
    if not keep["opening_hours"] and other["opening_hours"]:
        keep["opening_hours"], keep["hours_source"] = other["opening_hours"], other["hours_source"]
    keep["attrs"] = {**other["attrs"], **keep["attrs"]}
    keep["attrs"].setdefault("also", []).append(f"{other['source']}:{other['source_id']}")


def dedup(cands):
    """Same category within 25 m (6 m for seats, 40 m for food) and a similar or missing name: one place.
    Areas merge when they overlap by 60% of the smaller one; points fall into an area they lie in."""
    kept, grid, areas = [], {}, {}
    for c in cands:
        g, cat = c["geom"], c["category"]
        is_area = g.geom_type in ("Polygon", "MultiPolygon")
        hit = None
        if is_area:
            for a in areas.get(cat, []):
                if a["geom"].intersects(g) and same_name(a["name"], c["name"]):
                    if a["geom"].intersection(g).area >= 0.6 * min(a["geom"].area, g.area):
                        hit = a
                        break
        else:
            for a in areas.get(cat, []):
                if a["geom"].distance(g) < 10 and same_name(a["name"], c["name"]):
                    hit = a
                    break
            r = {"rest": 6, "food": 40}.get(cat, 25)        # permits are geocoded to the address point
            ix, iy = int(g.x // 25), int(g.y // 25)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for p in grid.get((cat, ix + dx, iy + dy), []):
                        if hit is None and p["source"] != c["source"] and p["geom"].distance(g) <= r \
                                and same_name(p["name"], c["name"]):
                            hit = p
        if hit:
            merge(hit, c)
            continue
        kept.append(c)
        if is_area:
            areas.setdefault(cat, []).append(c)
        else:
            grid.setdefault((cat, int(g.x // 25), int(g.y // 25)), []).append(c)
    return kept


# ---------------------------------------------------------------- names for unnamed places

LABELS = {"bench": "Bench", "picnic_table": "Picnic table", "shelter": "Shelter", "drinking_water": "Drinking water",
          "toilets": "Toilets", "field": "Sports field", "fitness_station": "Outdoor fitness station",
          "community": "Community garden", "dock": "Dock", "artwork": "Artwork", "historic": "Historic site",
          "fountain": "Fountain", "public_bookcase": "Little free library", "woods": "Woods",
          "dog_park": "Dog park", "plaza": "Plaza"}
NAMED_AREAS = {"park", "cemetery", "nature", "garden"}   # what a nearby place may be named after
NEAR_AREA_M, ON_STREET_M, NEAR_STREET_M = 100, 40, 150


def street_lines():
    df = pyogrio.read_dataframe(OSM, layer="lines", columns=["name", "highway"],
                                where="highway IS NOT NULL AND name IS NOT NULL")
    return [to_metres(g) for g in shapely.from_wkb(shapely.to_wkb(df.geometry.values))], list(df["name"])


def name_unnamed(places):
    """Give places without a name a plain one, so a message or a rater can point to them: what it is, then the
    named park (or cemetery, garden, nature area) it is in or within 100 m of, else the nearest named street:
    "Bench, Danehy Park", "Drinking water on Cambridge Street" (within 40 m), "Bench near Oxford Street"
    (within 150 m). attrs.name_from says which."""
    areas = [p for p in places if p["name"] and p["category"] in NAMED_AREAS
             and p["geom"].geom_type in ("Polygon", "MultiPolygon")]
    area_tree = shapely.STRtree([a["geom"] for a in areas])
    lines, names = street_lines()
    street_tree = shapely.STRtree(lines)
    for p in places:
        if p["name"]:
            continue
        label = LABELS.get(p["subcategory"]) or p["subcategory"].replace("_", " ").capitalize()
        g = p["geom"] if p["geom"].geom_type == "Point" else p["geom"].representative_point()
        near = [areas[i] for i in area_tree.query(g, predicate="dwithin", distance=NEAR_AREA_M) if areas[i] is not p]
        if near:
            a = min(near, key=lambda a: (a["geom"].distance(g), a["geom"].area))   # inside first, then the closest
            p["name"], p["attrs"]["name_from"] = f"{label}, {a['name']}", "nearby area"
            continue
        i, d = street_tree.query_nearest(g, max_distance=NEAR_STREET_M, return_distance=True)
        if len(i):
            on = "on" if d[0] <= ON_STREET_M else "near"
            p["name"], p["attrs"]["name_from"] = f"{label} {on} {names[int(i[0])]}", "nearby street"
        else:
            p["name"], p["attrs"]["name_from"] = label, "kind only"


# ---------------------------------------------------------------- every named feature, for checking names

def osm_names():
    """Every named feature in the OSM extract (points, lines, areas): name, kind (its main tag) and outline.
    Not places the agent is offered: only for checking a place the agent named from memory (agent/checks.py)."""
    out = []
    keys = ["amenity", "leisure", "tourism", "historic", "shop", "highway", "natural", "waterway", "building",
            "man_made", "landuse", "railway", "bridge"]
    for layer in ("points", "lines", "multipolygons"):
        df = pyogrio.read_dataframe(OSM, layer=layer, where="name IS NOT NULL")
        geoms = shapely.from_wkb(shapely.to_wkb(df.geometry.values))
        for row, g in zip(df.to_dict("records"), geoms):
            if g is None or g.is_empty:
                continue
            tags = {**hstore(row.get("other_tags")), **{k: row[k] for k in keys if isinstance(row.get(k), str)}}
            kind = next((f"{k}={tags[k]}" for k in keys if tags.get(k)), "")
            g = shapely.make_valid(g.simplify(0.00003))
            g = shapely.set_precision(g, 1e-6, mode="pointwise")
            out.append({"type": "Feature", "geometry": mapping(g), "properties": {"name": row["name"], "kind": kind}})
    return out


# ---------------------------------------------------------------- food permits

NOT_PUBLIC = re.compile(r"school|daycare|child ?care|preschool|afterschool|church|ministr|hospital|aramark|eurest|"
                        r"sodexo|dining|commons|society|post \d|\bhall\b|university|college|academy|center|centre|"
                        r"huds|health|catering|cafeteria|employee|gift shop", re.I)


def from_food_permits():
    """Cafes, bakeries and restaurants from the city's food permits renewed in 2024 or later, with their
    posted hours. Where OSM has the same place, dedup keeps the OSM one and takes the hours if OSM has none."""
    fe = pd.read_csv(RAW / "food_establishments.csv", low_memory=False).copy()
    fe = fe.dropna(subset=["Latitude", "Longitude"]).assign(year=fe["Issue Date"].str[6:10].astype(int))
    fe = fe.sort_values("year").drop_duplicates(["Business Name", "Full Address"], keep="last")
    fe = fe[(fe.year >= 2024) & fe["Food establishment permit type"].isin(["Non Alcohol", "Alcohol", "Bakery"])]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    out = []
    for _, r in fe.iterrows():
        name = r["DBA"] if isinstance(r["DBA"], str) else r["Business Name"]
        if NOT_PUBLIC.search(f"{name} {r['Business Name']}"):
            continue
        n = name.lower()
        sub = ("bakery" if r["Food establishment permit type"] == "Bakery" or "bakery" in n
               else "cafe" if re.search(r"caf[eé]|coffee|espresso|tea\b|tatte|dunkin|starbucks", n)
               else "ice_cream" if re.search(r"ice cream|gelato|creamery|frozen yogurt", n) else "restaurant")
        p = place(Point(*to_m(r["Longitude"], r["Latitude"])), name, "food", sub, "food_establishments", r["ID"],
                  city_hours([r[f"{d} Hours"] for d in days]), {"address": r["Full Address"]})
        p["hours_source"] = "city" if p["opening_hours"] else None
        out.append(p)
    return out


# ---------------------------------------------------------------- entrances

def entrances(area, segs, tree, ids):
    """Where walking segments cross into the area (else where they pass within 25 m), spread to <= 8."""
    g = area["geom"]
    near = tree.query(g, predicate="dwithin", distance=25)
    pts = []
    if area["category"] != "waterfront":
        inner = g.buffer(-4)
        for i in near:
            s = segs[i]
            if s.crosses(g) and s.intersects(inner):
                x = s.intersection(g.boundary)
                pts += [(p, i) for p in getattr(x, "geoms", [x]) if p.geom_type == "Point"]
    if len(pts) < 4:                      # few paths cross in: add where the sidewalks pass by
        pts += [(shapely.ops.nearest_points(segs[i], g)[0], i) for i in near if not segs[i].intersects(g)]
    if not pts:
        return []
    # farthest-point sampling: spread over the area, stop at 8 or when points are within 40 m
    xy = np.array([[p.x, p.y] for p, _ in pts])
    chosen = [int(np.argmin(np.hypot(*(xy - xy.mean(0)).T)))]
    dmin = np.hypot(*(xy - xy[chosen[0]]).T)
    while len(chosen) < 8 and dmin.max() > 40:
        k = int(dmin.argmax())
        chosen.append(k)
        dmin = np.minimum(dmin, np.hypot(*(xy - xy[k]).T))
    return [(pts[k][0], ids[pts[k][1]]) for k in chosen]


# ---------------------------------------------------------------- main

def main():
    feats = load_segments()
    ids = [f["properties"]["id"] for f in feats]
    segs = [to_metres(LineString(f["geometry"]["coordinates"])) for f in feats]
    tree = shapely.STRtree(segs)

    city, osm = from_city(), from_osm()
    city_areas = [c for c in city if c["category"] in AREAS and c["geom"].geom_type != "Point"]
    rest = [c for c in city if c["category"] not in AREAS or c["geom"].geom_type == "Point"]
    cands = city_areas + osm + water_edges() + rest + from_food_permits() + from_gtfs()
    for c in cands:
        if not c["geom"].is_valid:
            c["geom"] = c["geom"].buffer(0)
    hit = tree.query([c["geom"] for c in cands], predicate="dwithin", distance=150)[0]
    cands = [cands[i] for i in sorted(set(hit))]
    places = dedup(cands)
    name_unnamed(places)

    hours = {(r["category"], r["subcategory"]): r for r in csv.DictReader(open(HERE / "categories.csv"))}
    for p in places:
        if not p["opening_hours"]:
            r = hours.get((p["category"], p["subcategory"])) or hours[(p["category"], "")]
            p["opening_hours"], p["hours_source"] = r["typical_hours"] or None, r["hours_basis"]

    OUT.mkdir(parents=True, exist_ok=True)
    pf, af, ef, seen = [], [], [], set()
    for p in places:
        p["id"] = pid(p["source"], p["source_id"])
        while p["id"] in seen:
            p["id"] = pid(p["id"], "again")
        seen.add(p["id"])
        g = p["geom"]
        if g.geom_type in ("Polygon", "MultiPolygon"):
            for pt, seg_id in entrances(p, segs, tree, ids):
                lon, lat = to_ll(pt.x, pt.y)
                ef.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
                           "properties": {"place_id": p["id"], "seg_id": seg_id}})
            p["attrs"].setdefault("area_m2", round(g.area))
            outline = shapely.set_precision(to_lonlat(g.simplify(3)), 1e-5)
            af.append({"type": "Feature", "geometry": mapping(outline), "properties": {"place_id": p["id"]}})
            g = g.representative_point()
        lon, lat = to_ll(g.x, g.y)
        props = {k: p[k] for k in ("id", "name", "category", "subcategory", "source", "source_id",
                                   "opening_hours", "hours_source")}
        props["attrs"] = p["attrs"]
        pf.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
                   "properties": props})
    for name, fs in (("places", pf), ("areas", af), ("entrances", ef), ("osm_names", osm_names())):
        with open(OUT / f"{name}.geojson", "w") as f:
            json.dump({"type": "FeatureCollection", "features": fs}, f, separators=(",", ":"), default=str)
    cats = pd.Series([p["category"] for p in places]).value_counts()
    print(f"{len(pf)} places, {len(af)} areas, {len(ef)} entrances")
    print(cats.to_string())


if __name__ == "__main__":
    main()
