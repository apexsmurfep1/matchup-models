"""
End-to-end run for one sport: box scores -> features -> backtest -> train -> predict -> props -> site JSON.

    python -m holic.pipeline nhl|cbb|cfb|soccer [--skip-backtest]
"""
from __future__ import annotations

import base64
import json
import sys
import os
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from scipy.stats import norm

from . import box, build, model, props, propsrun, proplines
from .config import CFG, CURRENT_SEASON, out_dir, set_sport, work_dir

TEAM_COLS = {
    "cbb": [("ortg", "ORtg", 1, 1), ("drtg", "DRtg", 1, 1), ("net", "Net", 1, 1), ("pace", "Pace", 1, 1),
            ("efg", "eFG%", 100, 1), ("tov_pct", "TOV%", 100, 1), ("orb_pct", "ORB%", 100, 1), ("ftr", "FT rate", 100, 1),
            ("opp_efg", "Opp eFG%", 100, 1), ("fg3a_rate", "3PA rate", 100, 1)],
    "nhl": [("ortg", "GF/GP", 1, 2), ("drtg", "GA/GP", 1, 2), ("net", "Goal diff/GP", 1, 2), ("sog_share", "Shot share", 100, 1),
            ("sh_pct", "Shooting %", 100, 1), ("sv_pct", "Save %", 100, 1), ("pp_pct", "PP%", 100, 1), ("pk_pct", "PK%", 100, 1),
            ("fo_pct", "Faceoff %", 100, 1)],
    "cfb": [("ortg", "Pts/G", 1, 1), ("drtg", "Opp pts/G", 1, 1), ("net", "Margin", 1, 1), ("ypp", "Yds/play", 1, 2),
            ("opp_ypp", "Opp yds/play", 1, 2), ("to_margin", "TO margin/G", 1, 2), ("third_pct", "3rd down %", 100, 1),
            ("pass_rate", "Pass rate", 100, 1)],
    "soccer": [("ortg", "GF/GP", 1, 2), ("drtg", "GA/GP", 1, 2), ("net", "GD/GP", 1, 2), ("sot_share", "SoT share", 100, 1),
               ("shots", "Shots", 1, 1), ("shots_a", "Shots against", 1, 1), ("conv", "Goals/SoT", 100, 1),
               ("poss", "Possession", 100, 1)],
}
FACTOR_STATS = {"cbb": [("efg", "eFG%", 100), ("tov_pct", "TOV%", 100), ("orb_pct", "ORB%", 100)],
                "nhl": [("sog_share", "Shot share", 100), ("sv_pct", "Save %", 100), ("pp_pct", "PP%", 100)],
                "cfb": [("ypp", "Yds/play", 1), ("opp_ypp", "Opp yds/play", 1), ("to_margin", "TO margin", 1)],
                "soccer": [("sot_share", "SoT share", 100), ("shots", "Shots", 1), ("conv", "Goals/SoT", 100)]}


def _r(x, n=1):
    try:
        if x is None or (isinstance(x, float) and np.isnan(x)) or pd.isna(x):
            return None
    except Exception:
        pass
    return round(float(x), n)


def _write(sport, name, obj):
    (out_dir(sport) / name).write_text(json.dumps(obj, default=str, separators=(",", ":")))


def implied(*mls):
    ps = []
    for m in mls:
        if m is None or pd.isna(m):
            return None
        m = float(m)
        ps.append(100 / (m + 100) if m > 0 else -m / (-m + 100))
    s = sum(ps)
    return [p / s for p in ps] if s > 0 else None


# ----------------------------------------------------------------------------- teams
def _vs_cbb(g):
    """Season stat line for the Team ratings "Vs" comparison (totals-based ratios)."""
    S = lambda c: float(g[c].sum()) if c in g else float("nan")
    n = max(len(g), 1)
    div = lambda a, b: a / b if b else float("nan")
    poss = float(g["pace"].sum()) if "pace" in g else float("nan")
    out = {"ppg": S("pts") / n, "opp_ppg": S("opp_pts") / n, "margin": S("margin") / n,
           "fg_pct": 100 * div(S("FGM"), S("FGA")), "fg3_pct": 100 * div(S("FG3M"), S("FG3A")), "ft_pct": 100 * div(S("FTM"), S("FTA")),
           "fg3m": S("FG3M") / n, "fta": S("FTA") / n, "reb": (S("OREB") + S("DREB")) / n, "ast": S("AST") / n,
           "ast_rate": 100 * div(S("AST"), S("FGM")), "tov": S("TOV") / n, "stl": S("STL") / n, "blk": S("BLK") / n,
           "drb_pct": 100 * div(S("DREB"), S("DREB") + S("OPP_OREB")), "opp_fg_pct": 100 * div(S("OPP_FGM"), S("OPP_FGA")),
           "opp_fg3_pct": 100 * div(S("OPP_FG3M"), S("OPP_FG3A")), "opp_tov_pct": 100 * div(S("OPP_TOV"), poss),
           "opp_ftr": 100 * div(S("OPP_FTM"), S("OPP_FGA")), "opp_reb": (S("OPP_OREB") + S("OPP_DREB")) / n,
           "home": f"{int(((g['HOME'] == 1) & (g['margin'] > 0)).sum())}-{int(((g['HOME'] == 1) & (g['margin'] < 0)).sum())}" if "HOME" in g else None,
           "away": f"{int(((g['HOME'] == 0) & (g['margin'] > 0)).sum())}-{int(((g['HOME'] == 0) & (g['margin'] < 0)).sum())}" if "HOME" in g else None,
           "close": f"{int(((g['margin'].abs() <= 5) & (g['margin'] > 0)).sum())}-{int(((g['margin'].abs() <= 5) & (g['margin'] < 0)).sum())}"}
    return {k: (round(v, 1) if isinstance(v, float) and v == v else (None if isinstance(v, float) else v)) for k, v in out.items()}


def team_table(tg, elo_now, teams, sport):
    cur = tg[(tg["SEASON"] == tg.loc[tg["COMPLETED"] == 1, "SEASON"].max()) & (tg["COMPLETED"] == 1)].sort_values("GAME_DATE")
    elo = dict(zip(elo_now["TEAM"], elo_now["elo_now"]))
    rows = []
    for t, g in cur.groupby("TEAM"):
        if sport == "cfb" and t not in build._fbs_ids():
            continue
        if len(g) < 2:
            continue
        l10 = g.tail(10)
        meta = teams.get(t, {})
        w, l = int((g["margin"] > 0).sum()), int((g["margin"] < 0).sum())
        row = {"team": t, "abbr": meta.get("abbr"), "name": meta.get("name"), "league": meta.get("league"),
               "gp": int(len(g)), "w": w, "l": l, "d": int((g["margin"] == 0).sum()),
               "adj_net": _r(g["adj_game"].mean(), 2), "sos": _r(g["opp_pre_net"].mean(), 2),
               "net_last10": _r(l10["net"].mean(), 2), "elo": _r(elo.get(t), 0),
               "streak": int(g["streak"].iloc[-1]) if "streak" in g else 0,
               "form": [{"d": d.strftime("%m/%d"), "opp": teams.get(o, {}).get("abbr", o), "h": int(h), "adj": _r(a, 2),
                         "pm": _r(pm, 0)} for d, o, h, a, pm in zip(l10["GAME_DATE"], l10["OPP"], l10["HOME"],
                                                                     l10["adj_game"], l10["margin"])]}
        if sport == "soccer":
            row["pts"] = 3 * w + row["d"]
        for k, _, sc, dp in TEAM_COLS[sport]:
            row[k] = _r(g[k].mean() * sc, dp)
        if sport == "cbb":
            row["vs"] = _vs_cbb(g)
        rows.append(row)
    return sorted(rows, key=lambda r: -(r["adj_net"] or 0))


# ----------------------------------------------------------------------------- availability
def availability(fut, roster, sport):
    """Injury list -> per game, per side entries with P(sits), expected minutes and value."""
    inj = box.injury_list(sport)
    by_team = {}
    for x in inj:
        by_team.setdefault(x["team"], []).append(x)
    ros = roster.set_index("PID") if len(roster) else pd.DataFrame()
    entries = []
    for i, g in fut.iterrows():
        for side in ("h", "a"):
            t = g[f"{side}_TEAM"]
            for x in by_team.get(t, []):
                r = ros.loc[x["pid"]] if x["pid"] in ros.index else None
                if isinstance(r, pd.DataFrame):
                    r = r.iloc[0]
                em = float(r["exp_min"]) if r is not None else 0.0
                rate = float(r["val_rate"]) if r is not None else 0.0
                entries.append({"row": i, "side": side, "pid": x["pid"], "player": x["player"], "status": x["status"],
                                "reason": x["reason"], "comment": x["comment"], "w": x["p_out"], "exp_min": em,
                                "rate": rate, "date": x["date"]})
    return entries


def apply_avail(fut, adj):
    f = fut.copy()
    for row, side, w, em, rate in adj:
        if row not in f.index or em <= 0:
            continue
        o = "a" if side == "h" else "h"
        if em >= CFG.fringe_min:
            f.at[row, f"{side}_miss_min"] += w * em
        f.at[row, f"{side}_miss_val"] += w * em * rate
        f.at[row, f"{side}_lineup_val"] -= w * em * rate
    for c in ("miss_min", "miss_val", "lineup_val"):
        f[f"d_{c}"] = f[f"h_{c}"] - f[f"a_{c}"]
    return f


# ----------------------------------------------------------------------------- predictions
def predict_upcoming(gm, m, roster, teams, sport):
    fut = m[m["COMPLETED"] == 0].copy()
    if fut.empty:
        return []
    # upcoming lineup value starts from the full recent rotation
    lv = roster.groupby("TEAM")["val_game"].sum().to_dict() if len(roster) else {}
    for side in ("h", "a"):
        fut[f"{side}_lineup_val"] = fut[f"{side}_TEAM"].map(lv).fillna(fut[f"{side}_lineup_val"])
        fut[f"{side}_miss_min"] = 0.0
        fut[f"{side}_miss_val"] = 0.0
    fut = apply_avail(fut, [])
    entries = availability(fut, roster, sport)
    adj = [(e["row"], e["side"], e["w"], e["exp_min"], e["rate"]) for e in entries]
    base = gm.predict(fut)
    applied = apply_avail(fut, adj)
    p = gm.predict(applied)
    worth = {}
    cf_rows, keys = [], []
    for k, e in enumerate(entries):
        if e["exp_min"] <= 0:
            continue
        others = [a for j, a in enumerate(adj) if j != k and a[0] == e["row"]]
        for w in (0.0, 1.0):
            cf_rows.append(apply_avail(fut.loc[[e["row"]]], others + [(e["row"], e["side"], w, e["exp_min"], e["rate"])]))
            keys.append((k, w))
    if cf_rows:
        cf = gm.predict(pd.concat(cf_rows, ignore_index=True))["margin"].values
        res = dict(zip(keys, cf))
        for k, e in enumerate(entries):
            if (k, 0.0) in res:
                d = res[(k, 0.0)] - res[(k, 1.0)]
                worth[k] = d if e["side"] == "h" else -d
    out = []
    for i, g in fut.iterrows():
        h, a = g["h_TEAM"], g["a_TEAM"]
        inj = {"home": [], "away": []}
        for k, e in enumerate(entries):
            if e["row"] != i:
                continue
            inj["home" if e["side"] == "h" else "away"].append({
                "player": e["player"], "pid": e["pid"], "status": e["status"], "reason": e["reason"],
                "comment": e["comment"], "p_out": e["w"], "exp_min": _r(e["exp_min"]), "worth": _r(worth.get(k, 0.0), 2),
                "expected": _r(worth.get(k, 0.0) * e["w"], 2)})
        for s in inj:
            inj[s].sort(key=lambda x: -(x["expected"] or 0))
        margin, total = float(p.at[i, "margin"]), float(p.at[i, "total"])
        rec = {"game_id": g["GAME_ID"], "date": g["GAME_DATE"].strftime("%Y-%m-%d"), "tipoff_utc": g.get("TIPOFF_UTC"),
               "arena": g.get("ARENA"), "label": g.get("LABEL") or "", "league": g.get("LEAGUE"),
               "home": h, "away": a, "neutral": bool(g["NEUTRAL"]),
               "pred_margin": _r(margin, 2), "pred_total": _r(total, 2), "home_win_prob": _r(p.at[i, "home_win_prob"], 3),
               "model_margin_pre_injury": _r(base.at[i, "margin"], 2), "model_total_pre_injury": _r(base.at[i, "total"], 2),
               "proj_home_pts": _r((total + margin) / 2, 2), "proj_away_pts": _r((total - margin) / 2, 2),
               "injuries": inj,
               "factors": {"net_diff": _r(g["d_s_net"], 2), "adj_net_diff": _r(g["d_s_adj_net"], 2),
                           "net_last10_diff": _r(g["d_r10_net"], 2), "elo_diff": _r(g["elo_diff"], 0),
                           "home_rest": _r(g["h_rest_days"], 0), "away_rest": _r(g["a_rest_days"], 0),
                           "home_b2b": bool(g["h_b2b"]), "away_b2b": bool(g["a_b2b"]),
                           "hca": _r(g["hca_eff"], 2), "injury_swing": _r(margin - base.at[i, "margin"], 2),
                           "exp_margin": _r(g["exp_margin_s"], 2), "exp_total": _r(g["exp_total_s"], 2),
                           "home_gp": int(g["h_gp"]), "away_gp": int(g["a_gp"]),
                           "stats": [{"label": lab, "home": _r(g[f"h_s_{k}"] * sc, 2), "away": _r(g[f"a_s_{k}"] * sc, 2)}
                                     for k, lab, sc in FACTOR_STATS[sport]]}}
        if CFG.draws:
            rec["draw_prob"] = _r(p.at[i, "draw_prob"], 3)
            rec["away_win_prob"] = _r(p.at[i, "away_win_prob"], 3)
        rec["market"] = market_for(rec, g.get("LINE"), sport)
        out.append(rec)
    return sorted(out, key=lambda r: (r["tipoff_utc"] or "", r["game_id"]))


def market_for(g, line, sport):
    if not isinstance(line, dict) or (line.get("spread") is None and line.get("total") is None and line.get("home_ml") is None):
        return None
    hs = line.get("spread")
    try:
        hs = float(hs) if hs is not None else None
    except Exception:
        hs = None
    tot = line.get("total")
    try:
        tot = float(tot) if tot is not None else None
    except Exception:
        tot = None
    probs = implied(line.get("home_ml"), line.get("draw_ml"), line.get("away_ml")) if CFG.draws else \
        implied(line.get("home_ml"), line.get("away_ml"))
    mk = {"provider": line.get("provider"), "home_spread": hs, "total": tot, "home_ml": line.get("home_ml"),
          "away_ml": line.get("away_ml"), "draw_ml": line.get("draw_ml"), "open_home_spread": line.get("open_spread"),
          "open_total": line.get("open_total")}
    if probs:
        mk["home_prob"] = _r(probs[0], 3)
        mk["away_prob"] = _r(probs[-1], 3)
        if CFG.draws:
            mk["draw_prob"] = _r(probs[1], 3)
        mk["prob_edge"] = _r(g["home_win_prob"] - probs[0], 3)
    use_spread = sport in ("cbb", "cfb") and hs is not None
    if use_spread:
        se = g["pred_margin"] + hs
        side = g["home"] if se > 0 else g["away"]
        sl = hs if se > 0 else -hs
        mk["spread_edge"] = _r(se, 2)
        mk["ats_side_team"] = side
        mk["ats_line"] = sl
    if tot is not None:
        te = g["pred_total"] - tot
        mk["total_edge"] = _r(te, 2)
        mk["ou_side"] = ("Over" if te > 0 else "Under") + f" {tot:g}"
    if probs and not use_spread:
        # moneyline lean: model probability vs no-vig price on the side the model prefers
        if CFG.draws:
            mp = [g["home_win_prob"], g.get("draw_prob"), g.get("away_win_prob")]
            names = ["home", "draw", "away"]
            edges = [mp[j] - probs[j] for j in range(3)]
            j = int(np.argmax(edges))
            mk["ml_side"], mk["ml_edge"] = names[j], _r(edges[j], 3)
        else:
            eh = g["home_win_prob"] - probs[0]
            mk["ml_side"], mk["ml_edge"] = ("home", _r(eh, 3)) if eh > 0 else ("away", _r(-eh, 3))
    return mk


# ----------------------------------------------------------------------------- market evaluation (closing lines)
def market_eval(preds: pd.DataFrame, lines: dict, sport):
    rows = []
    for r in preds.itertuples():
        ln = lines.get(str(r.GAME_ID))
        if not ln:
            continue
        d = {"date": r.GAME_DATE, "home": r.h_TEAM, "away": r.a_TEAM, "margin": r.margin, "total": r.total,
             "pm": r.pred_margin, "pt": r.pred_total, "pw": r.pred_home_win_prob,
             "spread": ln.get("spread"), "line_total": ln.get("total"), "provider": ln.get("provider")}
        pr = implied(ln.get("home_ml"), ln.get("draw_ml"), ln.get("away_ml")) if CFG.draws else implied(ln.get("home_ml"), ln.get("away_ml"))
        d["mp"] = pr[0] if pr else None
        if CFG.draws:
            d["pdraw"] = r.pred_draw_prob
            d["mdraw"] = pr[1] if pr else None
        rows.append(d)
    df = pd.DataFrame(rows)
    if df.empty:
        return None
    for c in ("spread", "line_total", "mp"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    out = {"games": int(len(df)), "provider": df["provider"].mode().iat[0] if df["provider"].notna().any() else None}
    # moneyline-implied probability vs model
    mm = df.dropna(subset=["mp"])
    mm = mm[(mm["mp"] > 0.02) & (mm["mp"] < 0.98)]
    if len(mm) > 50:
        y = (mm["margin"] > 0).astype(float)
        ll = lambda p: float(-np.mean(y * np.log(np.clip(p, 1e-4, 1)) + (1 - y) * np.log(np.clip(1 - p, 1e-4, 1))))
        best = min(((w, ll(w * mm["pw"] + (1 - w) * mm["mp"])) for w in np.arange(0, 1.01, 0.05)), key=lambda x: x[1])
        out["moneyline"] = {"games": int(len(mm)), "model_log_loss": ll(mm["pw"]), "market_log_loss": ll(mm["mp"]),
                            "model_brier": float(np.mean((mm["pw"] - y) ** 2)), "market_brier": float(np.mean((mm["mp"] - y) ** 2)),
                            "best_model_weight": round(float(best[0]), 2)}
        if CFG.draws:
            out["moneyline"]["by_edge"] = _three_way_edges(mm)
            out["moneyline"]["note"] = "Log loss / Brier above score the home-win price only; the edge table uses all three outcomes."
            mm = mm.iloc[0:0]
        e = mm["pw"] - mm["mp"]
        ml_rows = []
        for lo, hi, lab in ((0.0, 0.03, "0-3 pts"), (0.03, 0.06, "3-6 pts"), (0.06, 1, "6+ pts")):
            sel = (e.abs() >= lo) & (e.abs() < hi)
            pick_home = e[sel] > 0
            won = np.where(pick_home, mm.loc[sel, "margin"] > 0, mm.loc[sel, "margin"] < 0)
            fair = np.where(pick_home, mm.loc[sel, "mp"], 1 - mm.loc[sel, "mp"])
            roi = np.mean(np.where(won, 1 / fair - 1, -1)) if len(won) else None
            ml_rows.append({"bucket": lab, "n": int(sel.sum()), "win_rate": _r(np.mean(won) if len(won) else None, 3),
                            "roi_at_fair": _r(roi, 3)})
        out["moneyline"]["by_edge"] = ml_rows
    sp = df.dropna(subset=["spread"])
    if sport in ("cbb", "cfb") and len(sp) > 50:
        mkt_margin = -sp["spread"]
        out["spread"] = {"games": int(len(sp)), "model_mae": float(np.mean(np.abs(sp["margin"] - sp["pm"]))),
                         "market_mae": float(np.mean(np.abs(sp["margin"] - mkt_margin)))}
        edge = sp["pm"] + sp["spread"]
        res = sp["margin"] + sp["spread"]
        out["spread"]["by_edge"] = _ats(edge, res, [(0, 2, "0-2"), (2, 4, "2-4"), (4, 7, "4-7"), (7, 99, "7+")])
    tt = df.dropna(subset=["line_total"])
    if len(tt) > 50:
        tt = tt.assign(line_total=pd.to_numeric(tt["line_total"], errors="coerce")).dropna(subset=["line_total"])
        out["total"] = {"games": int(len(tt)), "model_mae": float(np.mean(np.abs(tt["total"] - tt["pt"]))),
                        "market_mae": float(np.mean(np.abs(tt["total"] - tt["line_total"])))}
        b = [(0, 2, "0-2"), (2, 4, "2-4"), (4, 7, "4-7"), (7, 99, "7+")] if sport in ("cbb", "cfb") else \
            [(0, 0.25, "0-0.25"), (0.25, 0.5, "0.25-0.5"), (0.5, 99, "0.5+")]
        out["total"]["by_edge"] = _ats(tt["pt"] - tt["line_total"], tt["total"] - tt["line_total"], b)
    rec = df.sort_values("date", ascending=False).head(150)
    out["recent"] = [{"date": pd.Timestamp(r.date).strftime("%Y-%m-%d"), "home": r.home, "away": r.away,
                      "home_spread": _r(r.spread, 1) if pd.notna(r.spread) else None,
                      "total_line": _r(r.line_total, 1) if pd.notna(r.line_total) else None,
                      "pred_margin": _r(r.pm, 2), "actual_margin": int(r.margin), "pred_total": _r(r.pt, 2),
                      "actual_total": int(r.total), "home_prob": _r(r.pw, 3), "market_prob": _r(r.mp, 3)}
                     for r in rec.itertuples()]
    return out


def _three_way_edges(mm):
    rows = []
    P = np.stack([mm["pw"], mm["pdraw"], 1 - mm["pw"] - mm["pdraw"]], 1)
    M = np.stack([mm["mp"], mm["mdraw"], 1 - mm["mp"] - mm["mdraw"]], 1)
    E = P - M
    j = E.argmax(1)
    e = E[np.arange(len(j)), j]
    res = np.where(mm["margin"] > 0, 0, np.where(mm["margin"] == 0, 1, 2))
    won = j == res
    price = M[np.arange(len(j)), j]
    for lo, hi, lab in ((0.0, 0.03, "0-3 pts"), (0.03, 0.06, "3-6 pts"), (0.06, 1, "6+ pts")):
        sel = (e >= lo) & (e < hi)
        n = int(sel.sum())
        rows.append({"bucket": lab, "n": n, "win_rate": _r(np.mean(won[sel]) if n else None, 3),
                     "roi_at_fair": _r(np.mean(np.where(won[sel], 1 / price[sel] - 1, -1)) if n else None, 3)})
    return rows


def _ats(edge, res, buckets):
    rows = []
    for lo, hi, lab in buckets:
        sel = (edge.abs() >= lo) & (edge.abs() < hi) & (res != 0)
        won = (np.sign(edge[sel]) == np.sign(res[sel]))
        n = int(sel.sum())
        w = int(won.sum())
        rows.append({"bucket": lab, "n": n, "w": w, "l": n - w, "pct": _r(w / n, 3) if n else None,
                     "roi": _r((w * 100 / 110 - (n - w)) / n, 3) if n else None})
    return rows


# ----------------------------------------------------------------------------- props (live)
def live_props(pm, m, roster, tg, pg_train, sport, preds):
    fut = m[m["COMPLETED"] == 0]
    if fut.empty or not len(roster):
        return {"players": [], "dates": []}
    env = propsrun.game_env(fut)
    latest = pg_train.sort_values("GAME_DATE").groupby("PID").tail(1).set_index("PID")
    lag_cols = [c for c in pg_train.columns if c.startswith(("s_rate_", "r5_rate_", "r10_rate_", "prior_", "lg_rate_", "l10_", "s_avg_"))]
    # post-last-game state: recompute "including the last game" by taking the next-row values; approximate with the
    # last row's pre-game values blended with its result (keeps it simple and leak-free for the future)
    hist = pg_train[pg_train["MIN"] > 0].sort_values("GAME_DATE")
    g = hist.groupby("PID")
    cur_season = int(hist["SEASON"].max())
    _, dv_cur = props.dvp(hist, sport)
    dv_cur = dv_cur.set_index(["OPP", "PG"])
    inj = {x["pid"]: x for x in box.injury_list(sport)}
    rows = []
    for e in env.itertuples(index=False):
        team_roster = roster[(roster["TEAM"] == e.TEAM) & (roster["exp_min"] >= props.MIN_FLOOR[sport] * 0.6)]
        for r in team_roster.itertuples(index=False):
            if r.PID not in latest.index:
                continue
            L = latest.loc[r.PID]
            if int(L["SEASON"]) != cur_season:
                continue
            ph = hist[hist["PID"] == r.PID]
            sea = ph[ph["SEASON"] == cur_season]
            d = {"GAME_ID": e.GAME_ID, "TEAM": e.TEAM, "OPP": e.OPP, "PID": r.PID, "NAME": r.NAME, "PG": L["PG"],
                 "home": e.home, "abs_margin": e.abs_margin, "team_total": e.team_total, "team_pts": e.team_pts,
                 "opp_pts_allowed": e.opp_pts_allowed, "b2b": e.b2b, "exp_min": r.exp_min,
                 "s_min": sea["MIN"].mean() if len(sea) else np.nan, "gp_season": len(sea),
                 "r5_min": ph["MIN"].tail(5).mean(), "r10_min": ph["MIN"].tail(10).mean(),
                 "r5_starts": ph["STARTER"].tail(5).mean() if "STARTER" in ph else 0,
                 "days_since": min(30, (pd.Timestamp(preds_date(preds, e.GAME_ID)) - ph["GAME_DATE"].max()).days)}
            K = props.PRIOR_MIN[sport]
            for s in props.STATS[sport]:
                prior = L[f"prior_{s}"]
                d[f"prior_{s}"] = prior
                d[f"lg_rate_{s}"] = L[f"lg_rate_{s}"]
                d[f"s_rate_{s}"] = (sea[s].sum() + K * prior) / (sea["MIN"].sum() + K)
                for w in (5, 10):
                    t = ph.tail(w)
                    d[f"r{w}_rate_{s}"] = (t[s].sum() + 0.25 * K * d[f"s_rate_{s}"]) / (t["MIN"].sum() + 0.25 * K)
                d[f"l10_{s}"] = ph[s].tail(10).mean()
                d[f"s_avg_{s}"] = sea[s].mean() if len(sea) else np.nan
                d[f"last10_{s}"] = [float(x) for x in ph[s].tail(10)]
                try:
                    d[f"dvp_{s}"] = float(dv_cur.loc[(e.OPP, L["PG"]), f"dvp_{s}"])
                except KeyError:
                    d[f"dvp_{s}"] = 1.0
            rows.append(d)
    if not rows:
        return {"players": [], "dates": []}
    X = pd.DataFrame(rows)
    pr = pm.predict(X)
    # injury list: Out players are dropped, others carry a status
    lines = {}
    if sport in ("nhl", "soccer"):
        games = sorted(set((g["game_id"], g["league"]) for g in preds))
        try:
            lines = proplines.fetch(sport, games)
        except Exception as ex:
            print("  prop lines failed:", ex)
    gdate = {g["game_id"]: g["date"] for g in preds}
    players = []
    for i, r in X.iterrows():
        st = inj.get(r["PID"])
        if st and st["p_out"] >= 0.99:
            continue
        mins = float(pr.at[i, "pmin"])
        rec = {"pid": r["PID"], "name": r["NAME"], "team": r["TEAM"], "opp": r["OPP"], "game_id": r["GAME_ID"],
               "date": gdate.get(r["GAME_ID"]), "pos": r["PG"], "home": int(r["home"]), "min": _r(mins, 1),
               "exp_min": _r(r["exp_min"], 1), "season_min": _r(r["s_min"], 1), "gp": int(r["gp_season"]),
               "status": st["status"] if st else None, "reason": st["reason"] if st else None, "markets": {}}
        for s, lab in props.STATS[sport].items():
            rel = props.REL_MIN.get(sport, {}).get(s)
            if rel and not (r[f"s_avg_{s}"] >= rel):
                continue
            mu = float(pr.at[i, f"proj_{s}"])
            disp = pm.disp.get(s, 20)
            mk = {"proj": _r(mu, 2), "season": _r(r[f"s_avg_{s}"], 2), "l10": _r(r[f"l10_{s}"], 2),
                  "last10": r[f"last10_{s}"], "dvp": _r(r[f"dvp_{s}"], 3),
                  "matchup": _r(mu - mu / max(r[f"dvp_{s}"], 0.2), 2)}
            pl_lines = lines.get(str(r["PID"])) or {}
            ln = pl_lines.get(s)
            ladder = (pl_lines.get("_ladder") or {}).get(s)
            if ladder and not ln:
                # one-sided "N+" price: no under to remove the vig, so compare with the raw implied probability
                rung = min(ladder, key=lambda x: abs(x["line"] - mu))
                po = props.p_over(mu, rung["line"], disp)
                o = rung["over"]
                raw = 100 / (o + 100) if o > 0 else -o / (-o + 100)
                mk["line"] = {"line": rung["line"], "over": o, "under": None, "p_over": _r(po, 3), "book_over": None,
                              "raw_over": _r(raw, 3), "edge": None, "edge_raw": _r(100 * (po - raw), 1),
                              "fair": (int(round(-100 * po / (1 - po))) if po >= 0.5 else int(round(100 * (1 - po) / po))) if 0.01 < po < 0.99 else None,
                              "anytime": True, "ladder": sorted(ladder, key=lambda x: x["line"])}
                ln = None
            if ln:
                po = props.p_over(mu, ln["line"], disp)
                nv = implied(ln.get("over"), ln.get("under")) if ln.get("under") is not None else None
                if nv is None and ln.get("over") is not None:
                    o = ln["over"]
                    nv = [(100 / (o + 100) if o > 0 else -o / (-o + 100)) / 1.06, None]
                book = nv[0] if nv else None
                bad = book is None or (ln.get("under") is not None and not (0 < sum(
                    (100 / (x + 100) if x > 0 else -x / (-x + 100)) for x in (ln["over"], ln["under"])) - 1 < 0.2))
                anyt = bool(ln.get("anytime"))
                mk["line"] = {"line": ln["line"], "over": ln.get("over"), "under": ln.get("under"),
                              "p_over": _r(po, 3), "book_over": _r(book, 3) if not (bad or anyt) else None,
                              "edge": _r(100 * (po - book), 1) if (book is not None and not bad and not anyt) else None,
                              "fair": (int(round(-100 * po / (1 - po))) if po >= 0.5 else int(round(100 * (1 - po) / po))) if 0.01 < po < 0.99 else None,
                              "anytime": anyt}
            elif "line" not in mk:
                # reference line: season average rounded to .5
                ref = np.floor(r[f"s_avg_{s}"] if pd.notna(r[f"s_avg_{s}"]) else mu) + 0.5
                mk["ref"] = {"line": float(ref), "p_over": _r(props.p_over(mu, ref, disp), 3)}
            rec["markets"][s] = mk
        if rec["markets"]:
            players.append(rec)
    return {"players": players, "dates": sorted(set(p["date"] for p in players if p["date"])),
            "lines_posted": int(sum(1 for p in players for m_ in p["markets"].values() if "line" in m_))}


def preds_date(preds, gid):
    for g in preds:
        if g["game_id"] == gid:
            return g["date"]
    return datetime.now().strftime("%Y-%m-%d")


def dvp_table(pg_train, sport, teams):
    hist = pg_train[pg_train["MIN"] > 0]
    _, cur = props.dvp(hist, sport)
    out = []
    for r in cur.itertuples(index=False):
        d = {"team": r.OPP, "abbr": teams.get(r.OPP, {}).get("abbr"), "pos": r.PG}
        for s in props.STATS[sport]:
            d[s] = _r(getattr(r, f"dvp_{s}"), 3)
        out.append(d)
    return out


# ----------------------------------------------------------------------------- logos
def logos(sport, teams, ids):
    """Small inline team logos (the site can't load remote images), split into files of <=120."""
    import hashlib
    import urllib.parse
    import urllib.request
    from pate.espn import ROOT
    cache = ROOT / "img"
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for t in ids:
        u = (teams.get(t) or {}).get("logo")
        if not u:
            continue
        path = urllib.parse.urlparse(u).path
        key = cache / hashlib.md5(f"{path}40".encode()).hexdigest()
        if not key.exists():
            try:
                comb = f"https://a.espncdn.com/combiner/i?img={urllib.parse.quote(path)}&w=40&h=40&scale=crop&cquality=80"
                key.write_bytes(urllib.request.urlopen(comb, timeout=20).read())
            except Exception:
                continue
        b = key.read_bytes()
        mime = "image/png" if b[:4] == b"\x89PNG" else "image/jpeg"
        out[t] = f"data:{mime};base64," + base64.b64encode(b).decode()
    keys = sorted(out)
    files = []
    for j in range(0, len(keys), 120):
        name = f"logos_{j // 120}.json"
        _write(sport, name, {k: out[k] for k in keys[j:j + 120]})
        files.append(name)
    return files


# ----------------------------------------------------------------------------- main
def run(sport, skip_backtest=False):
    set_sport(sport)
    t0 = time.time()
    tg, m, roster, pstate, pg, teams, lines, elo_now = build.build_all(sport)
    print(f"[{sport}] features {time.time() - t0:.0f}s  games={int((m['COMPLETED'] == 1).sum())} upcoming={int((m['COMPLETED'] == 0).sum())}", flush=True)
    wd = work_dir(sport)
    if not skip_backtest or not (wd / "backtest.pkl").exists():
        bt = model.walk_forward_backtest(m, sport, use_players=True)
        bt_np = model.walk_forward_backtest(m, sport, use_players=False) if sport != "cfb" else None
        pd.to_pickle((bt, bt_np), wd / "backtest.pkl")
    bt, bt_np = pd.read_pickle(wd / "backtest.pkl")
    preds_df = bt["predictions"]
    results = [{"d": r.GAME_DATE.strftime("%Y-%m-%d"), "p": round(float(r.pred_home_win_prob), 3),
                "y": int(r.margin > 0), "dr": int(r.margin == 0)} for r in preds_df.sort_values("GAME_DATE").itertuples()]
    _write(sport, "backtest.json", {"per_season": bt["per_season"], "overall": bt["overall"],
                                    "overall_no_players": bt_np["overall"] if bt_np else None,
                                    "calibration": bt["calibration"], "results": results[-1500:]})
    _write(sport, "market.json", market_eval(preds_df, lines, sport) or {})
    train = model.training_frame(m, sport)
    gm = model.GameModel(sport).fit(train, ref=CURRENT_SEASON + 1)
    preds = predict_upcoming(gm, m, roster, teams, sport)
    print(f"[{sport}] model sigma={gm.sigma_margin:.2f} total_sd={gm.sigma_total:.2f} draw_k={gm.draw_k:.2f}; {len(preds)} upcoming", flush=True)
    _write(sport, "predictions.json", preds)
    tt = team_table(tg, elo_now, teams, sport)
    _write(sport, "teams.json", tt)
    # props
    df = propsrun.training(pg, pstate, m, sport)
    if not skip_backtest or not (wd / "props_bt.pkl").exists():
        pres, _ = props.backtest(df, sport)
        pd.to_pickle(pres, wd / "props_bt.pkl")
    pres = pd.read_pickle(wd / "props_bt.pkl")
    pm = props.PropModel(sport).fit(df)
    pm.disp = {r["stat"]: r["dispersion"] for r in pres["stats"]}
    live = live_props(pm, m, roster, tg, df, sport, preds)
    live["dvp"] = dvp_table(df, sport, teams)
    live["stats"] = props.STATS[sport]
    _write(sport, "props.json", live)
    _write(sport, "props_backtest.json", pres)
    inj = box.injury_list(sport)
    rmap = roster.set_index("PID")["exp_min"].to_dict() if len(roster) else {}
    _write(sport, "injuries.json", [{**x, "exp_min": _r(rmap.get(x["pid"]), 1)} for x in inj])
    ids = set(r["team"] for r in tt) | set(g["home"] for g in preds) | set(g["away"] for g in preds)
    logo_files = logos(sport, teams, ids)
    tmeta = {t: {k: v for k, v in teams[t].items() if k != "logo"} for t in ids if t in teams}
    done = m[m["COMPLETED"] == 1]
    meta = {"sport": sport, "brand": CFG.brand, "label": CFG.label, "unit": CFG.unit, "draws": CFG.draws,
            "season": f"{CURRENT_SEASON}-{str(CURRENT_SEASON + 1)[-2:]}" if sport != "cfb" else str(CURRENT_SEASON),
            "data_through": done["GAME_DATE"].max().strftime("%Y-%m-%d"),
            "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "minutes_label": CFG.minutes_label, "has_minutes": CFG.has_minutes,
            "lean_spread": CFG.lean_spread, "lean_total": CFG.lean_total, "sigma": round(gm.sigma_margin, 3),
            "team_cols": [{"key": k, "label": lab} for k, lab, _, _ in TEAM_COLS[sport]],
            "prop_stats": props.STATS[sport], "teams": tmeta, "logo_files": logo_files,
            "injury_source": {"nhl": "ESPN NHL injury list", "cfb": "ESPN college football injury list"}.get(sport),
            "training_games": int(len(train)), "read_only": True,
            "leagues": box.SOCCER_LEAGUES if sport == "soccer" else None}
    _write(sport, "meta.json", meta)
    if sport in ("cbb", "cfb") and os.environ.get("ODDS_API_KEY"):
        from . import booklines
        try:
            booklines.team_sport(sport)
        except Exception as ex:
            print("  book lines failed:", ex)
    print(f"[{sport}] done in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    run(sys.argv[1], skip_backtest="--skip-backtest" in sys.argv)
