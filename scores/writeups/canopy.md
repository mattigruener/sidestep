---
id: canopy
summary: Share of the ground beside every sidewalk segment that is under tree canopy, from the city's 2024 canopy map. Measured from aerial imagery, private trees included; leaf-on.
---

## What it measures

How green and shaded the walk is overhead: the percentage of a 20 m wide band around each
~50 m sidewalk segment (10 m to each side of the sidewalk's centre line) that lies under a tree
crown in the city's 2024 canopy map. The band covers the sidewalk, the planting strip, most of
the street next to it and the front yards or building edge on the other side. The score turns
that into 0–1: **1 = 60% canopy or more** (a continuous green ceiling), **0 = no canopy**,
linear in between, so 30% canopy scores 0.5.

It serves the outcomes about nature, shade and restoration (trees, green streets and heat in the
review). The agent will use it to compare a detour with the direct route: same trip, how many
more minutes under trees. Street trees (count, big trees, flowering trees) ride along as details
the agent can mention, for example "a street of old oaks" or "cherries in bloom".

## How the datasets were used

{{datasets}}

- **Tree Canopy 2024**: 60,347 polygons, one per tree crown, traced by the city from leaf-on
  aerial imagery and lidar; they include private trees in yards, parks and campuses. Each has a
  height. The shapefile is in Massachusetts State Plane **US feet** (EPSG:2249) and is reprojected
  to metres (EPSG:26986). The crowns barely overlap, so the canopy inside a band is the sum of
  the crown pieces inside it (capped at 100%). Together they cover 4.96 km², about a quarter of
  the city, in line with the city's own canopy figures.
- **Street trees**: 43,527 records of city, DCR, Harvard and MIT trees and planting sites. Only
  living trees count: `SiteType` "Tree" and no removal or retire date (31,406). Each tree is
  assigned to its nearest segment within 15 m. Per segment, `extra` holds `trees` (count),
  `big` (trunk 24 in or more) and `flower` (spring-flowering genera: cherry and plum, pear,
  crabapple, lilac, serviceberry, dogwood, redbud, magnolia, horse chestnut, hawthorn,
  yellowwood, silverbell, fringetree, katsura). These do **not** change the score.
- **City boundary**: both layers stop at the city line, so the share is taken over the part of
  the band inside Cambridge (see below).
- **Street centerlines** only name the nearest street for the checks below.
- **Sidewalk centerlines** give the segments themselves (see the format notes in `scores/README.md`).

## The method

For each sidewalk segment:

- Draw a band 10 m to each side of the line with flat ends, so the bands of consecutive segments
  don't overlap. Segments shorter than 10 m (23% of them, mostly corners and crossing stubs) get
  round ends instead, so their band is not a sliver.
- Intersect the band with the crowns and add up the area. `raw` = canopy area ÷ the band's area
  inside Cambridge, in %.
- `v` = `raw` ÷ 60, capped at 1.
- Segments whose band is less than half inside Cambridge (1,072 border pieces in Somerville,
  Belmont and Watertown) can't be measured: they get the median of measured segments within
  150 m (998 of them) or the city median, 28% (74), and are flagged `extra.outside = 1`.

Why not count street trees into the score? The canopy map already sees every street tree from
above, plus private and park trees the list doesn't have. A newly planted street tree gives no
shade for years, and a dense row of young trees would otherwise outscore one big old oak.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Band width | 10 m each side of the sidewalk centre line | Covers the sidewalk, the planting strip and crowns reaching over it; wider bands mostly measure back yards |
| Symmetric band | Street side and yard side alike | The sidewalk line doesn't say which side is the street; trees on both sides shade and frame the walk |
| Full score | 60% canopy | Above that the sidewalk is already continuously shaded; a few streets reach 80–100% but don't feel twice as green |
| Shape of the scale | Linear | Simple and explainable; every extra bit of canopy counts the same |
| Season | Leaf-on (summer imagery) | The evaluation day is a weekday in May, when the leaves are out |
| Street trees | Shown in `extra`, not in `v` | Avoids double counting and doesn't reward canopy that isn't there yet |
| Big tree | Trunk 24 in (61 cm) or more | A mature shade tree; about 6% of living street trees |
| Outside Cambridge | Median of measured neighbours within 150 m | Neither layer covers other towns; a border street is usually like the Cambridge side next to it |

## Checks so far

- The ranking matches what you'd expect, but the contrast is smaller than intuition says. Avon
  Hill and the Brattle St area: median 35% (v 0.57); Fresh Pond and Huron Ave 30%; Mid-Cambridge
  28%; Central Square 15%, Kendall Square 14%, North Point 15%. Mass Ave in Central Square 13%,
  Main St in Kendall 15%, Binney St 11%.
- The leafiest named streets are private ways and small residential streets west of Harvard
  Square: Craigie St, Larchwood Dr, Coolidge Hill Rd, Hubbard Park Rd, Sparks St (52–67%).
- Brattle St as a whole is only 34%: it runs from Harvard Square (shops, little canopy) to the
  big estates, and the median mixes both. Memorial Dr is 33%, held up by the riverside sycamores
  (137 big street trees beside it, by far the most of any street).
- Oddity: **street trees and canopy agree only loosely** (rank correlation 0.25). Hubbard Park
  Rd has 52% canopy but only 1.2 listed street trees per 100 m (it's a private way: the trees are
  in yards). Binney St has 9.2 young street trees per 100 m and only 11% canopy. Both are what
  the canopy score is meant to capture, and why street trees stay out of `v`.
- Oddity: about half of measured segments have no listed street tree within 15 m, also 30% of
  segments 40 m or longer. Planting is often on one side of the street only, and each tree counts
  once, for its nearest sidewalk.
- Road class barely matters: major roads 27%, locals 29%. Parkways along the river and Fresh
  Pond are leafy; it's the commercial squares that are bare.
- Bridges (Harvard, Longfellow) and parts of Monsignor O'Brien Hwy are at 0–1%, as they should be.

{{stats}}

## Known gaps

- Leaf-on only. In winter the deciduous canopy (most of it) gives little shade and much less
  green; a winter version would need the species mix or a leaf-off image.
- Canopy is not shade. The score says nothing about where the shadow falls at a given hour;
  building shadow (`buildings` with heights) and sun position would make a separate shade score.
- The canopy map is from 2024. Trees lost since (storms, construction) and the many street trees
  planted since are not in it.
- The band is symmetric, so a sidewalk next to a leafy park reads as leafy even if the trees are
  10 m away across a fence; a one-sided band would need to know which side is the street.
- The 1,072 border segments outside Cambridge are filled in from neighbours, not measured. A
  regional layer (e.g. MassGIS land cover) would close the gap.
- Lawns, hedges and planted medians count as nothing; only tree crowns count. Low crowns (some
  polygons are under 2 m tall) count the same as tall ones.

## On the map

{{images}}

## Changelog

- **0.2 (4 Dec 2026)**: rebuilt on the new segment network: 933 OpenStreetMap path segments (35 km of park
  and riverside paths, pedestrian streets and shared-use paths the city layer doesn't have) added to the
  19,787 sidewalk segments. Method unchanged.
- **0.1 (4 Dec 2026)**: first version. 20 m band (flat ends, round for pieces under 10 m),
  2024 canopy, 60% = 1, measured inside the city line with border segments filled from
  neighbours, street-tree counts (all, big, spring-flowering) as details.
