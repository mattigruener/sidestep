"""Where the eval40 scripts read and write. All generated files go to data/out/eval40/
(git-ignored, like the rest of data/); only code, templates and the 40-person list live here."""
from pathlib import Path

HERE = Path(__file__).parent              # eval40/ (code, templates, sample40.csv)
REPO = HERE.parent                        # repository root
RAW = REPO / "data/raw"                   # inputs downloaded by synth/fetch.py
SYN = REPO / "data/out/synth"             # outputs of the synth/ pipeline
OUT = REPO / "data/out/eval40"            # everything these scripts build
ENV = REPO / ".env"                       # GOOGLE_MAPS_API_KEY=... (git-ignored)
OUT.mkdir(parents=True, exist_ok=True)
