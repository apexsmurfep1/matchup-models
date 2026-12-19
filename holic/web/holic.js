/* holic: one front end for CBBholic, CFBholic, NHLholic, Soccerholic and Tennisholic (NBAholic layout).
   Reads data/*.json next to the page: meta, predictions, teams, props, props_backtest, backtest, market, injuries. */
{
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x, d = 1) => (x === null || x === undefined || Number.isNaN(+x) ? "–" : Number(x).toFixed(d));
const signed = (x, d = 1) => (x === null || x === undefined ? "–" : (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(Number(x)).toFixed(d));
const pct = (x, d = 0) => (x == null ? "–" : (100 * x).toFixed(d) + "%");
const cls = (x) => (x > 0 ? "pos" : x < 0 ? "neg" : "");
const fairML = (p) => (p == null || p <= 0.01 || p >= 0.99 ? null : p >= 0.5 ? -Math.round(100 * p / (1 - p)) : Math.round(100 * (1 - p) / p));
const ml = (x) => (x == null ? "–" : x > 0 ? "+" + x : String(x));
const get = async (n) => { try { const r = await fetch("data/" + n, { cache: "no-store" }); return r.ok ? r.json() : null; } catch (e) { return null; } };

let META, TEAMS = {}, LOGO = {};
const ab = (t) => (TEAMS[t] && TEAMS[t].abbr) || t;
const nm = (t) => (TEAMS[t] && (TEAMS[t].short || TEAMS[t].name)) || ab(t);
const lum = (h) => { const n = parseInt(String(h).slice(1), 16); if (Number.isNaN(n)) return 0; const c = [n >> 16, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
const tcol = (t) => { const m = TEAMS[t] || {}; for (const c of [m.color, m.alt]) { const L = lum(c || ""); if (c && L > 0.045 && L < 0.8) return c; } return "#8e98a8"; };
const logo = (t, s = 24) => LOGO[t] ? `<span class="tlogo" style="--lg:${s}px"><img src="${LOGO[t]}" alt=""></span>` : `<span class="tlogo hx-mono" style="--lg:${s}px;background:${esc(tcol(t))}">${esc((TEAMS[t] && TEAMS[t].ini) || String(ab(t)).slice(0, 3))}</span>`;
const isTennis = () => META.sport === "tennis";
const DEC = () => (["nhl", "soccer"].includes(META.sport) ? 2 : META.sport === "tennis" ? 1 : 1);
const SC = () => (["nhl", "soccer"].includes(META.sport) ? 1 : 0);   // projected-score decimals on cards

/* ---------- theme / density / tabs / tooltip ---------- */
function applyTheme(t) { document.documentElement.dataset.theme = t === "light" ? "light" : ""; $("#theme-btn").textContent = t === "light" ? "☾ Dark" : "☀ Light"; }
let theme = "dark"; try { theme = localStorage.getItem("theme") || "dark"; } catch (e) {}
applyTheme(theme);
$("#theme-btn").addEventListener("click", () => { theme = theme === "light" ? "dark" : "light"; applyTheme(theme); try { localStorage.setItem("theme", theme); } catch (e) {} });
$("#density-btn").addEventListener("click", (e) => { const on = !document.body.classList.contains("compact"); document.body.classList.toggle("compact", on); e.target.setAttribute("aria-pressed", on); });
$$(".tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
function showTab(t) {
  $$(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === t));
  $$(".panel").forEach((x) => x.classList.toggle("active", x.id === "tab-" + t));
  if (LOADERS[t] && !LOADED[t]) { LOADED[t] = 1; LOADERS[t](); }
}
const tipEl = $("#tip");
document.addEventListener("mouseover", (e) => { const el = e.target.closest("[data-tip]"); if (!el) { tipEl.classList.remove("show"); return; }
  tipEl.textContent = el.dataset.tip; const r = el.getBoundingClientRect(); tipEl.classList.add("show");
  const w = tipEl.offsetWidth; tipEl.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + "px";
  tipEl.style.top = (r.bottom + 8 + scrollY) + "px"; });

/* ---------- shared helpers ---------- */
function dayLabel(iso) {
  const d = new Date(iso + "T12:00:00"), t = new Date(); t.setHours(12, 0, 0, 0);
  const diff = Math.round((d - t) / 864e5);
  const w = d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  return diff === 0 ? "Today · " + w : diff === 1 ? "Tomorrow · " + w : w;
}
function renderTable(table, cols, rows, state) {
  const sorted = [...rows].sort((a, b) => { const va = a[state.key], vb = b[state.key];
    const r = typeof va === "string" ? va.localeCompare(vb) : (va ?? -1e9) - (vb ?? -1e9); return state.asc ? r : -r; });
  table.innerHTML = `<thead><tr>${cols.map((c) => `<th data-k="${c.k}" class="${c.k === state.key ? "sorted" : ""}" ${c.title ? `data-tip="${esc(c.title)}"` : ""}>${c.label}${c.k === state.key ? (state.asc ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead>
    <tbody>${sorted.slice(0, state.limit || 1e9).map((r, i) => `<tr>${cols.map((c) => `<td class="${c.text ? "text" : ""} ${c.color ? cls(r[c.k]) : ""}">${c.f ? c.f(r[c.k], r, i) : esc(r[c.k])}</td>`).join("")}</tr>`).join("")}</tbody>`;
  $$("th", table).forEach((th) => th.addEventListener("click", () => { const k = th.dataset.k;
    state.asc = state.key === k ? !state.asc : typeof rows[0][k] === "string"; state.key = k; renderTable(table, cols, rows, state); }));
}
function formSpark(form, mx) {
  if (!form || !form.length) return "–";
  const W = 74, H = 22, n = form.length, bw = W / n, mid = H / 2;
  const bars = form.map((g, i) => { const v = g.adj || 0, h = Math.max(1.5, (Math.min(Math.abs(v), mx) / mx) * (mid - 1));
    return `<rect x="${(i * bw + 1).toFixed(1)}" y="${(v >= 0 ? mid - h : mid).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${h.toFixed(1)}" rx="1" fill="var(${v >= 0 ? "--div-pos" : "--div-neg"})"></rect>`; }).join("");
  const tip = form.map((g) => `${g.d} ${g.h ? "vs" : "@"} ${g.opp}: ${g.pm > 0 ? "W" : g.pm < 0 ? "L" : "D"} ${Math.abs(g.pm)} · adj ${signed(g.adj)}`).join("\n");
  return `<svg class="form-spark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" data-tip="${esc("Last " + n + ", oldest first\n" + tip)}"><line x1="0" x2="${W}" y1="${mid}" y2="${mid}" stroke="var(--border)"/>${bars}</svg>`;
}

/* ---------- games ---------- */
function injRow(t, p, home) {
  const st = (p.status || "").toLowerCase().includes("reserve") || (p.status || "").toLowerCase() === "out" ? "out" : (p.status || "").toLowerCase().includes("day") ? "questionable" : (p.status || "").toLowerCase();
  return `<div class="avail-row"><span>${logo(t, 16)} <b style="color:var(${home ? "--ch" : "--ca"})">${esc(ab(t))}</b> ${esc(p.player)}</span>
    <span class="status s-${esc(st)}" data-tip="${esc((p.reason || "") + (p.comment ? " · " + p.comment : "") + " · chance he sits " + pct(p.p_out))}">${esc(p.status)}</span>
    <span class="num" data-tip="${esc(`Expected ${META.minutes_label}: ${fmt(p.exp_min)} · margin lost if out: ${fmt(p.worth, 2)}`)}">${p.expected ? "−" + fmt(p.expected, 2) : "–"}</span></div>`;
}
function cardMarket(g) {
  const m = g.market;
  if (!m) return isTennis() ? `<span class="pill"><span class="k">Fair price</span><b>${esc(ab(g.home))} ${ml(fairML(g.home_win_prob))}</b><b>${esc(ab(g.away))} ${ml(fairML(1 - g.home_win_prob))}</b></span>` : `<span class="pill"><span class="k">No betting line yet</span></span>`;
  const out = [];
  if (["cbb", "cfb"].includes(META.sport) && m.home_spread != null) {
    const favHome = m.home_spread <= 0;
    out.push(`<span class="pill"><span class="k">${esc(m.provider || "Line")}</span><b>${m.home_spread === 0 ? "PK" : `${esc(ab(favHome ? g.home : g.away))} −${fmt(Math.abs(m.home_spread))}`}</b><span class="k">O/U</span><b>${fmt(m.total)}</b></span>`);
    if (m.spread_edge != null && Math.abs(m.spread_edge) >= META.lean_spread)
      out.push(`<span class="pill edge-on" data-tip="Model margin differs from the spread by ${fmt(Math.abs(m.spread_edge))} pts">${esc(ab(m.ats_side_team))} ${m.ats_line > 0 ? "+" : ""}${fmt(m.ats_line)} <b>${fmt(Math.abs(m.spread_edge))}</b></span>`);
  } else {
    const parts = META.draws ? `${esc(ab(g.home))} <b>${ml(m.home_ml)}</b> <span class="k">D</span> <b>${ml(m.draw_ml)}</b> ${esc(ab(g.away))} <b>${ml(m.away_ml)}</b>`
      : `${esc(ab(g.away))} <b>${ml(m.away_ml)}</b> ${esc(ab(g.home))} <b>${ml(m.home_ml)}</b>`;
    out.push(`<span class="pill"><span class="k">${esc(m.provider || "Line")}</span>${parts}${m.total != null ? `<span class="k">O/U</span><b>${fmt(m.total, 1)}</b>` : ""}</span>`);
    if (m.ml_edge != null && m.ml_edge >= 0.06) {
      const side = m.ml_side === "draw" ? "Draw" : ab(m.ml_side === "home" ? g.home : g.away);
      out.push(`<span class="pill edge-on" data-tip="Model probability minus the no-vig price (6+ pts flagged)">${esc(side)} <b>+${fmt(100 * m.ml_edge, 1)} pts</b></span>`);
    }
  }
  if (m.total_edge != null && Math.abs(m.total_edge) >= META.lean_total)
    out.push(`<span class="pill edge-on" data-tip="Model total differs from the posted total by ${fmt(Math.abs(m.total_edge), 2)}">${esc(m.ou_side)} <b>${fmt(Math.abs(m.total_edge), DEC())}</b></span>`);
  return out.join("");
}
function marketDetail(g) {
  const m = g.market; if (!m) return "";
  const rows = [];
  if (m.home_spread != null && ["cbb", "cfb"].includes(META.sport)) rows.push([`Spread (${ab(g.home)})`, `${signed(m.home_spread)}${m.open_home_spread != null ? ` · opened ${signed(m.open_home_spread)}` : ""}`], [`Model spread (${ab(g.home)})`, signed(-g.pred_margin)]);
  if (m.home_spread != null && META.sport === "nhl") rows.push([`Puck line (${ab(g.home)})`, signed(m.home_spread)]);
  if (m.total != null) rows.push(["Total", `${fmt(m.total, 1)}${m.open_total != null ? ` · opened ${fmt(m.open_total, 1)}` : ""}`], ["Model total", fmt(g.pred_total, DEC())]);
  if (m.home_prob != null) {
    rows.push([`No-vig ${ab(g.home)}`, pct(m.home_prob, 1)], [`Model ${ab(g.home)}`, pct(g.home_win_prob, 1)]);
    if (META.draws) rows.push(["No-vig draw", pct(m.draw_prob, 1)], ["Model draw", pct(g.draw_prob, 1)]);
    rows.push([`No-vig ${ab(g.away)}`, pct(m.away_prob, 1)], [`Model ${ab(g.away)}`, pct(META.draws ? g.away_win_prob : 1 - g.home_win_prob, 1)]);
  }
  return `<div class="kv">${rows.map(([a, b]) => `<span>${esc(a)}</span><span>${esc(b)}</span>`).join("")}</div>`;
}
function gameCard(g) {
  const ph = g.home_win_prob, pd = META.draws ? g.draw_prob : 0, pa = META.draws ? g.away_win_prob : 1 - ph;
  const homeFav = ph >= pa;
  const f = g.factors;
  const tip = g.tipoff_utc ? new Date(g.tipoff_utc).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
  const inj = [...g.injuries.away.map((p) => [g.away, p, 0]), ...g.injuries.home.map((p) => [g.home, p, 1])];
  const keyCut = META.sport === "nhl" || META.sport === "soccer" ? 0.05 : 0.3;
  const key = inj.filter(([, p]) => (p.expected || 0) >= keyCut), minor = inj.filter(([, p]) => (p.expected || 0) < keyCut);
  const impact = (t) => key.filter(([tt]) => tt === t).reduce((a, [, p]) => a + (p.expected || 0), 0);
  const impTxt = [g.away, g.home].filter((t) => impact(t) > 0.005).map((t) => `${ab(t)} −${fmt(impact(t), 2)}`).join(" · ");
  const availHtml = inj.length ? `<details class="disc"><summary>${key.length ? `<span class="status s-out">${key.length} key absence${key.length > 1 ? "s" : ""}</span><span class="k">${impTxt ? "impact " + impTxt : ""}</span>` : `<span class="k">${inj.length} listed · minimal projected impact</span>`}</summary>
    <div class="body avail">${key.map(([t, p, h]) => injRow(t, p, h)).join("")}${minor.length ? `<div class="muted small" style="margin-top:4px">Other listed players:</div>${minor.map(([t, p, h]) => injRow(t, p, h)).join("")}` : ""}</div></details>` : "";
  const chips = [];
  if (f.home_b2b) chips.push(`${ab(g.home)} on back-to-back`); if (f.away_b2b) chips.push(`${ab(g.away)} on back-to-back`);
  if (f.home_rest != null && Math.abs(f.home_rest - f.away_rest) >= 2 && f.home_rest < 10 && f.away_rest < 10) chips.push(`Rest: ${ab(g.home)} ${f.home_rest}d · ${ab(g.away)} ${f.away_rest}d`);
  if (g.neutral && !isTennis()) chips.push("Neutral site");
  const fav = g.pred_margin >= 0 ? g.home : g.away;
  const unit = META.unit;
  const wpBar = META.draws
    ? `<div class="wp-bar"><span class="a ${!homeFav ? "fav" : ""}" style="width:${(pa * 100).toFixed(1)}%"></span><span class="d" style="width:${(pd * 100).toFixed(1)}%"></span><span class="h ${homeFav ? "fav" : ""}" style="flex:1"></span></div>
       <div class="wp-lab"><span><i class="wp-key" style="background:var(--ca)"></i>${esc(ab(g.away))} ${Math.round(pa * 100)}%</span><span>Draw ${Math.round(pd * 100)}%</span><span>${esc(ab(g.home))} ${Math.round(ph * 100)}%<i class="wp-key" style="background:var(--ch)"></i></span></div>`
    : `<div class="wp-bar"><span class="a ${!homeFav ? "fav" : ""}" style="width:${(pa * 100).toFixed(1)}%"></span><span class="h ${homeFav ? "fav" : ""}" style="flex:1"></span></div>
       <div class="wp-lab"><span><i class="wp-key" style="background:var(--ca)"></i>${!homeFav ? "<b>" : ""}${esc(ab(g.away))} ${Math.round(pa * 100)}%${!homeFav ? "</b>" : ""}</span><span>${homeFav ? "<b>" : ""}${esc(ab(g.home))} ${Math.round(ph * 100)}%${homeFav ? "</b>" : ""}<i class="wp-key" style="background:var(--ch)"></i></span></div>`;
  const modelPill = META.draws
    ? `<span class="pill" data-tip="Model goal difference (home minus away)"><span class="k">Model</span><b>${esc(ab(fav))} ${signed(Math.abs(g.pred_margin), 2)}</b></span>`
    : `<span class="pill" data-tip="Model margin (favorite −${unit})"><span class="k">Model</span><b>${esc(ab(fav))} −${fmt(Math.abs(g.pred_margin), DEC())}</b></span>`;
  const sl = (f.stats || []).map((s) => `<span>${esc(s.label)} (${esc(ab(g.home))} / ${esc(ab(g.away))})</span><span>${fmt(s.home)} / ${fmt(s.away)}</span>`).join("");
  return `<article class="card game-card" style="--ca:${esc(tcol(g.away))};--ch:${esc(tcol(g.home))}">
    <div class="card-top"><span>${esc(tip)}${g.arena ? " · " + esc(g.arena) : ""}</span><span class="lbl">${esc(g.label || (META.leagues && META.leagues[g.league]) || "")}</span></div>
    <div class="score">
      <div class="side ${!homeFav ? "fav" : ""}"><div class="abbr">${logo(g.away, 26)} ${esc(ab(g.away))}${isTennis() ? "" : "<small>away</small>"}</div><div class="big">${fmt(g.proj_away_pts, SC())}</div><div class="hx-nm">${esc(nm(g.away))}</div></div>
      <div class="vs">${META.draws ? "v" : isTennis() ? "vs" : "@"}</div>
      <div class="side home ${homeFav ? "fav" : ""}"><div class="abbr">${isTennis() ? "" : `<small>${g.neutral ? "home*" : "home"}</small>`}${esc(ab(g.home))} ${logo(g.home, 26)}</div><div class="big">${fmt(g.proj_home_pts, SC())}</div><div class="hx-nm">${esc(nm(g.home))}</div></div>
    </div>
    <div class="wp" data-tip="Model win probability">${wpBar}</div>
    <div class="proj-row">${modelPill}<span class="pill"><span class="k">Total</span><b>${fmt(g.pred_total, DEC())}</b></span></div>
    <div class="proj-row">${cardMarket(g)}</div>
    ${chips.length ? `<div class="proj-row">${chips.map((c) => `<span class="chip">${esc(c)}</span>`).join("")}</div>` : ""}
    ${availHtml}
    ${g.market ? `<details class="disc"><summary><span class="k">Market details</span></summary><div class="body">${marketDetail(g)}</div></details>` : ""}
    <details class="disc"><summary><span class="k">Why: rating breakdown</span></summary><div class="body kv">
      ${isTennis() ? `<span>Games-won % edge, season (${esc(ab(g.home))})</span><span>${signed(f.net_diff, 1)}</span><span>Games-won % edge, last 10</span><span>${signed(f.adj_net_diff, 1)}</span><span>Game margin edge, last 10</span><span>${signed(f.net_last10_diff, 2)}</span>`
      : `<span>Season margin edge (${esc(ab(g.home))})</span><span>${signed(f.net_diff, 2)}</span>
      <span>Opponent-adjusted edge</span><span>${signed(f.adj_net_diff, 2)}</span>
      <span>Last-10 margin edge</span><span>${signed(f.net_last10_diff, 2)}</span>`}
      <span>Elo edge (incl. home)</span><span>${signed(f.elo_diff, 0)}</span>
      ${isTennis() ? "" : `<span>Home edge (league, trailing)</span><span>${signed(f.hca, 2)}</span>
      <span>Matchup formula margin / total</span><span>${signed(f.exp_margin, 2)} / ${fmt(f.exp_total, DEC())}</span>`}
      ${sl}
      <span>${isTennis() ? "Matches this year" : "Games played"}</span><span>${f.home_gp} / ${f.away_gp}</span>
      ${isTennis() ? `<span>Rest days</span><span>${f.home_rest} / ${f.away_rest}</span><span>Format</span><span>Best of ${g.bo5 ? 5 : 3}</span>` : `<span>Injury swing</span><span>${signed(f.injury_swing, 2)}</span>`}</div></details>
  </article>`;
}
async function loadGames() {
  const games = (await get("predictions.json")) || [];
  const el = $("#tab-games");
  if (!games.length) { el.innerHTML = `<div class="empty">No upcoming games in the projection window.</div>`; return; }
  const leagues = META.leagues ? Object.entries(META.leagues) : null;
  const byDay = {}; games.forEach((g) => (byDay[g.date] ||= []).push(g));
  const flt = `<div class="prop-controls">${leagues ? `<label>League <select id="g-lg"><option value="">All</option>${leagues.map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>` : ""}
    <label>Team <input id="g-q" type="search" placeholder="Search"></label><label class="chk"><input id="g-edge" type="checkbox"> Model vs market edges only</label></div>`;
  const note = isTennis() ? "Projected games won and win probability for each player. ESPN posts no tennis prices, so each card shows the model's fair moneyline; the Match markets tab prices set scores, total games and handicaps." : META.draws ? "Projected score (expected goals) and home / draw / away probabilities. Amber = the model is 6+ pts more confident than the no-vig price, or differs from the total by " + META.lean_total + "+ goals."
    : ["cbb", "cfb"].includes(META.sport) ? `Projected score and win probability, with the model's spread and total. Amber = the model differs from the book by ${META.lean_spread}+ pts on the spread or ${META.lean_total}+ on the total.`
    : `Projected score and win probability. Amber = the model is 6+ pts more confident than the no-vig moneyline, or differs from the total by ${META.lean_total}+ ${META.unit}.`;
  el.innerHTML = `<p class="note">${note} ${isTennis() ? "Open a card for the form breakdown." : "Open a card's sections for injuries, market detail and the rating breakdown."}</p>${flt}<div id="g-list"></div>`;
  const draw = () => {
    const lg = $("#g-lg") ? $("#g-lg").value : "", q = $("#g-q").value.toLowerCase(), eo = $("#g-edge").checked;
    const keep = (g) => (!lg || g.league === lg) && (!q || [g.home, g.away].some((t) => (nm(t) + " " + ab(t) + " " + ((TEAMS[t] || {}).name || "")).toLowerCase().includes(q)))
      && (!eo || $$(".edge-on", Object.assign(document.createElement("div"), { innerHTML: cardMarket(g) })).length);
    $("#g-list").innerHTML = Object.entries(byDay).map(([d, gs]) => { const k = gs.filter(keep); return k.length ? `<div class="day"><h2 class="day-head">${dayLabel(d)} · ${k.length} game${k.length > 1 ? "s" : ""}</h2><div class="games">${k.map(gameCard).join("")}</div></div>` : ""; }).join("") || `<div class="empty">No games match.</div>`;
  };
  ["g-lg", "g-q", "g-edge"].forEach((id) => $("#" + id) && $("#" + id).addEventListener("input", draw));
  draw();
}

/* ---------- teams ---------- */
async function loadTeams() {
  const rows = (await get("teams.json")) || [];
  const el = $("#tab-teams");
  const leagues = META.leagues ? Object.entries(META.leagues) : null;
  const unit = META.unit;
  el.innerHTML = isTennis() ? `<p class="note">Last 12 months, players with 15+ matches. <b>Adj</b> is the average game margin per match; Elo updates after every match with the game margin. Click a column to sort.</p>
    <div class="prop-controls"><label>Tour <select id="t-lg"><option value="atp">ATP</option><option value="wta">WTA</option></select></label><label>Player <input id="t-q" type="search" placeholder="Search"></label></div>
    <div class="rank-strip" id="rank-strip"></div><div class="table-wrap"><table id="teams-table" class="data"></table></div>` : `<p class="note">Season to date. <b>Adj</b> is the average per-game margin (${esc(unit)}) after correcting for opponent strength and home edge, the same opponent adjustment NBAholic applies to net rating. Click a column to sort.</p>
    <div class="prop-controls">${leagues ? `<label>League <select id="t-lg">${leagues.map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>` : ""}<label>Team <input id="t-q" type="search" placeholder="Search"></label><button type="button" class="vs-btn" id="vs-btn">Vs ⇄</button></div>
    <div id="vs-panel" hidden></div>
    <div class="rank-strip" id="rank-strip"></div><div class="table-wrap"><table id="teams-table" class="data"></table></div>`;
  if (isTennis()) META.leagues = null;
  rows.forEach((r) => { r.record = META.draws ? `${r.w}-${r.d}-${r.l}` : `${r.w}-${r.l}`; r.form_sum = r.form && r.form.length ? r.form.reduce((a, g) => a + (g.adj || 0), 0) / r.form.length : null; });
  const mx = Math.max(1, ...rows.map((r) => Math.abs(r.adj_net || 0))) * 1.6;
  const d = META.sport === "nhl" || META.sport === "soccer" ? 2 : 1;
  const cols = [
    { k: "abbr", label: "Team", text: true, f: (_, r) => `<span class="team-cell">${logo(r.team, 20)} <b>${esc(r.abbr)}</b> <span class="muted small">${esc(nm(r.team))}</span></span>` },
    { k: META.draws ? "pts" : "w", label: META.draws ? "Pts" : "W-L", f: (_, r) => META.draws ? `${r.pts} <span class="muted small">${r.record}</span>` : r.record },
    { k: "adj_net", label: "Adj", color: true, f: (v) => signed(v, d), title: "Opponent- and venue-adjusted average margin per game" },
    { k: "net_last10", label: "L10", color: true, f: (v) => signed(v, d), title: "Average margin over the last 10 games" },
    { k: "form_sum", label: "Form", f: (_, r) => formSpark(r.form, mx), title: "Last 10 games, oldest first: each bar is that game's adjusted margin" },
    { k: "sos", label: "SOS", color: true, f: (v) => signed(v, d), title: "Average opponent rating" },
    { k: "elo", label: "Elo", f: (v) => fmt(v, 0) },
    ...META.team_cols.map((c) => ({ k: c.key, label: c.label, f: (v) => fmt(v, d === 2 && !/%|share|Poss/.test(c.label) ? 2 : 1) })),
    { k: "streak", label: "Streak", f: (v) => (v > 0 ? `W${v}` : v < 0 ? `L${-v}` : "–") }];
  const st = { key: META.draws ? "pts" : isTennis() ? "elo" : "adj_net", asc: false };
  if (isTennis()) { cols.splice(5, 1); cols[0].label = "Player"; cols[0].f = (_, r) => `<span class="team-cell">${logo(r.team, 20)} <b>${esc(r.name)}</b></span>`; }
  const draw = () => {
    const lg = $("#t-lg") ? $("#t-lg").value : "", q = $("#t-q").value.toLowerCase();
    const rs = rows.filter((r) => (!lg || r.league === lg || (isTennis() && false)) && (!q || ((r.name || "") + " " + r.abbr).toLowerCase().includes(q)));
    if (!rs.length) { $("#teams-table").innerHTML = ""; return; }
    renderTable($("#teams-table"), cols, rs, st);
    const by = [...rs].sort((a, b) => b.adj_net - a.adj_net), m2 = Math.max(...rs.map((r) => Math.abs(r.adj_net || 0)), 0.01);
    const rr = (r) => `<div class="rank-row"><span class="i">${by.indexOf(r) + 1}</span><span class="t">${logo(r.team, 18)} ${esc(r.abbr)}</span><span class="track"><span class="fill" style="width:${(Math.abs(r.adj_net) / m2 * 100).toFixed(0)}%;background:var(${r.adj_net >= 0 ? "--good" : "--bad"})"></span></span><span class="v ${cls(r.adj_net)}">${signed(r.adj_net, d)}</span>${formSpark(r.form, mx)}</div>`;
    $("#rank-strip").innerHTML = `<div class="rank-card"><h3>Top 5 · Adj</h3>${by.slice(0, 5).map(rr).join("")}</div><div class="rank-card"><h3>Bottom 5 · Adj</h3>${by.slice(-5).reverse().map(rr).join("")}</div>`;
  };
  ["t-lg", "t-q"].forEach((id) => $("#" + id) && $("#" + id).addEventListener("input", draw));
  draw();
  if ($("#vs-btn")) setupVs(rows, d, mx);
}

/* ---------- Vs: two teams side by side ---------- */
function vsStats(d) {
  const tc = META.team_cols || [];
  if (META.sport === "cbb") return [
    ["Ratings", [["adj_net", "Adjusted margin", 1, d, true], ["net_last10", "Last 10 net", 1, d, true], ["sos", "Strength of schedule", 1, d, true], ["elo", "Elo", 1, 0]]],
    ["Scoring", [["ppg", "Points per game", 1, 1], ["opp_ppg", "Points allowed", -1, 1], ["margin", "Avg margin", 1, 1, true]]],
    ["Efficiency", [["ortg", "Offensive rating", 1, 1], ["drtg", "Defensive rating", -1, 1], ["net", "Net rating", 1, 1, true], ["pace", "Pace (poss/40)", 0, 1]]],
    ["Shooting", [["efg", "eFG%", 1, 1], ["fg_pct", "FG%", 1, 1], ["fg3_pct", "3P%", 1, 1], ["ft_pct", "FT%", 1, 1], ["fg3a_rate", "3PA rate", 0, 1], ["fg3m", "3PM per game", 1, 1], ["ftr", "FT rate", 1, 1]]],
    ["Ball & glass", [["tov_pct", "Turnover %", -1, 1], ["tov", "Turnovers per game", -1, 1], ["orb_pct", "Off. rebound %", 1, 1], ["drb_pct", "Def. rebound %", 1, 1], ["reb", "Rebounds per game", 1, 1], ["ast", "Assists per game", 1, 1], ["ast_rate", "Assisted FG %", 1, 1]]],
    ["Defense", [["opp_efg", "Opp eFG%", -1, 1], ["opp_fg_pct", "Opp FG%", -1, 1], ["opp_fg3_pct", "Opp 3P%", -1, 1], ["opp_tov_pct", "Forced turnover %", 1, 1], ["opp_ftr", "Opp FT rate", -1, 1], ["stl", "Steals per game", 1, 1], ["blk", "Blocks per game", 1, 1], ["opp_reb", "Opp rebounds per game", -1, 1]]],
  ];
  return [["Ratings", [["adj_net", "Adjusted margin", 1, d, true], ["net_last10", "Last 10 net", 1, d, true], ["sos", "Strength of schedule", 1, d, true], ["elo", "Elo", 1, 0]]],
          ["Team stats", tc.map((c) => [c.key, c.label, 0, d === 2 ? 2 : 1])]];
}
function setupVs(rows, d, mx) {
  const val = (r, k) => (r[k] !== undefined && r[k] !== null ? r[k] : r.vs ? r.vs[k] : null);
  const groups = vsStats(d);
  const rank = {};
  groups.forEach(([, st]) => st.forEach(([k, , dir]) => {
    const vs = rows.map((r) => [r.team, val(r, k)]).filter((x) => x[1] !== null && x[1] !== undefined);
    vs.sort((a, b) => (dir < 0 ? a[1] - b[1] : b[1] - a[1]));
    const m = {}; let prev = null, rk = 0; vs.forEach(([t, v], i) => { if (v !== prev) rk = i + 1; prev = v; m[t] = rk; });
    rank[k] = { m, n: vs.length };
  }));
  const byName = [...rows].sort((a, b) => (a.name || a.abbr).localeCompare(b.name || b.abbr));
  let A = (rows[0] || {}).team, B = (rows[1] || {}).team;
  try { const sv = JSON.parse(localStorage.getItem("vs-" + META.sport) || "null"); if (sv && rows.some((r) => r.team === sv[0]) && rows.some((r) => r.team === sv[1])) [A, B] = sv; } catch (e) {}
  const panel = $("#vs-panel");
  let SITE = "n", PRED = [];
  get("predictions.json").then((p) => { PRED = Array.isArray(p) ? p : []; if (!panel.hidden) draw(); });
  const lgAvg = (k) => { const v = rows.map((r) => val(r, k)).filter((x) => typeof x === "number"); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : null; };
  const LG = {}; ["ortg", "drtg", "pace"].forEach((k) => (LG[k] = lgAvg(k)));
  const pctl = (k, t) => { const R = rank[k]; return R && R.m[t] ? 1 - (R.m[t] - 1) / Math.max(R.n - 1, 1) : null; };
  const Phi = (z) => { const t = 1 / (1 + 0.2316419 * Math.abs(z)), d = 0.3989423 * Math.exp(-z * z / 2); const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274)))); return z > 0 ? 1 - p : p; };
  const HCA = { cbb: 3.0, cfb: 2.5, nhl: 0.2, soccer: 0.3 }[META.sport] ?? 0;
  const SD = { cbb: 11, cfb: 14, nhl: 2.4, soccer: 1.6 }[META.sport] ?? 11;
  const FACT = [["Shooting", "efg", "opp_efg", "eFG%"], ["Three-point shooting", "fg3_pct", "opp_fg3_pct", "3P%"], ["Ball security", "tov_pct", "opp_tov_pct", "TOV%"],
                ["Offensive glass", "orb_pct", "drb_pct", "OReb%"], ["Getting to the line", "ftr", "opp_ftr", "FT rate"]];
  const LBL = {}; groups.forEach(([, st]) => st.forEach(([k, lab]) => (LBL[k] = lab)));
  function analysis(a, b) {
    const g = PRED.find((x) => (x.home === a.team && x.away === b.team) || (x.home === b.team && x.away === a.team));
    const site = g ? (g.neutral ? "n" : g.home === a.team ? "a" : "b") : SITE;
    // early-season numbers run hot against soft schedules: pull each rating 40% back toward the D-I average
    const sh = (r, k) => { const v = val(r, k); return v === null || v === undefined || LG[k] === null ? null : LG[k] + 0.6 * (v - LG[k]); };
    const pa = sh(a, "pace"), pb = sh(b, "pace");
    const poss = pa && pb && LG.pace ? pa + pb - LG.pace : null;
    const ppA = sh(a, "ortg") + sh(b, "drtg") - LG.drtg, ppB = sh(b, "ortg") + sh(a, "drtg") - LG.drtg;
    const total = poss ? poss * (ppA + ppB) / 100 : (val(a, "ppg") || 0) + (val(b, "ppg") || 0);
    const mEff = poss ? poss * (ppA - ppB) / 100 : 0;
    const mAdj = (a.adj_net || 0) - (b.adj_net || 0);
    const margin = 0.5 * mAdj + 0.5 * mEff + (site === "a" ? HCA : site === "b" ? -HCA : 0);
    const pA = Phi(margin / SD), fav = margin >= 0 ? a : b, dog = fav === a ? b : a;
    const sA = total / 2 + margin / 2, sB = total / 2 - margin / 2;
    // four-factor matchups: offense percentile vs the defense it faces
    const edges = [];
    [[a, b], [b, a]].forEach(([o, dd]) => FACT.forEach(([name, ok, dk, short]) => {
      const po = pctl(ok, o.team), pd = pctl(dk, dd.team); if (po === null || pd === null) return;
      const e = po - pd;
      if (Math.abs(e) >= 0.3) edges.push({ e, txt: e > 0 ? `<b>${esc(o.abbr)} offense</b> has the edge in ${name.toLowerCase()}: ${esc(o.abbr)} ${short} #${rank[ok].m[o.team]} vs ${esc(dd.abbr)}'s defense #${rank[dk].m[dd.team]}.`
        : `<b>${esc(dd.abbr)} defense</b> wins ${name.toLowerCase()}: holds opponents at #${rank[dk].m[dd.team]} vs ${esc(o.abbr)}'s ${short} #${rank[ok].m[o.team]}.`, side: e > 0 ? o.team : dd.team });
    }));
    edges.sort((x, y) => Math.abs(y.e) - Math.abs(x.e));
    const sw = (r) => { const ks = Object.keys(rank).filter((k) => !["pace", "fg3a_rate"].includes(k) && rank[k].m[r.team]);
      const by = ks.map((k) => [k, pctl(k, r.team)]).sort((x, y) => y[1] - x[1]);
      return { s: by.filter((x) => x[1] >= 0.75).slice(0, 4), w: by.filter((x) => x[1] <= 0.35).slice(-4).reverse() }; };
    const trend = (r) => { const d = (r.net_last10 ?? 0) - (r.adj_net ?? 0); return Math.abs(d) >= 6 ? `${esc(r.abbr)} is ${d > 0 ? "trending up" : "cooling off"}: last-10 net ${signed(r.net_last10, 1)} vs season ${signed(r.adj_net, 1)}.` : ""; };
    const paceTxt = poss ? `${fmt(poss, 0)} possessions, ${poss > LG.pace + 2 ? "faster than" : poss < LG.pace - 2 ? "slower than" : "about"} the D-I average (${fmt(LG.pace, 0)}).` : "";
    let book = "";
    if (g && g.market) { const mk = g.market, homeIsA = g.home === a.team;
      const mt = mk.total, ms = mk.home_spread, lean = mt ? (total - mt >= 3 ? "Over" : mt - total >= 3 ? "Under" : "No lean") : null;
      book = `<div class="vsa-book"><b>On today's slate.</b> ${esc(mk.provider || "Book")}: ${esc((homeIsA ? a : b).abbr)} ${ms > 0 ? "+" : ""}${fmt(ms, 1)}, total ${fmt(mt, 1)}. Classic game model: ${esc((g.pred_margin >= 0 ? (homeIsA ? a : b) : (homeIsA ? b : a)).abbr)} by ${fmt(Math.abs(g.pred_margin), 1)}, total ${fmt(g.pred_total, 1)}.${lean ? ` Vs total ${fmt(total, 1)} → <b>${lean}</b>${lean !== "No lean" ? ` (${signed(total - mt, 1)})` : ""}.` : ""}</div>`; }
    const S = (r) => { const x = sw(r); return `<div class="vsa-sw"><div class="vsa-t">${logo(r.team, 18)} ${esc(r.abbr)}</div>
      <div><span class="vsa-k good">Strengths</span> ${x.s.map(([k]) => `${esc(LBL[k] || k)} <span class="muted">#${rank[k].m[r.team]}</span>`).join(" · ") || "<span class=muted>none in the top quarter</span>"}</div>
      <div><span class="vsa-k bad">Weaknesses</span> ${x.w.map(([k]) => `${esc(LBL[k] || k)} <span class="muted">#${rank[k].m[r.team]}</span>`).join(" · ") || "<span class=muted>nothing in the bottom third</span>"}</div></div>`; };
    const bullets = [
      `<b>${esc(fav.name || fav.abbr)}</b> wins ${fmt(Math.max(sA, sB), 0)}-${fmt(Math.min(sA, sB), 0)} in this projection, by ${fmt(Math.abs(margin), 1)} (${Math.round(Math.max(pA, 1 - pA) * 100)}% to win)${site === "n" ? " on a neutral floor" : ` with ${esc((site === "a" ? a : b).abbr)} at home`}.`,
      `Total ${fmt(total, 1)}. Pace: ${paceTxt}`,
      ...edges.slice(0, 4).map((x) => x.txt), trend(a), trend(b)].filter(Boolean);
    return `<div class="vs-g vsa"><h4>Analysis · projected result</h4>
      <div class="vsa-top"><div class="vsa-score"><span>${logo(a.team, 22)} ${esc(a.abbr)} <b>${fmt(sA, 0)}</b></span><span class="muted">–</span><span><b>${fmt(sB, 0)}</b> ${esc(b.abbr)} ${logo(b.team, 22)}</span></div>
      <div class="vsa-kv"><span>Winner</span><b>${esc(fav.abbr)} ${Math.round(Math.max(pA, 1 - pA) * 100)}%</b><span>Spread</span><b>${esc(fav.abbr)} −${fmt(Math.round(Math.abs(margin) * 2) / 2, 1)}</b><span>Total</span><b>${fmt(Math.round(total * 2) / 2, 1)}</b></div>
      ${g ? "" : `<div class="vsa-site"><button data-site="a" class="${SITE === "a" ? "on" : ""}">${esc(a.abbr)} home</button><button data-site="n" class="${SITE === "n" ? "on" : ""}">Neutral</button><button data-site="b" class="${SITE === "b" ? "on" : ""}">${esc(b.abbr)} home</button></div>`}</div>
      ${book}<ul class="vsa-ul">${bullets.map((x) => `<li>${x}</li>`).join("")}</ul>
      <div class="vsa-sws">${S(a)}${S(b)}</div>
      <p class="note">How it's built: margin = half the gap in opponent-adjusted margin plus half the efficiency matchup (each offense vs the other's defense at the projected pace), plus ${HCA} for home court. Total = projected possessions × both teams' expected points per possession, with each team's pace and ratings pulled 40% toward the D-I average so early-season blowouts don't inflate it. On this week's slate it lands within about 4.5 points of the DraftKings total on average. Win % assumes an ${SD}-point game spread. A separate quick read from this page's stats, not the Classic game model.</p></div>`;
  }
  const tier = (r, n) => { const q = r / n; return q <= 0.1 ? "vr1" : q <= 0.3 ? "vr2" : q <= 0.7 ? "vr3" : q <= 0.9 ? "vr4" : "vr5"; };
  const show = (v, dp, sg) => (v === null || v === undefined ? "–" : sg ? signed(v, dp) : fmt(v, dp));
  const draw = () => {
    const a = rows.find((r) => r.team === A), b = rows.find((r) => r.team === B);
    if (!a || !b) return;
    localStorage.setItem("vs-" + META.sport, JSON.stringify([A, B]));
    let edgeA = 0, edgeB = 0;
    const body = groups.map(([g, st]) => `<div class="vs-g"><h4>${esc(g)}</h4>${st.map(([k, lab, dir, dp, sg]) => {
      const va = val(a, k), vb = val(b, k); if ((va === null || va === undefined) && (vb === null || vb === undefined)) return "";
      const R = rank[k] || { m: {}, n: 0 }, ra = R.m[a.team], rb = R.m[b.team];
      let wa = false, wb = false;
      if (dir && va !== null && vb !== null && va !== vb) { wa = dir > 0 ? va > vb : va < vb; wb = !wa; wa ? edgeA++ : edgeB++; }
      const lo = Math.min(va ?? 0, vb ?? 0), hi = Math.max(va ?? 0, vb ?? 0), span = Math.max(Math.abs(lo), Math.abs(hi), 1e-9);
      const w = (v) => Math.max(4, Math.abs(v ?? 0) / span * 100);
      return `<div class="vs-r"><div class="vs-a ${wa ? "vs-win" : ""}"><span class="vs-v">${show(va, dp, sg)}</span>${ra ? `<span class="vs-rk ${tier(ra, R.n)}">#${ra}</span>` : ""}<span class="vs-bar"><i style="width:${w(va)}%"></i></span></div>
        <div class="vs-l">${esc(lab)}</div>
        <div class="vs-b ${wb ? "vs-win" : ""}"><span class="vs-bar"><i style="width:${w(vb)}%"></i></span>${rb ? `<span class="vs-rk ${tier(rb, R.n)}">#${rb}</span>` : ""}<span class="vs-v">${show(vb, dp, sg)}</span></div></div>`; }).join("")}</div>`).join("");
    const head = (r) => `<div class="vs-h">${logo(r.team, 40)}<div><div class="vs-n">${esc(r.name || r.abbr)}</div><div class="muted small">${esc(r.record || "")}${r.vs && r.vs.home ? ` · home ${r.vs.home} · away ${r.vs.away} · within 5: ${r.vs.close}` : ""}</div></div></div>`;
    const recent = (r) => `<div class="vs-form">${formSpark(r.form, mx)}<div class="vs-games">${(r.form || []).slice().reverse().map((x) => `<span class="${x.pm > 0 ? "good" : x.pm < 0 ? "bad" : ""}">${esc(x.d)} ${x.h ? "vs" : "@"} ${esc(x.opp)} ${x.pm > 0 ? "W" : x.pm < 0 ? "L" : "T"} ${x.pm > 0 ? "+" : ""}${fmt(x.pm, 0)}</span>`).join("")}</div></div>`;
    const lab = (r) => `${r.name || r.abbr} (${r.abbr})`;
    panel.innerHTML = `<datalist id="vs-list">${byName.map((r) => `<option value="${esc(lab(r))}"></option>`).join("")}</datalist>
      <div class="vs-top"><input id="vs-a" list="vs-list" type="search" autocomplete="off" placeholder="Search a team…" value="${esc(lab(a))}"><button type="button" id="vs-sw" title="Swap">⇄</button><input id="vs-b" list="vs-list" type="search" autocomplete="off" placeholder="Search a team…" value="${esc(lab(b))}"><button type="button" class="vs-x" id="vs-x">Close</button></div>
      <div class="vs-heads">${head(a)}<div class="vs-tally"><b>${edgeA}</b><span>stat edges</span><b>${edgeB}</b></div>${head(b)}</div>
      ${analysis(a, b)}
      ${body}
      <div class="vs-g"><h4>Last 10 games</h4><div class="vs-recent">${recent(a)}${recent(b)}</div></div>
      <p class="note">Season to date. The bold side is better on that stat; #rank is among all ${rows.length} teams (green = top 10%, red = bottom 10%). Pace and 3PA rate are style, not better or worse, so they don't count toward the edge tally.</p>`;
    const pick = (inp, set) => {
      const find = (q) => { q = q.trim().toLowerCase(); if (!q) return null;
        return rows.find((r) => lab(r).toLowerCase() === q) || rows.find((r) => (r.abbr || "").toLowerCase() === q)
          || (rows.filter((r) => lab(r).toLowerCase().includes(q)).length === 1 ? rows.find((r) => lab(r).toLowerCase().includes(q)) : null); };
      inp.addEventListener("focus", () => inp.select());
      inp.addEventListener("input", () => { const r = find(inp.value); if (r && lab(r) === inp.value) { set(r.team); draw(); } });
      inp.addEventListener("change", () => { const r = find(inp.value); if (r) { set(r.team); draw(); } });
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { const r = find(inp.value); if (r) { set(r.team); draw(); } } });
    };
    pick($("#vs-a"), (t) => (A = t));
    pick($("#vs-b"), (t) => (B = t));
    $("#vs-sw").onclick = () => { [A, B] = [B, A]; draw(); };
    $("#vs-x").onclick = () => { panel.hidden = true; };
    panel.querySelectorAll("[data-site]").forEach((bt) => (bt.onclick = () => { SITE = bt.dataset.site; draw(); }));
  };
  $("#vs-btn").onclick = () => { panel.hidden = !panel.hidden; if (!panel.hidden) { draw(); panel.scrollIntoView({ behavior: "smooth", block: "start" }); } };
  // clicking a team in the table loads it into the comparison
  $("#teams-table").addEventListener("click", (e) => {
    const tr = e.target.closest("tr"); if (!tr || panel.hidden) return;
    const i = [...tr.parentNode.children].indexOf(tr); const abbr = (tr.querySelector(".team-cell b") || {}).textContent;
    const r = rows.find((x) => x.abbr === abbr); if (r && r.team !== A) { B = A; A = r.team; draw(); }
  });
}

/* ---------- props ---------- */
let PROPS, PSTAT, PROW = null;
function bookRow(m) {
  const b = m.book; if (!b) return "";
  const e = (x) => x == null ? "" : `<span class="pill ${Math.abs(x) >= 4 ? "edge-on" : ""}">${x > 0 ? "+" : ""}${fmt(x, 1)} pts</span>`;
  const parts = [];
  if (b.h2h) parts.push(`<div><span class="lbl">${esc(b.h2h.book)} moneyline</span> ${esc(ab(m.p1))} ${ml(b.h2h.p1)} / ${esc(ab(m.p2))} ${ml(b.h2h.p2)} <span class="muted">· no-vig ${pct(b.h2h.book_p1)} vs model ${pct(m.p1_win)}</span> ${e(b.h2h.edge_p1)}</div>`);
  if (b.totals) parts.push(`<div><span class="lbl">${esc(b.totals.book)} total games</span> O/U ${fmt(b.totals.line, 1)} (${ml(b.totals.over)} / ${ml(b.totals.under)}) <span class="muted">· model over ${pct(b.totals.p_over)}</span> ${e(b.totals.edge)}</div>`);
  if (b.spreads) parts.push(`<div><span class="lbl">${esc(b.spreads.book)} game handicap</span> ${esc(ab(m.p1))} ${b.spreads.line > 0 ? "+" : ""}${fmt(b.spreads.line, 1)} (${ml(b.spreads.p1)}) <span class="muted">· model cover ${pct(b.spreads.p_cover)}</span> ${e(b.spreads.edge)}</div>`);
  return `<div class="hx-book">${parts.join("")}</div>`;
}
async function loadMarkets() {
  const P = (await get("props.json")) || { markets: [] }, el = $("#tab-props");
  const ms = P.markets || [];
  if (!ms.length) { el.innerHTML = `<div class="empty">No matches scheduled in the next few days.</div>`; return; }
  el.innerHTML = `${P.lines_posted ? `<p class="note">Book prices (DraftKings first) from The Odds API on ${P.lines_posted} of ${ms.length} matches. Edge = model probability minus the no-vig book probability.</p>` : ""}<p class="note">Sportsbooks post no player props for tennis, so this tab prices the match markets from the model: set scores (sets treated as independent, with the per-set edge implied by the match probability), total games and game handicaps (Normal around the projection, spread fit on past misses). Fair odds carry no vig.</p>` +
    ms.map((m) => { const n1 = nm(m.p1), n2 = nm(m.p2);
      return `<article class="card hx-mm"><div class="card-top"><span>${esc(m.event)} · ${esc(m.round)} · ${dayLabel(m.date)}</span><span class="lbl">Best of ${m.bo5 ? 5 : 3}</span></div>
      <div class="hx-mm-h"><b>${esc(n1)}</b> <span class="muted">${pct(m.p1_win)} · fair ${ml(m.fair_p1)}</span><span class="muted"> vs </span><b>${esc(n2)}</b> <span class="muted">${pct(1 - m.p1_win)} · fair ${ml(m.fair_p2)}</span></div>
      ${bookRow(m)}<div class="two-col"><div><h3 class="sub-h">Set score (${esc(ab(m.p1))} first)</h3><div class="kv">${Object.entries(m.sets).map(([k, v]) => `<span>${esc(k)}</span><span>${pct(v, 1)} · ${ml(fairML(v))}</span>`).join("")}</div></div>
      <div><h3 class="sub-h">Total games · proj ${fmt(m.total, 1)}</h3><div class="kv">${m.totals.map((t) => `<span>Over ${fmt(t.line, 1)}</span><span>${pct(t.p_over, 1)} · ${ml(t.fair_over)}</span>`).join("")}</div></div>
      <div><h3 class="sub-h">${esc(ab(m.p1))} game handicap · proj ${signed(m.margin, 1)}</h3><div class="kv">${m.handicap.map((h) => `<span>${esc(ab(m.p1))} ${h.line > 0 ? "+" : ""}${fmt(h.line, 1)}</span><span>${pct(h.p_cover, 1)} · ${ml(h.fair)}</span>`).join("")}</div></div></div></article>`; }).join("");
}
async function loadProps() {
  if (isTennis()) return loadMarkets();
  PROPS = (await get("props.json")) || { players: [] };
  const el = $("#tab-props");
  const stats = Object.entries(META.prop_stats || {});
  if (!PROPS.players.length) { el.innerHTML = `<div class="empty">No player projections for the upcoming slate.</div>`; return; }
  PSTAT = stats[0][0];
  const games = {}; PROPS.players.forEach((p) => { games[p.game_id] ||= { d: p.date, t: [] }; if (!games[p.game_id].t.includes(p.team)) games[p.game_id].t.push(p.team); });
  const lined = PROPS.lines_posted > 0;
  el.innerHTML = `<div class="prop-controls">
      <label>Date <select id="pp-date">${PROPS.dates.map((d) => `<option value="${d}">${dayLabel(d)}</option>`).join("")}</select></label>
      <label>Game <select id="pp-game"></select></label>
      <label>Player <input id="pp-search" type="search" placeholder="Search"></label>
      <label>Min ${esc(META.minutes_label)} <select id="pp-minf"><option value="0">Any</option>${(META.sport === "cfb" ? [5, 10, 15, 20] : META.sport === "soccer" ? [45, 60, 75] : META.sport === "nhl" ? [12, 15, 18] : [15, 20, 25, 30]).map((x) => `<option value="${x}">${x}+</option>`).join("")}</select></label>
      ${lined ? `<label>Edge <select id="pp-edgef"><option value="0">Any</option><option value="3">3+ pts</option><option value="5">5+ pts</option><option value="8">8+ pts</option></select></label><label class="chk"><input id="pp-lined" type="checkbox" checked> Posted lines only</label>` : ""}
      <label class="chk" data-tip="The opponent allows more of this stat to the position than average"><input id="pp-soft" type="checkbox"> Soft matchups only</label>
      <div class="stat-bar" id="pp-stats">${stats.map(([k, v]) => `<button type="button" class="stat-btn ${k === PSTAT ? "active" : ""}" data-s="${k}">${esc(v)}</button>`).join("")}</div></div>
    ${lined ? `<div class="sec-head"><h3>Top edges on this date</h3><span class="muted small">Model probability minus the book's no-vig price, every market</span></div><div class="top-edges" id="pp-top"></div>` : `<p class="note">No sportsbook player props are loaded for ${esc(META.label)} yet, so this tab shows projections with a reference line at each player's season average (rounded to .5). Over% is the model's chance to clear it.</p>`}
    ${PROPS.lines_source ? `<p class="note">Posted lines from ${esc(PROPS.lines_source)} via The Odds API (DraftKings first, then the next book that has the market).</p>` : ""}
    <p class="note" id="pp-note"></p>
    <div class="table-wrap"><table id="pp-table" class="data props-table"></table></div>
    <details class="pp-acc"><summary>Defense vs position tables</summary><p class="note">What each defense allows per ${META.has_minutes ? "minute" : META.sport === "cfb" ? "touch" : "minute played"} to a position group, vs league average (1.00), season to date, shrunk toward last season until the sample builds.</p><label class="dvp-ctl">Position <select id="dvp-pos"></select></label><div class="table-wrap"><table id="dvp-table" class="data heatmap"></table></div></details>
    <details class="pp-acc"><summary>How accurate are the projections?</summary><div id="pp-acc"></div></details>`;
  const gsel = () => { const d = $("#pp-date").value; $("#pp-game").innerHTML = `<option value="">All games</option>` + Object.entries(games).filter(([, g]) => g.d === d).map(([id, g]) => `<option value="${id}">${g.t.map(ab).join(" vs ")}</option>`).join(""); };
  gsel();
  const autoLined = () => { if (!$("#pp-lined")) return; const d = $("#pp-date").value; $("#pp-lined").checked = PROPS.players.some((p) => p.date === d && Object.values(p.markets).some((m) => m.line)); };
  autoLined();
  $("#pp-date").addEventListener("input", () => { gsel(); autoLined(); drawProps(); });
  ["pp-game", "pp-search", "pp-minf", "pp-edgef", "pp-lined", "pp-soft"].forEach((id) => $("#" + id) && $("#" + id).addEventListener("input", drawProps));
  $$("#pp-stats .stat-btn").forEach((b) => b.addEventListener("click", () => { PSTAT = b.dataset.s; $$("#pp-stats .stat-btn").forEach((x) => x.classList.toggle("active", x === b)); drawProps(); }));
  drawProps(); drawDvp(); loadPropAcc();
}
function barsVsLine(arr, line) {
  if (!arr || !arr.length) return "";
  const mx = Math.max(line || 0, ...arr, 1) * 1.15, W = 120, H = 26, bw = W / arr.length;
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" class="hx-bars">${arr.map((v, i) => { const h = Math.max(1, v / mx * (H - 2));
    return `<rect x="${(i * bw + 1).toFixed(1)}" y="${(H - h).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${h.toFixed(1)}" rx="1" fill="var(${line != null && v > line ? "--good" : "--muted"})" opacity="${line != null && v > line ? 1 : .55}"></rect>`; }).join("")}
    ${line != null ? `<line x1="0" x2="${W}" y1="${(H - line / mx * (H - 2)).toFixed(1)}" y2="${(H - line / mx * (H - 2)).toFixed(1)}" stroke="var(--edge)" stroke-dasharray="3 2"/>` : ""}</svg>`;
}
function drawProps() {
  const d = $("#pp-date").value, gid = $("#pp-game").value, q = $("#pp-search").value.toLowerCase(), mf = +$("#pp-minf").value;
  const ef = $("#pp-edgef") ? +$("#pp-edgef").value : 0, lo = $("#pp-lined") ? $("#pp-lined").checked : false, soft = $("#pp-soft").checked;
  const base = PROPS.players.filter((p) => p.date === d && (!gid || p.game_id === gid) && (!q || p.name.toLowerCase().includes(q)) && (p.min || 0) >= mf);
  // top edges (all markets)
  if ($("#pp-top")) {
    const all = [];
    base.forEach((p) => Object.entries(p.markets).forEach(([s, m]) => { if (!m.line) return;
      if (m.line.edge != null) { const e = m.line.edge; all.push({ p, s, m, e: Math.abs(e), side: e > 0 ? "Over" : "Under" }); }
      else if (m.line.edge_raw != null && m.line.edge_raw > 0) all.push({ p, s, m, e: m.line.edge_raw, side: "Over", one: 1 }); }));
    all.sort((a, b) => b.e - a.e);
    $("#pp-top").innerHTML = all.slice(0, 8).map((x) => `<div class="card hx-te"><div class="muted small">${logo(x.p.team, 16)} ${esc(ab(x.p.team))} vs ${esc(ab(x.p.opp))} · ${esc(META.prop_stats[x.s])}</div>
      <div><b>${esc(x.p.name)}</b></div><div>${x.one ? `${Math.round(x.m.line.line + 0.5)}+ ${x.s === "goals" ? "(anytime)" : ""}` : `${x.side} ${fmt(x.m.line.line, 1)}`} <span class="muted">(${ml(x.side === "Over" ? x.m.line.over : x.m.line.under)})</span></div>
      <div class="hx-te-e"><span class="pill edge-on" ${x.one ? `data-tip="One-sided price: edge vs the raw implied probability, vig included"` : ""}><b>+${fmt(x.e, 1)}</b> pts${x.one ? "†" : ""} edge</span><span class="muted small">proj ${fmt(x.m.proj, 2)}</span></div></div>`).join("") || `<div class="muted small">No posted lines on this date yet.</div>`;
  }
  let rows = base.map((p) => ({ p, m: p.markets[PSTAT] })).filter((x) => x.m);
  if (lo) rows = rows.filter((x) => x.m.line);
  if (ef) rows = rows.filter((x) => x.m.line && Math.abs(x.m.line.edge ?? x.m.line.edge_raw ?? 0) >= ef);
  if (soft) rows = rows.filter((x) => (x.m.dvp || 1) > 1.03);
  const ev = (x) => (x.m.line ? Math.abs(x.m.line.edge ?? x.m.line.edge_raw ?? -1) : -1);
  rows.sort((a, b) => ev(b) - ev(a) || b.m.proj - a.m.proj);
  $("#pp-note").textContent = `${rows.length} players · ${META.prop_stats[PSTAT]}. Proj = expected ${META.minutes_label.toLowerCase()} × projected rate, matchup included. Over% from ${/_yds$/.test(PSTAT) ? "a Normal" : "a negative binomial"} fit on past misses. Click a row for detail.`;
  const lineOf = (m) => m.line || m.ref;
  $("#pp-table").innerHTML = `<thead><tr><th>Player</th><th>Matchup</th><th data-tip="Projected ${esc(META.minutes_label)}">${esc(META.minutes_label)}</th><th>Proj</th><th>Line</th><th data-tip="Model over% minus the no-vig over%">Edge</th><th>Over %</th><th>Odds O / U</th><th data-tip="Projection change from the opponent's defense vs position">Matchup</th><th>L10</th><th>Season</th></tr></thead><tbody>${rows.slice(0, 250).map(({ p, m }, i) => {
    const L = lineOf(m), e = m.line ? (m.line.edge != null ? m.line.edge : m.line.edge_raw) : null;
    return `<tr class="pp-row" data-i="${i}"><td class="text"><b>${esc(p.name)}</b> <span class="muted small">${esc(p.pos || "")}${p.status ? ` · <span class="status s-questionable">${esc(p.status)}</span>` : ""}</span></td>
      <td class="text">${logo(p.team, 16)} ${esc(ab(p.team))} ${p.home ? "vs" : "@"} ${esc(ab(p.opp))}</td><td>${fmt(p.min, 1)}</td><td><b>${fmt(m.proj, 2)}</b></td>
      <td>${L ? (m.line ? (m.line.anytime ? `<span data-tip="One-sided ${esc(Math.round(L.line + 0.5))}+ price; edge (†) is vs the raw implied probability, vig included">${Math.round(L.line + 0.5)}+ †</span>` : fmt(L.line, 1)) : `<span class="muted" data-tip="Reference line: season average rounded to .5">${fmt(L.line, 1)}*</span>`) : "–"}</td>
      <td class="${e != null && Math.abs(e) >= 5 ? "hx-edge" : ""} ${cls(e)}">${e != null ? signed(e, 1) : "–"}</td><td>${L ? pct(L.p_over) : "–"}</td>
      <td>${m.line ? (m.line.anytime ? `${ml(m.line.over)} <span class="muted small" data-tip="Model fair price">fair ${ml(m.line.fair)}</span>` : `${ml(m.line.over)} / ${ml(m.line.under)}`) : "–"}</td><td class="${cls(m.matchup)}">${signed(m.matchup, 2)}</td><td>${fmt(m.l10, 1)}</td><td>${fmt(m.season, 1)}</td></tr>
      <tr class="pp-detail" hidden><td colspan="11"><div class="hx-det"><div><div class="muted small">Last 10 vs ${L ? "line " + fmt(L.line, 1) : "projection"}</div>${barsVsLine(m.last10, L ? L.line : m.proj)}</div>
      <div class="kv"><span>Expected ${esc(META.minutes_label)} (last 10, misses = 0)</span><span>${fmt(p.exp_min, 1)}</span><span>Season ${esc(META.minutes_label)}</span><span>${fmt(p.season_min, 1)}</span>
      <span>Opponent vs ${esc(p.pos)} (1.00 = avg)</span><span>${fmt(m.dvp, 2)}</span><span>Games this season</span><span>${p.gp}</span>
      ${m.line ? (m.line.anytime ? `<span>Anytime price (one-sided, vig unknown)</span><span>${ml(m.line.over)}</span><span>Model chance to score</span><span>${pct(m.line.p_over, 1)} · fair ${ml(m.line.fair)}</span>` : `<span>${esc(m.line.book || "Book")} over (no-vig)</span><span>${pct(m.line.book_over, 1)}</span><span>Model over</span><span>${pct(m.line.p_over, 1)} · fair ${ml(m.line.fair)}</span>`) : ""}</div></div></td></tr>`; }).join("")}</tbody>`;
  $$("#pp-table .pp-row").forEach((tr) => tr.addEventListener("click", () => { const d2 = tr.nextElementSibling; d2.hidden = !d2.hidden; }));
}
function drawDvp() {
  const rows = PROPS.dvp || []; if (!rows.length) return;
  const pos = [...new Set(rows.map((r) => r.pos))];
  $("#dvp-pos").innerHTML = pos.map((p) => `<option>${esc(p)}</option>`).join("");
  const draw = () => { const p = $("#dvp-pos").value, rs = rows.filter((r) => r.pos === p).map((r) => ({ ...r, abbr: r.abbr || ab(r.team) }));
    const heat = (v) => { if (v == null) return ""; const x = Math.max(-1, Math.min(1, (v - 1) / 0.25)); return `background:color-mix(in srgb, var(${x > 0 ? "--div-pos" : "--div-neg"}) ${Math.round(Math.abs(x) * 45)}%, transparent)`; };
    const cols = [{ k: "abbr", label: "Team", text: true, f: (v, r) => `${logo(r.team, 16)} ${esc(v)}` }, ...Object.entries(META.prop_stats).map(([k, v]) => ({ k, label: v, f: (x) => `<span class="hx-heat" style="${heat(x)}">${fmt(x, 2)}</span>` }))];
    renderTable($("#dvp-table"), cols, rs, { key: Object.keys(META.prop_stats)[0], asc: false, limit: 400 }); };
  $("#dvp-pos").addEventListener("input", draw); draw();
}
async function loadPropAcc() {
  const a = await get("props_backtest.json"); if (!a || !a.stats) return;
  $("#pp-acc").innerHTML = `<p class="note">Walk-forward test (train on earlier seasons, test on ${a.seasons.join(", ")}), ${a.player_games.toLocaleString()} player-games of regulars. Average miss vs simple baselines; lower is better.</p>
    <div class="table-wrap"><table class="data"><thead><tr><th>Stat</th><th>Model</th><th>Season avg</th><th>Last-10 avg</th><th>Bias</th><th data-tip="Brier score of P(over the season-average line), model vs the same distribution centred on the season average. Lower is better; the fair test for low-count stats.">Over Brier · model / season</th></tr></thead><tbody>
    ${a.stats.map((s) => `<tr><td class="text">${esc(s.label)}</td><td><b>${fmt(s.mae, 3)}</b></td><td>${fmt(s.mae_season, 3)}</td><td>${fmt(s.mae_last10, 3)}</td><td>${signed(s.bias, 3)}</td><td>${s.brier != null ? `<b>${fmt(s.brier, 4)}</b> / ${fmt(s.brier_season, 4)}` : "–"}</td></tr>`).join("")}
    <tr><td class="text">${esc(META.minutes_label)}</td><td><b>${fmt(a.minutes.mae, 2)}</b></td><td>–</td><td>${fmt(a.minutes.mae_last10, 2)}</td><td>–</td><td>–</td></tr></tbody></table></div>
    <h3 class="sub-h" style="margin-top:14px">Over% calibration (line at season average rounded to .5)</h3><div class="hx-mult">${a.stats.map((s) => `<div class="card"><div class="muted small">${esc(s.label)}</div>${calibSvg(s.calibration, 150)}</div>`).join("")}</div>`;
}

/* ---------- injuries ---------- */
async function loadInjuries() {
  const rows = (await get("injuries.json")) || [];
  const el = $("#tab-injuries");
  if (!META.injury_source) {
    el.innerHTML = `<h2 style="margin-top:4px">Availability</h2><p class="note">ESPN publishes no injury report for ${esc(META.label)}. The model's availability inputs come from the box scores instead: each player's expected ${esc(META.minutes_label.toLowerCase())} is his average over the team's last 10 games with missed games counted as zero, so players who have been out fade from the projection, and the value of regulars who missed a game is a model input (the same way NBAholic treats historical absences).</p>`;
    return;
  }
  const by = {}; rows.forEach((r) => (by[r.team] ||= []).push(r));
  el.innerHTML = `<h2 style="margin-top:4px">${esc(META.injury_source)}</h2><p class="note">Each listed player is valued from his expected ${esc(META.minutes_label)} and season-to-date production; the game model is re-run with him out to price his absence (see each game card). Chance he sits: Out / IR 100%, Doubtful 85%, Day-to-day / Questionable 45%, Probable 5%.</p>
   <div class="prop-controls"><label>Team <input id="inj-q" type="search" placeholder="Search"></label></div><div class="table-wrap"><table id="inj-table" class="data"></table></div>`;
  const draw = () => { const q = $("#inj-q").value.toLowerCase();
    const rs = rows.filter((r) => !q || (nm(r.team) + ab(r.team) + r.player).toLowerCase().includes(q)).map((r) => ({ ...r, tm: ab(r.team) }));
    renderTable($("#inj-table"), [{ k: "tm", label: "Team", text: true, f: (v, r) => `${logo(r.team, 16)} ${esc(v)}` }, { k: "player", label: "Player", text: true },
      { k: "status", label: "Status", text: true }, { k: "reason", label: "Injury", text: true }, { k: "exp_min", label: `Exp ${esc(META.minutes_label)}`, f: (v) => fmt(v, 1) },
      { k: "date", label: "Updated", text: true }, { k: "comment", label: "Note", text: true, f: (v) => `<span class="hx-wrap">${esc(v)}</span>` }], rs, { key: "exp_min", asc: false }); };
  $("#inj-q").addEventListener("input", draw); draw();
}

/* ---------- model ---------- */
function calibSvg(cal, W = 260) {
  const H = W, P = 26, sx = (v) => P + v * (W - P - 6), sy = (v) => H - P - v * (H - P - 6);
  const pts = (cal || []).filter((c) => (c.games || c.n) >= 5);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:${W}px" class="calib-svg"><rect x="${P}" y="6" width="${W - P - 6}" height="${H - P - 6}" fill="none" stroke="var(--border)"/>
    <line x1="${sx(0)}" y1="${sy(0)}" x2="${sx(1)}" y2="${sy(1)}" stroke="var(--muted)" stroke-dasharray="3 3"/>
    <polyline fill="none" stroke="var(--accent)" stroke-width="2" points="${pts.map((c) => `${sx(c.predicted).toFixed(1)},${sy(c.actual).toFixed(1)}`).join(" ")}"/>
    ${pts.map((c) => `<circle cx="${sx(c.predicted).toFixed(1)}" cy="${sy(c.actual).toFixed(1)}" r="3.5" fill="var(--accent)"><title>predicted ${pct(c.predicted)} · actual ${pct(c.actual)} · ${c.games || c.n}</title></circle>`).join("")}
    <text x="${P}" y="${H - 8}" font-size="10" fill="var(--muted)">predicted →</text><text x="4" y="14" font-size="10" fill="var(--muted)">actual</text></svg>`;
}
function rollingBrier(res, win = 100) {
  if (!res || res.length < win + 10) return "";
  const W = 640, H = 150, P = 30, vals = [];
  for (let i = win; i <= res.length; i++) { let s = 0; for (let j = i - win; j < i; j++) { const r = res[j]; s += META.draws ? 0 : (r.p - r.y) ** 2; } vals.push(s / win); }
  if (META.draws) return "";
  const lo = Math.min(...vals, 0.2), hi = Math.max(...vals, 0.26), sx = (i) => P + i / (vals.length - 1) * (W - P - 8), sy = (v) => H - 20 - (v - lo) / (hi - lo) * (H - 30);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" class="hx-roll"><line x1="${P}" x2="${W - 8}" y1="${sy(0.25)}" y2="${sy(0.25)}" stroke="var(--muted)" stroke-dasharray="3 3"/><text x="${W - 120}" y="${sy(0.25) - 4}" font-size="10" fill="var(--muted)">coin flip 0.250</text>
    <polyline fill="none" stroke="var(--accent)" stroke-width="1.6" points="${vals.map((v, i) => `${sx(i).toFixed(1)},${sy(v).toFixed(1)}`).join(" ")}"/>
    <text x="2" y="${sy(hi) + 8}" font-size="10" fill="var(--muted)">${hi.toFixed(3)}</text><text x="2" y="${sy(lo)}" font-size="10" fill="var(--muted)">${lo.toFixed(3)}</text>
    <text x="${P}" y="${H - 4}" font-size="10" fill="var(--muted)">${esc(res[win].d)}</text><text x="${W - 70}" y="${H - 4}" font-size="10" fill="var(--muted)">${esc(res[res.length - 1].d)}</text></svg>`;
}
function bucketTable(title, rows, roiKey = "roi") {
  if (!rows || !rows.length) return "";
  return `<h3 class="sub-h">${esc(title)}</h3><div class="table-wrap"><table class="data"><thead><tr><th>Model edge</th><th>Games</th><th>Record</th><th>Win %</th><th>ROI</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td class="text">${esc(r.bucket)}</td><td>${r.n}</td><td>${r.w != null ? `${r.w}-${r.l}` : "–"}</td><td>${pct(r.pct ?? r.win_rate, 1)}</td><td class="${cls(r[roiKey])}">${r[roiKey] != null ? signed(100 * r[roiKey], 1) + "%" : "–"}</td></tr>`).join("")}</tbody></table></div>`;
}
async function loadModel() {
  const [bt, mk] = await Promise.all([get("backtest.json"), get("market.json")]);
  const el = $("#tab-model");
  if (!bt) { el.innerHTML = `<div class="empty">No backtest yet.</div>`; return; }
  const o = bt.overall, onp = bt.overall_no_players;
  const tiles = [["Games tested", o.games.toLocaleString()], [META.draws ? "Result picked (H/D/A)" : "Winners picked", pct(o.win_accuracy, 1)],
    [META.draws ? "Brier (3-way)" : "Brier", fmt(o.brier, 4)], ["Log loss", fmt(o.log_loss, 4)], [`Margin MAE (${META.unit})`, fmt(o.margin_mae, 2)], [`Total MAE (${META.unit})`, fmt(o.total_mae, 2)]];
  const seasonRows = bt.per_season.map((s) => `<tr><td class="text">${esc(s.season)}</td><td>${s.ensemble.games}</td><td>${pct(s.ensemble.win_accuracy, 1)}</td><td><b>${fmt(s.ensemble.brier, 4)}</b></td><td>${fmt(s.ridge.brier, 4)}</td><td>${fmt(s.gbm.brier, 4)}</td><td>${fmt(s.elo_baseline.brier, 4)}</td><td>${fmt(s.ensemble.margin_mae, 2)}</td><td><b>${fmt(s.ensemble.total_mae, 2)}</b></td><td>${fmt(s.total_baseline_mae, 2)}</td><td>${pct(s.home_win_rate, 1)}</td></tr>`).join("");
  let mkt = "";
  if (mk && mk.games) {
    const m = mk.moneyline, s = mk.spread, t = mk.total;
    mkt = `<h2>Model vs the betting market</h2><p class="note">Backtest games with a ${esc(mk.provider || "")} closing line in ESPN's game summaries (${mk.games.toLocaleString()} games). The market is the bar to clear: these show where the model and the price disagree and how that went.</p>
      <div class="hx-tiles">${m ? `<div class="tile"><div class="k">Moneyline log loss · model / market</div><div class="value">${fmt(m.model_log_loss, 4)} / ${fmt(m.market_log_loss, 4)}</div><div class="muted small">Best blend: ${Math.round(m.best_model_weight * 100)}% model · Brier ${fmt(m.model_brier, 4)} / ${fmt(m.market_brier, 4)}</div></div>` : ""}
      ${s ? `<div class="tile"><div class="k">Margin MAE · model / spread</div><div class="value">${fmt(s.model_mae, 2)} / ${fmt(s.market_mae, 2)}</div></div>` : ""}
      ${t ? `<div class="tile"><div class="k">Total MAE · model / posted total</div><div class="value">${fmt(t.model_mae, 2)} / ${fmt(t.market_mae, 2)}</div></div>` : ""}</div>
      <div class="two-col">${s ? `<div>${bucketTable("Against the spread by edge (at −110)", s.by_edge)}</div>` : ""}${t ? `<div>${bucketTable("Over / under by edge (at −110)", t.by_edge)}</div>` : ""}
      ${m && m.by_edge ? `<div>${bucketTable("Moneyline side the model prefers, by edge (ROI at the no-vig price)", m.by_edge, "roi_at_fair")}</div>` : ""}</div>`;
  }
  el.innerHTML = `<p class="note">Walk-forward backtest, the NBAholic way: for each season, train on every earlier season only, then predict that season game by game using only information available before each game. 70% ridge regression + 30% gradient boosting for margin and total; ${META.draws ? "home / draw / away from Poisson goals with a fitted draw adjustment" : `win probability = Φ(margin / ${fmt(META.sigma, 2)})`}. ${META.training_games.toLocaleString()} games train the live model.</p>
    <div class="hx-tiles">${tiles.map(([k, v]) => `<div class="tile"><div class="k">${esc(k)}</div><div class="value">${esc(v)}</div></div>`).join("")}</div>
    ${onp ? `<p class="note">Without the player-availability inputs: ${pct(onp.win_accuracy, 1)} picked, Brier ${fmt(onp.brier, 4)}, margin MAE ${fmt(onp.margin_mae, 2)}.</p>` : ""}
    <h2>By season</h2><div class="table-wrap"><table class="data"><thead><tr><th>Season</th><th>Games</th><th>Picked</th><th>Brier</th><th>Ridge</th><th>Boosting</th><th data-tip="Margin-of-victory Elo alone">Elo only</th><th>Margin MAE</th><th>Total MAE</th><th data-tip="Trailing league-average total">Total baseline</th><th>Home win %</th></tr></thead><tbody>${seasonRows}</tbody></table></div>
    <div class="two-col"><div><h2>Calibration</h2><p class="note">Predicted home win probability vs how often the home team won.</p>${calibSvg(bt.calibration)}</div>
    <div><h2>Rolling Brier (100 games)</h2><p class="note">Lower is better; 0.25 is a coin flip.</p>${rollingBrier(bt.results) || `<p class="muted small">Shown for two-way sports.</p>`}</div></div>${mkt}`;
}

const LOADERS = { games: loadGames, teams: loadTeams, props: loadProps, injuries: loadInjuries, model: loadModel }, LOADED = { games: 1 };
(async function init() {
  META = await get("meta.json");
  if (!META) { $("#tab-games").innerHTML = `<div class="empty">Couldn't load this page's data.</div>`; return; }
  TEAMS = META.teams || {};
  const files = await Promise.all((META.logo_files || []).map(get));
  files.forEach((f) => Object.assign(LOGO, f || {}));
  const [pre] = META.brand.split("holic");
  document.title = META.brand;
  $("#wordmark").innerHTML = `${esc(pre)}<span class="holic">holic</span><span class="tagline">${isTennis() ? "projections · match markets · form" : "projections · props · matchups"}</span>`;
  $("#mark").textContent = { nhl: "NHL", cbb: "CBB", cfb: "CFB", soccer: "FUT", tennis: "TEN" }[META.sport] || "";
  const upd = new Date(META.updated_utc).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  $("#meta-line").textContent = `${META.season} · data through ${META.data_through} · updated ${upd} · read-only snapshot`;
  if (isTennis()) { $("#props-tab").textContent = "Match markets"; $(".tab[data-tab=teams]").textContent = "Player ratings"; }
  if (META.hide_injuries) $(".tab[data-tab=injuries]").remove();
  loadGames();
  const h = location.hash.slice(1);
  if (LOADERS[h]) showTab(h);
  addEventListener("hashchange", () => { const k = location.hash.slice(1); if (LOADERS[k]) showTab(k); });
})();
}
