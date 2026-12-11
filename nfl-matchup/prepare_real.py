"""
Turn raw nflverse downloads (data_real/raw/) into the engine's data bundle (data_real/).

Inputs (all from github.com/nflverse):
  games.csv, stats_team_week_{2021..season}.csv, injuries_{season}.csv,
  depth_charts_{season}.csv, roster_{season}.csv, roster_weekly_{season}.csv,
  stats_player_week_{season}.csv, snap_counts_{season}.csv, play_by_play_{season}.csv.gz

Outputs: games.csv, team_games.csv, players.csv, production.csv, injuries.csv,
         game_control.csv, meta.json

Choices (documented here because they are data decisions, not model ones):
* Depth chart on the field = the LATEST ESPN snapshot per team, mapped onto
  11 personnel (3WR/1TE) vs nickel. 3-4 teams: OLBs -> EDGE, DEs -> DT, NT sits.
  4-3 teams: DEs -> EDGE, DTs -> DT, SLB sits. Backup = next rank at that spot.
* "Week 1 starter" = rank-1 on the last snapshot before the opener, OR rank-1 now.
* Early production = weeks 1..EARLY_WEEKS: QB dropbacks, RB carries+targets,
  WR/TE targets, OL offensive snaps, DL 50% defensive snaps + 50% (sacks+QB hits),
  LB/DB defensive snaps.
* Injury report = the most recent official report with game statuses, plus every
  player on the Reserve list (weekly roster status RES) shown as IR.
* Game control = mean of (2*WP - 1) over all plays from nflverse play-by-play.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from nflmodel.loaders import TEAM_FIX, team_games_from_nflverse

EARLY_WEEKS = 4
GROUP_OF = {"QB": "QB", "RB": "RB", "FB": "RB", "WR": "WR", "TE": "TE",
            "T": "OL", "G": "OL", "C": "OL", "OT": "OL", "OG": "OL", "OL": "OL",
            "DE": "DL", "DT": "DL", "NT": "DL", "DL": "DL",
            "LB": "LB", "ILB": "LB", "OLB": "LB", "MLB": "LB",
            "CB": "DB", "S": "DB", "FS": "DB", "SS": "DB", "DB": "DB"}

# slot -> candidate ESPN spots (first available wins). For WR, pos_slot order matters.
OFF_MAP = {"QB1": ["QB"], "RB1": ["RB"], "TE1": ["TE"], "LT": ["LT"], "LG": ["LG"], "C": ["C"],
           "RG": ["RG"], "RT": ["RT"]}
DEF_MAP_43 = {"EDGE1": ["LDE"], "DT1": ["LDT", "NT"], "DT2": ["RDT", "NT"], "EDGE2": ["RDE"],
              "LB1": ["MLB", "LILB"], "LB2": ["WLB", "RILB", "SLB"],
              "CB1": ["LCB"], "CB2": ["RCB"], "NB": ["NB"], "S1": ["SS"], "S2": ["FS"]}
DEF_MAP_34 = {"EDGE1": ["WLB", "LOLB"], "DT1": ["LDE", "NT"], "DT2": ["RDE", "NT"], "EDGE2": ["SLB", "ROLB"],
              "LB1": ["LILB", "MLB"], "LB2": ["RILB", "WLB"],
              "CB1": ["LCB"], "CB2": ["RCB"], "NB": ["NB"], "S1": ["SS"], "S2": ["FS"]}
SLOT_POS = {"QB1": "QB", "RB1": "RB", "WR1": "WR", "WR2": "WR", "WR3": "WR", "TE1": "TE", "LT": "LT",
            "LG": "LG", "C": "C", "RG": "RG", "RT": "RT", "EDGE1": "EDGE", "EDGE2": "EDGE", "DT1": "DT",
            "DT2": "DT", "LB1": "LB", "LB2": "LB", "CB1": "CB", "CB2": "CB", "NB": "NB", "S1": "S", "S2": "S"}
SLOT_GROUP = {"QB1": "QB", "RB1": "RB", "WR1": "WR", "WR2": "WR", "WR3": "WR", "TE1": "TE", "LT": "OL",
              "LG": "OL", "C": "OL", "RG": "OL", "RT": "OL", "EDGE1": "DL", "EDGE2": "DL", "DT1": "DL",
              "DT2": "DL", "LB1": "LB", "LB2": "LB", "CB1": "DB", "CB2": "DB", "NB": "DB", "S1": "DB", "S2": "DB"}


def fix(df, cols):
    for c in cols:
        if c in df.columns:
            df[c] = df[c].replace(TEAM_FIX)
    return df


def map_chart(chart: pd.DataFrame) -> dict[str, list[str]]:
    """chart: one team's snapshot -> {slot: [gsis_id rank1, rank2, ...]}"""
    out = {}
    off = chart[chart.pos_grp.str.contains("WR")]
    wr = off[off.pos_abb == "WR"]
    for k, s in enumerate(sorted(wr.pos_slot.unique())[:3]):
        out[f"WR{k + 1}"] = wr[wr.pos_slot == s].sort_values("pos_rank").gsis_id.tolist()
    if "WR3" not in out:  # team lists only two WR spots: promote the best remaining receiver
        taken = {v[0] for v in out.values() if v}
        rest = wr.sort_values("pos_rank").gsis_id.drop_duplicates()
        rest = [x for x in rest if x not in taken]
        if rest:
            out["WR3"] = rest
    for slot, cands in OFF_MAP.items():
        for c in cands:
            sub = off[off.pos_abb == c].sort_values("pos_rank")
            if len(sub):
                out[slot] = sub.gsis_id.tolist()
                break
    de = chart[chart.pos_grp.str.contains(" D")]
    mp = DEF_MAP_34 if de.pos_grp.str.contains("3-4").any() else DEF_MAP_43
    used = set()
    for slot, cands in mp.items():
        for c in cands:
            if c in used:
                continue
            sub = de[de.pos_abb == c].sort_values("pos_rank")
            if len(sub):
                out[slot] = sub.gsis_id.tolist()
                used.add(c)
                break
    return out


def main(raw: Path, out: Path, season: int, week: int):
    out.mkdir(parents=True, exist_ok=True)
    games = fix(pd.read_csv(raw / "games.csv"), ["home_team", "away_team"])
    games = games[games.season >= 2002]
    games.to_csv(out / "games.csv", index=False)

    ts = pd.concat([pd.read_csv(f, low_memory=False) for f in sorted(raw.glob("stats_team_week_*.csv"))])
    tg = team_games_from_nflverse(ts, games)
    tg.to_csv(out / "team_games.csv", index=False)

    # ---------------- rosters & depth charts ----------------
    roster = fix(pd.read_csv(raw / f"roster_weekly_{season}.csv", low_memory=False), ["team"])
    roster = roster[roster.week <= week - 1]
    latest = roster.sort_values("week").groupby("gsis_id").tail(1)
    info = latest.set_index("gsis_id")

    dc = fix(pd.read_csv(raw / f"depth_charts_{season}.csv",
                         usecols=["dt", "team", "pos_grp", "pos_abb", "pos_slot", "pos_rank", "player_name", "gsis_id"]),
             ["team"])
    opener = games[(games.season == season) & (games.week == 1)].gameday.min()
    now = dc[dc.dt == dc.groupby("team").dt.transform("max")]
    pre = dc[dc.dt.str[:10] <= opener]
    wk1 = pre[pre.dt == pre.groupby("team").dt.transform("max")]

    # ---------------- early production ----------------
    ps = fix(pd.read_csv(raw / f"stats_player_week_{season}.csv", low_memory=False), ["team"])
    ps = ps[(ps.week <= EARLY_WEEKS) & (ps.season_type == "REG")]
    sc = fix(pd.read_csv(raw / f"snap_counts_{season}.csv"), ["team"])
    sc = sc[(sc.week <= EARLY_WEEKS) & (sc.game_type == "REG")]
    pfr2gsis = roster.dropna(subset=["pfr_id"]).drop_duplicates("pfr_id").set_index("pfr_id").gsis_id
    sc["gsis_id"] = sc.pfr_player_id.map(pfr2gsis)
    snaps = sc.groupby(["gsis_id", "team"])[["offense_snaps", "defense_snaps"]].sum().reset_index()
    agg = ps.groupby(["player_id", "team"]).agg(
        pos=("position", "last"), att=("attempts", "sum"), sk=("sacks_suffered", "sum"),
        car=("carries", "sum"), tgt=("targets", "sum"),
        dsk=("def_sacks", "sum"), qbh=("def_qb_hits", "sum")).reset_index().rename(columns={"player_id": "gsis_id"})
    prod = snaps.merge(agg, on=["gsis_id", "team"], how="outer").fillna({"offense_snaps": 0, "defense_snaps": 0})
    prod["pos"] = prod.pos.fillna(prod.gsis_id.map(info.position))
    prod["group"] = prod.pos.map(GROUP_OF)
    prod = prod.dropna(subset=["group", "gsis_id"]).fillna(0)
    rows = []
    for (team, grp), d in prod.groupby(["team", "group"]):
        if grp == "QB":
            v, metric = d.att + d.sk, "dropbacks"
        elif grp == "RB":
            v, metric = d.car + d.tgt, "touches"
        elif grp in ("WR", "TE"):
            v, metric = d.tgt, "targets"
        elif grp == "OL":
            v, metric = d.offense_snaps, "snaps"
        elif grp == "DL":
            s, pr = d.defense_snaps, d.dsk + d.qbh
            v = 0.5 * s / max(s.sum(), 1) + 0.5 * pr / max(pr.sum(), 1)
            metric = "snaps + pressures"
        else:
            v, metric = d.defense_snaps, "snaps"
        tot = v.sum()
        if tot <= 0:
            continue
        for pid, val in zip(d.gsis_id, v):
            if val > 0:
                rows.append(dict(team=team, player_id=pid, group=grp, metric=metric,
                                 value=round(float(val), 3), share=round(float(val / tot), 4)))
    production = pd.DataFrame(rows)
    production.to_csv(out / "production.csv", index=False)

    # ---------------- players.csv ----------------
    def name(pid, fallback=""):
        return info.full_name.get(pid, fallback) if pid in info.index else fallback

    players = {}
    for team, chart in now.groupby("team"):
        m_now = map_chart(chart)
        m_wk1 = map_chart(wk1[wk1.team == team]) if (wk1.team == team).any() else {}
        wk1_starters = {v[0] for v in m_wk1.values() if v}
        for slot, ids in m_now.items():
            ids = [i for i in ids if isinstance(i, str)]
            if not ids:
                continue
            starter_id = ids[0]
            # keep a Week-1 starter who has since left the chart (e.g. now on IR) visible in his slot
            w1 = m_wk1.get(slot, [None])[0]
            if isinstance(w1, str) and w1 != starter_id and info.status.get(w1, "") == "RES" and info.team.get(w1) == team:
                ids = [w1] + ids
                starter_id = w1
            for rank, pid in enumerate(ids[:3]):
                key = (team, pid)
                if key in players and players[key]["slot"]:
                    continue
                players[key] = dict(team=team, player_id=pid,
                                    name=name(pid, chart.loc[chart.gsis_id == pid, "player_name"].head(1).squeeze() if (chart.gsis_id == pid).any() else pid),
                                    position=SLOT_POS[slot] if rank == 0 else (info.position.get(pid, SLOT_POS[slot]) if pid in info.index else SLOT_POS[slot]),
                                    group=SLOT_GROUP[slot],
                                    slot=slot if rank == 0 else f"{slot}_{rank + 1}",
                                    jersey=int(info.jersey_number.get(pid)) if pid in info.index and pd.notna(info.jersey_number.get(pid)) else 0,
                                    starter=(rank == 0) or pid in wk1_starters,
                                    backup_slot=f"{slot}_2" if rank == 0 and len(ids) > 1 else "")
    for r in production.itertuples():
        if (r.team, r.player_id) not in players:
            players[(r.team, r.player_id)] = dict(team=r.team, player_id=r.player_id, name=name(r.player_id, r.player_id),
                                                  position=info.position.get(r.player_id, r.group) if r.player_id in info.index else r.group,
                                                  group=r.group, slot="", jersey=0, starter=False, backup_slot="")
    pl = pd.DataFrame(players.values())
    pl.to_csv(out / "players.csv", index=False)

    # ---------------- injuries ----------------
    inj = fix(pd.read_csv(raw / f"injuries_{season}.csv"), ["team"])
    inj = inj[inj.season_type == "REG"]
    rep_week = int(inj.week.max())
    rep = inj[(inj.week == rep_week) & inj.report_status.notna()].copy()
    rep["report_status"] = rep.report_status.str.upper()
    rep["practice_status"] = (rep.practice_status.fillna("").str.replace("Did Not Participate In Practice", "DNP")
                              .str.replace("Limited Participation in Practice", "LIMITED")
                              .str.replace("Full Participation in Practice", "FULL"))
    res = latest[(latest.status == "RES") & latest.team.isin(pl.team.unique())]
    ir = pd.DataFrame({"season": season, "week": rep_week, "team": res.team, "gsis_id": res.gsis_id,
                       "full_name": res.full_name, "position": res.position, "report_status": "IR",
                       "practice_status": "", "report_primary_injury": "Reserve list"})
    ir = ir[~ir.gsis_id.isin(rep.gsis_id)]
    # Only keep reserve players who matter: in production or on a chart.
    relevant = set(pl.player_id) | set(production.player_id)
    ir = ir[ir.gsis_id.isin(relevant)]
    cols = ["season", "week", "team", "gsis_id", "full_name", "position", "report_status",
            "practice_status", "report_primary_injury"]
    injuries = pd.concat([rep[cols], ir[cols]]).fillna("")
    # names in the injury report must match players.csv names
    nm = pl.drop_duplicates("player_id").set_index("player_id").name
    injuries["full_name"] = injuries.gsis_id.map(nm).fillna(injuries.full_name)
    # games already missed this season (already reflected in results-based ratings)
    sc_all = fix(pd.read_csv(raw / f"snap_counts_{season}.csv"), ["team"])
    sc_all = sc_all[(sc_all.game_type == "REG") & (sc_all.week <= week - 1)]
    sc_all["gsis_id"] = sc_all.pfr_player_id.map(pfr2gsis)
    played = sc_all[(sc_all.offense_snaps + sc_all.defense_snaps) > 0].groupby("gsis_id").week.max()
    tw = tg[(tg.season == season) & (tg.week <= week - 1)].groupby("team").week.apply(sorted)
    def missed(r):
        weeks = tw.get(r.team, [])
        last = played.get(r.gsis_id, 0)
        return sum(1 for w in weeks if w > last)
    injuries["games_missed"] = [missed(r) for r in injuries.itertuples()]
    injuries["team_games"] = [len(tw.get(t, [])) for t in injuries.team]
    injuries.to_csv(out / "injuries.csv", index=False)

    # ---------------- game control from play-by-play ----------------
    pbp = pd.read_csv(raw / f"play_by_play_{season}.csv.gz", usecols=["game_id", "home_team", "away_team", "week",
                                                                       "season_type", "home_wp"], low_memory=False)
    pbp = fix(pbp[(pbp.season_type == "REG") & pbp.home_wp.notna() & (pbp.week <= week - 1)], ["home_team", "away_team"])
    pbp["edge"] = 2 * pbp.home_wp - 1
    h = pbp.groupby("home_team").edge.mean() * pbp.groupby("home_team").size()
    a = -pbp.groupby("away_team").edge.mean() * pbp.groupby("away_team").size()
    n = pbp.groupby("home_team").size().add(pbp.groupby("away_team").size(), fill_value=0)
    gc = (h.add(a, fill_value=0) / n).rename("game_control")
    gc.to_csv(out / "game_control.csv")

    (out / "meta.json").write_text(json.dumps({
        "source": "nflverse", "injury_report_week": rep_week, "target_week": week,
        "depth_chart_snapshot": str(now.dt.max()), "week1_snapshot_cutoff": opener,
        "early_production_weeks": EARLY_WEEKS}, indent=1))
    print(f"games {len(games)}, team_games {len(tg)}, players {len(pl)}, production {len(production)}, "
          f"injuries {len(injuries)} (report week {rep_week}), game_control {gc.notna().sum()} teams")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data_real/raw")
    ap.add_argument("--out", default="data_real")
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week", type=int, default=13, help="the upcoming week to build")
    a = ap.parse_args()
    main(Path(a.raw), Path(a.out), a.season, a.week)
