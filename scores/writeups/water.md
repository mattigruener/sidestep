---
id: water
summary: How close each segment is to water (the Charles, Fresh Pond, Alewife Brook, the Little River, ponds) and whether you can see it. Distance to the water's edge, with sight lines blocked by buildings; small ponds and marshes count less.
---

## What it measures

How much the walk is "by the water": **1 = within 10 m of the river or a large pond, in clear
view** (the riverside path, the Fresh Pond loop, a bridge), falling off with distance to **0 at
200 m or more**. Water hidden behind a building counts about a third as much as water in view,
and small ponds and marshes count less than the river. The riverside path scores higher than the
far sidewalk of Memorial Drive: it is closer, with nothing in the way.

It serves the outcomes about nature and restoration (blue space in the review). The agent will
use it to compare a detour with the direct route: same trip, how many more minutes by the water.
Traffic is not part of it: the Memorial Drive sidewalk is by the water and loud, and the noise
score says the second part.

## How the datasets were used

{{datasets}}

- **Water Bodies**: 74 polygons. Open water: the Charles River (one polygon, which also covers
  the Broad Canal and the Lechmere Canal), the ponds (`POND`: Fresh Pond, Little Fresh Pond,
  Black's Nook, Jerry's Pit, Blair Pond, ...), the Little River and Alewife Brook (`WATER`) and
  streams. Retention basins (`RETENT`, 15 of them, 0.2 ha in all) are left out: they are
  stormwater basins, often dry. Wet areas (`WETAREA`, `FWETAREA`) count as marsh at half weight.
  The file in `data/raw/vector_extra/HYDRO_WaterBodies.geojson` is the same layer, polygon for
  polygon, so it adds nothing.
- **Wetlands**: 31 polygons. Open-water and river wetlands (`Unconsolidated Bottom`, `Riverine`:
  Jerry's Pond, Yates Pond, Halcyon Pond, the Millers River, Wellington Brook) are open water;
  emergent and forested wetlands are marsh at half weight; upland and the fenced W.R. Grace ponds
  are left out. Its location names (`NAMELOCATI`) also name water bodies the other layer leaves
  unnamed.
- **Buildings**: footprints block sight lines.
- **Docks**: 34 docks and landings, where you can reach the water's edge. The distance to the
  nearest one is a detail in `extra`, not part of the score: a dock is about getting to the
  water, which the agent can mention, not about how watery the walk feels.
- Not used: **Waterplay** (34 spray features in playgrounds). They are seasonal sprinklers, not
  open water, and a detour "by the water" shouldn't lead to a splash pad.
- **Sidewalk centerlines** and OpenStreetMap paths give the segments themselves (see the format
  notes in `scores/README.md`).

## The method

- **Water bodies.** Open-water pieces less than 2 m apart are merged into one body (26 in all,
  3.24 km²); marsh pieces the same (22, 17.6 ha), minus anywhere that is already open water.
- **Size weight** of a body: 0 at 100 m², 1 at 2 ha, log-linear in between (1,000 m² → 0.43,
  5,000 m² → 0.74). Marsh × 0.5. The Charles, Fresh Pond, the Little River and Jerry's Pond
  weigh 1.
- **Edge points**: every 5 m along each body's edge (12,574 points).
- **Viewpoints**: both ends and the middle of each segment.
- For every viewpoint and every edge point within 200 m: closeness
  p(d) = (1 − (d − 10) ÷ 190)^1.5, so 1 within 10 m, 0.74 at 45 m, 0.38 at 100 m, 0 at 200 m.
- **View**: the straight line from the viewpoint to the edge point (shortened by 1 m at the
  water end, so a boathouse or canal-side building doesn't block its own edge) is blocked if it
  crosses a building footprint. Blocked water counts × 0.35.
- **v** = the best of weight × p(d) × (1 or 0.35) over all those pairs. A viewpoint standing on
  water (a bridge) gets the body's weight.
- **raw** = distance in metres from the segment to the nearest water of any size.

`extra` per segment: `name` of the water body that gives the score (the nearest named feature
to the best edge point, so Alewife Brook keeps its name where it meets the Little River),
`blocked` = 1 when the nearest good water is hidden behind a building, `dock_m` = distance to
the nearest dock (when 500 m or less).

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Reach | 0 from 200 m | Beyond a block or two you no longer feel near the water |
| Full score | Within 10 m of the edge | The riverside path, the pond loop, a bridge |
| Shape | (1 − x)^1.5 | Falls faster than linear: across a four-lane parkway (45 m) is 0.74, a block away (100 m) 0.38 |
| Hidden water | × 0.35 | You may glimpse it or know it's there, but you don't walk beside it |
| What blocks a view | Building footprints only | The only obstacle mapped citywide |
| Size weight | 0 at 100 m², 1 at 2 ha, log-linear | A fountain-sized pond is not a waterside walk; a 2 ha pond already is |
| Marsh | Half weight | Reeds and wet meadow more than open water |
| Retention basins | Left out | Stormwater basins, often dry or fenced |
| Docks | Detail only | Access to the edge, not how watery the walk feels |
| Spray features | Not used | Seasonal playground sprinklers |

## Checks so far

- Memorial Drive: the paths and sidewalks between the drive and the river (median 6 m from the
  water) score 1.0; the sidewalks 25–60 m away, along the drive, 0.74; those further away,
  across the drive and the buildings' side, 0.47, with a quarter of them blocked. So the
  riverside path beats the far sidewalk, as it should.
- 25% of segments (5,186) have some water within 200 m; 5.1% score 0.9 or more. Harvard Square,
  Central Square and Mid-Cambridge are all 0.
- Places: Kendall / Broad Canal median 0.67, Fresh Pond Reservation 0.54 (the 550 m circle
  also takes in paths away from the shore and the parkway), Alewife and the Little River 0.50, Lechmere Canal 0.47 with 40% of
  segments looking at it past buildings.
- Example streets: Memorial Dr median 0.84, Alewife Brook Pkwy 0.81, Land Blvd 0.61, Fresh Pond
  Pkwy 0.43 (the pond is behind the reservation's trees and fence, which the model doesn't see),
  Concord Ave 0.13 (only its western end reaches Fresh Pond), Mass Ave at the Harvard Bridge end
  0 for the median (most of it is more than 200 m from the river) and 0.63 for the 90th percentile.
- Bridges: 188 segments have a point standing on water (the river bridges, plus paths that cross
  the water's mapped edge) and score the body's full weight.
- Oddity: the Danehy Park wetland (a 1 ha wet meadow, half weight) scores 178 segments in the
  park at up to 0.21; it reads as "a little water", which is about right.
- Oddity: a tiny unnamed marsh piece (0.05 ha) is the best water for 120 segments, all at 0.14 or
  less.

{{stats}}

## Known gaps

- Only buildings block views. Trees, embankments, walls, fences and the parkway's traffic are not
  modelled: from Fresh Pond Pkwy you mostly see the reservation's trees and fence, not the pond.
- Water outside the city layers is missing: the Mystic, Spy Pond and the Boston bank's lagoons.
  The Charles is complete because the city's polygon spans the river.
- Buildings outside Cambridge (Boston, Somerville) are missing, so views from border segments are
  never blocked by them.
- Fountains and small water features in plazas are not in any layer; the size weight would make
  them count little anyway.
- Distance is straight-line: a riverbank behind a fence or a steep wall counts as reachable. Docks
  in `extra` say where you can actually reach the edge.

## On the map

{{images}}

## Changelog

- **0.1 (4 Dec 2026)**: first version. Water bodies and wetlands (open water full weight, marsh
  half, retention basins out), size weight 100 m² → 0, 2 ha → 1, closeness from 10 m to 200 m,
  building-blocked sight lines × 0.35, dock distance and water-body name as details.
