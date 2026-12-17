# Gaps and proxies

What the data can't tell you directly, and the best available workaround.
Worth reading before the agent makes claims to a user.

## 1. Mom-and-pop / family-owned businesses

**No official dataset records ownership type.** Cambridge doesn't publish its
business certificate (DBA) filings as data, and food permits list the business
name but not whether it's a chain.

What we have, in layers:

| Evidence | Source | Meaning |
|---|---|---|
| Listed in the guide | `cambridge_local_first_locations` (174 businesses, 124 geocoded) | Self-identified independent, locally owned (strong) |
| Listed | `business_diversity_directory` | Locally rooted, owned by a historically excluded group (strong) |
| Has `brand` / `brand:wikidata` tag | `osm_pois` | Chain (strong) |
| Name matches a brand | `name_suggestion_index` | Chain (strong) |
| None of the above | — | Unknown. Don't label it either way. |

Join on normalized name + location (lowercase, strip punctuation and
"Inc/LLC/Corp", match within ~30 m).

**How far this gets us.** For the coffee-shop use case, the guide covers many of
the best-known independents (1369, Andala, barismo, Simon's, Dado Tea, Flour,
Luxor Cafe, Mariposa…), and OSM brand tags catch the big chains. In July 2026 OSM
data, 14 of 69 cafés carried a brand tag (Starbucks ×4, Caffè Nero ×3, Tatte ×2,
Peet's, Blue Bottle, Blank Street, Kung Fu Tea, OneZo). The gap is unlisted
independents, which would read as "unknown". The full CLF member list
(`cambridge_local_first_full_list`, optional) or asking in
person would close most of it.

**"Family-owned" is a stronger claim than "independent".** Eight guide
descriptions say it outright (column `family_owned_stated`: e.g. Cambridge
Naturals, Broadway Marketplace, Pemberton Farms, Teddy Shoes, Central Square
Florist, The Middle East). Otherwise say "independent" or "locally owned".

## 2. Opening hours

**No official source.** Food permits have no hours.

- `osm_pois.opening_hours`: in the July 2026 test, ~65% of food/drink places in
  Cambridge had hours (51 of 69 cafés). Parse with the `opening_hours` library
  (JS) or `humanized_opening_hours` (Python).
- Google Places / Yelp have better coverage, but their terms restrict storing
  and redistributing data. Fine for live lookups in the app; don't put them
  in this repo.

## 3. Noise

**No measured street-level noise data for Cambridge.** The city regulates noise
(variances, complaints) but doesn't monitor it.

- `bts_noise_map`: modeled road/rail/aviation noise from the federal government.
  The only official noise surface, but coarse and meant for trends.
- Proxies: distance to `major_roads`/`rail_lines`, truck and bus counts from
  `miovision_hourly_volumes` (~30 intersections only), `land_use`.
- If the class has time: real dB readings on 20–30 segments to calibrate the
  proxy model. That would be a strong methods section.

## 4. Air quality at street level

**No hyperlocal official data.** `epa_air_quality` comes from regional monitors
(Kenmore, Roxbury, Chelsea), useful for "is today a bad day" but not for comparing
streets. Use traffic proximity as the exposure proxy. Low-cost sensor networks
(`sensor_community_air`) exist but are sparse and uncalibrated.

## 5. Murals beyond the city collection

The city layer covers commissioned works (~300+). Many murals are private or
community-painted and aren't in it. OSM has a handful (`artwork_type=mural`).
Options: crowdsource from users ("spotted something lovely?"), or a team walk. That would also capture the small charming details
(painted utility boxes, little free libraries, doors) that no dataset has.

Possibly useful later: `osm_pois` can be extended with `amenity=public_bookcase`
(Little Free Libraries) and `man_made=street_cabinet` + `artwork_type`.

## 6. Sunlight

No ready-made shade layer. It has to be computed from `buildings` heights and
`tree_canopy_2024` (see SIGNALS.md). Seasonality is out of scope for v1, but sun
angle by time of day still matters for shadows.

## 7. Staleness to watch

- `avg_daily_traffic_historical`: last updated 2017.
- `art_organizations`: last updated 2024.
- `buildings`: built from imagery through 2021.
- Find It Cambridge events: updates paused since April 2025, so excluded.
- Overpass mirror data can lag OSM by weeks (check `osm3s.timestamp_osm_base` in the file).
