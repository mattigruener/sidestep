---
id: birdsong
summary: How much songbird song a walker is likely to hear on each segment, for six times of day in May and June. Habitat within 75 m (canopy, parks, wetlands, big green areas), masked by the noise score's traffic levels, times a dawn-chorus activity curve; eBird checklists nudge it by at most 15%.
---

## What it measures

How much birdsong you are likely to hear walking a ~50 m segment on a spring or early-summer
weekday (May–June), in each of the six periods. **1 = a path in a large wooded or wet area, away
from traffic, during the dawn chorus**; 0 = no habitat, traffic loud enough to drown song, or
night. `raw` is the same number as an index from 0 to 100.

Three things decide it, multiplied together: **is there habitat for songbirds nearby** (trees,
parks, wetlands, and especially big connected green areas), **can you hear them over the traffic**
(from the noise score), and **are they singing at this hour** (a fixed curve: the dawn chorus is
loudest from 5 to 7, then song falls through the morning and stays low the rest of the day). A
fourth, small part comes from eBird: places where birders record more songbird species than the
habitat predicts are nudged up, poorer ones down, by at most 15%.

It serves the nature outcomes in the review (birdsong, restoration, "hearing nature"). The agent
can use it for a morning walk with birdsong: the early period ranks Fresh Pond, Danehy Park and
Alewife far above any street. Within one period the ranking is what matters; values are low at
midday everywhere because birds sing less then.

**Season:** May–June only. In winter there is far less song everywhere (residents only, no
breeding song) and the trees are bare; in July and August song fades too. The score is not
meant for those months.

**Night** is near 0 (at most 0.03) rather than null: we do know the answer, which is "almost no
birdsong anywhere" (a few mockingbirds and robins under street lights), so the agent should not
promise birdsong at night.

## How the datasets were used

{{datasets}}

- **Tree Canopy 2024**: 60,347 leaf-on crown polygons, rasterised at 2 m. Ground under a crown is
  full habitat (value 1). The layer stops at the city line.
- **Open Space**, **Cemeteries**, **Vegetation**, **Wetlands**, **Water Bodies**: green land picked
  exactly as the green score does (parks, cemeteries, golf course, gardens, DCR parkland, playing
  fields, woods; plazas, courts and similar dropped by name). Green land without canopy (lawns,
  fields, open cemetery ground) is worth 0.4; outside the city line, where we have no canopy, green
  land is worth 0.8 (it is mostly wooded: Mount Auburn and the Watertown edge, the Belmont and
  Somerville sides of Alewife). Vegetated wetlands (emergent, forested, wet areas) are worth 1:
  red-winged blackbirds, yellow warblers, song sparrows. Open water is worth 0.25 (swallows over it,
  shore birds at its edge). The green areas (pieces less than 6 m apart merged) also give the
  **patch size**.
- **Buildings** and **Street centerlines**: building footprints and roadways (centre line ± 4.5–9 m
  by class, as in the green score) are taken out of green land; a roadway is worth 0 unless a crown
  hangs over it.
- **Street trees**: through the canopy score's output (`canopy.json`, living street trees within
  15 m), as a small bonus.
- **City boundary**: where the canopy is known.
- **eBird via GBIF** (`gbif_ebird_occurrences`): 133,618 records of passerines (order
  Passeriformes, the songbirds) in the box 42.35–42.405 N, 71.165–71.06 W, May and June of 2022,
  2023 and 2024, fetched day by day from the GBIF search API (`scores/fetch_ebird.py`, no key; deep
  offsets are very slow, so a day per query). They form 9,493 checklists at 1,026 eBird locations.
  Used to check the habitat model and to nudge it, never as counts (below).
- **Noise** (the noise score's output, which uses **Average daily traffic** and the **Miovision**
  hourly counts): traffic and rail dB(A) per period, used for masking.

## The method

**1. Habitat H (0–1, the same for every period).**

- Habitat value per 2 m cell: canopy or vegetated wetland 1, green land outside the city 0.8,
  green land without canopy 0.4, open water 0.25, anything else (buildings, pavement, yards
  without trees) 0.
- `hab` = the mean value over a 75 m disk around points every 10 m along the segment, over the part
  of the disk whose land cover we know (inside Cambridge, or green land or water outside it).
  905 segments, mostly across the city line, have less than half their disk known and take the
  median `hab` of neighbours within 150 m (`extra.outside = 1`).
- Patch size P: the area of the largest green area within 75 m; 0 at 1 ha, 1 at 30 ha, log-linear.
  Fresh Pond Reservation (62 ha), Cambridge Cemetery (29 ha), Alewife Brook Reservation (25 ha) and
  Danehy Park (23 ha) are near or above full; Mount Auburn's Cambridge part (17 ha) 0.83.
- H = 0.65 × min(hab ÷ 0.6, 1) + 0.35 × P + 0.05 × min(street trees per 100 m ÷ 8, 1), capped at 1.
  So a leafy street with half its surroundings under canopy reaches about 0.55, and only a segment
  beside a large green area gets near 1.

**2. eBird evidence E (0.85–1.15).** Record counts mostly measure birders, not birds: Mount Auburn
Cemetery alone has 3,684 checklists, Fresh Pond 491, most streets none. So the score never uses
counts. Instead:

- For each eBird location, the **median number of passerine species per checklist**: an
  effort-normalised richness, so 3,000 checklists count no more than 30.
- Each location's H is taken at the best spot within 200 m (hotspot pins often sit in the middle
  of the pond or in a parking lot). Locations whose pin is outside our land cover (Mount Auburn's
  pin is in the Watertown part, the Boston Common and Public Garden, Somerville) are left out.
- On the 84 locations with at least 3 checklists: log(median species) = 0.52 + 2.06 × H (weighted
  by √checklists). The residual says whether a place is richer or poorer than its habitat predicts.
- Per segment: the residuals of locations within 400 m, weighted by checklists × a Gaussian of
  distance (σ 150 m), shrunk towards 0 with a prior of 30 checklists; E = exp(0.5 × residual),
  clipped to 0.85–1.15. Far from any checklist E = 1.

**3. Masking M (per period).** M = 1 ÷ (1 + exp((dB − 63) ÷ 4)), with dB the noise score's level
for that period: 96% of song audible at 50 dB, 88% at 55, 68% at 60, 38% at 65, 15% at 70, 5% at
75. `extra.aud` holds M in % for the six periods.

**4. Activity A (per period).**

| Period | A | Why |
| --- | --- | --- |
| Early morning 5–7 | 1.0 | The dawn chorus: in May–June sunrise is about 5:10, and song output peaks in the hour around it |
| Morning peak 7–10 | 0.6 | Song continues strongly through the early morning, then falls |
| Midday 10–16 | 0.3 | Low; some species (vireos, robins) keep singing |
| Evening peak 16–19 | 0.3 | Low, a small afternoon rise |
| Evening 19–22 | 0.3 | Dusk song (robins, thrushes, cardinals) in the hour around sunset (~8:15), then dark |
| Night 22–5 | 0.03 | Mockingbirds and a few robins under street lights |

These are fixed weights from the standard dawn-chorus pattern of temperate songbirds (song output
highest around sunrise, a minor evening peak, little at night), not from local recordings. eBird
gives a rough check (below).

**5. Combined:** v = H × E × M × A, capped at 1; raw = 100 × v.

`extra` per segment: `hab` (H), `ev` (E, when not 1), `aud` (% of song audible over traffic per
period), `patch` and `patch_ha` (name and size of the largest green area within 75 m, when 2 ha or
more), `outside` (habitat filled in from neighbours).

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Season | May–June, leaf-on | Breeding song; the evaluation day is in May. Winter is much quieter |
| Habitat radius | 75 m | Most songbird song carries 50–150 m in a city; what lives within 75 m dominates what you hear |
| Habitat values | Canopy / wetland 1, green land outside the city 0.8, lawn and fields 0.4, water 0.25, else 0 | Trees and wetland vegetation hold most songbirds; open grass holds robins and sparrows; water draws swallows and shore songbirds |
| Full habitat | Mean value 0.6 within 75 m | Even the best path has some path, water or field around it |
| Patch size | 1 ha → 0, 30 ha → 1, log-linear; 0.35 of H | Large connected habitat holds more species and more singing males than the same canopy spread in yards |
| Street trees | Up to +0.05 | Young trees without canopy still hold a robin or a house finch |
| eBird use | Effort-normalised richness, residual from habitat, ±15% at most | Birders crowd Mount Auburn and Fresh Pond; record counts would rank birders, not birds |
| Masking | 50% of song lost at 63 dB, mostly gone by 70 dB | Little loss below about 50 dB; song is mostly masked above 65–70 dB |
| Activity curve | 1 / 0.6 / 0.3 / 0.3 / 0.3 / 0.03 | Standard dawn-chorus pattern; matches the eBird detections by hour roughly |
| Night | Near 0, not null | We know the answer: almost no song |
| Weekday traffic | From the noise score | Weekend mornings are quieter, so more song is audible |

## Checks so far

- **Habitat predicts richness.** Across the 84 eBird locations with at least 3 checklists, H and
  the median passerine species per checklist have a Spearman correlation of 0.65. Locations with
  H 0.8 or more record a median of 11 species per checklist, those under 0.8 only 3–4.
- **Observer bias is visible and kept out.** Mount Auburn Cemetery (3,684 checklists, median 22
  species) and Fresh Pond (491, 19) dwarf everything else; a street location has a handful. With
  the effort-normalised residual, Fresh Pond comes out a little richer than its habitat predicts
  (E 1.13 nearby), Magazine Beach too (1.15, a migrant trap on the river), while the Alewife and
  Danehy locations sit on the fit (E 0.95–0.99). 56% of segments get E below 1, 12% above, and
  the middle half lies between 0.95 and 1.00: the evidence nudges, it does not drive.
- **Activity curve.** Passerine species per eBird checklist by start hour: 23.5 at 6:00, 19 at 7:00,
  15 at 8–9, 9–13 at midday, 7–11 in the afternoon, 5 at 19:00 and 3.6 at 20:00. Our curve
  (1 / 0.6 / 0.3) falls a little faster; eBird counts birds seen as well as heard, and keen birders
  go early, so it is a check, not a source.
- **Top segments, early morning:** the paths inside Fresh Pond Reservation (median v 0.79, up to
  0.99, 55 dB), Danehy Park (0.86, 45 dB), Alewife Brook Reservation (0.61). The best 15 segments of
  the city are all Fresh Pond paths at 42 dB.
- **Streets near zero:** Mass Ave in Central Square 0.05 early and 0.02 in the morning peak (64–68
  dB, only 23% of song audible), Main St in Kendall 0.08, Cambridge St 0.11, Memorial Dr sidewalks
  0.06, Alewife Brook Pkwy 0.07, Fresh Pond Pkwy sidewalks 0.12 (but 0.97 at the 90th percentile:
  some segments matched to the parkway are paths inside the reservation).
- **Leafy streets in between:** Hubbard Park Rd 0.53 early (54 dB), Brattle St 0.29, Garden St
  0.35, Concord Ave 0.33, Avon Hill 0.36, Mid-Cambridge 0.27. Sidewalks overall 0.26 early, 0.12
  in the morning peak.
- **The riverbank is not at the top, against our expectation.** Segments within 40 m of the
  Charles have good habitat (H 0.42, Magazine Beach 0.67) but the noise score puts them at 69 dB
  even from 5 to 7 (Memorial Drive), so their early median is about 0.1 (Magazine Beach 0.17).
  Version 0.1.1 tested whether this is an artefact of averaging the period: audibility is now
  worked out hour by hour, but the sensor counts say traffic at 5 am is only about half that at
  6 am (about 2 dB either side of the average), so the riverbank barely moves. It is what the noise
  model says; whether Memorial Drive is really that loud at 6 am needs a measurement. On summer
  Sundays, when Memorial Drive closes, the riverbank would be among the best.
- Mount Auburn Cemetery edge (Mt Auburn St, Coolidge Ave sidewalks): H 0.83 but 64 dB, 0.40 early.

{{stats}}

## Known gaps

- **Most of Mount Auburn Cemetery is outside our data**: the cemeteries layer holds only its
  17 ha Cambridge part, and its eBird pin (the region's busiest) lies in Watertown, so it is not
  in the fit. Segments next to it may be too low.
- **Period-average traffic.** The masking uses the noise score's period level; the dawn chorus
  peaks around 5–6 am when traffic is lightest, so streets and riverside paths along busy roads are
  probably undercounted in the early period. Weekends are quieter too.
- **Private yards and campuses** count only through tree canopy; shrubs, hedges and gardens
  (good for song sparrows, cardinals, catbirds) are invisible.
- **Species and song loudness** are not modelled: a robin and a warbler count the same, and loud
  city species (house sparrows, starlings) on bare commercial streets give a little song the
  habitat part does not see.
- **eBird** is checklists at points (often hotspot pins, not where the bird was), with no
  duration or distance in the GBIF copy: longer checklists at hotspots still inflate their
  richness a little. The nudge is capped at ±15% for that reason.
- **Activity** is one fixed curve for May–June, not by species, weather or date.
- Canopy outside Cambridge is unknown (905 border segments are filled in from neighbours).

## On the map

{{images}}

## Changelog

- **0.1.1 (4 Dec 2026)**: masking worked out hour by hour (each hour's traffic share) and averaged over
  the period, instead of from the period's average dB. Changes are at most 0.03; the riverbank stays low.
- **0.1 (4 Dec 2026)**: first version. Habitat within 75 m (canopy, green land, wetlands, water;
  patch size 1–30 ha; street trees), eBird May–June 2022–2024 passerine richness as a ±15% nudge,
  masking by the noise score's dB (50% at 63 dB), activity 1 / 0.6 / 0.3 / 0.3 / 0.3 / 0.03 for
  the six periods. Night near 0. Ramp pale grey through rose to wine.
