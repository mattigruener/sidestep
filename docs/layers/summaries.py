"""The text and maths of the Summary tab on each data-layer page. build_summaries.py puts it in the pages.

Transcribed from scores/build_<id>.py. `version` is the score version the summary was written for: the build
stops when a score has moved on, so the maths can't silently go out of date.

  idea    one or two plain sentences
  steps   (title, words, [formulas], where): formulas in the small LaTeX subset of build_summaries.py,
          inline maths between $...$
  hand    numbers we chose, to review: (what, value)
  data    numbers that come from data: (what, where from)
  differs (optional) places where the script's own description and its code disagree
"""

SUMMARIES = {

"noise": dict(version="0.2",
    idea="Every street and rail line is a row of small sound sources. Add up what reaches the sidewalk, take some off for "
         "buildings in the way, and turn the decibels into a score.",
    steps=[
        ("Traffic each hour", "Daily traffic on the street, shared out over the hours. A truck or bus counts as 8 cars.",
         [r"Q_i(h) = D_i \, \sigma(h) \, (1 + 7 \, \kappa_i \, \eta(h))"],
         r"$D_i$ daily vehicles on street $i$; $\sigma(h)$ share of the day's traffic in hour $h$; $\eta(h)$ share of trucks and "
         r"buses at the sensors; $\kappa_i$ how much of that share applies: 1 on parkways and major roads, 0.8 minor arterials, 0.4 local streets."),
        ("How loud the source is", "More vehicles and higher speeds are louder. Trains get their own line.",
         [r"L_i(h) = 37 + 10 \log_{10} Q_i(h) + 30 \log_{10} \frac{u_i}{40} \quad \text{(road, at 10 m)}",
          r"L_i(h) = 54.4 + 10 \log_{10} N_i(h) \quad \text{(rail, at 25 m)}"],
         r"$u_i$ speed in km/h (55, 40, 40 or 32 by class); $N_i(h)$ trains per hour."),
        ("Add it up at the segment", "Sum the sound energy of every 10 m piece within 200 m. Each building in the way takes decibels off. "
         "A background level stands in for everything further away.",
         [r"E(h) = 10^{F(h)/10} + \sum_{r_i \le 200} \frac{d_i \, \ell_i}{\pi \, \max(r_i, 4)^2} \, 10^{(L_i(h) - B_i)/10}",
          r"B_i = \begin{cases} 0 & \text{no building in the way} \\ \min(10 + 5(n_i - 1), 20) & n_i \text{ buildings} \end{cases}"],
         r"$r_i$ distance in m; $\ell_i$ length of the piece (about 10 m); $d_i$ the reference distance, 10 m for roads and 25 m for rail; "
         r"$F(h)$ background: 42 dB, or 37 dB from 23:00 to 5:00."),
        ("Score", "Average the energy over the hours of the period and place it between 45 and 70 dB.",
         [r"L_p = 10 \log_{10} \left( \frac{1}{|p|} \sum_{h \in p} E(h) \right)", r"v_p = \clip{\frac{70 - L_p}{70 - 45}}"],
         r"$p$ is one of the six periods, $|p|$ its number of hours."),
    ],
    hand=[("Score ends", "45 dB = 1, 70 dB = 0"), ("One truck or bus", "8 cars"), ("Building in the way", "10, 15, then at most 20 dB off"),
          ("Background", "42 dB day, 37 dB night"), ("Uncounted local streets", "at most 1,000 vehicles a day"),
          ("Heavy share off the main roads", "× 0.8 minor arterials, × 0.4 local streets"), ("Grand Junction freight", "one train every 2 hours, 6:00 to 22:00")],
    data=[("Daily traffic", "city counts 1998–2017; class median where there is no count"), ("Hourly share, heavy share", "Miovision sensors"),
          ("Fitchburg trains", "MBTA timetable"), ("Sight lines", "city building footprints")]),

"air": dict(version="0.1",
    idea="The same traffic as the noise layer, but spread like exhaust: it fades with distance, gets trapped between tall "
         "buildings, and lingers at night when the air is still.",
    steps=[
        ("Emissions, in car equivalents", "Cars, trucks, buses and diesel trains on one scale: how many cars would put out as much.",
         [r"Q_i(h) = \begin{cases} D_i \, \sigma(h) \, (1 + 14 \, \kappa_i \, \tau(h)) & \text{street} \\ 10 \, N_i(h) & \text{bus route} \\ 600 \, N_i(h) & \text{diesel rail} \end{cases}"],
         r"$D_i$ daily vehicles; $\sigma(h)$ hourly share; $\tau(h)$ truck share; $\kappa_i$ as for noise (1.5 on motorways outside the city); "
         r"$N_i(h)$ buses or trains per hour. Roads and buses within 50 m of a traffic signal count × 1.3."),
        ("Fading with distance", "Pollution drops fast in the first 50 m and is nearly gone by 300 m.",
         [r"K(r) = \frac{e^{-r/100}}{r + 10}"], r"$r$ distance in m, never less than 4."),
        ("Add it up at the segment", "Sum every 10 m piece within 300 m, allow for buildings, and scale by how still the air is.",
         [r"C(h) = k \, m(h) \sum_{r_i \le 300} Q_i(h) \, \ell_i \, K(r_i) \, b_i \, c_i",
          r"c_i = 1 + \min\left( \frac{H}{2W}, 1 \right) \quad \text{if } r_i \le 40, \text{ else } 1"],
         r"$\ell_i$ length of the piece; $b_i$ = 0.7 when a building stands between and $r_i \le 100$, else 1; $H/W$ height to width of the street "
         r"canyon at the segment (0 if one side is open); $m(h)$ still-air factor, 1.0 at midday to 1.6 at night; $k$ = 0.000247 turns the sum into µg/m³ of NO₂."),
        ("Score", "Average over the period's hours, on a log scale from 0.2 to 5 µg/m³.",
         [r"C_p = \frac{1}{|p|} \sum_{h \in p} C(h)", r"v_p = \clip{\frac{\ln(5 / C_p)}{\ln(5 / 0.2)}}"], ""),
    ],
    hand=[("Score ends", "0.2 µg/m³ = 1, 5 µg/m³ = 0"), ("Car equivalents", "truck 15, bus 10, train 600"), ("Near a signal", "× 1.3 within 50 m"),
          ("Building in between", "× 0.7 within 100 m"), ("Street canyon", "up to × 2, within 40 m"), ("Still-air factor", "1.0 midday to 1.6 night"),
          ("Scale factor k", "0.15 g NOx per car-km, 2 m/s wind, downwind half the time, 30% as NO₂"),
          ("Traffic on roads outside the city", "one default per road type, e.g. 150,000 a day for a motorway")],
    data=[("Street traffic and hours", "as for noise"), ("Buses and trains", "MBTA timetable"), ("Building heights", "city buildings layer"),
          ("Shape of the fall-off", "chosen to match near-road gradients in Karner et al. (2010)")]),

"birdsong": dict(version="0.1.1",
    idea="Three questions multiplied together: is there habitat nearby, can you hear song over the traffic, and are birds singing "
         "at this hour? eBird records nudge the result by at most 15%.",
    steps=[
        ("Habitat around the segment", "Average how good the land is for songbirds within 75 m.",
         [r"\bar{q} = \text{mean of } q(x) \text{ over known land within 75 m}"],
         r"$q$ = 1 tree canopy or vegetated wetland; 0.8 green land outside the city line; 0.4 grass; 0.25 open water; 0 everything else."),
        ("Add patch size and street trees", "Big connected green areas hold more birds. Street trees add a little.",
         [r"P = \clip{\frac{\ln A}{\ln 30}}", r"H = \clip{0.65 \min\left( \frac{\bar{q}}{0.6}, 1 \right) + 0.35 \, P + 0.05 \min\left( \frac{T}{8}, 1 \right)}"],
         r"$A$ hectares of the largest green area within 75 m; $T$ street trees per 100 m."),
        ("Nudge with eBird", "Where birders find more species than the habitat predicts, push up; where fewer, push down.",
         [r"z_j = \ln S_j - (a + b \, H_j)", r"\rho = \frac{\sum_j w_j \, z_j}{30 + \sum_j w_j}, \quad w_j = n_j \, e^{-d_j^2 / (2 \cdot 150^2)}",
          r"X = e^{0.5 \rho} \text{, kept between 0.85 and 1.15}"],
         r"$S_j$ median songbird species per checklist at eBird location $j$; $n_j$ its checklists (at least 3); $d_j$ distance, up to 400 m; $a, b$ fitted by least squares."),
        ("Audible over traffic", "Half the song is lost at 63 dB, nearly all of it at 75 dB.",
         [r"M_p = \frac{1}{|p|} \sum_{h \in p} \frac{1}{1 + e^{(L(h) - 63)/4}}"],
         r"$L(h)$ traffic noise in hour $h$: the noise layer's level for the period, shifted by that hour's share of traffic."),
        ("Score", "Multiply by how much birds sing at that time of day.",
         [r"v_p = \min(H X, 1) \cdot M_p \cdot A_p"],
         r"$A_p$ song activity: early 1.0, morning peak 0.6, midday 0.3, evening peak 0.3, evening 0.3, night 0.03."),
    ],
    hand=[("Land values q", "1, 0.8, 0.4, 0.25, 0"), ("Mix in H", "0.65 habitat, 0.35 patch, 0.05 street trees"), ("Full habitat", "mean value 0.6; patch 30 ha"),
          ("Masking", "half at 63 dB, slope 4 dB"), ("Song activity by period", "1.0, 0.6, 0.3, 0.3, 0.3, 0.03"), ("eBird limit", "±15%")],
    data=[("Land cover", "canopy, open space, wetlands and water layers"), ("Noise", "the noise layer"), ("Species per checklist", "eBird, May–June 2022–2024")]),

"people": dict(version="0.1",
    idea="Homes, jobs, shops, schools, transit stops and parks each send out walkers. Walkers thin out with distance. The result "
         "is then scaled to match the city's pedestrian counts.",
    steps=[
        ("How many walks each place makes", "Arrivals plus departures on foot per weekday, spread over the hours.",
         [r"g_j(h) = G_j \, \pi_j(h)"],
         r"$G_j$ per day: resident 1.5; job 1.5; college or school floor 0.05 per m²; food place 300; shop 100; park 40 per ha (cemetery 10); "
         r"transit 50, 30, 25 or 3 per departure (subway, commuter rail, light rail, bus). $\pi_j(h)$ share in hour $h$."),
        ("Walkers passing the segment", "Walkers fan out in all directions, and fewer keep going the further it is.",
         [r"f(h) = c \sum_{d_j \le 900} g_j(h) \, \frac{20 \, e^{-d_j / 300}}{2 \pi \, \max(d_j, 15)}"],
         r"$d_j$ distance in m; 20 m is the width of town each sidewalk serves; $c$ = 1.5 beside an arterial, 0.8 local street, 1 path."),
        ("Scale to the counts", "Fit two numbers so the model matches 19 intersection counters.",
         [r"f_{day} = \sum_h f(h), \quad N_{day} = e^a f_{day}^{\,b}", r"N(h) = N_{day} \, \frac{f(h)}{f_{day}} + R(h)"],
         r"$a$ = −0.14, $b$ = 1.07. $R(h)$ applies only to paths in or beside a park: walkers going round, from the Fresh Pond counters, scaled by "
         r"$\sqrt{\text{trips from homes and jobs within 1 km}}$ relative to Fresh Pond (0.25 to 3 times)."),
        ("Score", "Average over the period's hours, on a log scale from 1 to 500 people an hour.",
         [r"N_p = \frac{1}{|p|} \sum_{h \in p} N(h)", r"v_p = \clip{\frac{\log_{10} N_p}{\log_{10} 500}}"], ""),
    ],
    hand=[("Score ends", "1 person an hour = 0, 500 = 1"), ("Walks per place", "all the values of G in step 1"), ("Decay length", "300 m"),
          ("Street type", "arterial 1.5, local 0.8 (every sensor is on an arterial, so counts can't set this)"),
          ("Sidewalk share of a crossing count", "half"), ("People per home", "2.0")],
    data=[("a and b", "19 Miovision counters since January 2024; R² 0.75, typically off by × 1.7"), ("Hours", "national travel survey (NHTS 2022), timetable, Fresh Pond counters"),
          ("Homes, jobs, floor area", "city land use and buildings, census jobs (LODES 2024)")]),

"sun": dict(version="0.2",
    idea="Work out where the sun is on a clear 25 September (the autumn equilux), cast the shadow of every building and tree, and measure how much direct "
         "sun reaches the segment.",
    steps=[
        ("Shadow length", "The lower the sun, the longer the shadow. It points away from the sun.",
         [r"s = \frac{H}{\tan e(t)}"],
         r"$H$ height of the building or tree; $e(t)$ height of the sun above the horizon in degrees at time $t$ (NOAA formulas)."),
        ("Sun at each point", "Check points at most 5 m apart along the segment.",
         [r"\tau(x, t) = \begin{cases} 0 & \text{in a building's shadow} \\ 0.25 & \text{in tree shade only} \\ 1 & \text{in no shadow} \end{cases}"],
         r"A tree's shade is its crown overhead plus the shadow of the crown, which starts a third of the way up the tree."),
        ("Score", "Average along the segment and over the period, every 15 minutes.",
         [r"v_p = \frac{1}{|T_p|} \sum_{t \in T_p} \left( \frac{1}{K} \sum_{k=1}^{K} \tau(x_k, t) \right)"],
         r"$x_k$ the $K$ points on the segment; $T_p$ the sampled times with the sun at least 3° up. No score if there are none (night)."),
    ],
    hand=[("Date", "one clear day, 25 Sep 2030 (equilux)"), ("Sun through leaves", "25%"), ("Crown starts at", "1/3 of the tree's height"), ("Lowest sun that counts", "3°")],
    data=[("Building heights", "city buildings, halfway between roof edge and top"), ("Tree crowns and heights", "2024 canopy map")]),

"dogs": dict(version="0.1",
    idea="Take the licensed dogs in each neighborhood, walk them around it, favouring parks, and work out the chance of meeting "
         "at least one in 5 minutes.",
    steps=[
        ("Dog passes per day", "Share the neighborhood's dog walking out over its segments.",
         [r"R = \frac{2 \, D \times 2500 \times w}{\sum_i \ell_i \, w_i}"],
         r"$D$ licensed dogs in the neighborhood (doubled: half are assumed unlicensed); 2,500 m walked per dog per day; $\ell_i$, $w_i$ length and "
         r"weight of each segment $i$ in the neighborhood. $w$ = 3 in or beside a park, 5 near a dog park, otherwise 1; halved beside a major road."),
        ("Dogs you expect to meet", "Dogs on the street per metre, times the 400 m you cover in 5 minutes.",
         [r"\mu_p = \frac{R \, q_p}{|p|} \times \frac{400}{3000}"],
         r"$q_p$ share of the day's walking in period $p$: 0.15, 0.25, 0.20, 0.22, 0.15, 0.03; $|p|$ its hours; 3,000 m/h the speed of a dog walk."),
        ("Score", "The chance of meeting at least one, if dogs turn up at random.", [r"v_p = 1 - e^{-\mu_p}"], ""),
    ],
    hand=[("Licensed share", "half of all dogs"), ("Walking", "2.5 km per dog per day at 3 km/h"), ("Weights", "park 3, dog park 5, major road × 0.5"),
          ("Share per period", "all six values")],
    data=[("Dogs per neighborhood", "active city licences (4,266)"), ("Parks and dog parks", "city open space and OpenStreetMap; only 2 dog parks are mapped")]),

"lighting": dict(version="0.2",
    idea="Give every lamp a reach that depends on its type, then measure how much of the segment is inside at least one lamp's reach.",
    steps=[
        ("Is this point lit?", "Check points at most 5 m apart along the segment.",
         [r"\lambda_k = \begin{cases} 1 & \text{some lamp } j \text{ has } d_{jk} \le \rho_j \\ 0 & \text{otherwise} \end{cases}"],
         r"$d_{jk}$ distance from lamp $j$ to point $k$; $\rho_j$ reach: road lights 30, 25 or 20 m by class (22 if unknown), shoebox and flood 20 m, "
         r"post-top 15 m, unknown type 15 m, bollard 6 m."),
        ("Score", "The share of the length that is lit. Two lamps count no more than one.",
         [r"v = \frac{1}{K} \sum_{k=1}^{K} \frac{\lambda_{k-1} + \lambda_k}{2}"], r"$K$ the number of gaps between points. Counts only between sunset and sunrise."),
        ("When we don't know", "Some low scores are probably missing data, not darkness, so they get no score.",
         [r"v = \text{unknown} \quad \text{if } v < 0.5 \text{ and the segment is } \begin{cases} \text{on a state parkway, or} \\ \text{over 25 m from any street, or} \\ \text{outside Cambridge} \end{cases}"],
         "This applies to 25.8% of segments."),
    ],
    hand=[("Reach per lamp type", "all the values of ρ in step 1"), ("Unknown rule", "under 50% lit, in one of three places")],
    data=[("Lamps and types", "city street lights, park lights and lights the city doesn't own (8,472)")],
    differs=["The note under the “probably misses lights” table in <code>lighting_report.json</code> says the score is not changed for these segments. "
             "The code does change it: it sets the score to unknown."]),

"canopy": dict(version="0.2",
    idea="Draw a band 10 m either side of the sidewalk and measure how much of it is under trees.",
    steps=[
        ("Share under trees", "From the city's 2024 map of tree crowns, private trees included.",
         [r"c = 100 \times \frac{\text{area of band under tree crowns}}{\text{area of band inside Cambridge}}"],
         r"$c$ in %, at most 100. If less than half the band is inside Cambridge, $c$ is the median of measured segments within 150 m."),
        ("Score", "Full marks at 60% cover.", [r"v = \min\left( \frac{c}{60}, 1 \right)"], ""),
    ],
    hand=[("Band", "10 m each side"), ("Full score", "60% cover")],
    data=[("Tree crowns", "Tree Canopy 2024, summer imagery")]),

"green": dict(version="0.1",
    idea="Two ways to feel green: being in a park, or walking under good street trees. Either can make up for the other.",
    steps=[
        ("Bigger parks count more", "A pocket park barely counts; from 2 hectares up it counts fully.",
         [r"\omega(A) = \clip{\frac{\ln(A / 500)}{\ln(20000 / 500)}}"], r"$A$ size of the green area in m²."),
        ("Green land around you", "The size-weighted share of land within 30 m that is green. Beside a park, rather than in it, is capped at half.",
         [r"g = \frac{\sum_j a_j \, \omega(A_j)}{\text{land area within 30 m}}",
          r"G = \begin{cases} \min(g / 0.8, 1) & \text{inside green land} \\ \min(g / 0.8, 0.5) & \text{not inside} \end{cases}"],
         r"$a_j$ area of green piece $j$ within 30 m. Water is left out of the land area. Inside means $g \ge 0.35$ overall and on each side; a side that is mostly water passes."),
        ("Street trees", "Canopy, regular rows of trees and big old trees.",
         [r"T = \clip{0.7 \min\left( \frac{c}{50}, 1 \right) + 0.3 \min\left( \frac{n}{8}, 1 \right) + 0.05 \min(b, 3)}"],
         r"$c$ canopy % from the canopy layer; $n$ street trees per 100 m; $b$ big trees (trunk 24 inches or more)."),
        ("Score", "Each part fills in what the other leaves. Trees alone reach at most 0.7.", [r"v = 1 - (1 - G)(1 - 0.7 \, T)"], ""),
    ],
    hand=[("Park size", "0 at 500 m², full at 2 ha"), ("Full green share", "80% of the land"), ("Beside, not in", "capped at 0.5"),
          ("Mix in T", "0.7 canopy, 0.3 rows, 0.05 per big tree"), ("Trees alone", "at most 0.7")],
    data=[("Green land", "city open space, cemeteries, vegetation and wetlands, minus buildings and roads"), ("Trees", "the canopy layer")],
    differs=["The description at the top of <code>build_green.py</code> says “inside” means at least half the segment's length is in green land. "
             "The code tests for green on both sides, as in step 2."]),

"water": dict(version="0.1",
    idea="How close is the nearest water that matters, and can you see it? Big water counts more than ponds and marsh.",
    steps=[
        ("Bigger water counts more", "The river and Fresh Pond count fully.",
         [r"\omega = \clip{\frac{\ln(A / 100)}{\ln(20000 / 100)}} \times \begin{cases} 1 & \text{open water} \\ 0.5 & \text{marsh} \end{cases}"],
         r"$A$ area of the water body in m²."),
        ("Closeness", "Full within 10 m of the edge, nothing from 200 m.",
         [r"p(d) = \left( \clip{1 - \frac{d - 10}{190}} \right)^{1.5}"], r"$d$ distance in m to a point on the water's edge."),
        ("Score", "The best water you get from either end or the middle of the segment.",
         [r"v = \max_{x, j} \; \omega_j \, p(d_{xj}) \, b_{xj}"],
         r"$x$ the three points on the segment; $j$ points every 5 m along the water's edges; $b$ = 1 with a clear view, 0.35 if a building blocks it. "
         r"On a bridge, $v$ is at least $\omega$."),
    ],
    hand=[("Distance", "full at 10 m, zero at 200 m, power 1.5"), ("Behind a building", "× 0.35"), ("Marsh", "× 0.5"), ("Water size", "0 at 100 m², full at 2 ha")],
    data=[("Water and marsh", "city water bodies and wetlands"), ("View", "city building footprints")]),

"safety": dict(version="0.1",
    idea="Half the score is the crash record nearby, half is the street itself: how big the road is, and how you cross it.",
    steps=[
        ("Crash record", "Pedestrian and bicycle crashes within 100 m, closer ones counting more, per km of street per year.",
         [r"\lambda = \frac{\sum_{d_j \le 100} w_j \, (1 - (d_j / 100)^2)}{8 \times (\ell + 133) / 1000}", r"C = \min\left( \frac{o \, \lambda}{12}, 1 \right)"],
         r"$d_j$ distance to crash $j$ in m; $w_j$ = 1, × 3 if serious or fatal, × 0.5 if only a cyclist; $\ell$ segment length in m; 8 years of data."),
        ("How near the street is", "Paths well away from traffic carry no street risk.",
         [r"o = \begin{cases} 1 & \text{on a crossing} \\ \clip{(50 - d) / 30} & \text{otherwise} \end{cases}"], r"$d$ distance to the nearest street's centre line in m."),
        ("The street itself", "Walking beside it, or crossing it.",
         [r"S = \begin{cases} o \, k \, (\beta + \delta) & \text{beside a street} \\ 0.55 \, \beta & \text{crossing with a signal} \\ \beta + 0.1 & \text{crossing without one} \end{cases}",
          r"\delta = 0.015 \, (u - 30) \text{, kept between } -0.06 \text{ and } 0.12"],
         r"$\beta$ by street: parkway 1, major road 0.7, minor arterial 0.45, local 0.15; $u$ measured speed in mph that 85% of drivers stay under "
         r"($\delta$ = 0 if not measured); $k$ = 0.75 with a separated bike lane, else 1. Shared cycle paths add 0.05. $S$ stays within 0 to 1."),
        ("Score", "Half and half. No score outside Cambridge.", [r"v = 1 - 0.5 \, C - 0.5 \, S"], ""),
    ],
    hand=[("Split", "half crashes, half street"), ("Street risk β", "1, 0.7, 0.45, 0.15"), ("Crash weights", "serious × 3, cyclist only × 0.5"),
          ("Worst crash rate", "12 weighted crashes per km per year"), ("Crossings", "signal × 0.55, no signal + 0.1"), ("Speed and bike lane", "0.015 per mph; × 0.75")],
    data=[("Crashes", "Cambridge Police, 2018–2025 (1,808; 92% could be placed)"), ("Speeds", "city speed studies, 2000–2014"), ("Signals, bike lanes, street class", "city layers")]),

"frontage": dict(version="0.2",
    idea="Half the score is what the buildings beside you are used for, half is how many food places and shops there are. "
         "Empty storefronts take some off.",
    steps=[
        ("The edge you walk past", "Every 5 m, look at the nearest parcel within 20 m and average its liveliness.",
         [r"F = \frac{1}{K} \sum_{k=1}^{K} w_k"],
         r"$w$ = 1 shops, restaurants, banks; 0.7 other mixed use; 0.4 hotel, gas, car sales; 0.2 offices, labs, institutions; 0.1 homes and parks; 0 parking, vacant, industrial or nothing there."),
        ("Places to stop", "Food places and listed businesses within 40 m. The first few matter most.",
         [r"n = \frac{100 \, N}{\ell + 80}", r"P = \min\left( \frac{\ln(1 + n)}{\ln(1 + 6)}, 1 \right)"],
         r"$N$ places; $\ell$ segment length in m; $n$ places per 100 m of street."),
        ("Score", "Average the two and take off 0.1 per empty storefront within 25 m, at most 0.3.",
         [r"v = \clip{0.5 \, F + 0.5 \, P - \min(0.1 \, V, 0.3)}"], r"$V$ empty storefronts."),
    ],
    hand=[("Use weights w", "1, 0.7, 0.4, 0.2, 0.1, 0"), ("Split", "half land use, half places"), ("Full score for places", "6 per 100 m"), ("Empty storefront", "−0.1 each, at most −0.3")],
    data=[("Use of each parcel", "city land use"), ("Places", "food permits since 2025 (861) and the business directory (68)"), ("Empty storefronts", "city list, March 2026 (103)")]),

"history": dict(version="0.1",
    idea="Mostly named historic sites beside the sidewalk, plus how many of the buildings around are old.",
    steps=[
        ("Named sites", "Count sites within 30 m. Officially designated ones count double.",
         [r"S = \sum_{d_j \le 30} w_j"], r"$w_j$ = 2 if designated (National Register, historic district, landmark), else 1."),
        ("Old buildings", "The share of buildings within 30 m built before 1900.",
         [r"O = \begin{cases} n_{old} / n & n \ge 3 \\ 0 & n < 3 \end{cases}"], r"$n$ buildings within 30 m with a known year."),
        ("Score", "60% sites, 40% old buildings.", [r"v = 0.6 \min\left( \frac{S}{4}, 1 \right) + 0.4 \, O"], ""),
    ],
    hand=[("Split", "0.6 sites, 0.4 old buildings"), ("Full score for sites", "4"), ("Old means", "before 1900"), ("Designated", "counts 2"), ("Search distance", "30 m")],
    data=[("Sites", "state historic inventory and city markers (1,529)"), ("Year built", "city property database")]),

"culture": dict(version="0.1",
    idea="Count the cultural places you pass. Places you can go into count double.",
    steps=[
        ("Count nearby places", "Everything within 40 m of the segment.", [r"S = \sum_{d_j \le 40} w_j"],
         r"$w_j$ = 2 for a library, museum, gallery or theatre; 1 for public art, a mural, bookshop, public bookcase, place of worship or community centre."),
        ("Score", "Full marks at four.", [r"v = \min\left( \frac{S}{4}, 1 \right)"], ""),
    ],
    hand=[("Search distance", "40 m"), ("Full score", "4"), ("Venues", "count 2")],
    data=[("Places", "OpenStreetMap, the city's public art and libraries (660)")]),

"local": dict(version="0.2",
    idea="Count the independent businesses you pass. Ones known to be locally owned count double.",
    steps=[
        ("Count nearby businesses", "Everything within 40 m of the segment. Chains don't count.", [r"S = I + 2 K"],
         r"$I$ shops, cafés, restaurants and bars on OpenStreetMap with no chain brand; $K$ businesses on a local-ownership list. The lists aren't matched, so a "
         r"business on both counts 3."),
        ("Score", "Full marks at six.", [r"v = \min\left( \frac{S}{6}, 1 \right)"], ""),
    ],
    hand=[("Search distance", "40 m"), ("Full score", "6"), ("Known local", "counts 2")],
    data=[("Shops and restaurants", "OpenStreetMap (4,381, of which 964 chains)"), ("Known local", "Cambridge Local First and the city's business directory (226)")]),
}
