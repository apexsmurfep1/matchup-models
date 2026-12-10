"""
Multi-sport matchup builder (CFB, NHL, Soccer, Tennis) on the shared results-based engine.

    python fetch.py nhl                 # refresh ESPN data first (see fetch.py)
    python build.py build nhl           # today's slate -> output/nhl/index.html + matchups.json
    python build.py build cfb --date 2026-12-19
    python build.py validate nhl        # out-of-sample backtest -> data/<sport>/validation.json
    python build.py build all

Each page is self-contained (data embedded), same as the NFL / NBA / CBB pages.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent
SPORTS = ["cfb", "nhl", "soccer", "tennis"]


def clean(o):
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else round(float(o), 4)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if hasattr(o, "item"):
        return o.item()
    return o


def write(sport: str, data: dict, out_dir: Path) -> Path:
    out = out_dir / sport
    out.mkdir(parents=True, exist_ok=True)
    js = json.dumps(clean(data))
    (out / "matchups.json").write_text(js, encoding="utf-8")
    html = (ROOT / "web" / "template.html").read_text(encoding="utf-8")
    (out / "index.html").write_text(html.replace("/*__DATA__*/null", js.replace("</", "<\\/")), encoding="utf-8")
    return out / "index.html"


def build(sport: str, date: str, out_dir: Path, sims=None, pairs=None):
    t = time.time()
    mod = importlib.import_module(f"sports.{sport}")
    data = mod.build_payload(date, n_sims=sims, n_pairs=pairs)
    vf = ROOT / "data" / sport / "validation.json"
    if vf.exists():
        data["meta"]["validation"] = json.loads(vf.read_text())
    data["meta"]["generated"] = dt.datetime.now().isoformat(timespec="minutes")
    p = write(sport, data, out_dir)
    print(f"{sport}: {len(data['games'])} games -> {p} ({time.time() - t:.0f}s)")
    return p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["build", "validate"])
    ap.add_argument("sport", choices=SPORTS + ["all"])
    ap.add_argument("--date", default=dt.date.today().isoformat())
    ap.add_argument("--out", default=str(ROOT / "output"))
    ap.add_argument("--sims", type=int)
    ap.add_argument("--pairs", type=int)
    a = ap.parse_args()
    for s in (SPORTS if a.sport == "all" else [a.sport]):
        if a.cmd == "build":
            build(s, a.date, Path(a.out), a.sims, a.pairs)
        else:
            mod = importlib.import_module(f"sports.{s}")
            v = mod.validate()
            (ROOT / "data" / s).mkdir(parents=True, exist_ok=True)
            (ROOT / "data" / s / "validation.json").write_text(json.dumps(v, indent=1))
            print(s, v)


if __name__ == "__main__":
    main()
