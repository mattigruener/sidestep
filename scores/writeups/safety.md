---
id: safety
summary: How safe each segment is to walk with respect to motor traffic, from the pedestrian and bicycle crash record nearby (2018–2025) and the kind of street you walk beside or cross. Not about crime or personal safety.
---

## What it measures

How exposed you are to motor traffic on each ~50 m segment. **1 = safest** (a path away from
streets with no crash record nearby), **0 = riskiest** (a crash hot spot beside, or an
unsignalised crossing of, a fast and busy road). The score is about traffic only: it says nothing
about crime or about feeling safe at night (the lighting score covers part of that).

It is built from two halves of equal weight: what has happened there (pedestrian and bicycle
crashes nearby) and what the street is like (its class and speed, whether a crossing has a signal,
whether a separated bike lane sits between the sidewalk and traffic). The raw value is easy to read:
**pedestrian and bicycle crashes per km of street per year nearby**, smoothed over 100 m.

It serves the safety outcomes in the review; the agent can use it to show, for a detour, how much
of the walk avoids busy streets and unsignalised crossings.

## How the datasets were used

{{datasets}}

- **Police crash data**: 1,808 crashes from 2018–2025 (eight full years; 2026 is partial) that
  involve a pedestrian or a cyclist: "May involve pedestrian/cyclist", a first harmful event of
  "collision with pedestrian/pedalcycle", or a non-motorist listed as pedestrian or cyclist. Only a
  third of these records carry coordinates. The rest are placed where the street and the cross
  street meet on the city's street centerlines (names normalised: MASS AVE = Massachusetts Ave,
  MT = Mt, STREET = St, house numbers dropped), or, for mid-block records, where the street meets
  the "near" street. 92% are placed; the rest name streets that can't be matched.
  Severity is the worse injury of the first two people listed: fatal, suspected serious injury or
  "incapacitating" counts as serious.
- **Street centerlines**: the class of the street beside each segment (`MajorRoad`: 1 major,
  2 minor arterial, none local; names with Pkwy, Hwy, Tpk, Memorial Dr, Greenough Blvd or Land Blvd
  are parkways, as in the noise score), the streets each crossing crosses, and the geocoding above.
- **Sidewalk centerlines**: the segments, and their `TYPE`: the city draws crosswalks as their own
  lines (`CWALK-CL`).
- **Traffic signals**: a crossing within 30 m of a signal counts as signalised (city, DCR and
  MassDOT signals).
- **Speed studies**: 85th-percentile speeds measured 2000–2014 (316 points; older ones back to 1953
  are left out), matched to the street they were measured on; a segment takes the median of studies
  on its own street within 250 m.
- **Bike facilities**: separated and grade-separated bike lanes within 12 m of a sidewalk segment.
- Not used: **pedestrian ramps**. Ramps matter for wheelchairs, strollers and anyone who can't step
  off a curb, so they belong to the accessibility score still to come (the layer records slope,
  lip, puddling and condition for 4,605 ramps). For traffic safety a ramp adds little: it marks a
  crossing point, which the crosswalk lines already do.

## The method

Half the score is the crash record nearby, half is the kind of street you walk beside or cross; a
path away from streets gets neither and scores close to 1.

- **Crash rate**: every placed crash within 100 m of the segment counts with weight
  1 − (distance / 100 m)², so a crash on the segment counts fully and one 70 m away about half.
  The sum is divided by the segment's length plus 133 m (the kernel's length along a street) and by
  eight years, which gives crashes per km per year. That is `raw`.
- **Crash risk** (0–1): the same rate with serious and fatal crashes counted three times and
  crashes involving only a cyclist counted half, divided by 12 and capped at 1 (12 is about the
  99th percentile; 1.2% of segments reach it).
- **Street risk** (0–1): parkway 1.0, major road 0.7, minor arterial 0.45, local street 0.15, for the
  nearest street. On a crossing it is the class of the street crossed: +0.1 without a signal,
  ×0.55 with one. Along a street, measured 85th-percentile speed adds 0.015 per mph above 30
  (−0.06 to +0.12), and a separated bike lane takes off a quarter. OSM cycleways add 0.05 (shared
  with bikes).
- **Distance from the street**: segments within 20 m of a street centerline get full street and crash
  risk, fading to none at 50 m: crashes happen on the road, not on a path 60 m into a park.
- **Score**: v = 1 − (½ crash risk + ½ street risk). Segments outside Cambridge (the city's sidewalk
  layer runs a little into Somerville and Belmont) get no score, as the crash data stops at the line.
- `extra`: `crash` and `street` (the two risks), `n25` (crash records within 25 m), `severe25`,
  `cross` ("signal" / "no signal"), `cls` (street class, or "off-street"), `s85` (mph), `sep_bike`,
  `bikes` (OSM cycleway), `unsure`.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Years | 2018–2025 | Recent enough to reflect today's streets (many redesigns since 2016), long enough that one crash doesn't dominate |
| Which crashes | Pedestrian and bicycle involved | Car-only crashes say little about walking; bike crashes mark the same conflict points and double the sample |
| Kernel | 1 − (d/100 m)², normalised by length + 133 m | Smooths the exact spot (geocoding is approximate) and gives a per-km rate |
| Serious crash weight | ×3 | Severity matters, but only 86 serious crashes in eight years: more weight would make single events decide |
| Cyclist-only crash weight | ×0.5 in the risk | Shows a dangerous street, less directly a danger to walkers |
| Crash cap | 12 weighted crashes per km per year | About the 99th percentile |
| Class risk | 1.0 / 0.7 / 0.45 / 0.15 | Speed and volume grow with class; parkways are the fastest roads in the city |
| Crossing | +0.1 unsignalised, ×0.55 signalised | Most pedestrians are hit while crossing; signals separate the movements, though turning cars remain |
| Signal reach | 30 m | A crosswalk at a signalised intersection lies within about 30 m of a signal head |
| Speed nudge | 0.015 per mph above 30, −0.06 to +0.12 | The studies are old (median 2004), from before the 25 and 20 mph limits: a small nudge only |
| Separated bike lane | Street risk ×0.75 | Puts a lane and often a curb or posts between walker and traffic |
| Distance from street | Full to 20 m, none beyond 50 m | 95% of city sidewalk lines lie within 16 m of a centerline; park paths further out are away from traffic |
| Equal halves | ½ crash + ½ street | Crashes are sparse and follow exposure; street type is complete but generic. Each corrects the other |

## Checks so far

- The ordering is as expected: local streets 0.89 on average, minor arterials 0.71, crossings with
  a signal 0.72, major roads and parkways 0.53, unsignalised crossings of major roads and parkways
  0.47, paths more than 50 m from a street 1.0.
- Mass Ave is the city's crash corridor: 81 of the segments at the crash cap are on it. Central
  Square (0.34), Porter Square (0.45) and Hampshire St (0.58) come out lowest among the examples;
  quiet residential streets (Hurley, Berkshire, Fayerweather) score 0.91–0.93.
- **Crash counts follow exposure.** Central Square has more crashes than a side street partly
  because thousands more people walk there. A high count is not a per-walker risk; there are no
  pedestrian counts to divide by. The street half of the score keeps quiet but fast roads from
  reading safe just because few people walk there.
- **Parkways have almost no pedestrian crashes in the data** (median 0 per km per year on Memorial
  Dr, Alewife Brook and Fresh Pond Parkways). Few people walk along them, and crashes on these
  state roads may be reported by the State Police instead of the Cambridge Police. Their score
  (about 0.55–0.7) comes almost entirely from the street half.
- Geocoding could not be checked against known locations: only 17 records have both coordinates and
  a cross street. Intersection placement is usually right to within a block; "near street" records
  (121) are placed at the intersection, which may be up to a block off.
- 357 crosswalk lines don't touch a street centerline (driveways, ends of streets); they are treated
  as crossings of the nearest street.

{{stats}}

## Known gaps

- No pedestrian counts, so no true risk per walker (see above).
- Traffic volume is only implied by street class; the noise score's traffic model is not reused.
- Speed studies are old (2000–2014) and cover about a fifth of the segments; limits were lowered in
  2016 (25 mph) and on many streets since 2020 (20 mph).
- Crashes outside Cambridge and on state roads reported by other agencies are missing.
- Not modelled: crossing distance (number of lanes), turning traffic at signals, leading pedestrian
  intervals, raised crosswalks and other traffic calming, driveways and curb cuts, on-street parking
  as a buffer, sight lines.
- Severity uses only the first two people in a record; an injured pedestrian listed third is missed.
- Near-miss data (311 reports, Vision Zero requests) is not used.

## On the map

{{images}}

## Changelog

- **0.1 (4 Dec 2026)**: first version. Pedestrian and bicycle crashes 2018–2025 placed by
  coordinates or intersection, kernel-smoothed; street class, crossings, signals, speed studies and
  separated bike lanes.
