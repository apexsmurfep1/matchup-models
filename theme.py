"""Inject the shared site theme (web/theme.css + web/theme.js) into every matchup page. Idempotent.
    python theme.py /home/user/site"""
import re, sys
from pathlib import Path
SITE = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
WEB = Path(__file__).parent / "web"
css, js = (WEB / "theme.css").read_text(), (WEB / "theme.js").read_text()
block = f'<!--theme--><style id="site-theme">\n{css}</style><script id="site-theme-js">\n{js}</script><!--/theme-->'
for sport in ("nfl", "nba", "cbb", "cfb", "nhl", "soccer", "tennis"):
    p = SITE / sport / "index.html"
    if not p.exists():
        continue
    s = p.read_text(encoding="utf-8")
    s = re.sub(r"<!--theme-->.*?<!--/theme-->", "", s, flags=re.S)
    i = s.lower().rfind("</head>")
    s = s[:i] + block + s[i:]
    p.write_text(s, encoding="utf-8")
    print("themed", p)
