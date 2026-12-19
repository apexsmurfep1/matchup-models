/* NBA Classic: "Vs" side-by-side team comparison + analysis (data/teams.json + data/vs.json + data/predictions.json) */
(function () {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (x, d = 1) => (x === null || x === undefined || Number.isNaN(x) ? "–" : Number(x).toFixed(d));
  const signed = (x, d = 1) => (x === null || x === undefined ? "–" : (x > 0 ? "+" : "") + Number(x).toFixed(d));
  const logo = (t, n) => (typeof logoImg === "function" ? logoImg(t, n) : "");
  const spark = (f) => (typeof formSpark === "function" && f ? formSpark(f) : "");
  const J = async (n) => { try { const r = await fetch("data/" + n, { cache: "no-store" }); return r.ok ? r.json() : null; } catch (e) { return null; } };
  const GROUPS = [
    ["Ratings", [["adj_net", "Adj net rating", 1, 1, true], ["net_last10", "Last 10 net", 1, 1, true], ["sos", "Strength of schedule", 1, 1, true], ["elo", "Elo", 1, 0]]],
    ["Scoring", [["ppg", "Points per game", 1, 1], ["opp_ppg", "Points allowed", -1, 1], ["margin", "Avg margin", 1, 1, true], ["paint", "Paint points", 1, 1], ["fastbreak", "Fast-break points", 1, 1], ["pts_off_to", "Points off turnovers", 1, 1]]],
    ["Efficiency", [["ortg", "Offensive rating", 1, 1], ["drtg", "Defensive rating", -1, 1], ["net", "Net rating", 1, 1, true], ["pace", "Pace (poss/48)", 0, 1]]],
    ["Shooting", [["efg", "eFG%", 1, 1], ["fg_pct", "FG%", 1, 1], ["fg3_pct", "3P%", 1, 1], ["ft_pct", "FT%", 1, 1], ["fg3a_rate", "3PA rate", 0, 1], ["fg3m", "3PM per game", 1, 1], ["ftr", "FT rate", 1, 1]]],
    ["Ball & glass", [["tov_pct", "Turnover %", -1, 1], ["tov", "Turnovers per game", -1, 1], ["orb_pct", "Off. rebound %", 1, 1], ["drb_pct", "Def. rebound %", 1, 1], ["reb", "Rebounds per game", 1, 1], ["ast", "Assists per game", 1, 1], ["ast_rate", "Assisted FG %", 1, 1]]],
    ["Defense", [["opp_efg", "Opp eFG%", -1, 1], ["opp_fg_pct", "Opp FG%", -1, 1], ["opp_fg3_pct", "Opp 3P%", -1, 1], ["opp_fg3m", "Opp 3PM per game", -1, 1], ["opp_tov_pct", "Forced turnover %", 1, 1], ["opp_ftr", "Opp FT rate", -1, 1], ["opp_paint", "Opp paint points", -1, 1], ["opp_pts_off_to", "Opp points off turnovers", -1, 1], ["stl", "Steals per game", 1, 1], ["blk", "Blocks per game", 1, 1], ["opp_reb", "Opp rebounds per game", -1, 1]]],
  ];
  const FACT = [["Shooting", "efg", "opp_efg", "eFG%"], ["Three-point shooting", "fg3_pct", "opp_fg3_pct", "3P%"], ["Ball security", "tov_pct", "opp_tov_pct", "TOV%"],
                ["Offensive glass", "orb_pct", "drb_pct", "OReb%"], ["Getting to the line", "ftr", "opp_ftr", "FT rate"], ["Paint scoring", "paint", "opp_paint", "paint pts"]];
  const HCA = 2.5, SD = 12.5;
  const Phi = (z) => { const t = 1 / (1 + 0.2316419 * Math.abs(z)), d = 0.3989423 * Math.exp(-z * z / 2); const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274)))); return z > 0 ? 1 - p : p; };
  const num = (x) => (x === null || x === undefined || x === "" ? null : Number(x));

  async function mount() {
    const sec = $("#tab-teams"); if (!sec || $("#vs-btn")) return;
    const [teams, vs, pred] = await Promise.all([J("teams.json"), J("vs.json"), J("predictions.json")]);
    if (!Array.isArray(teams) || !teams.length) return;
    const V = (vs && vs.teams) || {};
    const rows = teams.map((r) => ({ ...r, vs: V[r.team] || {}, record: `${r.w}-${r.l}` }));
    const PRED = Array.isArray(pred) ? pred : [];
    const val = (r, k) => (r[k] !== undefined && r[k] !== null ? r[k] : r.vs ? r.vs[k] ?? null : null);
    const rank = {};
    GROUPS.forEach(([, st]) => st.forEach(([k, , dir]) => {
      const vv = rows.map((r) => [r.team, val(r, k)]).filter((x) => typeof x[1] === "number");
      vv.sort((a, b) => (dir < 0 ? a[1] - b[1] : b[1] - a[1]));
      const m = {}; let prev = null, rk = 0; vv.forEach(([t, v], i) => { if (v !== prev) rk = i + 1; prev = v; m[t] = rk; });
      rank[k] = { m, n: vv.length };
    }));
    const LBL = {}; GROUPS.forEach(([, st]) => st.forEach(([k, l]) => (LBL[k] = l)));
    const lgAvg = (k) => { const v = rows.map((r) => val(r, k)).filter((x) => typeof x === "number"); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : null; };
    const LG = { ortg: lgAvg("ortg"), drtg: lgAvg("drtg"), pace: lgAvg("pace") };
    const pctl = (k, t) => { const R = rank[k]; return R && R.m[t] ? 1 - (R.m[t] - 1) / Math.max(R.n - 1, 1) : null; };
    const tier = (r, n) => { const q = r / n; return q <= 0.1 ? "vr1" : q <= 0.3 ? "vr2" : q <= 0.7 ? "vr3" : q <= 0.9 ? "vr4" : "vr5"; };
    const show = (v, dp, sg) => (v === null || v === undefined ? "–" : sg ? signed(v, dp) : fmt(v, dp));
    const NAMES = {"ATL": "Atlanta Hawks", "BKN": "Brooklyn Nets", "BOS": "Boston Celtics", "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers", "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons", "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers", "LAC": "LA Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies", "MIA": "Miami Heat", "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves", "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder", "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns", "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs", "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards"};
    const lab = (r) => (NAMES[r.team] ? `${NAMES[r.team]} (${r.team})` : r.team);
    const byName = [...rows].sort((a, b) => lab(a).localeCompare(lab(b)));
    let A = rows.slice().sort((a, b) => b.adj_net - a.adj_net)[0].team, B = rows.slice().sort((a, b) => b.adj_net - a.adj_net)[1].team, SITE = "n";
    try { const sv = JSON.parse(localStorage.getItem("vs-nba") || "null"); if (sv && rows.some((r) => r.team === sv[0]) && rows.some((r) => r.team === sv[1])) [A, B] = sv; } catch (e) {}

    const ctl = document.createElement("div"); ctl.className = "prop-controls"; ctl.innerHTML = `<button type="button" class="vs-btn" id="vs-btn">Vs ⇄</button>`;
    const panel = document.createElement("div"); panel.id = "vs-panel"; panel.hidden = true;
    const strip = $("#rank-strip"); strip.parentNode.insertBefore(ctl, strip); strip.parentNode.insertBefore(panel, strip);

    function analysis(a, b) {
      const g = PRED.find((x) => (x.home === a.team && x.away === b.team) || (x.home === b.team && x.away === a.team));
      const neutral = g && String(g.neutral).toLowerCase() === "true";
      const site = g ? (neutral ? "n" : g.home === a.team ? "a" : "b") : SITE;
      const sh = (r, k, s = 0.85) => { const v = val(r, k); return v === null || LG[k] === null ? null : LG[k] + s * (v - LG[k]); };
      const poss = sh(a, "pace") + sh(b, "pace") - LG.pace;
      const ppA = sh(a, "ortg") + sh(b, "drtg") - LG.drtg, ppB = sh(b, "ortg") + sh(a, "drtg") - LG.drtg;
      const total = poss * (ppA + ppB) / 100;
      const mEff = poss * (ppA - ppB) / 100, mAdj = ((a.adj_net || 0) - (b.adj_net || 0)) * poss / 100;
      const margin = 0.5 * mAdj + 0.5 * mEff + (site === "a" ? HCA : site === "b" ? -HCA : 0);
      const pA = Phi(margin / SD), fav = margin >= 0 ? a : b;
      const sA = total / 2 + margin / 2, sB = total / 2 - margin / 2;
      const edges = [];
      [[a, b], [b, a]].forEach(([o, dd]) => FACT.forEach(([name, ok, dk, short]) => {
        const po = pctl(ok, o.team), pd = pctl(dk, dd.team); if (po === null || pd === null) return;
        const e = po - pd;
        if (Math.abs(e) >= 0.3) edges.push({ e, txt: e > 0 ? `<b>${esc(o.team)} offense</b> has the edge in ${name.toLowerCase()}: ${esc(o.team)} ${short} #${rank[ok].m[o.team]} vs ${esc(dd.team)}'s defense #${rank[dk].m[dd.team]}.`
          : `<b>${esc(dd.team)} defense</b> wins ${name.toLowerCase()}: #${rank[dk].m[dd.team]} vs ${esc(o.team)}'s ${short} #${rank[ok].m[o.team]}.` });
      }));
      edges.sort((x, y) => Math.abs(y.e) - Math.abs(x.e));
      const sw = (r) => { const ks = Object.keys(rank).filter((k) => !["pace", "fg3a_rate"].includes(k) && rank[k].m[r.team]);
        const by = ks.map((k) => [k, pctl(k, r.team)]).sort((x, y) => y[1] - x[1]);
        return { s: by.filter((x) => x[1] >= 0.75).slice(0, 4), w: by.filter((x) => x[1] <= 0.3).slice(-4).reverse() }; };
      const trend = (r) => { const d = (r.net_last10 ?? 0) - (r.adj_net ?? 0); return Math.abs(d) >= 4 ? `${esc(r.team)} is ${d > 0 ? "trending up" : "cooling off"}: last-10 net ${signed(r.net_last10)} vs season adj ${signed(r.adj_net)}.` : ""; };
      let book = "";
      if (g && g.market) { const mk = g.market, ms = num(mk.home_spread), mt = num(mk.total), pm = num(g.pred_margin), pt = num(g.pred_total);
        const lean = mt ? (total - mt >= 3 ? "Over" : mt - total >= 3 ? "Under" : "No lean") : null;
        book = `<div class="vsa-book"><b>On the current slate.</b> ${esc(mk.provider || "Book")}: ${esc(g.home)} ${ms > 0 ? "+" : ""}${fmt(ms, 1)}, total ${fmt(mt, 1)}. Classic game model (with injuries): ${esc(pm >= 0 ? g.home : g.away)} by ${fmt(Math.abs(pm), 1)}, total ${fmt(pt, 1)}.${lean ? ` Vs total ${fmt(total, 1)} → <b>${lean}</b>${lean !== "No lean" ? ` (${signed(total - mt, 1)})` : ""}.` : ""}</div>`; }
      const S = (r) => { const x = sw(r); return `<div class="vsa-sw"><div class="vsa-t">${logo(r.team, 18)} ${esc(r.team)}</div>
        <div><span class="vsa-k good">Strengths</span> ${x.s.map(([k]) => `${esc(LBL[k] || k)} <span class="muted">#${rank[k].m[r.team]}</span>`).join(" · ") || "<span class=muted>none in the top quarter</span>"}</div>
        <div><span class="vsa-k bad">Weaknesses</span> ${x.w.map(([k]) => `${esc(LBL[k] || k)} <span class="muted">#${rank[k].m[r.team]}</span>`).join(" · ") || "<span class=muted>nothing in the bottom 30%</span>"}</div></div>`; };
      const bullets = [
        `<b>${esc(fav.team)}</b> wins ${fmt(Math.max(sA, sB), 0)}-${fmt(Math.min(sA, sB), 0)} in this projection, by ${fmt(Math.abs(margin), 1)} (${Math.round(Math.max(pA, 1 - pA) * 100)}% to win)${site === "n" ? " on a neutral floor" : ` with ${esc((site === "a" ? a : b).team)} at home`}.`,
        `Total ${fmt(total, 1)}. Pace: ${fmt(poss, 1)} possessions, ${poss > LG.pace + 1.5 ? "faster than" : poss < LG.pace - 1.5 ? "slower than" : "about"} the league average (${fmt(LG.pace, 1)}).`,
        ...edges.slice(0, 4).map((x) => x.txt), trend(a), trend(b)].filter(Boolean);
      return `<div class="vs-g vsa"><h4>Analysis · projected result</h4>
        <div class="vsa-top"><div class="vsa-score"><span>${logo(a.team, 22)} ${esc(a.team)} <b>${fmt(sA, 0)}</b></span><span class="muted">–</span><span><b>${fmt(sB, 0)}</b> ${esc(b.team)} ${logo(b.team, 22)}</span></div>
        <div class="vsa-kv"><span>Winner</span><b>${esc(fav.team)} ${Math.round(Math.max(pA, 1 - pA) * 100)}%</b><span>Spread</span><b>${esc(fav.team)} −${fmt(Math.round(Math.abs(margin) * 2) / 2, 1)}</b><span>Total</span><b>${fmt(Math.round(total * 2) / 2, 1)}</b></div>
        ${g ? "" : `<div class="vsa-site"><button data-site="a" class="${SITE === "a" ? "on" : ""}">${esc(a.team)} home</button><button data-site="n" class="${SITE === "n" ? "on" : ""}">Neutral</button><button data-site="b" class="${SITE === "b" ? "on" : ""}">${esc(b.team)} home</button></div>`}</div>
        ${book}<ul class="vsa-ul">${bullets.map((x) => `<li>${x}</li>`).join("")}</ul>
        <div class="vsa-sws">${S(a)}${S(b)}</div>
        <p class="note">How it's built: margin = half the gap in adjusted net rating plus half the efficiency matchup (each offense vs the other's defense at the projected pace), plus ${HCA} for home court. Total = projected possessions × both teams' expected points per 100, with pace and ratings pulled 15% toward the league average. Win % assumes a ${SD}-point game spread. A quick read from this page's stats; it doesn't know about injuries, rest or back-to-backs, which the Classic game model does.</p></div>`;
    }

    const draw = () => {
      const a = rows.find((r) => r.team === A), b = rows.find((r) => r.team === B); if (!a || !b) return;
      localStorage.setItem("vs-nba", JSON.stringify([A, B]));
      let edgeA = 0, edgeB = 0;
      const body = GROUPS.map(([g, st]) => `<div class="vs-g"><h4>${esc(g)}</h4>${st.map(([k, l, dir, dp, sg]) => {
        const va = val(a, k), vb = val(b, k); if (va === null && vb === null) return "";
        const R = rank[k] || { m: {}, n: 0 }, ra = R.m[a.team], rb = R.m[b.team];
        let wa = false, wb = false;
        if (dir && va !== null && vb !== null && va !== vb) { wa = dir > 0 ? va > vb : va < vb; wb = !wa; wa ? edgeA++ : edgeB++; }
        const span = Math.max(Math.abs(va ?? 0), Math.abs(vb ?? 0), 1e-9), w = (v) => Math.max(4, Math.abs(v ?? 0) / span * 100);
        return `<div class="vs-r"><div class="vs-a ${wa ? "vs-win" : ""}"><span class="vs-v">${show(va, dp, sg)}</span>${ra ? `<span class="vs-rk ${tier(ra, R.n)}">#${ra}</span>` : ""}<span class="vs-bar"><i style="width:${w(va)}%"></i></span></div>
          <div class="vs-l">${esc(l)}</div>
          <div class="vs-b ${wb ? "vs-win" : ""}"><span class="vs-bar"><i style="width:${w(vb)}%"></i></span>${rb ? `<span class="vs-rk ${tier(rb, R.n)}">#${rb}</span>` : ""}<span class="vs-v">${show(vb, dp, sg)}</span></div></div>`; }).join("")}</div>`).join("");
      const head = (r) => `<div class="vs-h">${logo(r.team, 40)}<div><div class="vs-n">${esc(lab(r))}</div><div class="muted small">${esc(r.record)}${r.vs.home ? ` · home ${r.vs.home} · away ${r.vs.away} · within 5: ${r.vs.close}` : ""}</div></div></div>`;
      const recent = (r) => `<div class="vs-form">${spark(r.form)}<div class="vs-games">${(r.form || []).slice().reverse().map((x) => `<span class="${x.pm > 0 ? "good" : x.pm < 0 ? "bad" : ""}">${esc(x.d)} ${x.h ? "vs" : "@"} ${esc(x.opp)} ${x.pm > 0 ? "W" : "L"} ${x.pm > 0 ? "+" : ""}${fmt(x.pm, 0)}</span>`).join("")}</div></div>`;
      panel.innerHTML = `<datalist id="vs-list">${byName.map((r) => `<option value="${esc(lab(r))}"></option>`).join("")}</datalist>
        <div class="vs-top"><input id="vs-a" list="vs-list" type="search" autocomplete="off" placeholder="Search a team…" value="${esc(lab(a))}"><button type="button" id="vs-sw" title="Swap">⇄</button><input id="vs-b" list="vs-list" type="search" autocomplete="off" placeholder="Search a team…" value="${esc(lab(b))}"><button type="button" id="vs-x">Close</button></div>
        <div class="vs-heads">${head(a)}<div class="vs-tally"><b>${edgeA}</b><span>stat edges</span><b>${edgeB}</b></div>${head(b)}</div>
        ${analysis(a, b)}${body}
        <div class="vs-g"><h4>Last 10 games</h4><div class="vs-recent">${recent(a)}${recent(b)}</div></div>
        <p class="note">Season to date. The bold side is better on that stat; #rank is among all ${rows.length} teams (green = top 3, red = bottom 3). Pace and 3PA rate are style, so they don't count toward the edge tally. Box-score stats from ESPN${vs && vs.built ? `, updated ${esc(vs.built.replace("T", " "))} UTC` : ""}.</p>`;
      const find = (q) => { q = q.trim().toLowerCase(); if (!q) return null;
        const hits = rows.filter((r) => lab(r).toLowerCase().includes(q));
        return rows.find((r) => lab(r).toLowerCase() === q) || rows.find((r) => r.team.toLowerCase() === q) || (hits.length === 1 ? hits[0] : null); };
      const pick = (inp, set) => { inp.addEventListener("focus", () => inp.select());
        const go = () => { const r = find(inp.value); if (r) { set(r.team); draw(); } };
        inp.addEventListener("input", () => { const r = find(inp.value); if (r && lab(r) === inp.value) go(); });
        inp.addEventListener("change", go); inp.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); }); };
      pick($("#vs-a"), (t) => (A = t)); pick($("#vs-b"), (t) => (B = t));
      $("#vs-sw").onclick = () => { [A, B] = [B, A]; draw(); };
      $("#vs-x").onclick = () => { panel.hidden = true; };
      panel.querySelectorAll("[data-site]").forEach((bt) => (bt.onclick = () => { SITE = bt.dataset.site; draw(); }));
    };
    $("#vs-btn").onclick = () => { panel.hidden = !panel.hidden; if (!panel.hidden) { draw(); panel.scrollIntoView({ behavior: "smooth", block: "start" }); } };
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
