"""Link docs/theme/sidestep.css (and the Inter font) at the end of <head> in each team page, idempotently.

Re-run after a page is rebuilt. --remove takes the links out again.
Usage: python3 -I docs/theme/apply_theme.py [--remove]
"""
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CSS = REPO / "docs/theme/sidestep.css"
PAGES = ["data/out/eval40/map_eval40.html"]   # the other pages were redesigned natively on this branch
MARK = re.compile(r"\n?<!-- sidestep-theme -->.*?<!-- /sidestep-theme -->", re.S)
FONT = "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"

for rel in PAGES:
    page = REPO / rel
    if not page.exists():
        print("skip (not built):", rel); continue
    html = MARK.sub("", page.read_text())
    if "--remove" not in sys.argv:
        href = os.path.relpath(CSS, page.parent)
        block = (f'\n<!-- sidestep-theme --><link rel="stylesheet" href="{FONT}">'
                 f'<link rel="stylesheet" href="{href}"><!-- /sidestep-theme -->')
        html = html.replace("</head>", block + "\n</head>", 1)
    page.write_text(html)
    print(("unthemed: " if "--remove" in sys.argv else "themed: ") + rel)
