# Matthew Huang (53154): Feels safe in their daily commute

Status **submitted**, config `default`, model `anthropic/claude-sonnet-5-5`. steps 8, tool_calls 14, input_tokens 128611, output_tokens 3067, cost_usd 0.0662, seconds 33.9

## Message to them

For your early ride to work, try the slightly different route I mapped. It follows better-lit, calmer streets with a few more people about, and it adds under two minutes. Leave at 5:40 instead of 5:45 and you'll still be at work with a few minutes spare. The change is small, because your usual way is already fairly well lit. The ride home in daylight needs nothing changed.

## Trip 0: Morning ride to work, leaving 5:40 am

**Take the alternative route (r5) on the pre-dawn ride to work. It uses calmer, better-lit streets and adds about 1.7 minutes. Leave at 05:40 instead of 05:45 so you still arrive by 06:07, well before the 06:10 start.** (route r5 instead of r1, +1.7 min, leave 05:40, arrive 06:07)

Why: You want to feel safe on your commute, and your 5:45 am ride is in the dark (sunrise is 06:36). This route keeps to streets with more lamp coverage (lighting 0.975 vs 0.954), fewer recorded crashes and calmer traffic (traffic safety 0.765 vs 0.729), and slightly more people about (0.39 vs 0.354). I read 'people' as higher is better for you, because you are alone and on edge in the dark rather than bothered by crowds. Lighting and visibility matter most for feeling safe at night, and a protected, calmer street feels safer on a bike. The change is small: 1.7 extra minutes against a 10-minute budget, and it is easy to repeat every week.

Scores: lighting 0.954 → 0.975, safety 0.729 → 0.765, people 0.354 → 0.39

Evidence: envi-06; envi-07; gaps-access-00; gaps-access-01; envi-09

Caveats: The gains are modest because your usual route is already well lit. The scores are modelled: lighting is coverage, not brightness. The map knows nothing about one-way streets, bike lanes or cycling stress, so I can't say this route is safer to cycle, only calmer and better lit by these scores. Crash counts reflect how busy a street is, not your personal risk. Active frontage is slightly lower (0.148 vs 0.177), and the evidence is about perceived safety and crime, not cycling. The ride home at 13:45 is in daylight, so I left it unchanged.

## Also considered

I tried several bike routes for the pre-dawn ride, weighting lighting, safety, people and frontage in different mixes. The lighting+frontage+people version (r4) cut traffic safety from 0.729 to 0.666. The lighting+safety version (r3) gained only a little. I chose r5, which improves lighting, safety and people together. For the ride home (r6) I found only a marginal gain, and it is in daylight, so I dropped it. I didn't suggest walking or transit: they would be slower and add no clear safety gain for a pre-dawn trip.
