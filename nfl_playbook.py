"""'Play Book' for NFL matchup pages, computed from nflverse play-by-play.

Sections per game: officiating (assigned referee's crew tendencies), how they play, who gets the ball,
attack map (each offense vs the defense it faces, by field zone), volume mismatch, where the defense bends,
situational, by opponent type, trenches (line yards per gap) and kicking. Plus a league-wide Teams table.
"""
from __future__ import annotations

import json
import re
import urllib.request

import numpy as np
import pandas as pd

UA = {"User-Agent": "Mozilla/5.0 (matchup-models)"}
NUM = ["pass_attempt", "sack", "rush_attempt", "complete_pass", "epa", "success", "shotgun", "no_huddle", "air_yards",
       "yards_gained", "qb_hit", "penalty", "penalty_yards", "third_down_converted", "third_down_failed", "wp",
       "half_seconds_remaining", "yardline_100", "down", "ydstogo", "qtr", "kick_distance", "qb_scramble", "two_point_attempt",
       "pass_oe", "first_down_penalty", "week"]
PASS_Z = [(d, loc) for d in ("screen", "short", "intermediate", "deep") for loc in ("left", "middle", "right")]
RUN_Z = ["LE", "LT", "LG", "MID", "RG", "RT", "RE"]
ZLAB = {**{f"{d} {l}": f"{d.capitalize()} {l}" for d, l in PASS_Z},
        "LE": "Left end", "LT": "Left tackle", "LG": "Left guard", "MID": "Up the middle", "RG": "Right guard",
        "RT": "Right tackle", "RE": "Right end"}


def r(x, n=3):
    try:
        x = float(x)
    except Exception:
        return None
    return None if np.isnan(x) or np.isinf(x) else round(x, n)


def zone(df):
    z = pd.Series(None, index=df.index, dtype=object)
    pa = df.pass_attempt == 1
    depth = np.select([df.air_yards <= 0, df.air_yards < 10, df.air_yards < 20], ["screen", "short", "intermediate"], "deep")
    z[pa & df.pass_location.notna()] = (pd.Series(depth, index=df.index) + " " + df.pass_location.fillna(""))[pa & df.pass_location.notna()]
    ru = (df.rush_attempt == 1) & df.run_location.notna()
    gap = np.where(df.run_location == "middle", "MID",
                   np.where(df.run_location == "left", np.select([df.run_gap == "end", df.run_gap == "tackle"], ["LE", "LT"], "LG"),
                            np.select([df.run_gap == "end", df.run_gap == "tackle"], ["RE", "RT"], "RG")))
    z[ru] = pd.Series(gap, index=df.index)[ru]
    return z


def line_yards(y):
    y = np.asarray(y, dtype=float)
    return np.where(y < 0, 1.2 * y, np.where(y <= 4, y, np.where(y <= 10, 4 + 0.5 * (y - 4), 7.0)))


def load_pbp(path):
    p = pd.read_csv(path, low_memory=False)
    p = p[p.season_type == "REG"].copy()
    for c in NUM:
        if c in p:
            p[c] = pd.to_numeric(p[c], errors="coerce")
    return p


def referee_assignments(week_games):
    """Published crew-chief assignments (names only) for this week's games, via NFL Savant's matchup feed."""
    out = {}
    for gid in week_games:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://nflsavant.com/api/matchup/{gid}", headers=UA), timeout=20) as r_:
                ref = (json.load(r_).get("referee") or {})
            if ref.get("name"):
                out[gid] = ref["name"]
        except Exception:
            pass
    return out


def ref_profiles(raw, games, seasons):
    pens, gl = [], []
    for s in seasons:
        f = raw / f"play_by_play_{s}.csv.gz"
        if not f.exists():
            continue
        p = pd.read_csv(f, low_memory=False, usecols=["game_id", "season_type", "penalty", "penalty_type", "penalty_yards",
                                                       "first_down_penalty", "penalty_team", "home_team"])
        p = p[(p.season_type == "REG") & (p.penalty == 1)]
        pens.append(p)
    if not pens:
        return {}, {}
    pen = pd.concat(pens)
    g = games[games.season.isin(seasons) & (games.game_type == "REG") & games.home_score.notna() & games.referee.notna()]
    ng = len(g)
    lg_types = pen[pen.game_id.isin(g.game_id)].penalty_type.value_counts() / ng
    league = {"flags": len(pen[pen.game_id.isin(g.game_id)]) / ng, "yards": pen[pen.game_id.isin(g.game_id)].penalty_yards.sum() / ng,
              "auto1": pen[pen.game_id.isin(g.game_id)].first_down_penalty.fillna(0).sum() / ng}
    prof = {}
    rates = {}
    for ref, x in g.groupby("referee"):
        pp = pen[pen.game_id.isin(x.game_id)]
        n = len(x)
        rates[ref] = (pp.penalty_type.value_counts() / n, n)
        prof[ref] = {"games": n, "first": int(x.season.min()), "last": int(x.season.max()),
                     "flags": r(len(pp) / n, 2), "yards": r(pp.penalty_yards.sum() / n, 1), "auto1": r(pp.first_down_penalty.fillna(0).sum() / n, 2),
                     "home_share": r((pp.penalty_team == pp.home_team).mean()),
                     "total_pts": r((x.home_score + x.away_score).mean(), 1)}
    # most distinctive calls, ranked among referees with 30+ games
    big = {k: v for k, v in rates.items() if v[1] >= 30}
    for ref, (tr, n) in rates.items():
        cands = []
        for t, lr in lg_types.items():
            if lr < 0.1:
                continue
            v = tr.get(t, 0.0)
            peers = sorted((rr[0].get(t, 0.0) for rr in big.values()), reverse=True)
            rank = 1 + sum(1 for q in peers if q > v)
            cands.append({"type": t, "rate": r(v, 2), "league": r(lr, 2), "idx": r(v / lr * 100, 0), "rank": rank, "of": len(peers)})
        cands.sort(key=lambda c: -abs(c["idx"] - 100))
        prof[ref]["calls"] = cands[:3]
    return prof, {k: r(v, 2) for k, v in league.items()}


def build(raw, games_path, season, week_games=None):
    from pathlib import Path
    raw = Path(raw)
    games = pd.read_csv(games_path, low_memory=False)
    p = load_pbp(raw / f"play_by_play_{season}.csv.gz")
    g = games[(games.season == season) & (games.game_type == "REG")]
    done = g[g.home_score.notna()]
    pl = p[p.play_type.isin(["pass", "run"]) & (p.two_point_attempt != 1) & p.posteam.notna()].copy()
    pl["dropback"] = ((pl.pass_attempt == 1) | (pl.sack == 1) | (pl.qb_scramble == 1)).astype(int)
    pl["explosive"] = (((pl.pass_attempt == 1) & (pl.yards_gained >= 20)) | ((pl.rush_attempt == 1) & (pl.yards_gained >= 10))).astype(int)
    pl["z"] = zone(pl)
    teams = sorted(set(pl.posteam))
    gp = pl.groupby("posteam").game_id.nunique().to_dict()
    gpd = pl.groupby("defteam").game_id.nunique().to_dict()

    # ---- team-level numbers for "how they play" and the Teams table
    def teamstat(side):
        k = "posteam" if side == "off" else "defteam"
        a = pl.groupby(k)
        rz = pl[pl.yardline_100 <= 20].groupby(k).size()
        th = pl[pl.down == 3].groupby(k)
        d = pd.DataFrame({
            "shotgun": a.shotgun.mean(), "no_huddle": a.no_huddle.mean(), "dropback": a.dropback.mean(),
            "proe": a.pass_oe.mean(), "explosive": a.explosive.mean(), "success": a.success.mean(), "epa": a.epa.mean(),
            "plays_g": a.size() / pd.Series(gp if side == "off" else gpd),
            "sack_rate": pl[pl.dropback == 1].groupby(k).sack.mean(),
            "third": th.third_down_converted.sum() / (th.third_down_converted.sum() + th.third_down_failed.sum()),
            "rz_g": rz / pd.Series(gp if side == "off" else gpd),
            "deep_rate": pl[pl.pass_attempt == 1].assign(dp=lambda x: x.air_yards >= 20).groupby(k).dp.mean(),
        })
        return d
    OFF, DEF = teamstat("off"), teamstat("def")
    pen = p[(p.penalty == 1) & p.penalty_team.notna()]
    pen_g = pen.groupby("penalty_team").size() / pd.Series(gp)
    pen_y = pen.groupby("penalty_team").penalty_yards.sum() / pd.Series(gp)
    lg = {c: float(pl[c].mean()) for c in ("shotgun", "no_huddle", "dropback", "explosive", "success", "epa")}
    lg.update(proe=float(pl.pass_oe.mean()), plays_g=float(OFF.plays_g.mean()), pen_g=float(pen_g.mean()), pen_y=float(pen_y.mean()),
              sack_rate=float(OFF.sack_rate.mean()), third=float(OFF.third.mean()), rz_g=float(OFF.rz_g.mean()), deep_rate=float(OFF.deep_rate.mean()))

    # ---- zone shares
    zs = pl[pl.z.notna()]
    lg_share = zs.z.value_counts(normalize=True)
    off_share = zs.groupby("posteam").z.value_counts(normalize=True).unstack(fill_value=0)
    def_share = zs.groupby("defteam").z.value_counts(normalize=True).unstack(fill_value=0)
    lg_sr = zs.groupby("z").success.mean()
    def_sr = zs.groupby(["defteam", "z"]).success.agg(["mean", "size"]).unstack()
    sr_std = def_sr["mean"].std()

    # ---- trenches: line yards per gap
    ru = pl[(pl.rush_attempt == 1) & pl.z.isin(RUN_Z)].copy()
    ru["ly"] = line_yards(ru.yards_gained)
    lg_ly = ru.groupby("z").ly.mean()
    ol = ru.groupby(["posteam", "z"]).agg(ly=("ly", "mean"), ypc=("yards_gained", "mean"), n=("ly", "size"))
    dl = ru.groupby(["defteam", "z"]).agg(ly=("ly", "mean"), ypc=("yards_gained", "mean"), n=("ly", "size"))

    # ---- offense style for "by opponent type"
    def style(t):
        o, sd = OFF.loc[t], OFF.std()
        if (o.deep_rate - OFF.deep_rate.mean()) / sd.deep_rate >= 1:
            return "Deep-shot"
        zd = (o.dropback - OFF.dropback.mean()) / sd.dropback
        return "Pass-heavy" if zd >= 0.75 else "Run-heavy" if zd <= -0.75 else "Balanced"
    STY = {t: style(t) for t in teams}

    # ---- kicking
    kk = p[p.play_type.isin(["field_goal", "extra_point"]) & p.posteam.notna()]

    out = {}
    for t in teams:
        T = {"style": STY[t]}
        o = OFF.loc[t]
        sd = OFF.std()
        T["how"] = [{"k": k, "label": lab, "v": r(o[k]), "lg": r(lg[k]), "z": r((o[k] - OFF[k].mean()) / sd[k], 1), "fmt": f}
                    for k, lab, f in (("shotgun", "Shotgun", "%"), ("no_huddle", "No-huddle", "%"), ("dropback", "Dropback rate", "%"),
                                      ("proe", "Pass rate vs expected", "pp"), ("explosive", "Explosive play rate", "%"),
                                      ("success", "Success rate", "%"), ("epa", "EPA per play", "3"))]
        # who gets the ball
        mine = pl[pl.posteam == t]
        tg = mine[mine.pass_attempt == 1].dropna(subset=["receiver_player_name"])
        rs = mine[mine.rush_attempt == 1].dropna(subset=["rusher_player_name"])
        touch = []
        for nm in set(tg.receiver_player_name) | set(rs.rusher_player_name):
            a, b = tg[tg.receiver_player_name == nm], rs[rs.rusher_player_name == nm]
            if len(a) + len(b) < 15:
                continue
            main = "rush" if len(b) / max(len(rs), 1) >= len(a) / max(len(tg), 1) else "tgt"
            zz = pd.concat([a.z, b.z]).dropna().value_counts(normalize=True)
            touch.append({"name": nm, "ru": int(len(b)), "tg": int(len(a)), "share": r(len(b) / len(rs) if main == "rush" else len(a) / len(tg)),
                          "of": "rushes" if main == "rush" else "targets", "spot": ZLAB.get(zz.index[0], zz.index[0]) if len(zz) else None,
                          "spot_pct": r(zz.iloc[0]) if len(zz) else None})
        T["who"] = sorted(touch, key=lambda x: -(x["share"] or 0))[:6]
        # zones
        T["zones_off"] = {z: r(off_share.loc[t].get(z, 0), 4) for z in lg_share.index}
        T["zones_def"] = {z: r(def_share.loc[t].get(z, 0), 4) for z in lg_share.index}
        T["bends"] = []
        for z in lg_share.index:
            if (t, ) and z in def_sr["mean"].columns and not pd.isna(def_sr["mean"].loc[t].get(z)):
                v, n = def_sr["mean"].loc[t][z], def_sr["size"].loc[t][z]
                zz = (v - lg_sr[z]) / (sr_std[z] or 1)
                if n >= 15:
                    T["bends"].append({"z": z, "label": ZLAB.get(z, z), "sr": r(v), "lg": r(lg_sr[z]), "diff": r(v - lg_sr[z]), "zscore": r(zz, 2), "n": int(n)})
        # situational (offense + defense)
        T["sit"] = {"third": r(o.third), "third_d": r(DEF.loc[t].third), "sack": r(o.sack_rate), "sack_d": r(DEF.loc[t].sack_rate),
                    "rz_g": r(o.rz_g, 1), "rz_g_d": r(DEF.loc[t].rz_g, 1), "plays_g": r(o.plays_g, 1), "plays_g_d": r(DEF.loc[t].plays_g, 1),
                    "pen_g": r(pen_g.get(t), 1), "pen_y": r(pen_y.get(t), 1)}
        # by opponent type (this team's defense vs offense styles)
        dd = pl[pl.defteam == t]
        base = dd.success.mean()
        T["vs_type"] = []
        for sty in ("Balanced", "Run-heavy", "Pass-heavy", "Deep-shot"):
            x = dd[dd.posteam.map(STY) == sty]
            if len(x):
                T["vs_type"].append({"type": sty, "sr": r(x.success.mean()), "diff": r(x.success.mean() - base), "games": int(x.game_id.nunique()),
                                     "opps": int(x.posteam.nunique()), "snaps": int(len(x))})
        # trenches
        T["ol"] = {z: {"idx": r(ol.loc[(t, z)].ly / lg_ly[z] * 100, 0), "ypc": r(ol.loc[(t, z)].ypc, 1), "n": int(ol.loc[(t, z)].n)}
                   for z in RUN_Z if (t, z) in ol.index}
        T["dl"] = {z: {"idx": r(lg_ly[z] / dl.loc[(t, z)].ly * 100, 0) if dl.loc[(t, z)].ly > 0 else None, "ypc": r(dl.loc[(t, z)].ypc, 1), "n": int(dl.loc[(t, z)].n)}
                   for z in RUN_Z if (t, z) in dl.index}
        # kicking
        fg = kk[(kk.posteam == t) & (kk.play_type == "field_goal")]
        xp = kk[(kk.posteam == t) & (kk.play_type == "extra_point")]
        kick = None
        if len(fg):
            kname = fg.kicker_player_name.mode().iloc[0]
            f = fg[fg.kicker_player_name == kname]
            made = f.field_goal_result == "made"
            kick = {"name": kname, "made": int(made.sum()), "att": int(len(f)), "long": int(f[made].kick_distance.max()) if made.any() else None,
                    "bands": [{"b": lab, "m": int((made & f.kick_distance.between(lo, hi)).sum()), "a": int(f.kick_distance.between(lo, hi).sum())}
                              for lo, hi, lab in ((0, 29, "Under 30"), (30, 39, "30–39"), (40, 49, "40–49"), (50, 80, "50+"))],
                    "xp": f"{int((xp.extra_point_result == 'good').sum())}/{len(xp)}"}
        T["kick"] = kick
        # teams table row
        h, a_ = done[done.home_team == t], done[done.away_team == t]
        w = int((h.home_score > h.away_score).sum() + (a_.away_score > a_.home_score).sum())
        l = int((h.home_score < h.away_score).sum() + (a_.away_score < a_.home_score).sum())
        n = max(w + l, 1)
        T["row"] = {"w": w, "l": l, "pf": r((h.home_score.sum() + a_.away_score.sum()) / n, 1), "pa": r((h.away_score.sum() + a_.home_score.sum()) / n, 1),
                    "off_epa": r(o.epa), "def_epa": r(DEF.loc[t].epa), "off_sr": r(o.success), "def_sr": r(DEF.loc[t].success),
                    "dropback": r(o.dropback), "proe": r(o.proe), "explosive": r(o.explosive), "plays_g": r(o.plays_g, 1),
                    "sack": r(o.sack_rate), "sack_d": r(DEF.loc[t].sack_rate), "third": r(o.third), "third_d": r(DEF.loc[t].third),
                    "style": STY[t]}
        out[t] = T

    # referees
    seasons = [s for s in range(season - 3, season + 1)]
    prof, rl = ref_profiles(raw, games, seasons)
    assigned = referee_assignments(week_games or [])
    return {"season": season, "through": int(p.week.max()), "league": {k: r(v, 4) for k, v in lg.items()},
            "lg_share": {z: r(v, 4) for z, v in lg_share.items()}, "zlab": ZLAB, "pass_z": [f"{d} {l}" for d, l in PASS_Z], "run_z": RUN_Z,
            "teams": out, "refs": prof, "ref_league": rl, "assigned": assigned}
