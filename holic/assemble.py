"""Copy the holic front end + each sport's data into the combined site: SITE/holic/*, SITE/<sport>/holic/."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(site, sports):
    site = Path(site)
    (site / "holic").mkdir(parents=True, exist_ok=True)
    for f in ("holic.js", "holic.css"):
        shutil.copy(ROOT / "holic" / "web" / f, site / "holic" / f)
    for s in sports:
        src = ROOT / "output" / "holic" / s / "data"
        if not (src / "meta.json").exists():
            print("skip", s)
            continue
        dst = site / s / "holic"
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst / "data")
        shutil.copy(ROOT / "holic" / "web" / "index.html", dst / "index.html")
        print(s, sum(p.stat().st_size for p in (dst / "data").iterdir()) // 1024, "KB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:] or ["nhl", "cbb", "cfb", "soccer", "tennis"])
