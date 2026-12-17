---
id: sun
summary: How much direct sunlight reaches each segment for six times of day, from the shadows of buildings and leaf-on trees on a clear weekday at the autumn equilux (12 h of daylight). A geometric model; neither end is better.
---

## What it measures

How much direct sunlight reaches a ~50 m segment: the % of full sun, averaged along its length,
on a clear **Wednesday 25 September 2030**, the autumn equilux, over the daylit part of each of the six periods. Open
ground gets 100%, building shadow 0%, and leaf-on tree shade 25% (crowns let some of the beam
through). **1 = the whole segment in full sun, 0 = all in building shade**; a segment entirely
under trees scores 0.25. Night is null (unknown, drawn grey), and so is any period with no sun.

Like every score, it is informational: neither end is better in itself. The review links early
outdoor light to sleep and mood, so a morning walk may want the sunny side; in summer heat the same
walker wants shade. The direction comes from the person's outcome and situation; `high_means` is
"more direct sun".

The date is one constant (`DATE` at the top of `scores/build_sun.py`). Setting it to a July day
gives the summer-heat version with no other change: the sun is a little higher and shadows a
little shorter, and the canopy is the same leaf-on layer.

## How the datasets were used

{{datasets}}

- **Buildings (footprints with heights)**: 18,235 footprints from the city (2021 imagery),
  lon/lat, reprojected to metres. Heights are in US feet above ground: `TOP_GL` is the highest
  point and `ELEV_GL` the roofline edge (the city's data dictionary; `TOP_SL` − `BASE_ELEV`
  equals `TOP_GL`, so the `_GL` fields are above ground). We use the height halfway between the
  two, which splits the difference on pitched roofs: median 9.1 m, tallest 92 m. The 246
  footprints with no height get the median of their type (building, outbuilding, ...).
- **Tree Canopy 2024**: 60,347 leaf-on crown polygons (MA State Plane, US feet, EPSG:2249) with a
  lidar height per crown (median 10.8 m). Ground under a crown counts as tree shade at every
  hour; the crown also casts a shadow (below).
- **Sidewalk centerlines** and the OSM paths give the segments themselves (see `scores/README.md`).

## The method

- **Sun position**: the NOAA solar-position formulas (declination, equation of time, hour angle)
  for 42.375 N, 71.11 W, Eastern daylight time. On the date: sunrise 5:27, solar noon 12:41 with
  the sun 65.8° up, sunset 19:56 (these match published tables for Boston). Azimuths are turned
  into map directions with the 0.26° grid convergence of the State Plane projection.
- **Times**: four per hour (:08, :23, :38, :53, the middle of each quarter hour). A time counts
  only if the sun is at least 3° up. Early morning gets 5 of its 8 times, Evening 2 of its 12
  (7:08 and 7:23 pm), Night none, so Evening really means "7 pm until sunset" and Night is null.
- **Building shadows**: each footprint is a flat-roofed block. Its shadow is the footprint plus
  every edge swept along the shadow vector (length = height / tan(elevation), pointing away from
  the sun): a set of parallelograms, exact for any footprint shape, concave or with courtyards.
- **Tree shadows**: a crown is a block from 1/3 of the tree's height to its top. Its shadow is
  the convex hull of the crown moved by the shadow vector of the crown's base and of its top; the
  ground right under the crown is tree shade too. The 1/3 base still matters with partly
  transparent crowns: it decides *where* the crown's shade falls (the trunk below lets the low sun
  through), while the transmittance decides *how much* sun gets through it.
- **Transmittance**: leaf-on crowns pass 25% of the direct beam (`CANOPY_TRANSMITTANCE`).
  Overlapping crowns count once (not multiplied), to keep it simple; buildings are opaque.
- **Segments**: points at most 5 m apart along each segment (134,067 points). Each point gets
  100% of direct sun in no shadow, 0% in a building's shadow, 25% in tree shade only. raw = the
  length-weighted mean, "% of direct sunlight reaching the segment", averaged over the period's
  daylit times; v = raw / 100.
- **extra**: `bldg` = % of the length in building shade and `tree` = % in tree shade only (not
  also under a building's shadow), both averaged over midday (10–16).

The build takes about 30 seconds: shadows are not unioned; the sample points are tested against
an STRtree of the shadow pieces at each time.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Date | Wed 25 Sep 2030 | The autumn equilux, when day and night are equal (12 h 1 min in Cambridge): the project's one evaluated weekday, the same as the profiles' date. Trees are taken as still in leaf |
| Sky | Clear all day | No cloud data; the score is "where the sun would fall" |
| Lowest sun that counts | 3° above the horizon | Lower sun is weak, mostly blocked by the horizon, and its shadows run far beyond our building data |
| Building height | Halfway between roofline edge and highest point | Flat roofs: the two are equal; pitched roofs: the ridge shadow is narrower than the block |
| Missing heights | Median of the building type | 246 of 18,235 footprints |
| Ground | Flat | Cambridge is nearly flat; `BASE_ELEV` spans about 28 m (−12 to 80 ft), mostly gentle slopes |
| Canopy transmittance | 25% of direct sun through leaf-on crowns; overlapping crowns count once | Leaf-on deciduous street-tree crowns let roughly 10–30% of the direct beam through; 25% sits towards the open end, since many street trees are young or thin |
| Tree crowns | From 1/3 of the height to the top | Street trees are pruned for clearance under the crown, so low sun gets in under it |
| Canopy overhead | Always tree shade | Slightly too much at very low sun, when light gets under the crown |
| Sample spacing | At most 5 m | The same as the lighting score |

## Checks so far

Numbers from version 0.2 (25 Sep 2030). Version 0.1 (12 May 2027) had a higher sun and a longer day:
noon sun 66° against 47°, so shorter building shadows and more sun on every street.

- Sun times and the noon elevation match published Boston tables for late September (sunrise
  about 6:36, sunset about 6:37 pm, noon sun about 47°).
- Over the whole day, the sun reaching all segment length peaks at about 41% around 12:50,
  falls to about a quarter at 9:00 am and 4:00 pm and to under 10% in the first and last half hour
  of sun, when a 10 m building throws a 100–130 m shadow.
- Medians per period (all segments): morning peak 15% (middle half 4–27%), midday 28% (19–49%),
  evening peak 8% (0–22%). Early morning, evening and night are null: the sun is not 3° up in
  any of their sample times on this date.
- **Trees make most of the shade, but buildings matter more than in May.** At midday the typical
  sidewalk is 44% in tree shade only and 22% in building shade (May: 46% and 7%). Places now
  differ less at midday (Harvard Square 20%, Kendall 25%, Avon Hill / Brattle St 26%, Magazine
  Beach 33%), and in the morning peak the commercial squares are darkest (Kendall 7%, Harvard
  Square 10%) against 14–18% in the residential areas.
- Broadway in Kendall (74% building shade at midday, 11% sun reaching) and Mass Ave in Harvard
  Square (17%) are the darkest example streets; Memorial Dr gets 39%.
- North–south residential streets get more building shade at midday (35% against 17% for
  east–west ones) but trees even this out (27% vs 28% sun reaching). In the morning and evening
  peaks east–west streets get about twice the sun (18% vs 7%, 8% vs 4%), the low sun running
  along them.
- Oddity: fully wooded paths sit at a floor of 25% whenever the sun is up (Fresh Pond and Danehy
  Park 25–26% in every daylit period), because transmittance does not depend on the sun's angle.
  Low sun really crosses more leaves, so wooded paths in the first and last hour read too bright.

{{stats}}

## Known gaps

- **One date and a clear sky.** The autumn equilux only; no clouds. A July run (one line, with the
  profiles' date) is the summer-heat case; winter would need a leaf-off canopy as well. Some
  trees are starting to turn by late September; the canopy is still taken as fully in leaf.
- **Buildings outside Cambridge are missing**: the footprints stop at the city line, so border
  streets (Somerville, Belmont, Watertown, the Boston side of the river at low sun) read too sunny.
- **Tree heights and shapes**: one lidar height per crown, crown base guessed at 1/3 of the
  height, shadows a convex hull, and one transmittance for every crown and every sun angle:
  young thin trees and dense old ones pass the same 25%, and overlapping crowns count once.
- **Not modelled**: awnings, arcades, bus shelters and scaffolding; reflections off glass towers
  (which can put light into a shadow); terrain; the exact side of the street (each segment is the
  sidewalk centerline).
- Sun is not heat. For heat, Landsat land surface temperature and the Wicked Hot Boston
  street-level heat survey would be the later inputs, combined with this shade.

## On the map

{{images}}

## Changelog

- **0.1 (4 Dec 2026)**: first version. Clear-sky shadows of opaque buildings and leaf-on canopy
  (25% transmittance) on Wed 12 May 2027, four sample times per hour, sun at least 3° up, night
  null. Ramp slate grey-blue (shade) to bright yellow-orange (sun).
- **0.2 (12 Dec 2026)**: date moved to Wed 25 Sep 2030, the autumn equilux, the same date as the
  profiles. Lower noon sun (47° against 66°) and a shorter day: early morning and evening are now
  null (no sample time with the sun 3° up), and every street gets less sun.
