---
id: green
summary: How green it feels to walk each segment, being in green rather than next to it. Green land around you (parks, cemeteries, woods, wetlands, weighted by their size) combined with the trees on the street from the canopy score.
---

## What it measures

The general "how green does it feel here" score. It is high when you walk **in** green: a path
through Fresh Pond Reservation, Danehy Park or the Cambridge Common scores about 1. A sidewalk
along the edge of a park, with a road on the other side, scores at most about half from the park,
and a busy road past a pocket park barely moves at all. Trees on the street count too: a quiet
residential street under full canopy with a row of big street trees, but no park, reaches about
0.7; a bare commercial street scores near 0.

It serves the outcomes about nature and restoration (green space, parks and trees in the
review). The agent will use it to compare a detour with the direct route: same trip, how many
more minutes in green.

**Green or tree canopy, not both.** Green already contains the tree canopy (through the tree
part below). Tree canopy stays its own score for tree-specific questions: shade on a hot day,
flowering trees in spring. For a "green" goal the agent should use one or the other; adding both
would count the trees twice. Traffic is not part of green either: a park path beside a parkway is
still green, and the noise score says it is loud.

## How the datasets were used

{{datasets}}

- **Open Space**: 276 polygons; 169 count as green land. The type field (`FCODE`) decides:
  city parks and playgrounds (1), cemeteries (5), historic grounds (8, Longfellow House), the
  golf course (11), community gardens (13), DCR parkland (21, 22, 24, 27: the Charles River
  Basin, Magazine Beach, Alewife Brook Reservation and the strips along the parkways), private
  open space (41) and playing fields (49). Plazas, squares, medians, school yards, pools, the
  rink, walkways, rooftop gardens and the surface water are not green; within the kept types,
  names with Plaza, Square, Basketball, Court, Underpass, Skatepark, Pool, Rink, Walkway,
  Landing, Astroturf, Stadium, Dog Run or Path are dropped too.
- **Cemeteries**: all 5 (Mount Auburn, Cambridge Cemetery, the Catholic and Belmont cemeteries,
  the Old Burying Ground).
- **Vegetation**: the basemap's 96 vegetated areas (mostly the woods and meadows around Fresh
  Pond and Alewife), all green.
- **Wetlands** and the wet areas (`WETAREA`, `FWETAREA`) of **Water Bodies**: vegetated wetlands
  (emergent, forested, upland, intermittent streambed) are green. Open water (ponds, the river,
  `Unconsolidated Bottom` and riverine wetlands) is **neither green nor not green**: it is taken
  out of the band's area, so a path along Fresh Pond's shore is judged by the land beside it.
  Water has its own score.
- **Buildings**: footprints are cut out of green land (field houses, the water treatment plant).
- **Street centerlines**: each street, widened to a roadway (9 m from the centre line for
  parkways, 8 m for major roads, 6.5 m for minor arterials, 4.5 m for local streets), is cut
  out of green land. This matters: the DCR parkland polygons include Memorial Drive and the
  other parkways themselves.
- **Tree canopy 2024** and **Street trees**: not read directly. The tree part uses the canopy
  score's output (`canopy.json`: % of a 20 m band under canopy, living street trees within
  15 m, big trees with a trunk of 24 in or more).
- **City boundary**: the open-space layers stop at the city line (see below).
- **Sidewalk centerlines** and OpenStreetMap paths give the segments themselves (see the format
  notes in `scores/README.md`).

## The method

**1. Green surroundings (gs).** Draw a band 30 m to each side of the segment, with flat ends
(round ends under 10 m). Within it, over the land inside Cambridge (water left out):

- Green land is merged into green areas: pieces less than 6 m apart belong to one area (so a
  park cut by a footpath stays one park; a street between two parks keeps them apart).
- Each green area gets a **size weight**: 0 at 500 m², 1 at 2 ha, log-linear in between. A
  1,000 m² pocket park weighs 0.19, a 5,000 m² neighbourhood park 0.62, Cambridge Common (3.3 ha) 1.
- `raw` = size-weighted green area ÷ land area, in %.
- **Inside green**: the segment counts as inside green land when the 30 m band on *each* side
  on its own has a weighted green share of at least 35% (a side that is mostly water, like a
  riverbank, passes). A sidewalk with a park on one side and the road on the other fails.
- gs = `raw` ÷ 80%, capped at 1; **capped at 0.5 for segments that are not inside green**.
  So the edge of a park can never look like being in it.

**2. Trees on the street (T)**, from the canopy score:

- T = 0.7 × min(canopy % ÷ 50, 1) + 0.3 × min(street trees per 100 m ÷ 8, 1)
  + 0.05 per big street tree (up to 3), capped at 1. Segments shorter than 20 m are counted as
  20 m for the tree density.

**3. Combined:** v = 1 − (1 − gs) × (1 − 0.7 × T).

Either part can carry the score when the other is missing, and both together score highest:

| Example | gs | T | v |
| --- | --- | --- | --- |
| Path through a large park | 1 | any | 1 |
| Leafy residential street, big trees, no park | 0 | 1 | 0.70 |
| Same street along a large park | 0.5 | 1 | 0.85 |
| Busy road with a full row of street trees, little canopy | 0 | 0.5 | 0.35 |
| Busy road past a pocket park, few trees | 0.05 | 0.1 | 0.12 |
| Bare commercial street | 0 | 0 | 0 |

Segments whose band is less than half inside Cambridge (1,102 border pieces in Somerville,
Belmont, Watertown and on the Boston bank) get the median gs of measured segments within 150 m;
their `raw` is empty and `extra.outside = 1`. Their tree part comes from the canopy score, which
fills in the same way.

`extra` per segment: `gs` and `trees` (the two parts), `in_park` = 1 when inside green land,
`park_m2` and `park` = area and name of the largest green area touching the band (when 2,000 m²
or more), `outside` = 1 when filled in.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Band width | 30 m each side | Roughly what you take in while walking; wide enough that a path through a park sees mostly park, narrow enough that a park across a block doesn't count |
| What is green | Parks, cemeteries, golf course, gardens, DCR parkland, playing fields, woods, vegetated wetlands | Types that are mostly grass or trees; plazas, courts and school yards are mostly hard surface |
| Water | Left out of the area, neither green nor grey | A pond shore path should be judged by its land; water is its own score |
| Roadway | Street centre line ± 4.5–9 m by class, cut out of green | DCR parkland polygons include the parkways themselves |
| Size weight | 0 at 500 m², 1 at 2 ha, log-linear | A pocket park doesn't make a street feel green; a 2 ha park already feels like a park |
| Green areas | Pieces less than 6 m apart merged | Paths and fences inside a park shouldn't split it into small parks |
| Full green surroundings | 80% weighted share | Even a path in a park has some path, building or hard court around it |
| Inside green | Each side ≥ 35% weighted green, or mostly water | Being in green means green on both sides |
| Edge cap | gs ≤ 0.5 when not inside | The user's rule: the edge of a park must never look like being in it |
| Tree part | 0.7 canopy (full at 50%), 0.3 street-tree row (full at 8 per 100 m), +0.05 per big tree | Canopy is what you see; a row of street trees and big old trees add to the feeling even where the canopy is young or thin |
| Trees alone | Up to 0.7 | A leafy street is green, but not as green as a park |
| Combination | 1 − (1 − gs)(1 − 0.7 T) | Each part can make up for the other; both together highest; never above 1 |
| Season | Leaf-on (canopy from summer imagery) | The evaluation day is in May |

## Checks so far

- Park paths: segments inside green land at Fresh Pond Reservation, Danehy Park, the Cambridge
  Common, Magazine Beach and Mount Auburn Cemetery all score a median of 1.0. 6.5% of segments
  (1,356) count as inside green land; 93% of the segments scoring 0.9 or more are inside.
- Park edges: sidewalks along parks (at least 15% green, not inside) score gs 0.07 beside a park
  under 0.2 ha, 0.20 for 0.2–0.5 ha, 0.34 for 0.5–2 ha and 0.41 for larger parks. With few trees
  (T < 0.3) their v is 0.12, 0.26, 0.34 and 0.40: the "busy road past a small park" stays low.
- Streets without a park: sidewalks with less than 5% green land around score 0.05 (T under 0.2,
  4% canopy) up to 0.65 (T 0.8–1, 54% canopy). Brattle St median 0.46 (90th percentile 0.70),
  Garden St 0.60, Hubbard Park Rd 0.49 (52% canopy but few listed street trees: the trees are in
  yards), Mass Ave in Central Square 0.21, Main St in Kendall 0.22.
- Binney St, a busy road with a full row of young street trees (9 per 100 m) but 11% canopy,
  scores 0.26 (90th percentile 0.58): the row counts, but young trees don't yet make it leafy.
- Parkways: Fresh Pond Pkwy 0.70 (reservation on one side, big trees), Memorial Dr 0.54 (the
  river side is parkland, the city side is houses and MIT), Alewife Brook Pkwy 0.42.
- By the river at JFK Park: the paths inside the park score 0.9–1, the sidewalks around its edge
  (Memorial Drive, JFK St, University Rd) 0.65–0.8 thanks to their big trees, a bare edge
  sidewalk 0.35, and the streets of Harvard Square behind it mostly under 0.3.
- Oddity: Linear Park (the path on the old rail line in North Cambridge) is narrow, with houses
  close on both sides, so it doesn't count as "inside" and its gs stays under 0.5. Its tree part
  is high, so it still scores about 0.8.
- Oddity: the city's sidewalk layer includes many paths inside parks (JFK Park, the Common), so
  "inside green" is not only OpenStreetMap paths: 1,136 of the 1,356 inside segments are city
  sidewalk segments.

{{stats}}

## Known gaps

- Only the city's open-space and basemap layers count as green land. Harvard Yard, the MIT lawns,
  church yards and large private gardens are not in them; they count only through their tree
  canopy. OpenStreetMap `leisure=park` and `landuse=grass` would fill this.
- Lawns and hedges outside parks count as nothing; only tree canopy does.
- Street widths are estimated from the road class, not measured. A wide boulevard with a
  grassy median reads as road.
- The type field is coarse: a playground with mostly rubber surface counts as green, a grassy
  plaza does not. Artificial-turf fields are dropped only where the name says so.
- The 1,102 border segments outside Cambridge are filled in from neighbours, not measured.
- Leaf-on only; winter is much less green.

## On the map

{{images}}

## Changelog

- **0.1 (4 Dec 2026)**: first version. 30 m band, green land from open space (by type),
  cemeteries, vegetation and vegetated wetlands, size-weighted (500 m² → 0, 2 ha → 1), water left
  out, roadways cut out, edge cap 0.5 unless green on both sides; tree part from the canopy score;
  v = 1 − (1 − gs)(1 − 0.7 T).
