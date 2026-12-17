---
id: air
summary: Estimated traffic fumes (NO2, soot and ultrafine particles from nearby traffic and diesel trains) beside every segment, for six times of day on a weekday. A near-road model built on the noise score's traffic, not a measurement.
---

## What it measures

How much exhaust from nearby traffic is in the air where you walk: the extra NO2, in micrograms
per cubic metre (µg/m³), that roads, buses and diesel trains within 300 m add at the middle of each
segment, averaged over each of six periods of a weekday. NO2 is the unit, but it stands in for
traffic fumes as a whole: soot (black carbon) and ultrafine particles come from the same tailpipes
and fall off with distance from the road in much the same way.

The score turns that into 0–1 on a fixed log scale: **1 = 0.2 µg/m³ or less** (deep inside a
large park or on a quiet back street far from main roads), **0 = 5 µg/m³ or more** (the sidewalk of
Memorial Drive at the morning peak). Each step of 0.25 is roughly a doubling. The scale is the same
in every period, so the morning peak and night can be compared directly.

The city-wide background (roughly 25–30 µg/m³ of NO2 in Cambridge, from the whole region's traffic,
heating and power) is the same on every street, so it is left out: the score is about the part a
walker can avoid by choosing a different street. It serves the outcomes about cleaner air and
avoiding traffic: the agent can compare a detour with the direct route by how many minutes of
the walk are spent beside heavy traffic fumes.

## How the datasets were used

{{datasets}}

- **Street centerlines, Average daily traffic, Miovision hourly volumes**: the same street network,
  daily traffic and hourly pattern as the noise score (the build imports its functions). Every
  street piece gets its counted daily traffic (latest year at 309 count points, spread along the
  same street within 800 m) or its class default (parkway 37k, major 17k, minor arterial 9k,
  local 1k vehicles a day). The Miovision sensors give the share of the day's traffic in each hour
  and the share of trucks; their own bus counts are left out because buses come from the timetable.
- **Traffic signals**: road and bus pieces within 50 m of a signal emit 30% more (queues,
  idling and pulling away).
- **MBTA GTFS** (Wednesday 4 Nov 2026): every bus and commuter-rail trip whose route passes within
  300 m of a segment, by route shape and by the hour the trip is at its stop closest to Cambridge.
  That is 40 bus routes (4,019 trips) and 242 diesel trains on five lines: the Fitchburg line
  through Porter and North Cambridge, and the Lowell, Haverhill, Newburyport and Worcester lines
  that pass North Point and the BU Bridge. Subway and Green Line trains are electric and not counted.
- **OpenStreetMap** (Geofabrik extract, Nov 2026): the big roads just outside the city that the
  city's layer stops short of (Storrow Drive, Soldiers Field Road, the Mass Pike, McGrath Highway,
  I-93 ramps), with a default daily traffic per road type, and the Grand Junction freight track.
- **Buildings**: footprints with heights, for shielding and street canyons (below).
- **CACES air pollution** (Wang et al. 2020 block-group decomposition of the CACES NO2 and PM2.5
  models, 2015): used only as a check. See "Checks so far".

## The method

1. **Sources.** Every road, bus route and track is cut into 10 m pieces. Each piece emits, per
   hour, a number of "car equivalents": cars count 1, **trucks 15**, **buses 10**, a **diesel train
   600** per pass. These ratios are much larger than for noise (a truck is 8 cars there), because
   diesel engines put out far more NOx, soot and ultrafine particles per km than petrol cars:
   roughly 2–5 g of NOx per km for a truck, 1–2 for a hybrid diesel bus with exhaust cleaning,
   about 0.15 for the average car. A commuter-rail locomotive working at 1,500 kW past Cambridge
   emits on the order of 100–200 g of NOx per km of track, plus its generator for the coaches.
2. **Spread.** A piece of source at distance r adds exp(−r / 100 m) / (r + 10 m). Summed along a
   long road, the fumes at the sidewalk fall to about half by 50 m, a fifth by 100 m, a tenth by
   150 m and nearly nothing by 300 m. That is the shape of the near-road gradients in the
   literature (Karner et al. 2010: most traffic pollutants are back to background between about
   100 and 500 m; ultrafine particles and soot drop fastest, NO2 a little slower).
3. **Buildings.** Unlike noise, a building is a poor barrier for air: fumes go round and over it.
   A building on the line between the sidewalk and a source less than 100 m away takes off 30%;
   further away the fumes have mixed above the roofs and buildings are ignored. In a **street
   canyon**, buildings on both sides of the street trap the street's own fumes. Rays 40 m long are
   cast both ways from the middle of each segment; if both hit a building, the height-to-width
   ratio H/W of the street is (mean height of the two) / (distance between them), and sources
   within 40 m count 1 + 0.5 × H/W times, at most twice.
4. **Weather by hour.** The same traffic gives higher concentrations when the air is still and
   the mixed layer near the ground is shallow, at night and around dawn. A fixed multiplier:
   1.0 from 10 am to 4 pm, rising to 1.6 from 10 pm to 5 am (1.5 at 6 am, 1.35 at 7, 1.2 at 8,
   and from 1.05 at 4 pm back up to 1.5 at 9 pm). This is why the evening is not as clean as its
   traffic alone would say.
5. **Units.** The sum is scaled to µg/m³ of NO2 with a textbook line-source estimate: a long road
   carrying 1,000 cars an hour adds **0.83 µg/m³ at 10 m** at midday (car NOx 0.15 g/km, wind
   2 m/s, the sidewalk downwind half the time, 3 m of vertical mixing at 10 m, 30% of NOx as NO2).
   Hourly values are averaged within each period; v = log(5 / raw) / log(5 / 0.2), clipped to 0–1.
6. **extra**: `main` = the biggest source at midday (street, outside road, bus or rail, or "none
   nearby" under 0.05 µg/m³), and `canyon` = the street's H/W where the segment is in a canyon.

The build takes about 35 seconds (77,715 point sources, 16.7 million segment-source pairs).

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Truck, bus, train weight | 15, 10, 600 cars | NOx and soot per km of diesel trucks, hybrid buses with exhaust cleaning, and a commuter locomotive, vs an average car |
| Spread | exp(−r/100 m)/(r + 10 m), 300 m cut-off | Matches published near-road gradients: half by ~50 m, near background by 200–300 m |
| Signals | +30% within 50 m | Queuing and acceleration; modest because cars in Cambridge stop and start everywhere |
| Building shielding | −30%, only for sources within 100 m | Buildings slow and divert fumes but don't block them like sound |
| Street canyon | 1 + 0.5 × H/W on the street's own traffic, max 2× | Canyon studies find 1.5–2× in deep canyons; kept simple, no wind direction or leeward side |
| Weather | ×1.0 midday to ×1.6 at night | Shallow, still night air; a modest, fixed multiplier, not a weather model |
| Calibration | 1,000 cars/h → 0.83 µg/m³ NO2 at 10 m | Gaussian line source with rounded textbook values; puts big US highways at the 5–15 µg/m³ increments near-road monitors record |
| Daily traffic and hours | As for noise | Same counts, class defaults and Miovision pattern (UTC shifted −4 h) |
| Roads outside Cambridge | Motorway 150k, trunk 50k, primary 20k, secondary 10k a day (halved per one-way carriageway) | No counts in the city's data; OSM road type only |
| Grand Junction | 0.5 moves an hour, 6 am–10 pm | Not in the timetable; same as noise |
| Background | Not included | Same everywhere in the city; the score is about the avoidable part |
| Scale ends | 0.2 µg/m³ → 1, 5 µg/m³ → 0, log between | A quiet back street vs the busiest parkway sidewalks at the morning peak |

## Checks so far

- **The ranking is what you'd expect.** At the morning peak, the sidewalks of Memorial Drive
  (median 5.4 µg/m³, score 0), Alewife Brook and Fresh Pond Parkways (about 4, score 0.05) are the
  worst, then Mass Ave (2.6, score 0.2), Cambridge St and Hampshire St (1.9, 0.3), Broadway (1.7).
  Residential back streets such as Hurley St and Berkshire St come out at about 0.6 (score
  0.66–0.68). Danehy Park's paths (0.16, score 1.0) and the Alewife Brook Reservation (0.27, 0.91)
  are the cleanest places; Fresh Pond Reservation (0.48, 0.73) is cleaner than any street but
  has parkways and Route 2 along its edges.
- **The riverside paths are not clean.** The Charles River paths sit between Memorial Drive and,
  across the water, Storrow Drive and Soldiers Field Road: 3.0 µg/m³ at the morning peak, score
  0.16. That's the model working as intended (they are right beside a parkway), and it is the
  biggest disagreement with the green and water scores.
- **Hot spots** are the Alewife / Route 2 rotary and the BU Bridge, where Memorial Drive, Storrow
  Drive, Soldiers Field Road and the Mass Pike ramps meet (15–30 µg/m³ at the morning peak), and
  North Point Park, beside the commuter-rail approach into North Station (about 10 µg/m³).
- **Time of day.** The morning peak is the worst period on almost every segment (99.6%): the most
  traffic and the most trucks meet still morning air. Midday and the evening peak are close.
  Night is the cleanest (median 0.24 µg/m³; 42% of segments score 1), despite the still air,
  because traffic falls to a few percent of the day's.
- **Prospect St** comes out worse than Mass Ave (3.1 vs 2.6 at the morning peak), as in the noise
  score, because its counts are higher. Worth a look.
- **CACES does not confirm or contradict it.** The free block-group download linked from the CACES
  page is a spatial decomposition of the CACES NO2 and PM2.5 models into long-range, mid-range,
  neighbourhood and near-source parts. Its near-source NO2 per block group correlates only weakly
  with this model's block-group mean (rank correlation 0.16; top quarter of this model 0.43 ppb vs
  bottom quarter 0.30), and PM2.5 not at all (−0.36). It is a weak test: the near-source part is
  zero in a third of Cambridge's block groups (including East Cambridge beside the O'Brien
  Highway), and the NO2 parts add up to only 3–4 ppb in Cambridge (2.5 in central Los Angeles),
  far below measured totals, so they are smoothed shares rather than street-level concentrations.
  The CACES totals themselves come by email after a form with a reCAPTCHA, so they were not used.
- **Not checked against measurements.** No street-level NO2 or black carbon measurements for
  Cambridge were available here. A mobile monitoring campaign or low-cost sensors (PurpleAir
  for PM2.5) would be the real test.

{{stats}}

## Known gaps

- **No wind direction.** Every source spreads the same way in all directions, so the downwind
  side of a parkway reads the same as the upwind side; in Boston the prevailing west and
  south-west winds would push the parkways' fumes east and north.
- **Traffic is old and coarse**, as for noise: counts from 1998–2017 on 1,170 of 2,644 street
  pieces, every uncounted local street at 1,000 vehicles a day, one citywide hourly pattern and
  truck share, no weekends. Cut-through streets read too clean.
- **No idling hot spots**: bus layovers (Harvard, Central, Alewife busways), the Boston Engine
  Terminal next to North Point where locomotives idle, delivery trucks, construction equipment,
  and the private shuttles (EZRide, university shuttles) in the sensors' bus counts.
- **Roads outside Cambridge** have type defaults only, not counts.
- **Fleet changes**: emission factors are rounded 2010s–2020s values; older trucks and buses emit
  more, and every bus is treated as a diesel hybrid (battery-electric buses emit nothing at the
  tailpipe).
- **One height above ground and the segment's middle**: the sidewalk side, the exact distance
  from the kerb and the height of the walker's nose are not modelled; elevated roads and bridges
  are treated as if at ground level.
- **The background is not modelled.** Regional pollution, wood smoke and summer ozone change
  from day to day and are not in the score; a forecast or a sensor network would be the input.

## On the map

{{images}}

## Changelog

- **0.1 (4 Dec 2026)**: first version. Noise's road network and hourly traffic with diesel-heavy
  weights (truck 15, bus 10, train 600 cars), MBTA buses and five commuter-rail lines from GTFS,
  big roads outside Cambridge and the Grand Junction track from OpenStreetMap, +30% near signals,
  near-road decay exp(−r/100)/(r + 10), building shielding −30% within 100 m, street canyons up to
  2×, night mixing up to 1.6×. Scaled to µg/m³ of NO2; log scale 0.2 → 5 µg/m³. Ramp charcoal
  (fumes) to mint (clean). Checked against the CACES block-group decomposition (weak).
