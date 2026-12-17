# Detour agent

One eval40 person in, one to three small changes to their day's trips out, with a full log. Design:
[PRD.md](PRD.md).

## Setup

```sh
uv pip install --python .venv/bin/python -r requirements.txt
export ANTHROPIC_API_KEY=...          # or a line ANTHROPIC_API_KEY=... in .env (git-ignored); not needed for a dry run
```

## Run

```sh
.venv/bin/python agent/run.py --person 4561                       # one person, configs/default.json
.venv/bin/python agent/run.py --person 4561 --dry-run             # scripted fake model, no API key
.venv/bin/python agent/run.py --person 4561 --without find_places,search_evidence   # ablation
.venv/bin/python agent/run.py --person 4561 --model anthropic/claude-opus-5-5 --max-steps 20
```

`--person` is a pid with a file in `profiles/` (the 40 of eval40; rebuild them with
`.venv/bin/python agent/build_profiles.py`). Their walk, bike and transit trips are routed with `agent/routing`,
the router the agent uses, so each trip's times match its baseline route exactly; car trips keep the
synthetic diary's times. `bike_route` is given only to people
with a trip recorded as bike. `--without` switches off tools or tool groups (see Ablations below); only
`get_profile` and `final_answer` can't be switched off. `--config` takes a
name in `configs/` or a path to a JSON file.

## Ablations

`--without` also takes a tool group: `routing` (walk_route, transit_route, bike_route), `research` (search_evidence,
evidence_for_outcome) or `layers` (list_scores, score_route, compare_routes, segment_scores_near, find_places,
places_along_route). Only `get_profile` and `final_answer` can't be switched off.

```sh
.venv/bin/python agent/run.py --person 4561                         # everything
.venv/bin/python agent/run.py --person 4561 --without routing       # no routing
.venv/bin/python agent/run.py --person 4561 --without research      # no well-being research
.venv/bin/python agent/run.py --person 4561 --without layers        # no road scores and no places
```

The answer, its schema and the prompt follow the groups that are off, and `report.json` is the same for every run,
so runs compare directly:

- **No routing**: a suggestion describes its route (`"mode": "walk"` with `via` points, or `"mode": "transit"` with
  `board_stop` / `alight_stop`); after the run it is routed with the same router and added to `routes.json`; a
  route that can't be built makes the suggestion failed. On trips recorded as bike, `"mode": "bike"` with
  `via` points works the same way.
- **No layers**: `walk_route` and `bike_route` have no `prefer` / `avoid` (they route by the scores), stops are
  `{"name", "pt": [lat, lon], "minutes"}` and the report matches them to the nearest known place within 60 m
  (`given` keeps what the agent said).
- **No research**: evidence is `{"citation", "doi", "finding"}` from the model's own knowledge. The report marks each
  with the sweep paper it matches (DOI or title), or `sweep: null`, which means "not one of ours", not "made up".
  After the run, `agent/verify_citations.py` checks each one against Crossref (validation only, never a tool for the
  agent): `doi_ok`, `doi_other_paper` or `doi_not_found` for a given DOI, else `found` / `not_found` from a search on the
  citation text, with the matching or closest paper. Re-check an earlier run with
  `.venv/bin/python agent/verify_citations.py runs/<folder>`.

The dry run's scripted model calls the tools it has and submits one answer in the setup's format.
`.venv/bin/python -m agent.dry_run --set practice15 --person 400` measures hand-made answers instead (no model):
unusable suggestions come out as failed, not refused.

One submission, nothing enforced (since 12 Dec 2026): `final_answer` accepts any answer that matches its strict
JSON schema (sent with `strict: true` by `agent/model.py`, which also makes LiteLLM's "retry without strict" an
error) and only says "Submitted.". After the run `agent/checks.py measure` records each suggestion that can't be
used (route not built, unknown route/trip/place id, route made for another trip, only part of the trip, the
usual route by its streets and rides whatever its id, a second one for a trip, past `max_suggestions`) in
`failed_suggestions` with its reason, and measures the rest: `budget` (extra minutes incl. stops),
`fixed_times`, `places` (stops on the route and open when reached) and `evidence` (ids known).

Cost: each step's cost (LiteLLM's prices) is printed and logged in `trace.jsonl`; the run stops once the
total passes the config's `max_cost_usd` (status `cost_limit`).

A dry run uses the real `citydb` and `routing` modules with a scripted fake model instead of Claude
(`dry_run.py`): it tests the whole pipeline without an API key.

## Output

Each run writes `runs/<date>_<time>_<pid>_<config>[_without-...][_dry]/` (gitignored):

| File | What |
| --- | --- |
| `input.json` | profile, config, git commit, model, tools, baseline route ids, system prompt and task as sent |
| `trace.jsonl` | one line per step: new model input messages (all of them at step 1), model output and thinking summary, tool calls, observations, tokens, cost, time, error |
| `tool_calls.jsonl` | every tool call: name, arguments, full result, milliseconds, traceback if it failed |
| `routes.json` | every route made in the run (the baselines are r1..rN, one per trip) |
| `result.json`, `result.md` | status (`submitted`, `max_steps`, `cost_limit`, `error`, `interrupted`), the usable suggestions with their times, the `failed_suggestions` with reasons, the message to the person and run stats |
| `report.json` | deterministic, after a submitted run: per usable suggestion every check, times, stops with opening hours, all scores vs the baseline, minutes walked in the dark; `failed`: the suggestions that couldn't be used |

Everything is written even when the run stops early or crashes.

## Files

- `run.py`: the command line, the run folder, the trace callback and the result files.
- `tools/`: one smolagents `Tool` per file. `tools/__init__.py` has the shared `CityTool` (run context,
  JSON output, logging), small helpers, `REGISTRY` and `build_tools`.
- `tools/final_answer.py`: the answer tool, its strict schema per setup, and the route helpers `measure` uses.
- `checks.py`: after the run, which suggestions can't be used, and every check of the others (report.json).
- `model.py`: the LiteLLM model with strict tool use for `final_answer`.
- `prompts/system.md`: the agent's instructions, a Jinja template (tool list, budget, number of
  suggestions come from the run).
- `configs/default.json`: model, LiteLLM settings, step limit, tools, number of suggestions.
- `dry_run.py`: the scripted model for `--dry-run`.

## Adding a tool

1. Write `tools/<name>.py` with a `CityTool` subclass: `name`, `description` (what the model reads:
   what it does, when to use it, units, an example call), `inputs`, and `forward(...)` returning a dict
   or list. Use `self.ctx` for the profile, `ctx.db`/`ctx.con`, `ctx.routing` and `ctx.store`.
2. Import it in `tools/__init__.py` and add it to `REGISTRY`.
3. Add its name to the `tools` list of a config.
