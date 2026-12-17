# Extra charts and findings for the evaluation runs

Built by `build_eval40_extra.py` from the data inside `runs/eval40/compare-all-sessions.html`:

- `findings.html`: what the runs show, each point tagged with how sure we are.
- `eval40_extra_charts.html`: primary scores, every linked score on a common footing, trade-offs, papers.
- `../../runs/eval40/compare-all-sessions-plus.html`: the comparison page with those two added as tabs.

`eval40_asked.json` and `eval40_headroom.json` are inputs computed separately from the run files and the router
(`asked_eval40.py`, `headroom_eval40.py`). `asked_eval40.py` needs the tool-call logs, which are not published.

    .venv/bin/python agent/compare_sessions.py            # the comparison pages, from the run files
    .venv/bin/python docs/results/build_eval40_extra.py
    python3 -I docs/guide/build_guide.py
