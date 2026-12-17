# Road scores

Scores for every walkable segment in Cambridge (sidewalks cut into ~50 m pieces), in one format
that both the eval40 map and, later, the agent's routing tools read.

## Run it

From the repository root, with the project venv (`.venv`, which has shapely, pyproj, numpy, pandas):

```
# 1. Place data, with Om's script (place_data/, needs PyYAML)
python3 place_data/scripts/fetch.py --only sidewalk_centerlines,street_centerlines,major_roads,rail_lines,miovision_hourly_volumes,avg_daily_traffic_historical,city_boundary
# the other scores name their datasets in scores_meta.json; people also needs miovision_daily_pedestrians,fresh_pond_usership
.venv/bin/python scores/fetch_ebird.py 2022 2023 2024   # birdsong: eBird records via GBIF, no key
# also used: data/raw/vector/buildings_2d.geojson and data/raw/transit/MBTA_GTFS.zip (synth/fetch.py)

# 2. Segments, then each score, then the check
.venv/bin/python scores/segments.py
.venv/bin/python scores/build_noise.py      # likewise lighting, canopy, frontage, green, water, safety, sun, air, people; birdsong last (reads noise)
.venv/bin/python scores/check.py

# 3. The map picks the scores up on its next build
.venv/bin/python -I eval40/build_map40.py

```

Everything is written to `data/out/scores/`. Those outputs are committed (about 28 MB), so the
agent and the map can use the scores without the raw datasets; the raw downloads in `data/raw/`
stay out of git.

## The format

| File | What it holds |
| --- | --- |
| `segments.geojson` | One LineString per segment, lon/lat to 5 decimals. `id` is `sw_<hash of the city's line>_<piece>`, stable while the city's line is unchanged; `src`, `len_m` |
| `<score>.json` | `{segment id: {"v": ..., "raw": ..., "extra": {...}}}`. `v` is 0–1, with 1 the end that `high_means` names (no end is better in itself); `raw` is in the score's unit; `extra` (optional) holds details the agent's tools can show, such as tree counts |
| `scores_meta.json` | `periods` and one entry per score: label, `kind`, unit, `high_means` (what 1 means), file, version, build date, source datasets, caveat, colour ramp, legend ticks |

- **Static scores** (`kind: static`): `v` and `raw` are single numbers.
- **Time-of-day scores** (`kind: time_of_day`): `v` and `raw` are lists with one value per period, in
  the order of `periods` (early 5–7, morning peak 7–10, midday 10–16, evening peak 16–19, evening
  19–22, night 22–5).

Optional entry fields in `scores_meta.json`: `applies: "dark"` for a score that only counts between
sunset and sunrise (lighting): stored as static, applied by time and date when a route is scored;
Every score is informational: `high_means` says what v = 1 means ("quieter", "more people about",
"less traffic NO2") without calling it better. Which way is better depends on the person's outcome
and situation, and comes from the evidence map, not from the score.

A new score is one script `scores/build_<id>.py` that writes `<id>.json` and calls `register()` from
`common.py`. The map builds its menu, period switch and legend from `scores_meta.json`, so a new
score needs no map changes. `map_payload.py` packs the files for the map (aligned arrays, delta-coded
coordinates); the canonical files stay keyed by segment id.

## Write-ups

Every score has a write-up in `scores/writeups/<id>.md` and a page in `docs/layers/`.

## Scores

### `noise` — Quietness (time of day)

Estimated weekday traffic and rail noise, dB(A) Leq, at the middle of each segment. 1 = 45 dB or
quieter, 0 = 70 dB or louder. It's a model, not a measurement:

- Each street is a line of sound sources: 37 dB + 10·log10(vehicles per hour) at 10 m and 40 km/h,
  +30·log10(speed/40), heavy vehicles counted as 8 cars. Level falls 3 dB per doubling of distance;
  roads up to 200 m away count.
- Daily traffic: the city's counts (1998–2017, latest year per point), spread along the same street
  within 800 m; uncounted streets get their class's median (parkway 37k, major 17k, minor arterial 9k,
  local 1k a day).
- Hour of day and heavy-vehicle share: Miovision sensors at 20 intersections, weekdays, last 90 days.
  The time bins are UTC; shifted to Eastern time.
- Buildings between road and sidewalk: −10 dB for one, up to −20 dB for several.
- Fitchburg commuter rail (trains per hour at Porter from the GTFS feed) and the Grand Junction line.
- Background floor 42 dB by day, 37 dB at night.

Known gaps: roads outside Cambridge (Storrow Drive, Route 16), buses beyond the sensors' heavy
share, construction (`noise_variances`), weekends, local streets with no count all look the same.
The BTS National Transportation Noise Map (`bts_noise_map` in the catalog) would be a good
check on the absolute levels.

### `history`: Historic sites and old buildings (static)

Named sites within 30 m: standing points of the state's historic inventory (`mhc_historic_inventory`,
designated ones count 2) and the city's historical markers. Plus the share of buildings within 30 m built
before 1900 (`cambridge_property_database`, one row per building). v = 0.6 × sites (full at 4) + 0.4 × old
share. `extra.name` is the nearest named site, e.g. "Graustein, Adolph H. House, 1902, Colonial Revival".
Follows Om's design in `place_data/docs/SIGNALS.md`; districts and wall type are not used yet.

### `dogs`: Chance of meeting a dog (time of day)

v = the chance of meeting at least one dog in 5 minutes (400 m) of walking. Active dog licences
(`dogs_of_cambridge`) are masked to one point per neighborhood, so each neighborhood's dogs (licences ÷ 0.5)
walk 2.5 km a day each, with an assumed hour-of-day curve (morning and evening peaks). The walking is shared out
over the neighborhood's segments by length × weight: ×3 in or beside a park, nature area or waterfront, ×5 within
150 m of a dog park, ×0.5 beside a major road (the total per neighborhood stays the same). Expected meetings over
400 m ≈ dogs on the street per metre × 400. All assumptions are constants at the top of `build_dogs.py`. Only two
dog parks are mapped (OSM); the city's other off-leash areas have no data layer.

### `culture`: Cultural places (static)

Public art, murals, public bookcases, bookshops, places of worship and community centres (1 each) and libraries,
museums, galleries and theatres (2 each) within 40 m; full at 4. Reads the agent's places
(`data/out/places/places.geojson`), so run `agent/citydb/places.py` first. Historic sites are left to `history`.

### `local`: Local businesses (static)

Independent businesses within 40 m; full at 6. OSM shops, cafes, restaurants, bars and pubs with no brand
(no brand tag, and a name no branded OSM place carries) count 1. Cambridge Local First members and the city's
Business Diversity Directory (brick-and-mortar) count 2 more. `extra` has `indep`, `chains`, `known` and the
nearest known local business's `name`.
