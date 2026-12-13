"""Unified player props page (site/props/index.html), phase 1.
Reads each sport's prop projections (holic pipelines + NBAholic), recalibrates P(over) per prop type
from its walk-forward backtest bins, compares with the sportsbook's no-vig price and ranks the edges.
    python props.py SITE_DIR"""
import datetime as dt, json, sys
from pathlib import Path

SITE = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
HERE = Path(__file__).parent
SPORTS = [("nfl", "NFL", "nfl/props/data"), ("nba", "NBA", "nba/model/data"), ("cbb", "CBB", "cbb/holic/data"), ("nhl", "NHL", "nhl/holic/data"),
          ("soccer", "Soccer", "soccer/holic/data"), ("cfb", "CFB", "cfb/holic/data")]


def load(p):
    try:
        return json.loads((SITE / p).read_text(encoding="utf-8"))
    except Exception:
        return None


def implied(o):
    return None if o is None else (-o / (-o + 100) if o < 0 else 100 / (o + 100))


def calibrator(bins):
    """Piecewise-linear map predicted -> actual from backtest bins (pool-adjacent-violators for monotonicity)."""
    pts = [(b["p"], b["a"], b.get("n", 0)) for b in bins or [] if b.get("n", 0) >= 150]
    pts = sorted(p for p in pts if p[0] is not None)
    if len(pts) < 3:
        return None, 0
    blocks = [[x, y, n] for x, y, n in pts]
    i = 0
    while i < len(blocks) - 1:                       # PAV on actual rates, weighted by n
        if blocks[i][1] > blocks[i + 1][1]:
            a, b = blocks[i], blocks[i + 1]
            n = a[2] + b[2]
            blocks[i] = [(a[0] * a[2] + b[0] * b[2]) / n, (a[1] * a[2] + b[1] * b[2]) / n, n]
            del blocks[i + 1]
            i = max(i - 1, 0)
        else:
            i += 1
    xs, ys = [b[0] for b in blocks], [b[1] for b in blocks]
    drift = max(abs(x - y) for x, y, _ in pts)

    def f(p):
        if p <= xs[0]:
            return max(0.01, p + (ys[0] - xs[0]))
        if p >= xs[-1]:
            return min(0.99, p + (ys[-1] - xs[-1]))
        for k in range(len(xs) - 1):
            if xs[k] <= p <= xs[k + 1]:
                t = (p - xs[k]) / ((xs[k + 1] - xs[k]) or 1)
                return ys[k] + t * (ys[k + 1] - ys[k])
        return p
    return f, drift


COMBO = {"PRA": ["PTS", "REB", "AST"], "PR": ["PTS", "REB"], "PA": ["PTS", "AST"], "RA": ["REB", "AST"], "SB": ["STL", "BLK"]}


def backtest_table(bt, nba=False):
    out = {}
    for s in (bt or {}).get("stats", []):
        key = s["stat"]
        if nba:
            out[key] = {"label": s.get("label", key), "n": bt.get("games"), "mae": s.get("mae_model"), "mae_base": s.get("mae_season_avg"),
                        "acc": s.get("pick_acc_vs_avg_line"), "calib": [{"p": b["p"], "a": b["actual"], "n": b["n"]} for b in s.get("calibration", [])]}
        else:
            out[key] = {"label": s.get("label", key), "n": s.get("n"), "mae": s.get("mae"), "mae_base": s.get("mae_season"),
                        "brier": s.get("brier"), "brier_base": s.get("brier_season"),
                        "calib": [{"p": b["predicted"], "a": b["actual"], "n": b["n"]} for b in s.get("calibration", [])]}
    return out


def quality(gp, role):
    if gp is None:
        return "OK"
    if gp >= 15 and (role or 1) >= 0.85:
        return "Solid"
    if gp >= 8 and (role or 1) >= 0.6:
        return "OK"
    return "Thin"


def row(sport, label, p_model, line, over, under, book, base, cal, stat_label, last10, season, l10, why):
    p_cal = cal(p_model) if cal else p_model
    io, iu = implied(over), implied(under)
    if io is not None and iu is not None:
        bo, bu, two = io / (io + iu), iu / (io + iu), True
    elif io is not None:
        bo, bu, two = io, None, False                  # one-sided (anytime) price: still carries the vig
    else:
        return None
    eo = p_cal - bo
    eu = (1 - p_cal) - bu if bu is not None else None
    side = "Over" if eu is None or eo >= eu else "Under"
    edge = eo if side == "Over" else eu
    hits = sum(1 for v in last10 or [] if v > line) if last10 else None
    return {**base, "sport": sport, "sl": label, "prop": stat_label, "line": line, "side": side, "price": over if side == "Over" else under,
            "p": round(p_cal if side == "Over" else 1 - p_cal, 4), "p_raw": round(p_model if side == "Over" else 1 - p_model, 4),
            "book_p": round(bo if side == "Over" else bu, 4), "edge": round(edge, 4), "two_sided": two, "book": book,
            "last10": last10, "season": season, "l10": l10, "hits": hits, "why": why}


def build():
    out = {"built": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "sports": []}
    for key, label, d in SPORTS:
        pr, bt = load(f"{d}/props.json"), load(f"{d}/props_backtest.json")
        if not pr:
            continue
        nba = key == "nba"
        table = backtest_table(bt, nba)
        cals = {k: calibrator(v["calib"]) for k, v in table.items()}
        meta = load(f"{d}/meta.json") or {}
        teams = meta.get("teams") or {}
        ab = lambda t: (teams.get(str(t)) or {}).get("abbr", t)
        rows, today = [], dt.date.today().isoformat()
        if nba:
            labels = pr.get("labels", {})
            for p in pr.get("players", []):
                if p.get("p_out", 0) >= 0.5:
                    continue
                gp = (p.get("season") or {}).get("GP")
                role = (p.get("proj_min") or 0) / ((p.get("season") or {}).get("MIN") or p.get("proj_min") or 1)
                recent = p.get("recent") or []
                for st, ln in (p.get("lines") or {}).items():
                    if ln.get("p_over") is None or ln.get("line") is None:
                        continue
                    parts = COMBO.get(st, [st])
                    l10 = [sum(g[c] for c in parts) for g in recent[-10:] if all(g.get(c) is not None for c in parts)] or None
                    sea = p.get("season") or {}
                    sea_v = round(sum(sea[c] for c in parts), 1) if all(c in sea for c in parts) else None
                    why = []
                    if role >= 1.12:
                        why.append(f"minutes up to {p['proj_min']:.0f} from {(p.get('season') or {}).get('MIN', 0):.0f}")
                    if (p.get("teammates_out_value") or 0) >= 4:
                        why.append("key teammates out")
                    op = (p.get("opp_pos") or {}).get(st)
                    if op and abs(op - 1) >= 0.06:
                        why.append(f"{p['opp']} allows {abs(op - 1) * 100:.0f}% {'more' if op > 1 else 'less'} to {p['pos']}s")
                    base = {"date": p["date"], "game": f"{p['opp']} at {p['team']}" if p.get("home") else f"{p['team']} at {p['opp']}", "player": p["player"],
                            "team": p["team"], "opp": p["opp"], "pos": p.get("pos"), "proj": round(p["proj"].get(st, 0), 2), "gp": gp,
                            "role": round(role, 2), "q": quality(gp, role), "min": p.get("proj_min")}
                    r = row(key, label, ln["p_over"], ln["line"], ln.get("over"), ln.get("under"), "DraftKings", base, cals.get(st, (None, 0))[0],
                            labels.get(st, st), l10, sea_v, round(sum(l10) / len(l10), 1) if l10 else None, why)
                    if r:
                        rows.append(r)
        else:
            stats = pr.get("stats") or {}
            for p in pr.get("players", []):
                if (p.get("status") or "").lower() in ("out", "injured reserve"):
                    continue
                gp, role = p.get("gp"), (p.get("exp_min") or 0) / (p.get("season_min") or p.get("exp_min") or 1)
                for st, m in (p.get("markets") or {}).items():
                    ln = m.get("line")
                    if not ln or ln.get("p_over") is None:
                        continue
                    why = []
                    if m.get("flag"):
                        why.append("the book's line is far from this player's per-game history, which usually means a role change the model can't see yet")
                    if role >= 1.12:
                        why.append("role up vs season average")
                    if m.get("dvp") and abs(m["dvp"] - 1) >= 0.08 and m["dvp"] < 3:
                        why.append(f"{ab(p['opp'])} allows {abs(m['dvp'] - 1) * 100:.0f}% {'more' if m['dvp'] > 1 else 'less'} to {p.get('pos')}s")
                    base = {"date": p["date"], "game": f"{ab(p['opp'])} at {ab(p['team'])}" if p.get("home") else f"{ab(p['team'])} at {ab(p['opp'])}",
                            "player": p["name"], "team": ab(p["team"]), "opp": ab(p["opp"]), "pos": p.get("pos"), "proj": m.get("proj"), "gp": gp,
                            "role": round(role, 2), "q": "Thin" if m.get("flag") else quality(gp, role), "min": p.get("exp_min"), "alt": m.get("alt")}
                    r = row(key, label, ln["p_over"], ln["line"], ln.get("over"), ln.get("under"), ln.get("book") or "DraftKings", base,
                            cals.get(st.split("@")[0], (None, 0))[0], stats.get(st, st), m.get("last10"), m.get("season"), m.get("l10"), why)
                    if r:
                        rows.append(r)
        dates = sorted({r["date"] for r in rows if r["date"] >= today}) or sorted({r["date"] for r in rows})[-1:]
        rows = [r for r in rows if r["date"] in dates[:2]]
        rows.sort(key=lambda r: -r["edge"])
        health = [{"stat": k, **v, "drift": round(cals[k][1], 3) if cals.get(k) and cals[k][0] else None} for k, v in table.items()]
        out["sports"].append({"key": key, "label": label, "rows": rows, "dates": dates[:2], "health": health,
                              "updated": (meta.get("updated_utc") or pr.get("updated_utc"))})
        print(f"props: {label} {len(rows)} lined props on {dates[:2]}")
    return out


if __name__ == "__main__":
    data = build()
    tpl = (HERE / "web" / "props.html").read_text(encoding="utf-8")
    (SITE / "props").mkdir(parents=True, exist_ok=True)
    (SITE / "props" / "index.html").write_text(tpl.replace("/*__PROPS__*/null", json.dumps(data).replace("</", "<\\/")), encoding="utf-8")
