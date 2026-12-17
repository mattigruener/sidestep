"""A scripted stand-in for the LLM, to test the whole pipeline without an API key (run.py --dry-run).

It calls a few tools on trip 0 (a greener walk, or a bus for a transit trip; tools that are switched off are
skipped) and submits one answer, once, in the shape final_answer's schema asks for in this setup.

    .venv/bin/python -m agent.dry_run --set practice15 --person 400

runs the test below instead: no model and no agent, it measures a hand-made answer for one person and shows that
a suggestion whose route can't be built, or that is the usual route, is recorded as failed, not refused.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path
from types import SimpleNamespace

from smolagents import ChatMessage, MessageRole, Model, TokenUsage
from smolagents.models import ChatMessageToolCall, ChatMessageToolCallFunction


class ScriptedModel(Model):
    def __init__(self):
        super().__init__(model_id="dry-run")
        self.step, self.profile, self.new_id, self.extra = 0, None, None, 0.0

    def generate(self, messages, stop_sequences=None, response_format=None, tools_to_call_from=None, **kwargs):
        last = text_of(messages[-1])
        if tools_to_call_from is None:  # smolagents asks for a summary after the step limit
            return reply("Dry run stopped at the step limit.", messages)
        if self.step == 1 and self.profile is None:
            self.profile = json.loads(last.split("Observation:\n", 1)[1])
        if m := re.search(r'"id":"(r\d+)".*?"extra_min":(-?[\d.]+)', last):
            self.new_id, self.extra = m.group(1), float(m.group(2))
        tools = {t.name: t for t in tools_to_call_from}
        while True:
            self.step += 1
            name, args = self.script(self.step, tools)
            if name in tools:
                return reply(f"Step {self.step}: calling {name}.", messages, name, args)

    def answer(self, schema):
        """One suggestion for trip 0 with exactly the fields final_answer's schema has in this setup."""
        t0 = (self.profile or {}).get("trips", [{}])[0]
        props = schema["properties"]["suggestions"]["items"]["properties"]
        s = {"trip_seq": 0, "change": "Walk the greener way.", "why": "dry run", "evidence": [], "stops": [],
             "when": "first trip", "caveats": "made up", "depart": t0.get("depart", "08:00")}
        if "route_id" in props:
            s["route_id"] = self.new_id
        else:
            s.update(mode="walk", via=[])
        if "scores" in props:
            s["scores"] = []
        if "route_id" in props and self.extra > 0 and t0.get("limits", {}).get("arrive_by"):
            h, m = map(int, t0["depart"].split(":"))          # leave earlier to keep the fixed arrival
            dep = h * 60 + m - math.ceil(self.extra) - 1
            s["depart"] = f"{dep // 60:02d}:{dep % 60:02d}"
        return {"suggestions": [s], "message": "Try the greener way tomorrow morning.",
                "considered": "greener walk on trip 0 only"}

    def script(self, n, tools):
        t0 = (self.profile or {}).get("trips", [{}])[0]
        base = t0.get("baseline_route_id", "r1")
        return {
            1: ("get_profile", {}),
            2: ("evidence_for_outcome", {}),
            3: ("sun_and_time", {}),
            4: ("transit_route", {"trip_seq": 0, "modes": ["bus"]}) if t0.get("mode") == "transit"
            else ("bike_route", {"trip_seq": 0, **prefer(tools, "bike_route", 3.0)}) if t0.get("mode") == "bike"
            else ("walk_route", {"trip_seq": 0, **prefer(tools, "walk_route", 1.0)}),
            5: ("places_along_route", {"route_id": self.new_id, "category": "rest"}),
            6: ("compare_routes", {"route_a": base, "route_b": self.new_id}),
        }.get(n, ("final_answer", self.answer(tools["final_answer"].parameters)))


def prefer(tools, name, weight):
    """Favour green if the tool can (without the data layers it can't, and the route is the usual one)."""
    return {"prefer": {"green": weight}} if name in tools and "prefer" in tools[name].inputs else {}


def text_of(msg):
    c = msg.content if isinstance(msg, ChatMessage) else msg["content"]
    return c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [])


def reply(text, messages, name=None, args=None):
    calls = [ChatMessageToolCall(ChatMessageToolCallFunction(args, name), f"call_{len(messages)}", "function")] if name else None
    n_in = sum(len(text_of(m)) for m in messages) // 4
    return ChatMessage(MessageRole.ASSISTANT, text, calls, token_usage=TokenUsage(n_in, len(text) // 4 + 20))


def test_failed_not_refused(profile, without_routing=True):
    """Measure a hand-made answer: one usable suggestion, one whose route can't be built, one that is the usual
    route, one past the limit. final_answer accepts it as it is; measure() records the bad ones as failed."""
    from agent import routing
    from agent.checks import measure
    from agent.citydb import query as db
    from agent.tools import GROUPS, build_tools

    root = Path(__file__).resolve().parent
    cfg = json.loads((root / "configs" / "default.json").read_text())
    if without_routing:
        cfg["tools"] = [t for t in cfg["tools"] if t not in GROUPS["routing"]]
    ctx = SimpleNamespace(profile=profile, config=cfg, db=db, con=db.connect(), routing=routing,
                          store=routing.RouteStore(), baselines={}, route_trip={}, result=None, log=None)
    for t in profile["trips"]:
        ctx.baselines[t["seq"]] = rid = ctx.store.add(routing.baseline(t))
        ctx.route_trip[rid] = t["seq"]
    fa = next(t for t in build_tools(cfg["tools"], ctx) if t.name == "final_answer")
    seqs = [t["seq"] for t in profile["trips"]]
    common = {"stops": [], "change": "c", "why": "w", "evidence": [], "scores": [], "when": "w", "caveats": "c",
              "depart": profile["trips"][0]["depart"]}
    if without_routing:      # a walk, a ride from a stop that doesn't exist, the usual route again, one too many
        sugg = [dict(common, trip_seq=seqs[0], mode="walk", via=[]),
                dict(common, trip_seq=seqs[1], mode="transit", via=[], board_stop="No Such Stop", alight_stop="Nowhere"),
                dict(common, trip_seq=99, mode="walk", via=[]),
                dict(common, trip_seq=seqs[0], mode="walk", via=[])]
        expect = {"route_not_built", "unknown_trip", "over_limit"}
    else:                    # the usual route by its id, a route id never made, a second suggestion for a trip
        sugg = [dict(common, trip_seq=seqs[0], route_id=ctx.baselines[seqs[0]]),
                dict(common, trip_seq=seqs[1], route_id="r999"),
                dict(common, trip_seq=seqs[1], route_id=ctx.baselines[seqs[1]])]
        expect = {"same_as_usual", "unknown_route", "duplicate_trip"}
    answer = {"suggestions": sugg, "message": "m", "considered": "c"}
    assert fa(**answer) == "Submitted.", "final_answer must accept any well-shaped answer"
    used, failed, _ = measure(ctx, ctx.result["suggestions"])
    print(f"{'without' if without_routing else 'with'} routing: used {[(s['trip_seq'], s['route_id'], s['extra_min']) for s in used]}")
    for f in failed:
        print(f"  failed: suggestion {f['index'] + 1}, trip {f['trip_seq']}: {f['kind']}: {f['reason']}")
    kinds = {f["kind"] for f in failed}
    assert expect <= kinds, (expect, kinds)
    bad = fa(suggestions="not a list", message="m", considered="c")
    assert "format_error" in bad, bad
    print(f"  a wrongly shaped answer: {bad[:110]}...")
    return used, failed


def test_bike(profile):
    """For someone who cycles to work and home: final_answer says the same whatever happens to the bike; measure()
    fails what strands it; the routing tools warn beforehand; without routing, a bike route is described by points."""
    from agent import routing
    from agent.checks import measure
    from agent.citydb import query as db
    from agent.tools import GROUPS, build_tools

    config = json.loads((Path(__file__).resolve().parent / "configs" / "default.json").read_text())

    def setup(prof, tools):
        ctx = SimpleNamespace(profile=prof, config=dict(config, tools=tools), db=db, con=db.connect(), routing=routing,
                              store=routing.RouteStore(), baselines={}, route_trip={}, result=None, log=None)
        for t in prof["trips"]:
            ctx.baselines[t["seq"]] = rid = ctx.store.add(routing.baseline(t))
            ctx.route_trip[rid] = t["seq"]
        return ctx, {t.name: t for t in build_tools(tools, ctx)}

    common = {"stops": [], "change": "c", "why": "w", "evidence": [], "scores": [], "when": "w", "caveats": "c",
              "depart": "08:00"}

    def submit(ctx, tools, *sugg):
        assert tools["final_answer"](suggestions=[dict(common, **s) for s in sugg], message="m", considered="c") == "Submitted."
        used, failed, _ = measure(ctx, ctx.result["suggestions"])
        return [s["trip_seq"] for s in used], [(f["trip_seq"], f["kind"]) for f in failed]

    ctx, tools = setup(profile, config["tools"])
    walks = [json.loads(tools["walk_route"](trip_seq=k)) for k in (0, 1)]
    bikes = [json.loads(tools["bike_route"](trip_seq=k, prefer={"green": 3})) for k in (0, 1)]
    assert "bike_note" in walks[0] and "bike_note" not in walks[1] and "bike_note" not in bikes[0]
    s = lambda r: {"trip_seq": r["trip_seq"], "route_id": r["id"]}                                     # noqa: E731
    assert submit(ctx, tools, s(walks[0])) == ([], [(0, "bike_left_behind")])
    assert submit(ctx, tools, s(walks[0]), s(bikes[1])) == ([1], [(0, "bike_left_behind")])
    assert submit(ctx, tools, s(walks[0]), s(walks[1])) == ([0, 1], [])
    assert submit(ctx, tools, s(walks[1])) == ([1], [])                                  # the bike stays at work
    assert submit(ctx, tools, s(bikes[0]), s(bikes[1])) == ([0, 1], [])
    same = json.loads(tools["bike_route"](trip_seq=0))
    assert submit(ctx, tools, s(same)) == ([], [(0, "same_as_usual")])

    car = dict(profile, trips=[dict(profile["trips"][0], mode="walk"), profile["trips"][1]])
    ctx2, tools2 = setup(car, config["tools"])                                  # cycles, but not on trip 0
    assert "error" in json.loads(tools2["bike_route"](trip_seq=0))
    t = car["trips"][0]
    rid = ctx2.store.add(routing.bike(t["from_pt"], t["to_pt"], depart_min=480))
    assert submit(ctx2, tools2, {"trip_seq": 0, "route_id": rid}) == ([], [(0, "mode_not_allowed")])

    ctx3, tools3 = setup(profile, [t for t in config["tools"] if t not in GROUPS["routing"]])
    assert "bike_route" not in tools3
    near = routing.bike(profile["trips"][0]["from_pt"], profile["trips"][0]["to_pt"], prefer={"green": 3}).legs[0]["coords"]
    by_bike = {"mode": "bike", "via": [near[len(near) // 2]]}                       # described like a walk, by points
    assert submit(ctx3, tools3, dict(by_bike, trip_seq=0), dict(by_bike, trip_seq=1)) == ([0, 1], [])
    assert submit(ctx3, tools3, {"trip_seq": 0, "mode": "bike", "via": []}) == ([], [(0, "same_as_usual")])
    assert submit(ctx3, tools3, {"trip_seq": 0, "mode": "walk", "via": []}) == ([], [(0, "bike_left_behind")])

    ctx4, tools4 = setup(car, [t for t in config["tools"] if t not in GROUPS["routing"]])   # cycles, but not on trip 0
    assert submit(ctx4, tools4, dict(by_bike, trip_seq=0)) == ([], [(0, "mode_not_allowed")])
    nobike = dict(profile, trips=[dict(t, mode="walk") for t in profile["trips"]])
    ctx5, tools5 = setup(nobike, [t for t in config["tools"] if t not in GROUPS["routing"]])
    got = tools5["final_answer"](suggestions=[dict(common, **by_bike, trip_seq=0)], message="m", considered="c")
    assert "format_error" in got and "not one of ['walk', 'transit']" in got
    print("bike: stranding fails but is not told, the tools warn, cycling only on bike trips, with or without routing")


def test_depart(profile):
    """`depart` is required, and a transit suggestion is timed by the ride it catches: ready at 12:15 means the train
    that arrives at the route's own time, not every leg moved to 12:15."""
    from agent import routing
    from agent.checks import evaluate
    from agent.tools import to_min
    from agent.tools.final_answer import answer_schema, make_route
    assert to_min('"08:50"') == to_min("08:50") == 530

    config = json.loads((Path(__file__).resolve().parent / "configs" / "default.json").read_text())
    for tools in (config["tools"], ["get_profile", "final_answer"]):
        item = answer_schema(SimpleNamespace(profile=profile, config=dict(config, tools=tools)))["properties"]["suggestions"]["items"]
        assert "depart" in item["required"], tools
        assert ("via" in item["required"]) == ("via" in item["properties"]), tools
    ctx = SimpleNamespace(profile=profile, config=dict(config, tools=["get_profile", "final_answer"]), con=None, routing=routing,
                          store=routing.RouteStore(), baselines={}, route_trip={})
    for ready, on_time in (("12:15", False), ("12:05", True)):
        s = {"trip_seq": 0, "mode": "transit", "board_stop": "Harvard", "alight_stop": "Kendall/MIT", "modes": ["subway"],
             "depart": ready, "stops": [], "evidence": []}
        make_route(ctx, s)
        checks, info = evaluate(ctx, s)
        r = ctx.store.get(s["route_id"])
        fixed = next(c for c in checks if c["check"] == "fixed_times")
        assert to_min(info["arrive"]) == round(r.arrive_min) and fixed["ok"] == on_time, (ready, info, fixed)
        print(f"  ready {ready}: leaves {info['depart']}, arrives {info['arrive']}: {'on time' if on_time else 'too late'}")


def test_far_station(profile):
    """Someone who walks 1.4 km to the Red Line is offered it, as named stop, as mode and among the general options."""
    from agent import routing
    from agent.tools import to_min

    t = profile["trips"][0]
    for kw in ({"alight_stop": "Harvard"}, {"modes": ["subway"]}, {}):
        opts = routing.transit_options(t["from_pt"], t["to_pt"], to_min(t["depart_planned"]), max_options=4, **kw)
        rides = [[(l["board_stop"], l["alight_stop"]) for l in r.legs if l["board_stop"]] for r in opts]
        assert [("Kendall/MIT", "Harvard")] in rides, (kw, rides)
    print("  a station 1.4 km from home is offered")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="practice15", choices=["practice15"])
    ap.add_argument("--person", default="400")
    a = ap.parse_args()
    prof = json.loads((Path(__file__).resolve().parent / f"profiles_{a.set}" / f"{a.person}.json").read_text())
    test_failed_not_refused(prof, without_routing=True)
    test_failed_not_refused(prof, without_routing=False)
    test_bike(json.loads((Path(__file__).resolve().parent / "profiles_practice15" / "13710.json").read_text()))
    test_depart(json.loads((Path(__file__).resolve().parent / "profiles_practice15" / "26789.json").read_text()))
    test_far_station(json.loads((Path(__file__).resolve().parent / "profiles_practice15" / "400.json").read_text()))
    print("ok: failed suggestions are recorded, not refused")
