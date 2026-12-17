---
id: frontage
summary: How lively the street edge is beside every sidewalk segment, from shopfronts and cafés to quiet homes, minus empty storefronts. Informational, like every score: the agent decides per person which end to seek.
---

## What it measures

What you walk past: shopfronts, cafés and restaurants on one end, front gardens and house doors
on the other. Each ~50 m sidewalk segment gets a value from 0 to 1: **1 = a continuous run of
shops and restaurants with many places to stop** (Mass Ave in Central Square), **0 = no active
frontage at all** (homes, parks, parking, blank walls). Most of the city sits near 0.05: a
residential street with no shop within 40 m.

Like every score, it is informational: neither end is better in itself. Someone looking for a coffee, people-watching
or a sense of safety from "eyes on the street" wants the lively end; someone after restoration,
quiet or a calm walk with a child wants the calm end. The agent picks the direction per person
and per goal, and compares a detour with the direct route: how many more (or fewer) minutes past
shopfronts.

`raw` is the share of the segment's edge that faces a shop, restaurant or mixed-use ground floor,
in %. `extra` holds the two parts of the score: `places_100m` (food places and listed businesses
per 100 m of street), `frontage` (the land-use index, 0-1) and, where there are any, `vacant`
(vacant storefronts within 25 m).

## How the datasets were used

{{datasets}}

- **Land use (FY2027)**: 12,806 parcels with the assessor's use code. Each gets a weight for how
  active its street edge is: shops, restaurants, banks, supermarkets, theatres and
  "residential with ground floor commercial" 1.0; other mixed use 0.7; hotels, gas stations and car
  sales 0.4; offices, labs, colleges, schools, government, health and religious buildings 0.2;
  homes and parks 0.1; parking, vacant land, warehouses, rail and utilities 0.
- **Food establishment permits**: 7,131 permit rows, reduced to the latest permit per address and
  business name (1,623), then to those issued since January 2025 (947: permits are renewed every
  year, so anything older has closed or moved). Daycares, school and institutional cafeterias,
  wholesalers and names with SCHOOL, DAYCARE, NURSERY, ACADEMY or CHURCH are dropped, leaving 861
  places, cafés, restaurants, bars, bakeries and food shops.
- **Business diversity directory**: 68 self-listed brick-and-mortar businesses with coordinates
  (salons, gift shops, maker spaces...), restaurants left out because the permits already have them.
- **Retail vacant storefronts (March 2026)**: 103 empty shopfronts; each counts against the
  segments within 25 m.
- **Commercial districts**: not used in the score, only to check it (see below).
- **Street centerlines** give the street names in the tables; **sidewalk centerlines** give the
  segments themselves.

## The method

For each sidewalk segment:

- **Frontage index (half the score)**: points every 5 m along the segment; at each, the nearest
  parcel within 20 m is the edge you walk past. The index is the mean weight of those parcels.
  Because the sidewalk runs along its own side's parcel line, the two sides of a street can differ.
- **Places index (the other half)**: food places and directory businesses within 40 m of the
  segment, which covers both sides of the street, divided by the stretch the search reaches (the
  segment plus 40 m at each end), per 100 m. Scaled with a log so the first café counts most:
  log(1 + n) / log(1 + 6), capped at 1 at 6 or more places per 100 m.
- **Vacancy**: each vacant storefront within 25 m takes off 0.1, at most 0.3.

v = 0.5 × frontage index + 0.5 × places index − vacancy, clipped to 0-1.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Use weights | Shops and restaurants 1, other mixed use 0.7, hotel/gas/car sales 0.4, office and institution 0.2, homes and parks 0.1, parking and vacant 0 | Ranked by how often the ground floor has a door the public uses; offices and colleges have people coming and going but rarely shopfronts |
| Edge = nearest parcel within 20 m | 5 m sample spacing | Sidewalks sit 0-10 m from the parcel line; 20 m allows for wide sidewalks and plazas without reaching the far side of most streets |
| Places radius | 40 m | Reaches across the street, where shops are part of the experience, without counting the next block |
| Saturation | 6 places per 100 m | Roughly Mass Ave in Central Square; beyond that, more places don't make the street feel livelier |
| Food permits still open | Issued since 1 Jan 2025 | Permits renew yearly; 811 of the 1,623 address-name pairs were issued in 2026 |
| Vacancy penalty | 0.1 each, at most 0.3 | One empty shopfront in a lively block dulls it, but doesn't make it calm |
| Equal halves | 0.5 land use, 0.5 places | Land use covers every shop type but not what's inside; permits are specific but only cover food |

## Checks so far

- **Squares come out lively, side streets calm.** Mass Ave in Central Square has a median of 0.90
  (100% shopfront, about 7 places per 100 m); Cambridge St in Inman 0.75; Porter Square 0.52.
  Residential streets (Fayerweather St, Hubbard Park Rd, Hurley St, Berkshire St) sit at 0.05-0.10.
  Huron Village, the small strip on Huron Ave at Fayerweather St, reaches 0.8-0.98 even though
  the whole of Huron Ave has a median of 0.05.
- **The commercial districts agree, without being used.** Segments inside Harvard, Inman, Lower Mass
  Ave and Porter have medians of 0.50-0.58, against 0.05 outside every district; only 2% of
  segments outside a district reach 0.5.
- **Harvard Square looks calm on paper** (median 0.10 for Mass Ave within 200 m) because half of
  that sidewalk runs along Harvard Yard, coded as college. The shop side, from the Coop to
  Brattle St and JFK St, scores 0.7-1.0. This is right segment by segment, but median figures for
  a whole square hide it.
- **Kendall reads half-lively (Main St median 0.47)**: its ground-floor cafés and shops sit in
  office and lab buildings, so land use calls them offices (0% shopfront) and only the food
  permits lift them. Central, Kendall and East Cambridge district medians (0.20) are low because
  their district outlines take in lots of housing and office blocks.
- **Segment-level noise**: a 50 m stretch of shopfront with no food place nearby (a run of
  non-food shops) gets 0.5 rather than 0.9, so values flicker along some retail streets. Parking
  lots and blank walls count as the calmest edge (0), which is right for "lively" but they aren't
  pleasant-calm.
- Only 23% of segments have any place within 40 m; 62% score under 0.1.

{{stats}}

## Known gaps

- **Opening hours**: whether places are open is time-based and kept separate; a street of shut
  cafés at 6 am scores the same as at noon. The permits list hours as free text; OpenStreetMap has
  them as tags.
- **Non-food shops** count only through land use and the small directory. OpenStreetMap shops
  (`osm_pois`) would add them, with hours, but the download failed (Overpass busy, retried once); worth
  adding when it works.
- **Ground floors inside office and lab buildings** (Kendall, parts of Central) are invisible to the
  land-use codes. Building-level or OSM data would fix this.
- **Food permits are placed at the address point**, which for a big building or mall can be 30 m or
  more from the sidewalk; places in malls count toward the street outside.
- Upper-floor uses, street vendors, farmers' markets and events aren't included, nor how busy
  the sidewalk is with people.
- Vacancy data is a snapshot from March 2026 and only covers the city's survey districts.

## On the map

{{images}}

## Changelog

- **0.2 (4 Dec 2026)**: rebuilt on the new segment network: 933 OpenStreetMap path segments (35 km of park
  and riverside paths, pedestrian streets and shared-use paths the city layer doesn't have) added to the
  19,787 sidewalk segments. Method unchanged.
- **0.1 (4 Dec 2026)**: first version. Land-use weights along the edge, food permits since 2025
  and the business directory within 40 m, vacant storefronts as a penalty. Places search widened
  from 25 m to 40 m (both sides of the street) and saturation lowered from 8 to 6 per 100 m after
  the first look, to steady values along retail streets.
