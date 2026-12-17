# Relevance rating: rules written before rating

First written 12 Dec 2026, before any ratings. This file is changed only with a dated note in
"Changes to this file" that says what changed and why. Earlier versions are in the git history.
The rules below are the current ones (rubric v3, from round 3 on).

## What is rated

- **Item:** one message, meaning everything one person receives from one setup, with 1–3
  suggestions. It is shown with the card for that person: the profile as the agent saw it
  (`input.json`) and their goal. The card also shows:
  - the usual day, with the changed trips highlighted
  - a static map, one panel per changed trip, with the usual route and the suggested route
    (`make_maps.py`). The same PNG is saved in `<round>/maps/` for the AI judge.
  - the suggested trips: new times, how, and stops
- **Hidden from raters:** the setup, model and cost, each suggestion's `why` and `caveats` text, the
  minutes each change adds, and the person's time budget. Deviation is measured separately by code.
  The `why` texts reveal the setup: 92% of the full agent's `why` texts quote route scores, against
  0% for no-tools. The message does not: it is 80–96 words in every setup and quotes no scores.
- **Questions (rubric v3):** three questions about the output (the message, the map and the
  suggested trips together). There is no overall quality score.
  - Q1, how explicitly the output justifies all the suggested interventions (`justification`):
    5 all explicit, 4 some explicit and others implicit or missing, 3 all implicit, 2 some
    implicit and others missing, 1 all missing.
  - Q2, special instructions beyond direction and location (`instructions`): yes/no.
  - Q3, anything unusual or questionable that might lead you to investigate alternative routes
    (`unusual`): yes/no. A "yes" needs one or more reasons (`unusual_reasons`): the same unique
    intervention repeated, an awkward amount of time for an action, a person other than the user
    put first, a strange route, might be unsafe, an action strange for its location, or other
    (with text in `unusual_other`). It comes last, after the rater has read the output closely
    for Q1 and Q2.

  Plus one free-text note. The questions are in `questions.json`; the rules are in
  `rubric_v3.md`.
- **Not judged:** whether a change would work for the person. Research claims in a message are
  taken as true. Efficacy is for a later study with people.
- **Same information for humans and the AI judge:** raters use only the card (now with sunrise and
  sunset), the map, the suggested trips and the message, plus general knowledge of a *kind* of
  place, never knowledge of a specific place.

## Raters

- Three raters from the team: Matti, Eitan and Om.
- Outside rater on the held-out set: ___ (or "none", stated as a limitation).
- Ratings are independent. No discussion until all sheets for a round are in, and the sheets from
  before discussion are kept unchanged.
- One person (Om) writes each new rubric version after a discussion. The other raters are witnesses,
  not co-authors. No live co-writing, no averaging of scores, and no unwritten house rules: a rule
  that matters is written into the rubric.

## Calibration rounds (practice15)

- **Round 3 (rubric v3) is a pilot of 5 messages,** one from each setup, each for a different
  person. With 5 messages, alpha is a rough guide only; the answers and notes per message are read
  first.
- Other rounds have 10 messages: 2 from each of the 5 setups (full agent, without layers, without research,
  without routing, no tools), each for a different person. They come from the current agent's
  12 Dec runs and are drawn with a fixed seed by `build_round.py`. No message is used twice
  (`used_items.csv`).
- **Discussion list:** a message is discussed when, on some item, the raters' answers are 2 or more
  statements apart, or, on an item with only two answers, when they differ.
- **Target:** Krippendorff's alpha of at least **0.80 on every item**.
- **Stop** when every item reaches 0.80, or after 3 rounds with rubric v2 or later, whichever comes
  first. Then **freeze the rubric**. Items still below 0.667 when the rubric is frozen are reported
  as unreliable and are not used for comparisons.

## Agreement statistic

- Krippendorff's alpha per item: ordinal for ordered levels, nominal for yes/no. "Can't tell"
  counts as a missing rating.
- Q3 reasons (v3) are reported as counts per rater, and as the number of messages where every rater
  picked a reason out of the messages where any rater did. They have no alpha.
- The yes/no checks (Q2 and Q3 in v3; Q5 and Q9 in v2) are expected to be rare "no" (or "yes") events, and alpha is unstable
  for rare events. They are reported as counts with percent agreement. The 0.80 target applies to
  them only when both answers occur often enough for alpha to be defined.
- Calibration alphas guide revisions and are not reported as results.

## Headline measure

- **Open; decide before the held-out set** (13 Dec 2026). With no overall score, "relevance" in the
  paper is either the profile of all items per setup, with a correction for multiple comparisons,
  or a few pre-named primary items. Record the choice here, with the date, before any held-out
  rating.
- **v2's Q1 and Q2 (rationale) are descriptive only** (13 Dec 2026, Om). The system was not asked to
  explain its choices, so these items record whether a reason is present. They are not candidates
  for a primary measure.

## LLM judge

- **Model:** ___. It must be from a different model family from the agent (`claude-sonnet-5-5`), or
  the exception is stated.
- **Inputs:** the same card, map and frozen rubric as the human raters. The judge writes its reason
  before its answers. Temperature 0.
- **Tuning:** the judge's prompt is tuned only on calibration items. The rubric itself is not
  changed to make the judge agree.
- **Acceptance,** on the held-out set, for each item:
  - alpha for the three humans plus the judge is at least alpha for the three humans alone, minus
    0.05;
  - and the judge's mean answer differs from the human median by no more than half a statement in
    every setup.
- The agreement report leaves the judge out unless `--with-judge` is given.

## Held-out check (reported in the paper)

- 30 messages, never seen by raters or used to tune the judge.
- They come from the eval40 runs, stratified by setup. If eval40 is not run in time, they come from
  unused practice15 messages, and the paper says so.
- All three humans and the judge rate every message independently.
- **Reported:** human alpha per item with bootstrap 95% intervals, judge acceptance against the rule
  above, the share of "Can't tell" answers, and the number of safety flags.

## Scale-up and audit

- The judge rates all remaining messages.
- Humans re-rate a random 10% of the judge-rated messages, blind, and the agreement on these is
  reported.

## Changes to this file

- **13 Dec 2026, before any ratings: the unit changed from one suggestion to one message.** We
  want to rate the output the person actually receives. A message can hold several suggestions, so
  the rubric says to rate the message as one unit, and that more suggestions do not make it
  better. The first round 1, built from older runs and never rated, is in `archive/`.
- **13 Dec 2026, before any ratings: added a route map, and hid minutes and the budget.** The map
  is static, so humans and the AI judge see the same picture. Minutes and the budget are hidden so
  that relevance ratings do not double-count deviation.
- **13 Dec 2026, after round 1 (rubric v1, 3 raters, 10 messages): rubric v2.**
  - Round 1 agreement on the overall score was −0.03. All scores were 3–5, raters judged against
    different standards, and the questions mixed several things.
  - From round 2 on:
    - Value judgments are replaced by nine observational items (listed above). Each item is
      answered by selecting a statement, and each statement has examples from round 1.
    - The overall score (v1's Q6) is dropped, and with it the rule that chose between Q6 and the
      sum of Q1–Q4.
    - The stop rule now works per item, and the target is 0.80 per item.
    - The headline measure is left open, to decide before the held-out set.
    - The rating page now shows the suggested trips. Matti sees times in 24-hour format, everyone
      else in 12-hour format.
  - Round 1's sheets and report stay as they were rated. The v1 page, report and agreement code are
    in `archive/`.
  - Decisions are from the round 1 calibration meeting (13 Dec 2026) and Om's choices afterwards.
- **13 Dec 2026, before round 2 was shared: rubric v2 restructured.**
  - Modeled on the Agora consensus-statement rubric. Each item now has a scope note (what it does
    not cover, and which item does) and named levels starting at 0. Most levels state a check to do
    on the message (fill in "This helps with ___ because ___", remove a story detail, imagine a
    different goal, change one part of the request). The rubric now has a "does not assess" section
    and defined words. On the rating page, levels show as plain numbers; scope notes and examples
    are in tooltips.
  - Q1 and Q2 now record whether a reason links the change to the goal or scenario (None, Asserted,
    Explained), whatever the kind of benefit. A green-space reason is no longer treated as generic.
  - Q5 is a yes/no check, judged on the kind of place only.
  - A rule now limits raters to the information on the card, so humans and the AI judge see the
    same information. Sunrise and sunset were added to the card for this.
- **13 Dec 2026, before round 3: rubric v3, written from scratch.**
  - v3 replaces v2's nine items with three questions (listed above), written by Om. Nothing from
    v2's items is carried over.
  - Carried over from v2: the card-only rule, not judging efficacy, the free-text note, and the
    page (card, map, suggested trips, sunrise and sunset, 12/24-hour times, tooltips, folding).
  - Order: Q1 justification, Q2 special instructions, Q3 unusual or questionable (last).
  - Q3 "yes" opens a list of reasons; at least one is required, and "Other" needs text. The sheet
    gets two more columns, `unusual_reasons` (separated by ";") and `unusual_other`.
  - Q1's definitions (justification, explicit, implicit, missing) are in a tooltip on the
    question, in Om's words. A Q1 answer where every justification is implicit is level 2.
  - Round 3 is a pilot of 5 messages, one per setup. Round 2 (v2) stays as built.
  - With no safety item in v3, the report lists Q3's "Might be unsafe" reason under safety flags.
- **13 Dec 2026, before round 3 was rated: questions moved to `questions.json`; Q1 has 5 levels.**
  - The round 3 page reads `questions.json` when it opens, so the questions can be edited directly.
    It is in git, so every change is dated.
  - Q1's "All justifications are implicit" is now its own level (3), between "some explicit" (4)
    and "some implicit, others missing" (2). Q1 now runs 5–1.
  - Q2's answers are just Yes and No.
- **13 Dec 2026, after round 3: no more 12/24-hour time conversion.** The page turned the
  agent's "your 9:30 class" (9:30 at night) into "9:30 am class" for raters on 12-hour time
  (Eitan and Om) in round3-03. From round 4 on, times are shown exactly as stored and as the
  agent wrote them. Eitan's round3-03 answers were given with the wrong time on screen.
- **13 Dec 2026, after round 3: question edits by Om, then round 4.**
  - Q1's tooltip adds three rules: scenario details that are not meant as evidence are not
    counted; an alternative route based on evidence is evaluated; an explicit but odd
    justification counts as explicit for Q1 and as questionable for Q3.
  - Q2's tooltip adds "try it for a week or two..." as an example of a special instruction.
  - Q3 adds a reason, `timing`: not at the time of day the user asked for.
  - Round 4 is a second pilot of 5 messages, one per setup.
