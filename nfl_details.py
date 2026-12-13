"""'The Details' for NFL matchup pages: every offensive and defensive team stat, computed from nflverse
play-by-play for the current regular season, with league ranks. Opponent (defense) stats are what a team allows."""
from __future__ import annotations

import numpy as np
import pandas as pd

# key, label, group, fmt, higher_is_better_for_offense (None = neutral, ranked by most)
STATS = [
    ("pass_att", "Pass attempts per game", "Passing", "1", None),
    ("cmp", "Completions per game", "Passing", "1", True),
    ("inc", "Incompletions per game", "Passing", "1", False),
    ("cmp_pct", "Completion %", "Passing", "%", True),
    ("pass_yds", "Passing yards per game (net of sacks)", "Passing", "1", True),
    ("gross_pass_yds", "Gross passing yards per game", "Passing", "1", True),
    ("ypa", "Yards per pass attempt", "Passing", "2", True),
    ("ypc_pass", "Yards per completion", "Passing", "2", True),
    ("pass_fd", "Passing first downs per game", "Passing", "1", True),
    ("pass_td", "Passing touchdowns per game", "Passing", "2", True),
    ("pass_td_pct", "Passing touchdown %", "Passing", "%", True),
    ("int", "Interceptions per game", "Passing", "2", False),
    ("rating", "Team passer rating", "Passing", "1", True),
    ("sacks", "Sacks per game", "Passing", "2", False),
    ("sack_pct", "Sack % (sacks per dropback)", "Passing", "%", False),
    ("pass_play_pct", "Passing play %", "Passing", "%", None),
    ("pass_yds_pct", "Passing yards %", "Passing", "%", None),
    ("pass_fd_pct", "Passing first down %", "Passing", "%", None),
    ("rush_att", "Rushing attempts per game", "Rushing", "1", None),
    ("rush_yds", "Rushing yards per game", "Rushing", "1", True),
    ("rush_fd", "Rushing first downs per game", "Rushing", "1", True),
    ("rush_td", "Rushing touchdowns per game", "Rushing", "2", True),
    ("ypr", "Yards per rush attempt", "Rushing", "2", True),
    ("rush_play_pct", "Rushing play %", "Rushing", "%", None),
    ("rush_td_pct", "Rushing touchdown %", "Rushing", "%", True),
    ("rush_fd_pct", "Rushing first down %", "Rushing", "%", None),
    ("rush_yds_pct", "Rushing yards %", "Rushing", "%", None),
    ("ppg", "Points per game", "Overall", "1", True),
    ("yds", "Yards per game", "Overall", "1", True),
    ("plays", "Plays per game", "Overall", "1", None),
    ("ypp", "Yards per play", "Overall", "2", True),
    ("fd", "First downs per game", "Overall", "1", True),
    ("fd_per_play", "First downs per play", "Overall", "3", True),
    ("third", "Third downs per game", "Overall", "1", None),
    ("third_conv", "Third down conversions per game", "Overall", "1", True),
    ("third_pct", "Third down conversion %", "Overall", "%", True),
    ("fourth", "Fourth downs per game", "Overall", "2", None),
    ("fourth_conv", "Fourth down conversions per game", "Overall", "2", True),
    ("fourth_pct", "Fourth down conversion %", "Overall", "%", True),
    ("rz_td_pct", "Red zone touchdown %", "Overall", "%", True),
    ("giveaways", "Turnovers per game", "Overall", "2", False),
    ("pen_yds", "Penalty yards per game", "Overall", "1", False),
    ("top", "Time of possession (excl. OT)", "Overall", "top", None),
    ("top_pct", "Time of possession % (excl. OT)", "Overall", "%", None),
    ("sec_play", "Seconds per play", "Overall", "1", None),
    ("punts_play", "Punts per play", "Overall", "3", False),
    ("punts_score", "Punts per offensive score", "Overall", "2", False),
    ("tackles", "Tackles per game", "Tackles", "1", None),
    ("solo", "Solo tackles per game", "Tackles", "1", None),
    ("assist", "Assisted tackles per game", "Tackles", "1", None),
]


def _secs(s):
    try:
        m, x = str(s).split(":")
        return int(m) * 60 + int(x)
    except Exception:
        return np.nan


def _tackles(p):
    rows = []
    for c in ["solo_tackle_1_team", "solo_tackle_2_team", "tackle_with_assist_1_team", "tackle_with_assist_2_team"]:
        if c in p:
            rows.append(p[["game_id", c]].dropna().rename(columns={c: "team"}).assign(kind="solo"))
    for i in range(1, 5):
        c = f"assist_tackle_{i}_team"
        if c in p:
            rows.append(p[["game_id", c]].dropna().rename(columns={c: "team"}).assign(kind="assist"))
    return pd.concat(rows) if rows else pd.DataFrame(columns=["game_id", "team", "kind"])


def side_stats(p, drives, tk, key):
    """Stats for every team grouped by `key` ('posteam' = its offense, 'defteam' = what its defense allows)."""
    out = {}
    plays_all = p[p.play_type.isin(["pass", "run", "qb_kneel", "qb_spike"]) & (p.two_point_attempt != 1)]
    for t, d in plays_all.groupby(key):
        gp = p.loc[(p.posteam == t) | (p.defteam == t), "game_id"].nunique()
        if not gp:
            continue
        dp = d[(d.pass_attempt == 1) & (d.sack != 1)]
        sk = d[d.sack == 1]
        rr = d[(d.rush_attempt == 1)]
        att, cmp_, ints = len(dp), int(dp.complete_pass.sum()), int(dp.interception.sum())
        gross = float(dp.loc[dp.complete_pass == 1, "yards_gained"].sum())
        sack_yds = float(sk.yards_gained.sum())
        net = gross + sack_yds
        ptd = int(dp.pass_touchdown.sum())
        ryds, rtd = float(rr.yards_gained.sum()), int(rr.rush_touchdown.sum())
        pfd, rfd = int(d.first_down_pass.sum()), int(d.first_down_rush.sum())
        allfd = int(p.loc[p[key] == t, "first_down"].fillna(0).sum())
        n_plays, yds = len(d), net + ryds
        th = d[(d.down == 3) & ((d.third_down_converted == 1) | (d.third_down_failed == 1))]
        fo = d[(d.down == 4) & ((d.fourth_down_converted == 1) | (d.fourth_down_failed == 1))]
        a = min(max((cmp_ / att - .3) * 5, 0), 2.375) if att else 0
        b = min(max((gross / att - 3) * .25, 0), 2.375) if att else 0
        c = min(max(ptd / att * 20, 0), 2.375) if att else 0
        e = min(max(2.375 - ints / att * 25, 0), 2.375) if att else 0
        dr = drives[drives[key] == t]
        top = dr.top_s.sum()
        opp_key = "defteam" if key == "posteam" else "posteam"
        top_opp = drives[drives[opp_key] == t].top_s.sum()
        scores = int(dr.fixed_drive_result.isin(["Touchdown", "Field goal"]).sum())
        punts = int(p.loc[(p[key] == t) & (p.punt_attempt == 1)].shape[0])
        rz = dr[dr.inside20 > 0]
        pts = np.nan
        own = p[p[key] == t]
        give = int(own.interception.fillna(0).sum() + own.fumble_lost.fillna(0).sum())
        tg = (p.posteam == t) | (p.defteam == t)
        pen = float(p.loc[tg & (p.penalty == 1) & ((p.penalty_team == t) if key == "posteam" else (p.penalty_team != t)), "penalty_yards"].sum())
        if key == "posteam":
            tt = tk[tk.team == t]
        else:
            games = p.loc[(p.posteam == t) | (p.defteam == t), "game_id"].unique()
            tt = tk[tk.game_id.isin(games) & (tk.team != t)]
        solo, assist = int((tt.kind == "solo").sum()), int((tt.kind == "assist").sum())
        s = {
            "pass_att": att / gp, "cmp": cmp_ / gp, "inc": (att - cmp_) / gp, "cmp_pct": cmp_ / att if att else np.nan,
            "pass_yds": net / gp, "gross_pass_yds": gross / gp, "ypa": gross / att if att else np.nan,
            "ypc_pass": gross / cmp_ if cmp_ else np.nan, "pass_fd": pfd / gp, "pass_td": ptd / gp,
            "pass_td_pct": ptd / att if att else np.nan, "int": ints / gp, "rating": (a + b + c + e) / 6 * 100,
            "sacks": len(sk) / gp, "sack_pct": len(sk) / (att + len(sk)) if att else np.nan,
            "pass_play_pct": (att + len(sk)) / n_plays, "pass_yds_pct": net / yds if yds else np.nan,
            "pass_fd_pct": pfd / allfd if allfd else np.nan,
            "rush_att": len(rr) / gp, "rush_yds": ryds / gp, "rush_fd": rfd / gp, "rush_td": rtd / gp,
            "ypr": ryds / len(rr) if len(rr) else np.nan, "rush_play_pct": len(rr) / n_plays,
            "rush_td_pct": rtd / len(rr) if len(rr) else np.nan, "rush_fd_pct": rfd / allfd if allfd else np.nan,
            "rush_yds_pct": ryds / yds if yds else np.nan,
            "ppg": pts / gp, "yds": yds / gp, "plays": n_plays / gp, "ypp": yds / n_plays, "fd": allfd / gp,
            "fd_per_play": allfd / n_plays, "third": len(th) / gp, "third_conv": th.third_down_converted.sum() / gp,
            "third_pct": th.third_down_converted.sum() / len(th) if len(th) else np.nan, "fourth": len(fo) / gp,
            "fourth_conv": fo.fourth_down_converted.sum() / gp,
            "fourth_pct": fo.fourth_down_converted.sum() / len(fo) if len(fo) else np.nan,
            "rz_td_pct": (rz.fixed_drive_result == "Touchdown").sum() / len(rz) if len(rz) else np.nan,
            "giveaways": give / gp, "pen_yds": pen / gp,
            "top": top / gp, "top_pct": top / (top + top_opp) if top + top_opp else np.nan,
            "sec_play": top / n_plays if n_plays else np.nan, "punts_play": punts / n_plays,
            "punts_score": punts / scores if scores else np.nan,
            "tackles": (solo + assist) / gp, "solo": solo / gp, "assist": assist / gp, "gp": gp,
        }
        out[t] = s
    return out


def build(pbp_path, season):
    p = pd.read_csv(pbp_path, low_memory=False)
    p = p[(p.season_type == "REG") & p.posteam.notna() & p.defteam.notna()].copy()
    for c in ["pass_attempt", "sack", "rush_attempt", "complete_pass", "interception", "pass_touchdown", "rush_touchdown",
              "first_down_pass", "first_down_rush", "first_down", "third_down_converted", "third_down_failed",
              "fourth_down_converted", "fourth_down_failed", "punt_attempt", "two_point_attempt", "fumble_lost", "penalty",
              "penalty_yards", "yards_gained"]:
        p[c] = pd.to_numeric(p[c], errors="coerce").fillna(0)
    dv = p[p.qtr <= 4].drop_duplicates(["game_id", "fixed_drive"])[["game_id", "fixed_drive", "posteam", "defteam",
                                                                       "drive_time_of_possession", "fixed_drive_result",
                                                                       "drive_inside20"]].copy()
    dv["top_s"] = dv.drive_time_of_possession.map(_secs)
    dv["inside20"] = pd.to_numeric(dv.drive_inside20, errors="coerce").fillna(0)
    # points per drive owner from final scores per game (posteam_score_post deltas are noisy); use game totals instead
    last = p.sort_values("play_id").groupby(["game_id", "posteam"]).posteam_score_post.max().rename("pts").reset_index()
    tk = _tackles(p)
    off, dfn = side_stats(p, dv, tk, "posteam"), side_stats(p, dv, tk, "defteam")
    # points scored / allowed
    for t in off:
        gpts = last[last.posteam == t].pts.sum()
        off[t]["ppg"] = gpts / off[t]["gp"]
    opp = last.merge(last, on="game_id", suffixes=("", "_o"))
    opp = opp[opp.posteam != opp.posteam_o]
    for t in dfn:
        dfn[t]["ppg"] = opp[opp.posteam == t].pts_o.sum() / dfn[t]["gp"] if t in set(opp.posteam) else np.nan
    teams = sorted(set(off) & set(dfn))
    res = {t: {"off": {}, "def": {}} for t in teams}
    for side, src in (("off", off), ("def", dfn)):
        for k, _, _, _, hib in STATS:
            vals = pd.Series({t: src[t].get(k, np.nan) for t in teams}, dtype=float)
            good_high = True if hib is None else (hib if side == "off" else not hib)
            rk = vals.rank(ascending=not good_high, method="min")
            for t in teams:
                v = vals[t]
                res[t][side][k] = [None if pd.isna(v) else round(float(v), 4), None if pd.isna(rk[t]) else int(rk[t])]
    gp_max = max(off[t]["gp"] for t in teams)
    return {"season": season, "games_through": int(p.week.max()), "n_teams": len(teams), "gp_max": gp_max,
            "stats": [{"k": k, "label": lb, "group": g, "fmt": f, "dir": None if hib is None else (1 if hib else -1)}
                      for k, lb, g, f, hib in STATS], "teams": res}
