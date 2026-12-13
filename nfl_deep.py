"""Deep analysis: a separate game-script engine for each NFL matchup page.

It never feeds the matchup model. It reads only numbers that the page already carries (The Details, Play Book,
weather, posted props) plus this season's play-by-play for drive outcomes and player usage, and projects:
score and 1st-half split, pace and play-call mix, drive outcomes (TD / FG / punt / turnover), explosive plays,
and a box score per key player with a role tag and a lean against posted prop lines.
"""
from __future__ import annotations

import math
import re
import unicodedata

import numpy as np
import pandas as pd


def r(x, n=1):
    try:
        x = float(x)
    except Exception:
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, n)


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", s)
    return re.sub(r"[^a-z]", "", s)


def team_drive_profile(p):
    d = p[p.posteam.notna() & p.fixed_drive_result.notna()].drop_duplicates(["game_id", "fixed_drive"])
    d = d[~d.fixed_drive_result.isin(["End of half", "End of game"])]
    kind = np.select([d.fixed_drive_result == "Touchdown", d.fixed_drive_result == "Field goal", d.fixed_drive_result == "Punt",
                      d.fixed_drive_result.isin(["Turnover", "Opp touchdown"]), d.fixed_drive_result == "Turnover on downs"],
                     ["td", "fg", "punt", "to", "downs"], "other")
    d = d.assign(kind=kind)
    off = d.groupby("posteam").kind.value_counts(normalize=True).unstack(fill_value=0)
    dfn = d.groupby("defteam").kind.value_counts(normalize=True).unstack(fill_value=0)
    lg = d.kind.value_counts(normalize=True)
    dpg = d.groupby(["game_id", "posteam"]).size().groupby("posteam").mean()
    return off, dfn, lg, float(dpg.mean())


def player_usage(p):
    pl = p[p.play_type.isin(["pass", "run"]) & p.posteam.notna() & (p.two_point_attempt != 1)].copy()
    games = sorted(pl.game_id.unique())
    out = {}
    for t, x in pl.groupby("posteam"):
        gids = sorted(x.game_id.unique())
        l4 = set(gids[-4:])
        pa = x[x.pass_attempt == 1]
        ru = x[x.rush_attempt == 1]
        rows, names = {}, {}
        for pid, a in pa.dropna(subset=["receiver_player_id"]).groupby("receiver_player_id"):
            rows.setdefault(pid, {})["tg"] = a; names[pid] = a.receiver_player_name.mode().iat[0]
        for pid, a in ru.dropna(subset=["rusher_player_id"]).groupby("rusher_player_id"):
            rows.setdefault(pid, {})["ru"] = a; names.setdefault(pid, a.rusher_player_name.mode().iat[0])
        td_team = int(x.touchdown.fillna(0).sum())
        pl_out = []
        for pid, v in rows.items():
            nm = names[pid]
            tg, rs = v.get("tg", pa.iloc[:0]), v.get("ru", ru.iloc[:0])
            if len(tg) + len(rs) < 12:
                continue
            first = min(pd.concat([tg.game_id, rs.game_id]))   # mid-season arrivals: count only games since they joined
            pa_s, ru_s = pa[pa.game_id >= first], ru[ru.game_id >= first]
            tg4, rs4 = tg[tg.game_id.isin(l4)], rs[rs.game_id.isin(l4)]
            pa4, ru4 = pa[pa.game_id.isin(l4)], ru[ru.game_id.isin(l4)]
            tds = int(tg.pass_touchdown.fillna(0).sum() + rs.rush_touchdown.fillna(0).sum())
            pl_out.append({
                "id": pid, "name": nm, "tg": len(tg), "ru": len(rs),
                "tg_share": len(tg) / max(len(pa_s), 1), "tg_share4": len(tg4) / max(len(pa4), 1),
                "ru_share": len(rs) / max(len(ru_s), 1), "ru_share4": len(rs4) / max(len(ru4), 1),
                "catch": tg.complete_pass.mean() if len(tg) else np.nan, "ypt": tg.yards_gained.mean() if len(tg) else np.nan,
                "ypc": rs.yards_gained.mean() if len(rs) else np.nan, "epa": pd.concat([tg.epa, rs.epa]).mean(),
                "td_share": tds / max(td_team, 1), "tds": tds, "games": int(pd.concat([tg.game_id, rs.game_id]).nunique()),
            })
        qbs = pa[pa.game_id.isin(l4)].passer_player_id.value_counts().to_dict()
        for k, n in pa.passer_player_id.value_counts().items():
            qbs.setdefault(k, n / 100)
        out[t] = {"players": pl_out, "qb_order": list(qbs.keys())}
    qstat = {}
    for pid, q in pl[pl.pass_attempt == 1].dropna(subset=["passer_player_id"]).groupby("passer_player_id"):
        qstat[pid] = {"name": q.passer_player_name.mode().iat[0], "qb_cmp": q.complete_pass.mean(), "qb_ypa": q.yards_gained.mean(),
                      "qb_int": q.interception.mean(), "qb_epa": q.epa.mean(), "n": len(q)}
    for t in out:
        out[t]["qstat"] = qstat
    lg = {"catch": pl[pl.pass_attempt == 1].complete_pass.mean(), "ypt": pl[pl.pass_attempt == 1].yards_gained.mean(),
          "ypc": pl[pl.rush_attempt == 1].yards_gained.mean(), "epa": pl.epa.mean()}
    return out, lg


def half_share(p):
    s = p.dropna(subset=["posteam_score_post"]).groupby(["game_id", "qtr"])[["total_home_score", "total_away_score"]].max().reset_index()
    s["tot"] = s.total_home_score + s.total_away_score
    s = s.pivot(index="game_id", columns="qtr", values="tot").ffill(axis=1)
    if 2 not in s or 4 not in s:
        return 0.49
    return float((s[2] / s[4]).replace([np.inf], np.nan).dropna().clip(0, 1).mean())


def build(data, pbp_path, props_path=None):
    import json
    from pathlib import Path
    p = pd.read_csv(pbp_path, low_memory=False)
    p = p[p.season_type == "REG"]
    for c in ["pass_attempt", "rush_attempt", "complete_pass", "yards_gained", "epa", "interception", "touchdown", "pass_touchdown",
              "rush_touchdown", "qb_scramble", "two_point_attempt", "total_home_score", "total_away_score", "posteam_score_post"]:
        p[c] = pd.to_numeric(p[c], errors="coerce")
    off_dr, def_dr, lg_dr, drives_pg = team_drive_profile(p)
    usage, lg_u = player_usage(p)
    raw = Path(pbp_path).parent
    ros, inj, depth = {}, {}, {}
    try:
        rw = pd.read_csv(raw / f"roster_weekly_{p.season.max()}.csv", low_memory=False).sort_values("week")
        for r_ in rw.drop_duplicates("gsis_id", keep="last").itertuples():
            ros[r_.gsis_id] = (r_.team, r_.status, r_.full_name)
        ij = pd.read_csv(raw / f"injuries_{p.season.max()}.csv", low_memory=False)
        ij = ij[ij.week == ij.week.max()]
        inj = {r_.gsis_id: r_.report_status for r_ in ij.itertuples() if isinstance(r_.report_status, str)}
        dc = pd.read_csv(raw / f"depth_charts_{p.season.max()}.csv", low_memory=False)
        dc = dc[(dc.pos_abb == "QB")]
        dc = dc[dc.dt == dc.groupby("team").dt.transform("max")].sort_values("pos_rank")
        depth = dc.drop_duplicates("team").set_index("team").gsis_id.to_dict()
    except Exception as e:
        print("deep: roster/injury files unavailable:", e)
    def active(pid, t):
        if not ros:
            return True
        x = ros.get(pid)
        return bool(x) and x[0] == t and x[1] == "ACT" and inj.get(pid) != "Out"
    h1 = half_share(p)
    DT, PB = data.get("details") or {}, data.get("playbook") or {}
    props = {}
    if props_path and Path(props_path).exists():
        for pl in json.loads(Path(props_path).read_text()).get("players", []):
            for k, m in pl["markets"].items():
                st, book = k.split("@")
                props.setdefault(norm(pl["name"]), {}).setdefault(st, m["line"])
    al = {"LAR": "LA", "WSH": "WAS"}
    tk = lambda t: al.get(t, t)
    teamsD = DT.get("teams", {})
    teamsP = PB.get("teams", {})
    lgv = lambda side, k: float(np.nanmean([teamsD[t][side][k][0] for t in teamsD if teamsD[t][side][k][0] is not None]))
    L = {k: lgv("off", k) for k in ("ppg", "ypa", "ypr", "cmp_pct", "int", "plays", "giveaways", "pass_td", "rush_td")}
    L["epa"] = PB.get("league", {}).get("epa", 0.0) or 0.0
    L["explosive"] = PB.get("league", {}).get("explosive", 0.1) or 0.1
    out = {}
    for g in data["games"]:
        a, h = tk(g["away"]["abbr"]), tk(g["home"]["abbr"])
        if a not in teamsD or h not in teamsD or a not in teamsP or h not in teamsP:
            continue
        D = {a: teamsD[a], h: teamsD[h]}
        P = {a: teamsP[a], h: teamsP[h]}
        v = lambda t, side, k: D[t][side][k][0]
        w = g.get("weather") or {}
        wx_adj, wx_notes = 0.0, []
        if not w.get("indoor"):
            temp, wind, gust = w.get("temp"), w.get("max_wind") or 0, w.get("max_gust") or 0
            prec = max([x.get("precip", 0) for x in w.get("hours") or []] or [0])
            if temp is not None and temp <= 32:
                wx_adj -= 1.5; wx_notes.append(f"{temp}°F at kickoff")
            if wind >= 20 or gust >= 30:
                wx_adj -= 3.5; wx_notes.append(f"wind to {wind} mph, gusts {gust}")
            elif wind >= 15 or gust >= 25:
                wx_adj -= 2.0; wx_notes.append(f"wind to {wind} mph, gusts {gust}")
            if prec >= 50:
                wx_adj -= 1.5; wx_notes.append(f"{prec}% chance of precipitation")
        T = {}
        for t, o in ((a, h), (h, a)):
            base = v(t, "off", "ppg") * v(o, "def", "ppg") / L["ppg"]
            plays = ((P[t]["sit"]["plays_g"] or L["plays"]) + (P[o]["sit"]["plays_g_d"] or L["plays"])) / 2
            epa = ((P[t]["row"]["off_epa"] or 0) + (P[o]["row"]["def_epa"] or 0)) / 2 - L["epa"]
            pts = 0.6 * base + 0.4 * (L["ppg"] + epa * plays * 0.9)
            pts += 0.9 if t == h else -0.9
            T[t] = {"pts": pts, "plays": plays, "epa_edge": epa}
        for t in (a, h):
            T[t]["pts"] += wx_adj / 2
        margin = T[h]["pts"] - T[a]["pts"]
        # pace and play-call mix
        for t, o in ((a, h), (h, a)):
            lead = (T[t]["pts"] - T[o]["pts"])
            T[t]["plays"] += 0.12 * lead   # leading teams run more clock and snap a few more plays; trailing teams pass
            db = P[t]["row"]["dropback"] or 0.6
            pr = float(np.clip(db - 0.006 * lead + (-0.02 if wx_adj <= -2 else 0), 0.42, 0.75))
            T[t]["pass_rate"], T[t]["dropbacks"], T[t]["rushes"] = pr, T[t]["plays"] * pr, T[t]["plays"] * (1 - pr)
            # drive outcomes
            rate = {k: (off_dr.loc[t].get(k, 0) + def_dr.loc[o].get(k, 0)) / 2 for k in ("td", "fg", "punt", "to", "downs")}
            n_dr = drives_pg * (T[t]["plays"] / L["plays"]) ** 0.5
            T[t]["drives"] = {k: r(v_ * n_dr, 1) for k, v_ in rate.items()}
            T[t]["n_drives"] = r(n_dr, 1)
            T[t]["drive_pts"] = rate["td"] * n_dr * 6.95 + rate["fg"] * n_dr * 3
            exp = ((P[t]["row"]["explosive"] or L["explosive"]))
            T[t]["explosive"] = T[t]["plays"] * exp
            T[t]["to"] = ((v(t, "off", "giveaways") or 0) + (v(o, "def", "giveaways") or 0)) / 2
        for t in (a, h):
            T[t]["pts"] = 0.65 * T[t]["pts"] + 0.35 * T[t]["drive_pts"]
        total = T[a]["pts"] + T[h]["pts"]
        # players
        players = []
        for t, o in ((a, h), (h, a)):
            U = usage.get(t)
            if not U:
                continue
            opp_ypa = v(o, "def", "ypa") / L["ypa"]
            opp_ypr = v(o, "def", "ypr") / L["ypr"]
            opp_cmp = v(o, "def", "cmp_pct") / L["cmp_pct"]
            att = T[t]["dropbacks"] * 0.91
            pass_td = T[t]["drives"]["td"] * ((v(t, "off", "pass_td") or 1) / max((v(t, "off", "pass_td") or 1) + (v(t, "off", "rush_td") or 1), 0.1))
            team_td = T[t]["drives"]["td"]
            qid = next((q for q in U["qb_order"] if active(q, t)), None) or (depth.get(t) if depth.get(t) and active(depth.get(t), t) else None)
            Q = dict(U["qstat"].get(qid) or {"qb_cmp": np.nan, "qb_ypa": np.nan, "qb_int": np.nan, "qb_epa": np.nan})
            Q.setdefault("name", ros.get(qid, (None, None, None))[2] if qid else None)
            U = {**U, **Q, "qb": Q.get("name") if qid else None}
            U["players"] = [z for z in U["players"] if z["id"] != qid and active(z["id"], t)]
            if U["qb"]:
                cmp = float(np.clip((U["qb_cmp"] if not np.isnan(U["qb_cmp"]) else .64) * opp_cmp, .45, .8))
                ypa = (U["qb_ypa"] if not np.isnan(U["qb_ypa"]) else 7) * opp_ypa
                qb = {"name": U["qb"], "team": g["away"]["abbr"] if t == a else g["home"]["abbr"], "pos": "QB",
                      "proj": {"pass_att": r(att), "pass_cmp": r(att * cmp), "pass_yds": r(att * ypa, 0), "pass_td": r(pass_td, 2),
                               "int": r(att * (U["qb_int"] if not np.isnan(U["qb_int"]) else .025), 2)},
                      "eff": r(U["qb_epa"], 3), "tag": "Neutral", "why": ""}
                if not np.isnan(U["qb_epa"]):
                    if U["qb_epa"] < L["epa"] - 0.08:
                        qb["tag"], qb["why"] = "Inefficient", f"EPA per dropback {U['qb_epa']:+.2f} vs league {L['epa']:+.2f}"
                    elif U["qb_epa"] > L["epa"] + 0.12:
                        qb["tag"], qb["why"] = "Efficient", f"EPA per dropback {U['qb_epa']:+.2f} vs league {L['epa']:+.2f}"
                players.append(qb)
            for pl in sorted(U["players"], key=lambda z: -(z["tg"] + z["ru"]))[:6]:
                if pl["name"] == U["qb"]:
                    continue
                ts = 0.6 * pl["tg_share4"] + 0.4 * pl["tg_share"]
                rs = 0.6 * pl["ru_share4"] + 0.4 * pl["ru_share"]
                tg = att * ts
                car = T[t]["rushes"] * rs
                catch = (pl["catch"] * pl["tg"] + lg_u["catch"] * 15) / (pl["tg"] + 15) if pl["tg"] else lg_u["catch"]
                ypt = ((pl["ypt"] if not np.isnan(pl["ypt"]) else lg_u["ypt"]) * pl["tg"] + lg_u["ypt"] * 15) / (pl["tg"] + 15) * opp_ypa
                ypc = ((pl["ypc"] if not np.isnan(pl["ypc"]) else lg_u["ypc"]) * pl["ru"] + lg_u["ypc"] * 20) / (pl["ru"] + 20) * opp_ypr
                lam = team_td * pl["td_share"]
                proj = {}
                if tg >= 0.8:
                    proj.update(targets=r(tg), rec=r(tg * catch), rec_yds=r(tg * ypt, 0))
                if car >= 0.8:
                    proj.update(carries=r(car), rush_yds=r(car * ypc, 0))
                if "rec_yds" in proj and "rush_yds" in proj:
                    proj["rush_rec"] = r(proj["rec_yds"] + proj["rush_yds"], 0)
                proj["anytime_td"] = r(1 - math.exp(-lam), 2)
                d_t, d_r = pl["tg_share4"] - pl["tg_share"], pl["ru_share4"] - pl["ru_share"]
                tag, why = "Neutral", ""
                if d_t >= 0.05 or d_r >= 0.08:
                    tag, why = "Elevated role", f"last 4 games: {pl['tg_share4']:.0%} of targets (season {pl['tg_share']:.0%})" if d_t >= 0.05 else f"last 4 games: {pl['ru_share4']:.0%} of carries (season {pl['ru_share']:.0%})"
                elif d_t <= -0.05 or d_r <= -0.08:
                    tag, why = "Reduced role", f"last 4 games: {pl['tg_share4']:.0%} of targets (season {pl['tg_share']:.0%})" if d_t <= -0.05 else f"last 4 games: {pl['ru_share4']:.0%} of carries (season {pl['ru_share']:.0%})"
                elif pl["epa"] < L["epa"] - 0.12 and pl["tg"] + pl["ru"] >= 30:
                    tag, why = "Inefficient", f"EPA per touch {pl['epa']:+.2f} vs league {L['epa']:+.2f}"
                st_ = inj.get(pl["id"])
                if st_ in ("Questionable", "Doubtful"):
                    why = (why + "; " if why else "") + f"listed {st_} this week"
                players.append({"name": pl["name"], "team": g["away"]["abbr"] if t == a else g["home"]["abbr"], "pos": "RB" if pl["ru"] > pl["tg"] else "WR/TE",
                                "proj": proj, "eff": r(pl["epa"], 3), "tag": tag, "why": why})
        # leans vs posted lines (match "J.Cook" style names on last name + first initial)
        idx = {}
        for k, mk in props.items():
            idx[k] = mk
        def find(nm):
            m = re.match(r"([A-Za-z])\.?\s*(.+)", nm)
            if not m:
                return None
            ini, last = m.group(1).lower(), norm(m.group(2))
            cands = [k for k in idx if k.endswith(last) and k.startswith(ini)]
            return idx[cands[0]] if len(cands) == 1 else None
        for pl in players:
            mk = find(pl["name"]) or {}
            leans = []
            for st, val in pl["proj"].items():
                ln = mk.get(st)
                if not ln or val is None:
                    continue
                line = ln["line"]
                if st == "anytime_td":
                    imp = 100 / (ln["over"] + 100) if ln["over"] > 0 else -ln["over"] / (-ln["over"] + 100)
                    d = val - imp
                    leans.append({"stat": st, "line": line, "proj": val, "book_p": r(imp, 2), "lean": "Yes" if d >= .06 else "No" if d <= -.06 else "Neutral"})
                    continue
                d = (val - line) / max(line, 1)
                if line >= 5 and (val / line < 0.5 or val / line > 2):
                    leans.append({"stat": st, "line": line, "proj": val, "diff": r(d * 100, 0), "lean": "Role unclear"})
                    continue
                leans.append({"stat": st, "line": line, "proj": val, "diff": r(d * 100, 0), "lean": "Over" if d >= .08 else "Under" if d <= -.08 else "Neutral"})
            pl["leans"] = leans
            if any(l["lean"] == "Role unclear" for l in leans):
                pl["tag"], pl["why"] = "Role unclear", "the posted lines imply a much bigger (or smaller) role than his recent usage, often a return from injury"
        # narrative
        fav, dog = (h, a) if margin > 0 else (a, h)
        ab = {a: g["away"]["abbr"], h: g["home"]["abbr"]}
        notes = []
        notes.append(f"{ab[fav]} by {abs(margin):.1f}, total {total:.1f}. 1st half {total * h1:.1f} ({ab[a]} {T[a]['pts'] * h1:.1f}, {ab[h]} {T[h]['pts'] * h1:.1f}).")
        pace = T[a]["plays"] + T[h]["plays"]
        notes.append(f"Pace: about {pace:.0f} offensive plays ({ab[a]} {T[a]['plays']:.0f}, {ab[h]} {T[h]['plays']:.0f}), {'faster than' if pace > 2 * L['plays'] + 2 else 'slower than' if pace < 2 * L['plays'] - 2 else 'about the same as'} an average game.")
        for t in (a, h):
            lean = "pass" if T[t]["pass_rate"] >= 0.6 else "run" if T[t]["pass_rate"] <= 0.52 else "balanced"
            dr = T[t]["drives"]
            notes.append(f"{ab[t]}: {lean}-leaning call mix ({T[t]['pass_rate']:.0%} dropbacks: ~{T[t]['dropbacks']:.0f} dropbacks, ~{T[t]['rushes']:.0f} runs). On ~{T[t]['n_drives']} drives: {dr['td']} TDs, {dr['fg']} FGs, {dr['punt']} punts, {dr['to']} turnovers. ~{T[t]['explosive']:.1f} explosive plays.")
        if wx_notes:
            notes.append("Weather: " + ", ".join(wx_notes) + f", worth about {wx_adj:+.1f} points to the total in this engine.")
        gaps = []
        for t, o in ((a, h), (h, a)):
            ol, dl = P[t]["ol"], P[o]["dl"]
            best = max(((z, ol[z]["idx"] - (dl.get(z, {}).get("idx") or 100)) for z in ol if ol[z]["idx"] is not None), key=lambda x: x[1], default=None)
            if best and best[1] >= 20:
                gaps.append(f"{ab[t]}'s best run lane is {PB['zlab'].get(best[0], best[0]).lower()} (line-yards edge {best[1]:+.0f}).")
        notes += gaps
        out[g["game_id"]] = {
            "score": {ab[a]: r(T[a]["pts"]), ab[h]: r(T[h]["pts"])}, "total": r(total), "margin": r(margin), "fav": ab[fav],
            "h1": {ab[a]: r(T[a]["pts"] * h1), ab[h]: r(T[h]["pts"] * h1), "total": r(total * h1)}, "h1_share": r(h1, 3),
            "teams": {ab[t]: {"plays": r(T[t]["plays"]), "pass_rate": r(T[t]["pass_rate"], 3), "dropbacks": r(T[t]["dropbacks"]), "rushes": r(T[t]["rushes"]),
                              "drives": T[t]["drives"], "n_drives": T[t]["n_drives"], "explosive": r(T[t]["explosive"]), "turnovers": r(T[t]["to"], 2),
                              "epa_edge": r(T[t]["epa_edge"], 3)} for t in (a, h)},
            "weather_adj": r(wx_adj), "notes": notes, "players": players,
        }
    return out
