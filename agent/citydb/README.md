# citydb

One SQLite file, `data/out/city.sqlite`, with the walking segments and their road scores, places,
and the research evidence. The agent's tools read it through `query.py`.

## Build

```
# places: only when the raw data changed (needs data/raw/osm/cambridge.osm.pbf, data/raw/place_data/*,
# data/raw/transit/MBTA_GTFS.zip; fetch the city layers with place_data/scripts/fetch.py --only
# park_benches,public_art_points,community_gardens,libraries,historical_markers,athletic_facilities,bus_shelters,
# mhc_historic_inventory,business_diversity_directory)
.venv/bin/python agent/citydb/places.py      # -> data/out/places/{places,areas,entrances}.geojson  (~4 s)

.venv/bin/python agent/citydb/build.py       # -> data/out/city.sqlite (~80 MB, ~3 s), from committed files only
.venv/bin/python agent/citydb/selftest.py    # every query function on real examples, with timings
```

`build.py` reads only committed outputs (`data/out/scores/`, `data/out/places/`, `docs/sweep/`, the CSVs
here), so the database can be rebuilt without the raw downloads.

## Files

| File | What |
| --- | --- |
| `places.py` | Extracts places, area outlines and entrances |
| `hours.py` | `is_open(opening_hours, weekday, minute)` for the common OSM forms; parser for the food-permit hours |
| `build.py` | Builds the database |
| `query.py` | The read API: `connect`, `list_scores`, `seg_scores`, `segments_near`, `find_places`, `categories`, `outcome`, `evidence_for_outcome` (`{"links", "directions"}`: per score `better` = higher, lower or mixed, with the link ids), `search_evidence` |
| `categories.csv` | Place categories and subcategories, with typical hours and whether they are a `rule` or `assumed` |
| `feature_map.csv` | Hand-made bridge from evidence `group` (and `feature_match`, a substring of the link's feature) to score ids and place categories, with the direction (free text), `score_direction` (which end of each score the findings favour, e.g. `noise:higher;people:lower`; parsed once from the text, edit by hand) and notes |

## Tables

| Table | What |
| --- | --- |
| `segments` (+ `segments_rtree`) | id, src, kind, len_m, midpoint lon/lat, coords (JSON); R*Tree on the bounding box, keyed by `rid` |
| `scores_meta` | one row per score (label, kind, unit, high_means, applies, caveat, ends, full JSON); high_means says what 1 means, not which end is better |
| `periods` | id, ord, label, start_h, end_h |
| `segment_scores` | seg_id, score_id, period (`all` for static scores; `extra` rows hold the time-of-day scores' details), v, raw, extra. Primary key (seg_id, score_id, period); index (score_id, period) |
| `places` (+ `places_rtree`) | id, name, category, subcategory, lon, lat, source, source_id, opening_hours, hours_source, attrs, nearest seg_id and seg_dist_m, area (GeoJSON outline for areas). The R*Tree holds the outline's box for areas |
| `place_entrances` | place_id, lon, lat, seg_id |
| `categories` | category, subcategory, label, description, typical_hours, hours_basis |
| `outcomes`, `papers`, `evidence_links`, `link_outcomes` | from `docs/sweep/data.json`; the link's `group` is the column `grp`. `evidence_links.score_direction` is JSON `{score_id: "higher" \| "lower"}` from the `score_direction` of the feature_map rules that apply to the link (as `query.map_rules`; a score the rules give both ways is left out) |
| `paper_reviews` | paper, reviewer (from `notes-<name>.json`), verdict, note, outcomes, updated |
| `feature_map` | `feature_map.csv` |
| `evidence_fts` | FTS5 index over link feature, group, effect, note and paper title |

## Places

Sources: OSM (`cambridge.osm.pbf`: points and multipolygons, by the tag rules in `places.py`), city layers
(open space, cemeteries, wetlands, docks, community gardens, waterplay, park benches, bus shelters,
public art, historical markers, athletic facilities, libraries), named standing buildings of the state's
historic inventory (culture:historic, with year and style), local businesses (category `local`: Cambridge Local
First members and the city's Business Diversity Directory, brick-and-mortar only), the city's food permits (cafes and
restaurants renewed 2024 or later, with their posted hours) and MBTA GTFS stops. Individual trees,
bike parking and Bluebikes are left out (no bikes in scope; canopy covers trees). Only places within
150 m of a walking segment are kept.

- **Dedup**: same category within 25 m (6 m for seats, 40 m for food, since permits sit on the address
  point) and a similar or missing name, from different sources. Areas merge when they overlap by 60%
  of the smaller one; a point inside an area of its category merges into it. Merged sources are listed
  in `attrs.also`.
- **Areas** (park, playground, garden, cemetery, nature, waterfront): the point is a representative
  point; the outline is kept. **Entrances** are where walking segments cross the outline into the
  area; if fewer than 4, also the nearest points of sidewalks passing within 25 m (for water edges
  only those). Spread out by farthest-point sampling to at most 8, at least 40 m apart.
- **Names**: places without one (most benches, all drinking water, many gardens and fields: 4,820 of 8,651)
  get a plain name made from their kind and the named park, cemetery, garden or nature area they are in or
  within 100 m of ("Bench, Danehy Park"), else the nearest named street ("Bench on Ames Street" within
  40 m, "near" within 150 m). `attrs.name_from` marks them, and `find_places` matches them by kind only,
  not by the park or street in their name.
- **Waterfront** areas are the named rivers, ponds and canals (OSM water over 5000 m2), plus docks and piers.
- **Hours**: `osm` (the OSM tag), `city` (food permits; matched to OSM places that have no hours),
  `rule` (parks, gardens, playgrounds, nature dawn-dusk; cemeteries 08:00-17:00; plazas 24/7), or
  `assumed` (typical hours by category, in `categories.csv`). `is_open` reads dawn and dusk as fixed
  times for mid-May (12 May 2027, the profiles' date) and returns None for forms it does not read
  (months, week numbers, comments: 15 of 502 OSM values).

## Caveats

- Evidence link ids `gaps-00`… repeat across the three gaps agents in `data.json`; here they are
  renamed after the agent (`gaps-access-00`, `gaps-psych-00`, `gaps-time-00`).
- Assumed hours are guesses by category; places of worship are assumed open Sunday mornings only.
- Food permits may list places that have since closed; non-public kitchens (schools, daycare,
  hospitals, university dining) are filtered by name only.
- Unnamed OSM gardens and woods are kept (no name); some OSM gardens are semi-private courtyards
  (access tags that say private are dropped).
- Distances in `query.py` use a flat local projection (metres per degree at 42.375° N).
