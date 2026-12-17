---
id: noise
summary: Estimated weekday traffic and rail noise beside every sidewalk segment, for six times of day. A model built from traffic counts, not a measurement.
---

## What it measures

How loud the street is where you walk: the estimated A-weighted sound level (dB, an hourly
average or Leq) at the middle of each ~50 m sidewalk segment, on a weekday, for six periods of
the day. The score turns that into 0–1: **1 = 45 dB or quieter** (a quiet residential street at
night), **0 = 70 dB or louder** (beside a busy parkway). The scale is fixed rather than relative,
so midday and night can be compared directly.

It serves the outcomes about calm and restoration (traffic noise and quiet streets in the
review). The agent will use it to compare a detour with the direct route: same trip, how many
fewer minutes beside loud traffic.

## How the datasets were used

{{datasets}}

- **Street centerlines**: every street piece is a source of sound. Its class comes from the
  city's `MajorRoad` field (1 = major, 2 = minor arterial, none = local); names containing
  Pkwy, Hwy, Tpk, Memorial Dr, Greenough Blvd or Land Blvd count as parkways.
- **Average daily traffic, 1972–2017**: the latest year at each of 309 count points, snapped to
  the nearest street (within 30 m) and spread to pieces of the same street within 800 m (median if
  several). Values of 0 or over 90,000 are dropped as errors. Streets with no count get the median
  of their class.
- **Miovision hourly volumes, last 90 days**: 20 sensor intersections, weekdays only. Gives the
  share of daily traffic in each hour and the share of trucks and buses. The time bins are in UTC
  (traffic is lowest at 07:00 UTC, which is 3 am Eastern), so they are shifted 4 hours.
- **Rail lines**: active lines only. North of latitude 42.38 is the Fitchburg commuter rail; trains
  per hour come from the **MBTA GTFS** feed (trains stopping at Porter on Wednesday 4 Nov 2026).
  The Grand Junction line gets an assumed one train every two hours from 6 am to 10 pm.
- **Buildings**: every sight line from a sidewalk to a piece of road that crosses a building
  footprint is shielded.
- **Sidewalk centerlines** give the segments themselves (see the format notes in `scores/README.md`).

## The model

For each sidewalk segment, every 10 m piece of road or rail within 200 m adds sound energy:

- Next to a long road, the level at 10 m is **37 + 10·log10(vehicles per hour) dB at 40 km/h**,
  so 1,000 vehicles an hour gives 67 dB. Speed adds 30·log10(speed/40). A truck or bus counts as
  8 cars (+9 dB).
- Sound from a road falls by 3 dB each time the distance doubles. Summing the 10 m pieces gives
  the right answer for long, short and curved roads alike.
- Rail: 90 dB of sound exposure per train pass at 25 m.
- Each building in the way takes off 10 dB; two take off 15; three or more, 20.
- A background floor of 42 dB by day and 37 dB at night stands in for everything further away.

Hourly levels are energy-averaged within each period.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Speeds | Parkways 55, major and minor arterials 40, local 32 km/h | Cambridge limits are 25 mph (20 mph on many locals); parkways run faster |
| Default daily traffic | Parkway 37k, major 17k, minor arterial 9k, local 1k | Medians of the counts by class; local capped at 1,000 because the counted local streets are the busy ones |
| Heavy share on smaller roads | 80% of the sensor share on minor arterials, 40% on locals | The sensors sit on arterials, where trucks and buses concentrate |
| Hourly pattern | One citywide weekday pattern for every street | Only 20 sensor intersections; no per-street pattern yet |
| Time zone of sensor bins | UTC, shifted −4 h | Not documented; inferred from the 3 am minimum |
| Search radius | 200 m | Beyond that, buildings and distance make roads part of the background |
| Closest source | 4 m | Sidewalk to the nearest lane |
| Scale ends | 45 dB → 1, 70 dB → 0 | Roughly a quiet night street and a busy parkway |

## Checks so far

- The ranking matches what you'd expect: parkways (about 75 dB at midday) > Mass Ave and the big
  arterials (66–68) > side streets (57–59). Night is about 7 dB quieter everywhere.
- Absolute levels are plausible for US urban streets but **not yet checked against measurements**.
  The BTS National Transportation Noise Map (`bts_noise_map`) is the obvious comparison.
- Oddities: Oxford St (a minor arterial) comes out quieter than local Elm St because its count is
  low; Prospect St comes out louder than Mass Ave because its counts are higher; worth a look.

{{stats}}

## Known gaps

- Roads outside Cambridge are missing: Storrow Drive and Soldiers Field Road across the river,
  Route 16 and McGrath Highway in Somerville. The riverfront and the edges of the city read too quiet.
- Counts are old (1998–2017) and cover 1,170 of 2,644 street pieces. Every uncounted local street
  gets the same 1,000 vehicles a day, so they all look alike; streets that carry cut-through
  traffic will read too quiet.
- One hourly pattern for the whole city; no weekends.
- Buses are only in the sensors' heavy-vehicle share, not counted per street from GTFS.
- No construction (`noise_variances`), aircraft, sirens, reflections in street canyons, or the
  dampening of trees and parks.

## On the map

{{images}}

## Changelog

- **0.2 (4 Dec 2026)**: rebuilt on the new segment network: 933 OpenStreetMap path segments (35 km of park
  and riverside paths, pedestrian streets and shared-use paths the city layer doesn't have) added to the
  19,787 sidewalk segments. Method unchanged.
- **0.1 (4 Dec 2026)**: first version. Sidewalk segments, city counts with class defaults,
  Miovision hourly pattern, Fitchburg and Grand Junction rail, building shielding. Local-street
  default lowered from 1,500 to 1,000 vehicles a day after the first look.
