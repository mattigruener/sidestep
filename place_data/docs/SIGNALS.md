# Signals: from user needs to data

Each section is a route quality a user might ask for. It lists the datasets
(by catalog `id`) that inform it and a reasonable first way to score a
sidewalk segment. These are starting points, not final formulas.

A common pattern: split `sidewalk_centerlines` into ~50 m segments, compute
each signal per segment (count within X m, % covered, distance to), normalize
to 0–1, and let the router weight them by the user's need.

---

## Art — "someone would be glad they stopped"

**Data:** `public_art_points`, `public_art_master`, `public_art_conservation`,
`sidewalk_poetry`, `memorial_poles`, `historical_markers`, `osm_pois`
(`tourism=artwork`, incl. `artwork_type=mural`), `art_organizations`.
Negative: `billboards`.

**Score:** count of points within ~25 m of the segment (you have to pass close
to notice a sidewalk poem). Weight by quality:
- condition (`public_art_conservation.average_condition_numerical`, `sidewalk_poetry.condition`)
- `featured` in the master sheet
- outdoor/visible-from-street only

Small things count. A poem stamped in the sidewalk or a memorial pole is a
"charming detail" worth as much as a sculpture.

**Agent copy:** `short_description`, poem text, artist name, and tour card URLs
give the agent real things to say ("Look down at the corner of Pearl St, there's
a poem by a 9-year-old").

**Gap:** murals not in the city collection (private walls, community murals).
OSM has ~11 tagged murals; the rest would need crowdsourcing or a walk-through
survey. See GAPS.md.

## History — old facades and historic sites

**Data:** `mhc_historic_inventory` (state survey: 1,386 points with construction
year, style and historic name), `national_register_places`, `landmarks_easements`,
`historic_districts`, `neighborhood_conservation_districts`, `historical_markers`,
`cambridge_property_database` (year built and wall type for every building).

**Score:** two parts.
- *Named sites:* standing `mhc_historic_inventory` points (drop `DEMOLISHED = y`)
  within ~30 m of the segment, weighted up for NRHP, local landmark or
  preservation restriction. These are what the agent can name.
- *Old fabric:* share of buildings along the segment built before 1900 (or
  1940), from `cambridge_property_database`, one row per `gisid` + `bldgnum`.
  Clapboard, shingle and brick count for more than vinyl or aluminium siding.
  Being inside a historic or conservation district adds a little.

**Agent copy:** historic name, year and style ("the Margaret Fuller House, 1806,
Federal style, on Cherry St").

**Caveat:** the state survey favours famous buildings, and an old building is
not always a charming one. Treat old fabric as a mild signal and named sites as
a stronger one.

## Trees & nature

**Data:** `tree_canopy_2024`, `street_trees`, `open_space`, `community_gardens`,
`vegetation`, `cemeteries`, `public_footpaths`.

**Score:**
- `% of segment buffer (10 m) under tree_canopy_2024`, the strongest single signal
- plus street tree count/diameter (big old trees feel different from saplings)
- plus adjacency to open space

**Delight extras:** `street_trees.commonname`/`genus` let you flag flowering trees
(cherry, magnolia, crabapple) or rare species. `memtree` marks memorial trees.

## Water

**Data:** `water_bodies`, `wetlands`, `docks`, `waterplay`, `osm_pois`
(`amenity=drinking_water`, `fountain`).

**Score:** distance to the nearest water body (with a bonus for segments that
actually have a view, e.g. Memorial Drive along the Charles, Fresh Pond loop).
Docks mark spots where you can reach the edge.

## Quiet

There is no measured street-level noise data for Cambridge (see GAPS.md). Use
proxies:

**Data:** `bts_noise_map` (modeled dB), `miovision_hourly_volumes` (vehicles by
hour, trucks and buses separately), `avg_daily_traffic_historical`,
`major_roads`, `rail_lines`, `land_use`, `noise_variances`,
`service_requests_311` (Construction / Leaf Blower complaints).

**Score:** combine
1. BTS modeled noise at the segment (baseline)
2. distance from major roads and rail (the closer, the louder)
3. land use (residential side streets are quieter than retail corridors)
4. time-specific penalties: active noise variances, high truck/bus volume at
   that hour from Miovision

Quiet bonuses: cemeteries, interior park paths, libraries.

## Sunlight & shade (time of day)

**Data:** `buildings` (heights), `tree_canopy_2024`, optional `buildings_3d`.

**Score:** for a given time, compute the sun's position (e.g. `pvlib` or
`suncalc`), cast building shadows (footprint extruded by height), and union
with canopy. That gives the % of the segment in shade. Users wanting sun
invert it. Precompute for a few hours of the day to keep it fast.

## Time of day — open, lit, visible

**Data:**
- `street_lights`, `street_lights_private`, `park_lights` (after dark)
- `osm_pois.opening_hours` (cafés/shops open now)
- `mbta_gtfs` (transit running)
- `park_events_future`, `farmers_markets`, `block_parties` (scheduled happenings)
- `cemeteries` (gate hours)

**Logic:**
- After sunset (compute from date + location), down-weight unlit park paths
  and boost lit segments.
- Art and nature need daylight to be seen. Poems in the sidewalk are invisible
  at night.
- Only suggest a stop if it's open at the ETA.

## Liveliness (or calm, its inverse)

**Data:** `miovision_daily_pedestrians` and `Pedestrian` class in
`miovision_hourly_volumes`, `food_establishments` (`number_of_seats`),
`land_use`, `commercial_districts`, `vacant_storefronts` (negative),
`park_events_future`, `farmers_markets`, `park_benches`, `libraries`,
`bluebikes_summary`.

**Score:** density of active ground-floor uses (food, retail) along the
segment, minus vacant frontage, plus pedestrian counts where available. Users
who want calm get the inverse.

## Air & smell

**Data:** `major_roads`, `rail_lines`, `mbta_gtfs` (buses per hour),
`miovision_hourly_volumes` (SingleUnitTruck, ArticulatedTruck, Bus),
`epa_air_quality` (citywide "bad air day" flag), `service_requests_311`
(Rodent Sighting, Overflowing Trash, Dumping), `smart_rat_boxes`.
Pleasant: bakeries, coffee roasters and flowering trees (`food_establishments`,
`osm_pois`, `street_trees`).

**Score:** exposure ≈ proximity to major roads and diesel traffic at that hour.
Street-level measured air data doesn't exist for Cambridge, so treat this as
a proxy.

## Local business

**Data:** `cambridge_local_first_locations` (geocoded, in `curated/`),
`business_diversity_directory`, `food_establishments`, `osm_pois` (`brand`,
`brand:wikidata`), `name_suggestion_index`.

**Logic:** see GAPS.md. In short: brand tag or NSI name match → chain; in the
Local First guide or Diversity Directory → confirmed local; otherwise unknown.
The guide's descriptions are good material for the agent's "why stop here" copy.

## Accessibility & comfort

**Data:** `pedestrian_ramps`, `stairs`, `sidewalk_centerlines`, `park_benches`,
`osm_pois` (`toilets`, `drinking_water`), `service_requests_311` (Sidewalk Defect,
Icy Sidewalk, Botanical Obstruction).

**Logic:** for wheelchair users these are hard constraints, not preferences:
stairs or a missing ramp break the route.

## Safety

**Data:** `crashes` (pedestrian/bike-involved), `bike_facilities`,
`traffic_signals`, `speed_studies`, lights (above).
