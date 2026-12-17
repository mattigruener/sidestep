# practice15: a practice set kept apart from the evaluation 40

Fifteen people for trying the detour agent end to end, and for seeing what a rater will face, without
running the agent on (or looking at) the 40 that raters will judge.

- `pick15.py` → `sample15.csv`: picked from the 248 non-car commuters with the rules of `eval40/pick40.py`
  (age × kids quotas, each NHTS diary used at most twice, no work→work bug), with nobody from the 40.
  Where the quotas allow, it also avoids diaries the 40 use. 4 of the 15 still share one, all under-30s
  without kids, whose few diaries are heavily reused. Their places and routes differ.
- `scenarios15.json`: one new scenario per person, written for practice only. The outcome is the library's
  (`docs/sweep/data.json`), but the subgoal and scenario text are new, so no scenario text from the 40's
  "Personal Outcomes & Scenarios" doc is reused. `fixed` adds items to the profile's fixed list.
  `detour_budget_min` is each person's budget per trip, drawn at random with a fixed seed: 7 people
  have 10 minutes, 4 have 5 and 4 have 20. The 40 keep the default of 10 (`agent/build_profiles.py`).

```sh
python3 -I practice15/pick15.py                                   # rewrites sample15.csv (fixed seed)
.venv/bin/python agent/build_profiles.py --set practice15         # -> agent/profiles_practice15/
.venv/bin/python agent/run.py --set practice15 --batch 2026-12-11_budgets --person 400   # -> runs/practice15/<batch>/<run>/
.venv/bin/python agent/view_run.py --all runs/practice15          # review pages, an index per batch + runs/practice15/index.html
.venv/bin/python agent/paper_stats.py fetch runs/practice15       # Crossref citation counts, only for papers not cached yet
.venv/bin/python agent/summarize_runs.py runs/practice15 --ref 2026-12-11_whole-trip-check --html runs/practice15/compare.html \
    --exclude 2026-12-10_budget10,2026-12-11_budgets   # the two earlier full batches stay on disk, off the page
```

Runs are kept in batches, one folder per round, so a rerun never replaces earlier results:
`2026-12-10_budget10` (everyone on 10 minutes, before the budgets were drawn) and `2026-12-11_budgets`
(the drawn budgets).
