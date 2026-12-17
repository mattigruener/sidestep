---
id: people
summary: How many people walk past on each segment, per hour, for six times of a weekday. Modelled from where people live, work, study, eat, shop and catch transit, and scaled to the city's 19 pedestrian-counting intersections. A neutral score - the agent decides per person which end to seek.
---

## What it measures

How busy the sidewalk is: the expected number of **people walking past per hour** (both
directions) on each ~50 m segment, on a weekday, for six periods of the day. The score turns that
into 0-1 on a log scale: **1 = 500 or more an hour** (the sidewalks at the Harvard, Central and
Kendall T stops at the peaks), **0.5 = about 22 an hour** (a typical Cambridge street in the
daytime), **0 = one person an hour or fewer** (a back street at 3 am). A log scale because the
difference between 2 and 20 people an hour is felt as much as the difference between 50 and 500.

Like every score, it is informational: neither end is better in itself. Company, "eyes on the street" and the buzz of
a square suit one walker, often at night; space, calm and no crowds suit another, such as someone
who finds crowds stressful or wants a quiet walk. The agent picks the direction per person and per
time of day, and compares a detour with the direct route: how many more (or fewer) minutes among
people.

`raw` is people per hour for each period (the mean of its hours). `extra` holds `day` (people per
weekday) and `top`, the kind of place that adds most people to the segment (home, job, campus,
food, shop, transit or park), which the agent can use to explain why a street is busy.

## How the datasets were used

{{datasets}}

- **Miovision daily pedestrian counts** (ground truth): cameras at 20 signalised intersections
  count people crossing, summed over every crosswalk, every day since 2021. We use the median
  weekday since January 2024 (days under a quarter of the median dropped as camera outages; at
  least 60 days needed). 19 intersections qualify; Garden St and Huron Ave stopped reporting in
  2022. The hourly Miovision table has a pedestrian class at only one intersection, so it isn't
  used.
- **Fresh Pond Reservation people counters**: Eco-Counter sensors on the perimeter road, hourly,
  2011-2024 (86,990 weekday hours). Their weekday mean (about 1,100 people a day, 70-90 an hour
  from 7 am to 6 pm, almost none after 9 pm) gives the hours of park use and the level of walkers
  and runners on park paths.
- **Land use (FY2027)**: residential units per parcel (58,610) for homes; group-quarters and
  grad-student housing parcels from their floor area; college and school parcels for campuses;
  shop, bank, supermarket and similar parcels as shops.
- **Buildings**: footprints with heights give floor area (floors = height / 3.5 m) for campus
  buildings and dorms.
- **LEHD LODES 2024, workplace area characteristics**: 161,796 jobs in 718 Cambridge census blocks.
  LODES files all of Harvard's and MIT's education jobs (38,236) under one block each, so those
  are dropped and the campus floor area stands in for staff and students.
- **Census 2020 blocks**: block outlines to place the jobs.
- **MBTA GTFS (Wednesday 4 Nov 2026)**: departures per hour at every stop within 900 m of the
  city (1,024 stations and stops); platforms of a station are grouped at the station.
- **Food establishment permits** and the **business diversity directory**: the same 861 food places
  and 68 shops as the frontage score.
- **Open space**: parks and reservations as generators, and to find park paths.
- **NHTS 2022** (National Household Travel Survey, trip file): 22,444 weekday trips, weighted, give
  the hour of arrival and departure for each kind of activity (home, work, school, meals, shopping,
  transit trips).
- **Street centerlines** tell arterials from local streets; the segments are the sidewalk
  centerlines and OpenStreetMap paths.

## The method

1. **Generators.** Every place that people walk to or from is a point with a number of
   walking trip ends a weekday (arrivals plus departures on foot, including the walk to and from
   transit and parking):

   | Kind | Trip ends a day | City total |
   | --- | --- | --- |
   | Homes | 1.5 per resident (units × 2.0 people; dorms 35 m² a bed) | 179,000 |
   | Jobs | 1.5 per job | 185,000 |
   | Campuses and schools | 0.05 per m² of floor | 197,000 |
   | Food places | 300 each | 258,000 |
   | Shops | 100 each | 31,000 |
   | Transit stops | people on and off per departure: Red Line 50, Green Line 25, commuter rail 30, bus 3 | 1.2 million (incl. stops just outside the city) |
   | Parks | 40 per hectare (cemeteries 10) | 11,000 |

2. **Hours.** Each kind gets its own hour profile: NHTS arrivals and departures for homes
   (morning and evening peaks), jobs (peaks), campuses (half school, half work), food (lunch and
   dinner) and shops (late morning to afternoon). A stop's profile blends its own GTFS departures
   with NHTS transit trips, so a stop with no service at 2 am has no riders. Parks follow the
   Fresh Pond counters.
3. **Spreading.** People leave a place in all directions and fewer keep going the further it is.
   A generator adds to a segment `trip ends × exp(−d / 300 m) × 20 m / (2π·d)`, d at least 15 m
   and at most 900 m. Sidewalks on arterials get ×1.5 and local streets ×0.8: people walk along
   main streets more than the distances alone say.
4. **Calibration.** Half of an intersection's daily crossings is taken as the flow on an adjacent
   sidewalk (each person crosses about once, and an intersection has eight sidewalk ends). For the
   19 intersections, `log(target) = a + b·log(model)`, fitted by least squares, with the model
   value the mean of the segments within 40 m. Two numbers fitted: **a = −0.14, b = 1.07**. Every
   segment's day total is then `e^a × model^b`, split over the hours by its own mix of generators.
5. **Park paths.** Walkers and runners who go round a park, not to somewhere, are added to the 457
   path segments in or beside a park (within 15 m): the Fresh Pond counters' level and hours,
   scaled by the square root of the residents and jobs within 1 km relative to Fresh Pond (limits
   0.25-3×).
6. **Score.** `v = log10(people per hour) / log10(500)`, clipped to 0-1.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Trip-end rates | See the table above | Rough figures for a dense, walking city: Cambridge residents make about a third of trips on foot and another quarter by transit; a busy café serves a few hundred people a day. The fit's slope came out at 1.07, close to 1, so the mix holds up |
| Crossings to sidewalk flow | An adjacent sidewalk carries half the intersection's crossings | Between 0.25 (every walker crosses) and 0.7 (many turn the corner); this sets the absolute level only |
| Decay length | 300 m (reach 900 m) | Best of 150-450 m on the sensors, though 200-450 m all fit about as well (see the sensitivity table) |
| Arterial ×1.5, local ×0.8 | A prior, not fitted | All the sensors are on arterials, so the counts can't tell; it moves local streets down by about a third |
| Count window | Weekdays since Jan 2024 | Fits better than the last 12 months alone: some cameras lost crosswalks in 2026 (Mass Ave at Somerville Ave dropped from 2,600 to 670 a day) |
| Ridership per departure | Red Line 50, Green Line 25, commuter rail 30, bus 3 | 474 Red Line departures a day at Harvard × 50 ≈ 24,000 on and off, the order of the MBTA's gated entries × 2 |
| Park loop walkers | Fresh Pond level, × √(people within 1 km relative to Fresh Pond) | Only one park is counted; a park's users mostly live or work nearby |
| Hour profiles | National (NHTS) shares per activity | No local hourly pedestrian counts; the shapes (lunch peak at food places, peaks at stations) are what matter |
| Scale ends | 1 an hour → 0, 500 an hour → 1 | 500 an hour is about one person every 7 seconds, crowded for a Cambridge sidewalk |

## Checks so far

- **Fit against the counts: R² 0.75 on log counts, typical error ×1.7, ×1.8 leaving each
  intersection out in turn; rank correlation 0.81.** Central Square (Mass Ave at Prospect St, 12,200
  crossings a day) comes out right (model/target 1.04). The worst: First St at Thorndike St and at
  Binney St (×3.0 and ×2.7 too high: the Galleria's food places and Lechmere's riders spread onto
  streets that the counts say are quiet), Kendall (Broadway at Third St and Third at Binney, ×0.5:
  the lab and office towers there hold more people than LODES puts in them) and Mass Ave at
  Vassar St at MIT (×0.6).
- **Leaving out a kind of generator** makes the fit worse for campuses (R² 0.62), transit (0.65), jobs
  and food (0.72), and makes no difference for homes, shops and parks: the sensors sit on busy
  streets, where homes are a small share. Homes, shops and parks rest on the priors.
- **The squares are busiest.** Midday medians of the segments beside the main street within 200 m:
  Kendall (Main St) 360 an hour, Harvard (Mass Ave) 220, Central 210, Porter 195, Inman 75. The
  sidewalks at the T entrances reach 950-1,100 an hour at the peaks. At night (10 pm-5 am) the
  squares fall to 15-30 an hour.
- **Back streets and parks at night are empty.** Hubbard Park Rd and Fayerweather St: about 5-7
  an hour by day, under 0.5 at night. The Fresh Pond perimeter road: 60-80 an hour by day, 1 an
  hour at night.
- **Fresh Pond** matches its counters hour by hour, but by construction: those counters set both
  the level and the hours of park paths. There is no independent check on park paths.
- Half of all segments have 26 or more people an hour at midday and 1.6 or fewer at night.

{{stats}}

## Known gaps

- **Only 19 count points, all at signalised intersections on arterials.** Local streets and park
  paths have no count at all; their level rests on the generator rates and the ×0.8 prior. A
  handful of manual counts on side streets would test it.
- **People from beyond the city line** are missing, except at transit stops: Somerville's homes
  and shops near Porter, Union and Davis, and Boston's across the river. Edges of the city
  (Porter, the Somerville line, the riverside) read too quiet.
- **Big buildings are points.** A mall's or lab tower's people start at its address point, so the
  streets right around Cambridgeside and the Kendall towers are off (see the residuals).
- **Weekdays in term time only.** No weekends, summer, university breaks, weather, events (Head of
  the Charles, Harvard Commencement, street fairs), nightlife beyond the evening food profile.
- **National hour profiles.** NHTS shares are national; a local hourly pedestrian count (the
  Miovision raw table has 15-minute pedestrian bins, but only one intersection in the last 90 days)
  would sharpen them.
- **Transit ridership** is departures × a fixed number per departure, so every Red Line station gets
  the same riders. The MBTA's gated-entry counts per station would fix that.
- The straight-line distance ignores the river, rail lines and fenced campuses.

## On the map

{{images}}

## Changelog

- **0.1 (4 Dec 2026)**: first version. Generators from land use, LODES, campuses, food places, shops,
  GTFS stops and parks, each with its own hours; spread with a 300 m decay; calibrated on 19
  Miovision intersections (since Jan 2024). On the first look, park users treated as trip ends had
  to be scaled ×190 to match Fresh Pond, which swamped the city: park paths now get loop walkers
  directly instead. Green Line riders per departure lowered from 50 to 25 (the path at Lechmere
  came out among the ten busiest segments in the city).
