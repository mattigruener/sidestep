"""Run the detour agent for one person: one profile in, one run folder out (PRD §8).

    .venv/bin/python agent/run.py --person 4561
    .venv/bin/python agent/run.py --person 4561 --without find_places,search_evidence
    .venv/bin/python agent/run.py --person 4561 --only routing,sun_and_time   # the core tools plus these
    .venv/bin/python agent/run.py --person 4561 --dry-run          # scripted model, no API key needed
"""

from __future__ import annotations

import argparse
import importlib.resources
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import jinja2
import yaml
from smolagents import ToolCallingAgent
from smolagents.utils import make_json_serializable

AGENT = Path(__file__).resolve().parent
ROOT = AGENT.parent
sys.path.insert(0, str(ROOT))

from agent.tools import CORE, GROUPS, build_tools, has, has_bike  # noqa: E402
from agent.tools.final_answer import can_bike, format_check  # noqa: E402


def load_env(path=ROOT / ".env"):
    """KEY=value lines of the repo's git-ignored .env into the environment (a variable already set wins)."""
    if path.exists():
        for line in path.read_text().splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and k and not k.startswith("#"):
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def main():
    load_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--person", required=True, help="pid, e.g. 4561 (agent/profiles/<pid>.json)")
    ap.add_argument("--set", default="eval40", choices=["eval40", "practice15"],
                    help="profile set: eval40 (agent/profiles/) or practice15 (agent/profiles_practice15/)")
    ap.add_argument("--config", default="default", help="name in agent/configs/ or a path")
    ap.add_argument("--batch", default="", help="subfolder of the set's runs folder to write to, e.g. 2026-12-11_budgets")
    ap.add_argument("--without", default="", help="comma-separated tools or groups to switch off: "
                    + "; ".join(f"{g} = {', '.join(ts)}" for g, ts in GROUPS.items()))
    ap.add_argument("--model", help="override the config's model, e.g. anthropic/claude-opus-5-5")
    ap.add_argument("--only", default="", help="comma-separated tools or groups to keep, all others off "
                    "(get_profile and final_answer always stay); the opposite of --without")
    ap.add_argument("--max-steps", type=int)
    ap.add_argument("--dry-run", action="store_true", help="scripted fake model instead of Claude (no API key needed)")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    cfg_path = Path(a.config) if a.config.endswith(".json") else AGENT / "configs" / f"{a.config}.json"
    cfg = json.loads(cfg_path.read_text())
    off = [t for t in a.without.split(",") if t]
    only = [t for t in a.only.split(",") if t]
    if only and off:
        sys.exit("give --without or --only, not both")
    if only:
        keep = {t for o in only for t in GROUPS.get(o, [o])}
        unknown = keep - set(cfg["tools"]) - set(CORE)
        if unknown:
            sys.exit(f"not tools or groups of this config: {sorted(unknown)}; groups: {', '.join(GROUPS)}")
        off = [g for g, ts in GROUPS.items() if not set(ts) & keep] + \
              [t for t in cfg["tools"] if t not in keep and t not in CORE and not any(t in ts for ts in GROUPS.values())]
        off_partial = [t for g, ts in GROUPS.items() if set(ts) & keep for t in ts if t not in keep]
        off += off_partial
    if set(off) & set(CORE):
        sys.exit(f"core tools can't be switched off: {sorted(set(off) & set(CORE))}")
    off_tools = {t for o in off for t in GROUPS.get(o, [o])}
    cfg["tools"] = [t for t in cfg["tools"] if t not in off_tools]
    cfg["model"] = "dry-run" if a.dry_run else (a.model or cfg["model"])
    if not a.dry_run and cfg["model"].startswith("anthropic/") and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("no ANTHROPIC_API_KEY: export it or put ANTHROPIC_API_KEY=... in .env at the repo root")
    cfg["max_steps"] = a.max_steps or cfg["max_steps"]
    profiles = AGENT / ("profiles" if a.set == "eval40" else f"profiles_{a.set}")
    profile = json.loads((profiles / f"{a.person}.json").read_text())

    tag = (cfg["name"] + ("_only-" + "-".join(only) if only else "_without-" + "-".join(off) if off else "")
           + ("_" + a.model.split("/")[-1] if a.model and not a.dry_run else "") + ("_dry" if a.dry_run else ""))
    run_dir = (ROOT / "runs" / a.set / a.batch
               / f"{datetime.now():%Y-%m-%d_%H%M%S}_{a.person}_{tag}")
    run(profile, cfg, run_dir, a.dry_run, a.quiet)


def run(profile, cfg, run_dir, dry_run=False, quiet=False):
    from agent import routing
    from agent.citydb import query as db
    cfg = dict(cfg)
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"run folder: {run_dir}")
    ctx = SimpleNamespace(profile=profile, config=cfg, db=db, con=db.connect(), routing=routing,
                          store=routing.RouteStore(), baselines={}, route_trip={}, result=None, cost=[0.0, False],
                          log=open(run_dir / "tool_calls.jsonl", "a"))
    # Baselines: the trips as made now, r1..rN in trip order.
    baseline_errors = {}
    for t in profile["trips"]:
        try:
            ctx.baselines[t["seq"]] = rid = ctx.store.add(routing.baseline(t))
            ctx.route_trip[rid] = t["seq"]
        except Exception as e:
            baseline_errors[t["seq"]] = f"{type(e).__name__}: {e}"

    tools = build_tools(cfg["tools"], ctx)
    names = [t.name for t in tools]
    prompt = jinja2.Template((AGENT / "prompts" / cfg["prompt"]).read_text()).render(
        tools=tools, names=names, routing=has(ctx, "routing"), layers=has(ctx, "layers"), research=has(ctx, "research"),
        bike=has_bike(ctx), can_bike=can_bike(ctx),
        budget=profile["detour_budget_min"], max_suggestions=cfg["max_suggestions"],
        min_suggestions=cfg["min_suggestions"], max_steps=cfg["max_steps"],
        baselines=", ".join(f"trip {s} = {r}" for s, r in ctx.baselines.items()) or "none")
    task = (f"Suggest detours for person {profile['pid']} ({profile['name']}). Start with get_profile."
            + (f" No baseline route could be made for trips {sorted(baseline_errors)}: compare with their "
               f"recorded minutes instead." if baseline_errors else ""))

    if dry_run:
        from agent.dry_run import ScriptedModel
        model = ScriptedModel()
    else:
        # tool_choice=None: Claude chooses (auto). smolagents' default 'required' is rejected by Sonnet 5.5.
        # StrictToolModel sends final_answer with strict: true and makes any dropping of strict an error.
        from agent.model import StrictToolModel
        model = StrictToolModel(model_id=cfg["model"], tool_choice=None, **cfg.get("model_kwargs", {}))

    # smolagents' own tool-calling templates, with our prompt as the whole system prompt.
    templates = yaml.safe_load(importlib.resources.files("smolagents.prompts").joinpath("toolcalling_agent.yaml").read_text())
    templates["system_prompt"] = "{{ custom_instructions }}"
    trace = open(run_dir / "trace.jsonl", "a")
    agent = ToolCallingAgent(tools=tools, model=model, prompt_templates=templates, instructions=prompt,
                             max_steps=cfg["max_steps"], step_callbacks=[tracer(trace, ctx, cfg.get("max_cost_usd"))],
                             final_answer_checks=[format_check], verbosity_level=0 if quiet else 1)

    write(run_dir / "input.json", {"profile": profile, "config": cfg, "git_commit": git_commit(), "model": cfg["model"],
                                   "tools": names, "baselines": ctx.baselines,
                                   "baseline_errors": baseline_errors, "system_prompt": prompt, "task": task})
    t0, status, error = time.time(), "error", None
    try:
        agent.run(task)
        status = "submitted" if ctx.result else "cost_limit" if ctx.cost[1] else "max_steps"
    except KeyboardInterrupt:
        status = "interrupted"
    except Exception:
        error = traceback.format_exc()
        status = "cost_limit" if ctx.cost[1] else "error"
        print(error, file=sys.stderr)
    finally:
        ctx.log.close()
        trace.close()
        # The answer is measured only now: routes built (no routing), unusable suggestions recorded as failed.
        measured = None
        if ctx.result:
            try:
                from agent.checks import measure
                measured = measure(ctx, ctx.result["suggestions"])
            except Exception:
                error = (error or "") + "measuring the answer failed:\n" + traceback.format_exc()
                print(error, file=sys.stderr)
        write(run_dir / "routes.json", [dict(r, trip_seq=ctx.route_trip.get(r["id"]))
                                        for r in json.loads(ctx.store.to_json())])
        result = {"status": status, "pid": profile["pid"], "config": cfg["name"], "model": cfg["model"],
                  **({"suggestions": measured[0], "failed_suggestions": measured[1], "message": ctx.result["message"],
                      "considered": ctx.result["considered"]} if measured else {}),
                  "stats": stats(agent, run_dir, time.time() - t0), "error": error}
        write(run_dir / "result.json", result)
        if measured:
            from agent.checks import report
            write(run_dir / "report.json", report(ctx, measured[0], failed=measured[1], entries=measured[2]))
            from agent.verify_citations import verify_report     # validation only, after the run
            verify_report(run_dir)
        (run_dir / "result.md").write_text(markdown(result, profile))
        try:
            from agent.view_run import review
            review(run_dir)                                   # review.html; a page failure never breaks a run
        except Exception as e:
            print(f"review page failed: {e}", file=sys.stderr)
        print(f"{status}: {len(result.get('suggestions', []))} suggestions used, "
              f"{len(result.get('failed_suggestions', []))} failed, {result['stats']}")
    return result


def tracer(f, ctx, max_cost):
    """Step callback: one line per step in trace.jsonl (model input in full at step 1, then only new
    messages). Keeps the running cost in ctx.cost and stops the agent once it passes max_cost (USD)."""
    seen = [0]

    def on_step(step, agent=None):
        msgs = step.model_input_messages or []
        out = step.model_output_message
        raw = getattr(out, "raw", None)
        try:
            import litellm
            cost = litellm.completion_cost(completion_response=raw) if raw is not None else 0.0
        except Exception:
            cost = None                                   # model without a price in LiteLLM: reported as unknown
        ctx.cost[0] += cost or 0.0
        print(f"step {step.step_number}: ${cost or 0:.4f}, total ${ctx.cost[0]:.4f}", file=sys.stderr)
        if max_cost and ctx.cost[0] > max_cost and agent is not None:
            ctx.cost[1] = True
            agent.interrupt()
        f.write(json.dumps(make_json_serializable({
            "step": step.step_number,
            "start": step.timing.start_time, "seconds": step.timing.duration,
            "input_new": [m.dict() for m in msgs[seen[0]:]],
            "output": {"content": out.content, "reasoning": reasoning(raw),
                       "tool_calls": [c.dict() if hasattr(c, "dict") else str(c) for c in out.tool_calls or []],
                       "usage": raw.usage.model_dump() if hasattr(raw, "usage") else None} if out else None,
            "tool_calls": [c.dict() for c in step.tool_calls or []],
            "observations": step.observations,
            "tokens": step.token_usage.dict() if step.token_usage else None,
            "cost_usd": cost, "cost_total_usd": round(ctx.cost[0], 4),
            "error": str(step.error) if step.error else None,
            # a final_answer that didn't match its schema (the only answer ever bounced back; never with strict)
            "format_error": bool(step.error) and any(getattr(c, "name", None) == "final_answer"
                                                     for c in step.tool_calls or []),
            "final": step.is_final_answer,
        }), default=str) + "\n")
        f.flush()
        seen[0] = len(msgs)
    return on_step


def reasoning(raw):
    """The thinking summary LiteLLM returns next to the answer, if any."""
    try:
        return raw.choices[0].message.reasoning_content
    except Exception:
        return None


def stats(agent, run_dir, seconds):
    steps = [json.loads(line) for line in open(run_dir / "trace.jsonl")]
    calls = sum(1 for _ in open(run_dir / "tool_calls.jsonl"))
    tok = agent.monitor.get_total_token_counts()
    costs = [s["cost_usd"] for s in steps]
    return {"steps": len(steps), "tool_calls": calls, "input_tokens": tok.input_tokens, "output_tokens": tok.output_tokens,
            "cost_usd": None if None in costs else round(sum(costs), 4), "seconds": round(seconds, 1)}


def markdown(r, profile):
    lines = [f"# {profile['name']} ({r['pid']}): {profile['outcome']['outcome']}", "",
             f"Status **{r['status']}**, config `{r['config']}`, model `{r['model']}`. "
             + ", ".join(f"{k} {v}" for k, v in r["stats"].items()), ""]
    if r.get("message"):
        lines += ["## Message to them", "", r["message"], ""]
    for s in r.get("suggestions", []):
        lines += [f"## Trip {s['trip_seq']}: {s.get('when', '')}", "",
                  f"**{s['change']}** (route {s['route_id']} instead of {s.get('baseline_route_id')}, "
                  f"{s['extra_min']:+} min, leave {s.get('depart')}, arrive {s.get('arrive')})", "",
                  f"Why: {s['why']}", ""]
        if s.get("places"):
            lines += ["Stops: " + "; ".join(f"{p['name'] or p['id']} at {p['at']} for {p['stop_min']:g} min "
                                            f"(hours {p['hours'] or 'unknown'}, {p['hours_source']})" for p in s["places"]), ""]
        if s.get("scores"):
            lines += ["Scores: " + ", ".join(f"{k} {v[0]} → {v[1]}" for k, v in s["scores"].items()), ""]
        ev = [e if isinstance(e, str) else e.get("citation", str(e)) for e in s.get("evidence") or []]
        lines += [f"Evidence: {'; '.join(ev) or 'none'}", "", f"Caveats: {s.get('caveats', '')}", ""]
    if r.get("failed_suggestions"):
        lines += ["## Suggestions that couldn't be used", ""] + [
            f"- Suggestion {f['index'] + 1} (trip {f.get('trip_seq')}): {f['kind']}, {f['reason']}"
            for f in r["failed_suggestions"]] + [""]
    if r.get("considered"):
        lines += ["## Also considered", "", r["considered"], ""]
    if r.get("error"):
        lines += ["## Error", "", "```", r["error"], "```", ""]
    return "\n".join(lines)


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + "\n")


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except Exception:
        return None


if __name__ == "__main__":
    main()
