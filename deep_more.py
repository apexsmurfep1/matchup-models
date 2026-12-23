"""Deep analysis for the NBA, CBB and CFB matchup pages.

The same idea as nfl_deep.py: a separate game-script engine that never feeds the matchup model. It reads only what the page
already carries (ratings, pace, Unit vs Unit, rotation, injuries, odds) plus the props files and, for CFB, this season's team and
player game logs, and projects the score and 1st-half split, the shape of the game (possessions or plays, shot or call mix,
turnovers) and a box score per key player with a role tag and a lean against posted prop lines.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path

# share of points scored in the 1st half, from this site's cached scoreboards (regulation games):
# NBA 49.9% (134 games, Oct-Dec 2026), CBB 47.4% (11,502 games), CFB 52.3% (5,221 games)
H1 = {"nba": 0.499, "cbb": 0.474, "cfb": 0.523}
TEAM_MIN = {"nba": 240, "cbb": 200}
MAX_MIN = {"nba": 40, "cbb": 38}
FT_PCT = {"nba": 0.78, "cbb": 0.72}
DEBUG = False
HCA = {"nba": 2.0, "cbb": 3.0, "cfb": 2.5}


def r(x, n=1):
    try:
        x = float(x)
    except Exception:
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, n)


def num(x):
    try:
        return float(re.sub(r"[^0-9.+-]", "", str(x)))
    except Exception:
        return None


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", s)
    return re.sub(r"[^a-z]", "", s)


def lean(stat, val, line, lab=None):
    if not line or val is None:
        return None
    d = (val - line) / max(line, 1)
    if line >= 5 and (val / line < 0.5 or val / line > 2):
        return {"stat": stat, "line": line, "proj": val, "diff": r(d * 100, 0), "lean": "Role unclear"}
    return {"stat": stat, "line": line, "proj": val, "diff": r(d * 100, 0), "lean": "Over" if d >= .08 else "Under" if d <= -.08 else "Neutral"}


# ------------------------------------------------------------------ basketball
def _bb_props(sport, path):
    """name -> {"season": {...per game}, "min_recent", "min_season", "min_exp", "recent_pts", "lines": {stat: line}}"""
    out = {}
    if not path or not Path(path).exists():
        return out
    pr = json.loads(Path(path).read_text())
    for p in pr.get("players", []):
        if sport == "nba":
            se = p.get("season") or {}
            rec = (p.get("recent") or [])[-5:]
            lines = {k.lower(): v.get("line") for k, v in (p.get("lines") or {}).items() if v.get("line") is not None}
            out.setdefault(norm(p["player"]), {
                "season": {"pts": se.get("PTS"), "reb": se.get("REB"), "ast": se.get("AST"), "fg3m": se.get("FG3M")},
                "min_season": se.get("MIN"), "min_recent": p.get("min_l5"), "min_exp": p.get("proj_min"), "gp": se.get("GP"),
                "recent_pts": sum(g.get("PTS", 0) for g in rec) / len(rec) if rec else None, "n_recent": len(rec),
                "status": p.get("status"), "lines": lines, "game": p.get("game_id")})
        else:
            m = p.get("markets") or {}
            ln = {}
            for k, v in m.items():
                L = v.get("line")
                if isinstance(L, dict) and L.get("line") is not None:
                    ln[k.split("@")[0]] = L["line"]
            l10 = (m.get("pts") or {}).get("last10") or []
            key = str(p.get("pid") or norm(p["name"]))
            out.setdefault(key, {
                "season": {k: (m.get(k) or {}).get("season") for k in ("pts", "reb", "ast", "fg3m")},
                "min_season": p.get("season_min"), "min_recent": p.get("min"), "min_exp": p.get("exp_min"), "gp": p.get("gp"),
                "recent_pts": sum(l10[-5:]) / len(l10[-5:]) if l10 else None, "n_recent": len(l10[-5:]),
                "status": p.get("status"), "lines": ln, "game": p.get("game_id")})
    return out


def _out(st):
    return str(st or "").strip().lower() in ("out", "o", "inactive", "injured reserve", "suspended")


def build_bb(data, sport, props_path=None):
    props = _bb_props(sport, props_path)
    h1 = H1[sport]
    out = {}
    for g in data["games"]:
        try:
            out[g["game_id"]] = _bb_game(g, sport, props, h1)
        except Exception as e:
            print(f"{sport} deep: skipped {g.get('game_id')}: {e}")
    return {k: v for k, v in out.items() if v}


def _bb_game(g, sport, props, h1):
    A, B = g["away"], g["home"]
    a, h = A["abbr"], B["abbr"]
    units = {s: {u["unit"]: u for u in (g.get("units") or {}).get(s + "_ball", [])} for s in ("away", "home")}
    if not units["away"].get("efficiency") or not units["home"].get("efficiency"):
        return None
    tape = {t["key"]: t for t in g.get("tape") or []}
    pace = g.get("pace") or {}
    poss = pace.get("projected") or (g.get("odds") or {}).get("model", {}).get("pace")
    if not poss:
        return None
    model = (g.get("odds") or {}).get("model") or {}
    hca = 0.0 if g.get("neutral") else (model.get("hca") if model.get("hca") is not None else HCA[sport])
    # league-average rating: the page's adjusted offense is shown as pts/100 above average
    lgs = []
    for side, s in (("away", "away"), ("home", "home")):
        rel = num((tape.get("offense") or {}).get(s, {}).get("display"))
        if rel is not None:
            lgs.append(units[side]["efficiency"]["off_val"] - rel)
    lg = sum(lgs) / len(lgs) if lgs else (units["away"]["efficiency"]["off_val"] + units["home"]["efficiency"]["def_val"]) / 2
    T = {}
    for side, t, o in (("away", a, h), ("home", h, a)):
        U = units[side]
        p100 = U["efficiency"]["off_val"] + U["efficiency"]["def_val"] - lg
        pts = poss * p100 / 100 + (hca / 2 if side == "home" else -hca / 2)
        f = lambda k, d: ((U[k]["off_val"] + U[k]["def_val"]) / 2 / 100) if U.get(k) else d
        par, orb, tovp, ftr = f("three", .4 if sport == "nba" else .38), f("glass", .27 if sport == "nba" else .3), f("turnovers", .135 if sport == "nba" else .17), f("free_throws", .25 if sport == "nba" else .33)
        tov = poss * tovp
        fga = (poss - tov) / (1 - 0.53 * orb + 0.44 * ftr)
        T[t] = {"pts": pts, "p100": p100, "fga": fga, "tov": tov, "par": par, "fta": fga * ftr, "orb": fga * 0.53 * orb, "fg3a": fga * par}
    rot = g.get("rotation") or {}
    players, outs = [], []
    for side, t, o in (("away", a, h), ("home", h, a)):
        X = T[t]
        R = rot.get(side) or []
        inj_out = {norm(x["name"]) for grp in ((g.get("injuries") or {}).get(side) or {}).get("groups", {}).values()
                   for x in (grp.get("now") or {}).get("players", []) if str(x.get("status", "")).upper() == "OUT" or (x.get("p_miss") or 0) >= 0.5}
        sum3a = sum(p.get("fg3a") or 0 for p in R) or 1
        p3 = sum(p.get("fg3m") or 0 for p in R) / sum3a if R else (.36 if sport == "nba" else .34)
        p3 = min(max(p3, .28), .42)
        X["fg3m"] = X["fg3a"] * p3
        X["p3"] = p3
        X["ftm"] = X["fta"] * FT_PCT[sport]
        X["pts3"], X["ptsft"] = X["fg3m"] * 3, X["ftm"]
        X["pts2"] = max(X["pts"] - X["pts3"] - X["ptsft"], 0)
        X["fg2a"] = X["fga"] - X["fg3a"]
        X["p2"] = X["pts2"] / 2 / max(X["fg2a"], 1)
        team_pace = pace.get(side) or poss
        pf = poss / team_pace
        rows = []
        for p in R:
            P = props.get(str(p.get("player_id"))) if sport == "cbb" and p.get("player_id") else None
            P = P or props.get(norm(p["name"])) or {}
            st = p.get("status") or P.get("status") or ""
            if _out(st) or norm(p["name"]) in inj_out:
                outs.append(f"{p['name']} ({t})")
                continue
            mpg = p.get("mpg") or 0
            if mpg < 4:
                continue
            m = P.get("min_exp") or mpg
            se = P.get("season") or {}
            ms = P.get("min_season") or mpg
            def rate(k, rk):
                rec = (p.get(rk) or 0) / mpg if mpg else 0
                sv = se.get(k)
                return 0.5 * rec + 0.5 * (sv / ms) if sv is not None and ms else rec
            rows.append({"p": p, "P": P, "st": st, "min": m, "mpg": mpg, "ms": ms,
                         "pts": rate("pts", "ppg"), "reb": rate("reb", "rpg"), "ast": rate("ast", "apg"), "fg3m": rate("fg3m", "fg3m")})
        tot = sum(x["min"] for x in rows) or 1
        tm = TEAM_MIN[sport]
        if tot < tm * 0.97:
            k = tm / tot
            for x in rows:
                x["min"] = min(x["min"] * k, max(x["mpg"] * 1.2, x["min"]), MAX_MIN[sport])
        elif tot > tm * 1.03:
            for x in rows:
                x["min"] *= tm / tot
        raw_pts = sum(x["pts"] * x["min"] * pf for x in rows) or 1
        raw_3 = sum(x["fg3m"] * x["min"] * pf for x in rows) or 1
        kp = X["pts"] / raw_pts
        if DEBUG: print(t, "kp", round(kp, 2), "k3", round(X["fg3m"] / raw_3, 2), "min", round(sum(x["min"] for x in rows)))
        k3 = X["fg3m"] / raw_3
        opp_orb = T[o]["orb"]
        for x in sorted(rows, key=lambda z: -z["min"] * z["pts"])[:8]:
            p, P = x["p"], x["P"]
            proj = {"min": r(x["min"], 0), "pts": r(x["pts"] * x["min"] * pf * kp), "reb": r(x["reb"] * x["min"] * pf),
                    "ast": r(x["ast"] * x["min"] * pf), "fg3m": r(x["fg3m"] * x["min"] * pf * k3)}
            proj["pra"] = r(proj["pts"] + proj["reb"] + proj["ast"])
            tag, why = "Neutral", ""
            mr, ms_ = P.get("min_recent") or p.get("mpg"), x["ms"]
            if mr and ms_ and mr - ms_ >= 4 and mr / ms_ >= 1.12:
                tag, why = "Elevated role", f"{mr:.0f} min lately (season {ms_:.0f})"
            elif mr and ms_ and ms_ - mr >= 4 and mr / ms_ <= 0.88:
                tag, why = "Reduced role", f"{mr:.0f} min lately (season {ms_:.0f})"
            elif P.get("recent_pts") is not None and (se_p := (P.get("season") or {}).get("pts")) and (P.get("n_recent") or 0) >= 4:
                if P["recent_pts"] >= se_p * 1.2 and P["recent_pts"] - se_p >= 3:
                    tag, why = "Hot stretch", f"{P['recent_pts']:.1f} pts over the last {P['n_recent']} (season {se_p:.1f})"
                elif P["recent_pts"] <= se_p * 0.8 and se_p - P["recent_pts"] >= 3:
                    tag, why = "Cold stretch", f"{P['recent_pts']:.1f} pts over the last {P['n_recent']} (season {se_p:.1f})"
            if st and str(st).lower() in ("questionable", "doubtful", "probable", "gtd", "day-to-day"):
                why = (why + "; " if why else "") + f"listed {str(st).title()}"
            leans = [l for l in (lean(k, proj.get(k), (P.get("lines") or {}).get(k)) for k in ("pts", "reb", "ast", "fg3m", "pra")) if l]
            if any(l["lean"] == "Role unclear" and l["stat"] == "pts" for l in leans):
                tag, why = "Role unclear", "the posted lines imply a much bigger (or smaller) role than his recent minutes"
            players.append({"name": p["name"], "team": t, "pos": p.get("pos") or "", "proj": proj, "tag": tag, "why": why, "leans": leans})
    margin = T[h]["pts"] - T[a]["pts"]
    total = T[a]["pts"] + T[h]["pts"]
    fav = h if margin > 0 else a
    lgpace = None
    notes = [f"{fav} by {abs(margin):.1f}, total {total:.1f}. 1st half {total * h1:.1f} ({a} {T[a]['pts'] * h1:.1f}, {h} {T[h]['pts'] * h1:.1f})."]
    pct = [pace.get("away_pct"), pace.get("home_pct")]
    if all(x is not None for x in pct):
        avgp = sum(pct) / 2
        notes.append(f"Pace: about {poss:.1f} possessions each, {'faster than' if avgp >= 60 else 'slower than' if avgp <= 40 else 'about the same as'} an average game"
                     f" ({a} plays at a {pct[0]}th-percentile tempo, {h} {pct[1]}th).")
    for t in (a, h):
        X = T[t]
        notes.append(f"{t}: {X['p100']:.1f} pts per 100 in this matchup. ~{X['fga']:.0f} shots, {X['par']:.0%} from three (~{X['fg3a']:.0f} 3PA, ~{X['fg3m']:.1f} made), "
                     f"~{X['fta']:.0f} free throws, ~{X['tov']:.0f} turnovers, ~{X['orb']:.0f} offensive boards.")
    for side in ("away", "home"):
        for u in units[side].values():
            if str(u.get("text", "")).startswith("Big edge"):
                if sum(1 for n in notes if n.startswith("Big edge")) < 4:
                    notes.append(u["text"])
    for side in ("away", "home"):
        for grp in ((g.get("injuries") or {}).get(side) or {}).get("groups", {}).values():
            s = (grp.get("now") or {}).get("sentence")
            if s:
                notes.append(s)
    if outs:
        notes.append("Out and left out of the projections: " + ", ".join(outs) + ".")
    o = g.get("odds") or {}
    if o.get("spread_home") is not None and o.get("total"):
        mk = -o["spread_home"]
        notes.append(f"Market: {h if mk > 0 else a} {-abs(mk):+g}, total {o['total']:g}. This engine is {abs(margin - mk):.1f} pts "
                     f"{'toward ' + h if margin > mk else 'toward ' + a} on the side and {abs(total - o['total']):.1f} {'over' if total > o['total'] else 'under'} the total.")
    teams = {}
    for t in (a, h):
        X = T[t]
        teams[t] = {"kv": [["Possessions", r(poss)], ["Pts per 100", r(X["p100"])], ["Shots (FGA)", r(X["fga"], 0)],
                           ["3PA / 3PM", f"{r(X['fg3a'], 0):g} / {r(X['fg3m']):g}"], ["Free throws", r(X["fta"], 0)], ["Turnovers", r(X["tov"])],
                           ["Off. rebounds", r(X["orb"])]],
                    "mix": [{"k": "2s", "label": "2-pointers", "v": r(X["pts2"]), "c": "#1c7c4a"}, {"k": "3s", "label": "3-pointers", "v": r(X["pts3"]), "c": "#7fb89a"},
                            {"k": "ft", "label": "Free throws", "v": r(X["ptsft"]), "c": "#f2b544"}],
                    "mix_note": f"Scoring mix: ~{X['pts2']:.0f} from 2s ({X['p2']:.0%} on 2s) · ~{X['pts3']:.0f} from 3s ({X['p3']:.0%}) · ~{X['ptsft']:.0f} from the line"}
    return {"sport": sport, "score": {a: r(T[a]["pts"]), h: r(T[h]["pts"])}, "total": r(total), "margin": r(margin), "fav": fav,
            "h1": {a: r(T[a]["pts"] * h1), h: r(T[h]["pts"] * h1), "total": r(total * h1)}, "h1_share": h1,
            "teams": teams, "notes": notes, "players": players}


# ------------------------------------------------------------------ college football
def build_cfb(data, root):
    import pandas as pd
    tg = pd.read_pickle(Path(root) / "data/cfb/holic/tg.pkl")
    pg = pd.read_pickle(Path(root) / "data/cfb/holic/pg.pkl")
    season = int(tg.SEASON.max())
    tg = tg[(tg.SEASON == season) & (tg.COMPLETED == 1)].copy()
    pg = pg[pg.SEASON == season].copy()
    ids = {}
    for g in data["games"]:
        for s in ("away", "home"):
            m = re.search(r"/ncaa/500/(\d+)\.png", str(g[s].get("logo") or ""))
            if m:
                ids[g[s]["abbr"]] = m.group(1)
    if len(ids) < 2 * len(data["games"]):
        try:
            import cfb_players
            tid = cfb_players.team_ids()
            for g in data["games"]:
                for s in ("away", "home"):
                    ids.setdefault(g[s]["abbr"], tid.get(g[s]["abbr"]))
        except Exception as e:
            print("cfb deep: team ids", e)
    tg["plays"] = tg.PASS_ATT + tg.RUSH_ATT
    tg["opp_plays"] = tg.OPP_PASS_ATT + tg.OPP_RUSH_ATT
    agg = tg.groupby("TEAM").agg(gp=("pts", "size"), pts=("pts", "mean"), opp_pts=("opp_pts", "mean"), plays=("plays", "mean"), opp_plays=("opp_plays", "mean"),
                                 pa=("PASS_ATT", "sum"), py=("PASS_YDS", "sum"), cmp=("COMP", "sum"), ra=("RUSH_ATT", "sum"), ry=("RUSH_YDS", "sum"), to=("TO", "mean"),
                                 opa=("OPP_PASS_ATT", "sum"), opy=("OPP_PASS_YDS", "sum"), ocmp=("OPP_COMP", "sum"), ora=("OPP_RUSH_ATT", "sum"),
                                 ory=("OPP_RUSH_YDS", "sum"), oto=("OPP_TO", "mean"))
    agg = agg[agg.gp >= 4]
    agg["ypa"], agg["ypc"], agg["cmp_p"] = agg.py / agg.pa, agg.ry / agg.ra, agg.cmp / agg.pa
    agg["d_ypa"], agg["d_ypc"], agg["d_cmp"] = agg.opy / agg.opa, agg.ory / agg.ora, agg.ocmp / agg.opa
    agg["pr"], agg["d_pr"] = agg.pa / (agg.pa + agg.ra), agg.opa / (agg.opa + agg.ora)
    L = {k: float(agg[k].mean()) for k in ("pts", "plays", "ypa", "ypc", "cmp_p", "to", "pr")}
    L["ppy"] = float(tg.pts.sum() / (tg.PASS_YDS + tg.RUSH_YDS).sum())
    h1 = H1["cfb"]
    UP = data.get("unit_players") or {}
    out = {}
    for g in data["games"]:
        a, h = g["away"]["abbr"], g["home"]["abbr"]
        ia, ih = str(ids.get(a)), str(ids.get(h))
        if ia not in agg.index or ih not in agg.index:
            continue
        hca = 0.0 if g.get("neutral") else HCA["cfb"]
        T = {}
        for t, it, io, home in ((a, ia, ih, False), (h, ih, ia, True)):
            S, O = agg.loc[it], agg.loc[io]
            plays = (S.plays + O.opp_plays) / 2
            ypa = S.ypa * O.d_ypa / L["ypa"]
            ypc = S.ypc * O.d_ypc / L["ypc"]
            cmp = min(max(S.cmp_p * O.d_cmp / L["cmp_p"], .45), .78)
            T[t] = {"S": S, "plays": plays, "ypa": ypa, "ypc": ypc, "cmp": cmp, "id": it,
                    "base": 0.5 * S.pts * O.opp_pts / L["pts"], "home": home, "to": (S.to + O.oto) / 2}
        for t, o in ((a, h), (h, a)):
            X = T[t]
            pr0 = (X["S"].pr + T[o]["S"].d_pr) / 2
            X["pr0"] = pr0
            yds = X["plays"] * (pr0 * X["ypa"] + (1 - pr0) * X["ypc"])
            X["pts"] = X["base"] + 0.5 * yds * L["ppy"] + (hca / 2 if X["home"] else -hca / 2)
        for t, o in ((a, h), (h, a)):
            X = T[t]
            lead = X["pts"] - T[o]["pts"]
            X["plays"] += 0.1 * lead
            X["pr"] = min(max(X["pr0"] - 0.005 * lead, .3), .7)
            X["att"], X["rush"] = X["plays"] * X["pr"], X["plays"] * (1 - X["pr"])
            X["pyds"], X["ryds"] = X["att"] * X["ypa"], X["rush"] * X["ypc"]
        margin = T[h]["pts"] - T[a]["pts"]
        total = T[a]["pts"] + T[h]["pts"]
        players = []
        for t in (a, h):
            X = T[t]
            gone = {norm(re.sub(r"\s*\(.*\)$", "", n)) for n in (UP.get(t) or {}).get("_gone", [])}
            P = pg[pg.TEAM == X["id"]]
            gids = sorted(P.GAME_ID.unique(), key=lambda x: P[P.GAME_ID == x].GAME_DATE.iat[0])
            l4 = set(gids[-4:])
            tm = P.groupby("GAME_ID")[["pass_att", "rush_att", "rec", "pass_td", "rush_td", "rec_td"]].sum()
            tm4 = tm[tm.index.isin(l4)]
            tds = float(P.pass_td.fillna(0).sum() + P.rush_td.fillna(0).sum()) or 1
            team_td = X["pts"] / 7 * 0.82
            by = P.groupby(["PID", "NAME"])[["pass_att", "pass_cmp", "pass_yds", "pass_td", "pass_int", "rush_att", "rush_yds", "rush_td", "rec", "rec_yds", "rec_td"]].sum().reset_index()
            by4 = P[P.GAME_ID.isin(l4)].groupby("PID")[["pass_att", "rush_att", "rec"]].sum()
            by = by[~by.NAME.map(norm).isin(gone)]
            # QB: most pass attempts over the last 4 games
            qbs = by.assign(l4=by.PID.map(by4.pass_att).fillna(0)).sort_values(["l4", "pass_att"], ascending=False)
            qb = qbs.iloc[0] if len(qbs) and qbs.iloc[0].pass_att >= 30 else None
            if qb is not None:
                att = X["att"] * 0.93
                q_cmp = (qb.pass_cmp + L["cmp_p"] * 60) / (qb.pass_att + 60)
                q_ypa = (qb.pass_yds + L["ypa"] * 60) / (qb.pass_att + 60)
                adj = X["cmp"] / max(X["S"].cmp_p, .3)
                players.append({"name": qb.NAME, "team": t, "pos": "QB", "tag": "Neutral", "why": "", "leans": [],
                                "proj": {"pass_att": r(att), "pass_cmp": r(att * min(q_cmp * adj, .8)), "pass_yds": r(att * q_ypa * X["ypa"] / X["S"].ypa, 0),
                                         "pass_td": r(team_td * qb.pass_td / tds, 2), "int": r(att * qb.pass_int / max(qb.pass_att, 1), 2),
                                         **({"carries": r(X["rush"] * qb.rush_att / max(tm.rush_att.sum(), 1))} if qb.rush_att >= 40 else {})}})
            skill = by[(by.PID != (qb.PID if qb is not None else None)) & ((by.rush_att >= 25) | (by.rec >= 10))].copy()
            skill["touch"] = skill.rush_att + skill.rec
            for s in skill.sort_values("touch", ascending=False).head(5).itertuples():
                ru_s, rec_s = s.rush_att / max(tm.rush_att.sum(), 1), s.rec / max(tm.rec.sum(), 1)
                f4 = by4.loc[s.PID] if s.PID in by4.index else None
                ru4 = f4.rush_att / max(tm4.rush_att.sum(), 1) if f4 is not None else 0
                rec4 = f4.rec / max(tm4.rec.sum(), 1) if f4 is not None else 0
                rs, cs = 0.6 * ru4 + 0.4 * ru_s, 0.6 * rec4 + 0.4 * rec_s
                car = X["rush"] * rs
                rec = X["att"] * X["cmp"] * cs
                ypc = (s.rush_yds + L["ypc"] * 20) / (s.rush_att + 20) * X["ypc"] / X["S"].ypc
                ypr = (s.rec_yds + 11.5 * 10) / (s.rec + 10) * X["ypa"] / X["S"].ypa
                proj = {}
                if car >= 0.8:
                    proj.update(carries=r(car), rush_yds=r(car * ypc, 0))
                if rec >= 0.6:
                    proj.update(rec=r(rec), rec_yds=r(rec * ypr, 0))
                if "rush_yds" in proj and "rec_yds" in proj:
                    proj["rush_rec"] = r(proj["rush_yds"] + proj["rec_yds"], 0)
                proj["anytime_td"] = r(1 - math.exp(-team_td * (s.rush_td + s.rec_td) / tds), 2)
                tag, why = "Neutral", ""
                if f4 is None:
                    tag, why = "Reduced role", "no touches in the last 4 games"
                elif rec4 - rec_s >= .06 or ru4 - ru_s >= .1:
                    tag, why = "Elevated role", (f"last 4 games: {rec4:.0%} of catches (season {rec_s:.0%})" if rec4 - rec_s >= .06 else f"last 4 games: {ru4:.0%} of carries (season {ru_s:.0%})")
                elif rec_s - rec4 >= .06 or ru_s - ru4 >= .1:
                    tag, why = "Reduced role", (f"last 4 games: {rec4:.0%} of catches (season {rec_s:.0%})" if rec_s - rec4 >= .06 else f"last 4 games: {ru4:.0%} of carries (season {ru_s:.0%})")
                players.append({"name": s.NAME, "team": t, "pos": "RB" if s.rush_att > s.rec else "WR/TE", "proj": proj, "tag": tag, "why": why, "leans": []})
        fav = h if margin > 0 else a
        notes = [f"{fav} by {abs(margin):.1f}, total {total:.1f}. 1st half {total * h1:.1f} ({a} {T[a]['pts'] * h1:.1f}, {h} {T[h]['pts'] * h1:.1f})."]
        pace = T[a]["plays"] + T[h]["plays"]
        notes.append(f"Pace: about {pace:.0f} offensive plays ({a} {T[a]['plays']:.0f}, {h} {T[h]['plays']:.0f}), "
                     f"{'faster than' if pace > 2 * L['plays'] + 3 else 'slower than' if pace < 2 * L['plays'] - 3 else 'about the same as'} an average FBS game.")
        for t in (a, h):
            X = T[t]
            lean_ = "pass" if X["pr"] >= .55 else "run" if X["pr"] <= .45 else "balanced"
            notes.append(f"{t}: {lean_}-leaning ({X['pr']:.0%} passes: ~{X['att']:.0f} throws for ~{X['pyds']:.0f} yds at {X['ypa']:.1f} a throw, "
                         f"~{X['rush']:.0f} runs for ~{X['ryds']:.0f} at {X['ypc']:.1f} a carry). ~{X['to']:.1f} turnovers.")
        for side in ("away", "home"):
            for u in (g.get("units") or {}).get(side + "_ball", []):
                if str(u.get("text", "")).startswith("Big edge"):
                    if sum(1 for n in notes if n.startswith("Big edge")) < 4:
                        notes.append(u["text"])
        o = g.get("odds") or {}
        if o.get("spread_home") is not None and o.get("total"):
            mk = -o["spread_home"]
            notes.append(f"Market: {h if mk > 0 else a} {-abs(mk):+g}, total {o['total']:g}. This engine is {abs(margin - mk):.1f} pts "
                         f"toward {h if margin > mk else a} on the side and {abs(total - o['total']):.1f} {'over' if total > o['total'] else 'under'} the total.")
        notes.append("Bowl opt-outs that aren't reflected on ESPN's roster can still change these numbers; check the injury and opt-out news before kickoff.")
        teams = {t: {"kv": [["Plays", r(T[t]["plays"])], ["Call mix", f"{T[t]['pr']:.0%} pass · {1 - T[t]['pr']:.0%} run"],
                            ["Throws / runs", f"{r(T[t]['att'], 0):g} / {r(T[t]['rush'], 0):g}"], ["Pass yds", r(T[t]["pyds"], 0)], ["Rush yds", r(T[t]["ryds"], 0)],
                            ["Turnovers", r(T[t]["to"], 2)]],
                     "mix": [{"k": "pass", "label": "Pass yds", "v": r(T[t]["pyds"], 0), "c": "#1c7c4a"}, {"k": "rush", "label": "Rush yds", "v": r(T[t]["ryds"], 0), "c": "#f2b544"}],
                     "mix_note": f"~{T[t]['pyds'] + T[t]['ryds']:.0f} total yards: {T[t]['pyds']:.0f} passing, {T[t]['ryds']:.0f} rushing"} for t in (a, h)}
        out[g["game_id"]] = {"sport": "cfb", "score": {a: r(T[a]["pts"]), h: r(T[h]["pts"])}, "total": r(total), "margin": r(margin), "fav": fav,
                             "h1": {a: r(T[a]["pts"] * h1), h: r(T[h]["pts"] * h1), "total": r(total * h1)}, "h1_share": h1,
                             "teams": teams, "notes": notes, "players": players}
    return out
