const TEAMS = ["ATL","BOS","BKN","CHA","CHI","CLE","DAL","DEN","DET","GSW","HOU","IND","LAC","LAL","MEM",
  "MIA","MIL","MIN","NOP","NYK","OKC","ORL","PHI","PHX","POR","SAC","SAS","TOR","UTA","WAS"];
const STATUSES = ["Out", "Doubtful", "Questionable", "Probable"];

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x, d = 1) => (x === null || x === undefined || Number.isNaN(x) ? "–" : Number(x).toFixed(d));
const signed = (x, d = 1) => (x === null || x === undefined ? "–" : (x > 0 ? "+" : "") + Number(x).toFixed(d));
const cls = (x) => (x > 0 ? "pos" : x < 0 ? "neg" : "");

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

/* ---------------- tabs ---------------- */
document.querySelectorAll(".tab").forEach((t) =>
  t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + t.dataset.tab));
    try { localStorage.setItem("tab", t.dataset.tab); } catch (e) {}
  })
);
try { const saved = localStorage.getItem("tab"); if (saved) $(`.tab[data-tab="${saved}"]`)?.click(); } catch (e) {}

/* ---------------- theme + density ---------------- */
function applyTheme(t) {
  if (t === "light") document.documentElement.dataset.theme = "light"; else delete document.documentElement.dataset.theme;
  $("#theme-btn").textContent = t === "light" ? "☾ Dark" : "☀ Light";
}
function applyDensity(on) {
  document.body.classList.toggle("compact", on);
  $("#density-btn").setAttribute("aria-pressed", String(on));
}
let theme = "dark", compact = false;
try { theme = localStorage.getItem("theme") === "light" ? "light" : "dark"; compact = localStorage.getItem("density") === "compact"; } catch (e) {}
applyTheme(theme); applyDensity(compact);
$("#theme-btn").addEventListener("click", () => {
  theme = theme === "light" ? "dark" : "light"; applyTheme(theme);
  try { localStorage.setItem("theme", theme); } catch (e) {}
});
$("#density-btn").addEventListener("click", () => {
  compact = !compact; applyDensity(compact);
  try { localStorage.setItem("density", compact ? "compact" : "normal"); } catch (e) {}
});

/* ---------------- meta + refresh ---------------- */
async function loadMeta() {
  const m = await api("/api/meta");
  const upd = new Date(m.updated_utc).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  $("#meta-line").textContent = `${m.season} · data through ${m.data_through} · updated ${upd}` +
    (m.refresh.running ? " · refreshing…" : "") +
    (m.auto && m.auto.enabled ? ` · lines & injuries auto-refresh every ${m.auto.every_min} min` : "");
  $("#refresh-btn").disabled = m.refresh.running;
  $("#refresh-btn").textContent = m.refresh.running ? "Refreshing…" : "Refresh data";
  document.body.classList.toggle("read-only", !!m.read_only);
  const share = $("#share-link");
  if (share) share.innerHTML = !m.read_only && m.public_url
    ? `Share link: <a href="${esc(m.public_url)}" target="_blank" rel="noopener">${esc(m.public_url.replace("https://", ""))}</a>
       <button class="btn ghost small" id="share-copy" type="button">Copy</button>` : "";
  const cp = $("#share-copy");
  if (cp) cp.onclick = () => navigator.clipboard.writeText(m.public_url).then(() => { cp.textContent = "Copied"; });
  return m;
}

$("#refresh-btn").addEventListener("click", async () => {
  await api("/api/refresh", { method: "POST" });
  const poll = setInterval(async () => {
    const m = await loadMeta();
    if (!m.refresh.running) {
      clearInterval(poll);
      if (m.refresh.last_error) alert("Refresh failed:\n" + m.refresh.last_error);
      loadAll();
    }
  }, 3000);
  loadMeta();
});

/* ---------------- games ---------------- */
function dayLabel(iso) {
  const d = new Date(iso + "T12:00:00");
  const today = new Date(); today.setHours(12, 0, 0, 0);
  const diff = Math.round((d - today) / 864e5);
  const base = d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  return diff === 0 ? `Today · ${base}` : diff === 1 ? `Tomorrow · ${base}` : base;
}

function injTip(p) {
  const lines = [p.reason || "No reason listed"];
  if (p.source === "carried" || p.carried) lines.push("Status carried forward from the latest report");
  if (p.p_out !== undefined && p.source !== "manual") lines.push(`Chance he sits: ${Math.round(p.p_out * 100)}%`);
  if (p.worth) lines.push(`Worth ${fmt(p.worth)} pts of margin if out`);
  return `data-tip="${esc(lines.join("\n"))}" tabindex="0"`;
}

const LEAN_SPREAD = 3, LEAN_TOTAL = 5;
const ml = (x) => (x == null ? "–" : x > 0 ? "+" + x : String(x));

function marketHtml(g) {
  const m = g.market;
  if (!m) return `<div class="market muted small">No betting line posted yet</div>`;
  const favHome = m.home_spread <= 0;
  const lineTxt = m.home_spread === 0 ? "PK" : `${favHome ? g.home : g.away} −${fmt(Math.abs(m.home_spread))}`;
  const moved = "";
  const sLean = Math.abs(m.spread_edge) >= LEAN_SPREAD, tLean = m.total_edge != null && Math.abs(m.total_edge) >= LEAN_TOTAL;
  const prob = m.home_prob != null ? `<span data-tip="Win chance implied by the moneyline (vig removed) vs. the model">${g.home} win: model ${Math.round(g.home_win_prob * 100)}% · market ${Math.round(m.home_prob * 100)}%</span>` : "";
  return `<div class="market">
    <div class="mkt-head"><span class="muted">${esc(m.provider || "Line")}</span>
      <span>Spread <b>${lineTxt}</b>${moved}</span><span>O/U <b>${fmt(m.total)}</b></span>
      <span class="muted">ML ${g.away} ${ml(m.away_ml)} / ${g.home} ${ml(m.home_ml)}</span></div>
    <div class="mkt-edge">
      <span class="edge ${sLean ? "lean" : ""}" data-tip="Model margin vs. the spread. ${sLean ? "Edge of " + LEAN_SPREAD + "+ pts" : "Small edge"}">${esc(m.ats_side)} <b>${fmt(Math.abs(m.spread_edge))}</b></span>
      ${m.ou_side ? `<span class="edge ${tLean ? "lean" : ""}" data-tip="Model total vs. the posted total. ${tLean ? "Edge of " + LEAN_TOTAL + "+ pts" : "Small edge"}">${esc(m.ou_side)} <b>${fmt(Math.abs(m.total_edge))}</b></span>` : ""}
      ${prob}
    </div>
    ${movementHtml(g)}</div>`;
}

function sideLine(g, homeSpread) {
  if (homeSpread == null) return "–";
  if (homeSpread === 0) return "PK";
  return homeSpread < 0 ? `${g.home} −${fmt(-homeSpread)}` : `${g.away} −${fmt(homeSpread)}`;
}

function sparkline(points) {
  // points: home spreads over time; drawn so "up" = moving toward the home team
  const vals = points.map((v) => -v);
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  const W = 70, H = 18;
  const xy = vals.map((v, i) => [(i / Math.max(vals.length - 1, 1)) * W, H - 2 - ((v - lo) / span) * (H - 4)]);
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true">
    <polyline points="${xy.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ")}" fill="none" stroke="currentColor" stroke-width="1.5"/>
    <circle cx="${xy.at(-1)[0].toFixed(1)}" cy="${xy.at(-1)[1].toFixed(1)}" r="2" fill="currentColor"/></svg>`;
}

function movementHtml(g) {
  const m = g.market;
  const hist = (m.history || []).map((h) => h[1]).filter((v) => v != null);
  const series = m.open_home_spread != null ? [m.open_home_spread, ...hist] : hist;
  const start = series.length ? series[0] : null;
  if (start == null) return "";
  const pts = start - m.home_spread;
  const label = { 1: ["toward model", "mv-good"], "-1": ["away from model", "mv-bad"], 0: ["no move", "muted"] }[m.toward_model ?? 0];
  const tipTxt = `Spread opened ${sideLine(g, start)}, now ${sideLine(g, m.home_spread)}.\n` +
    `${series.length - 1} recorded change${series.length === 2 ? "" : "s"} (snapshots every refresh).\n` +
    `"Toward model" = the market moved to the side the model liked at the opening number.`;
  return `<div class="mkt-move" data-tip="${esc(tipTxt)}">
    <span class="muted">Line move</span>
    <span>${sideLine(g, start)} → <b>${sideLine(g, m.home_spread)}</b></span>
    ${series.length >= 2 && pts !== 0 ? sparkline(series) : ""}
    <span class="${label[1]}">${pts === 0 ? "no move" : label[0]}</span>
  </div>`;
}

function gameCard(g) {
  const pHome = g.home_win_prob, pAway = 1 - pHome;
  const homeFav = g.pred_margin >= 0;
  const fav = homeFav ? g.home : g.away;
  const tip = g.tipoff_utc ? new Date(g.tipoff_utc).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
  const f = g.factors;
  const chips = [];
  if (f.home_b2b) chips.push([`${g.home} on back-to-back`, true]);
  if (f.away_b2b) chips.push([`${g.away} on back-to-back`, true]);
  if (Math.abs(f.home_rest - f.away_rest) >= 2) chips.push([`Rest: ${g.home} ${f.home_rest}d · ${g.away} ${f.away_rest}d`, false]);
  if (f.altitude) chips.push([`${g.away} playing at altitude`, true]);
  if (f.away_travel_km >= 2000) chips.push([`${g.away} traveled ${Math.round(f.away_travel_km).toLocaleString()} km`, false]);
  if (Math.abs(f.away_tz_change) >= 2) chips.push([`${g.away} ${Math.abs(f.away_tz_change)} time zones`, false]);
  if (g.neutral) chips.push(["Neutral site", false]);

  // injuries: collapsed to a one-line summary of the ones that move the projection
  const inj = [...g.injuries.away.map((p) => [g.away, p]), ...g.injuries.home.map((p) => [g.home, p])];
  const isKey = (p) => (p.expected || 0) >= 0.3;   // chance-weighted margin cost of 0.3+ pts
  const key = inj.filter(([, p]) => isKey(p)), minor = inj.filter(([, p]) => !isKey(p));
  const impact = (t) => key.filter(([tt]) => tt === t).reduce((acc, [, p]) => acc + (p.expected || 0), 0);
  const impTxt = [g.away, g.home].filter((t) => impact(t) >= 0.05).map((t) => `${t} −${fmt(impact(t))}`).join(" · ");
  const injRow = ([t, p]) => `<div class="avail-row"><span class="who-inj">${p.pid ? headshot(p.pid, p.player, 24) : logoImg(t, 18)}<b style="color:var(${t === g.home ? "--ch" : "--ca"})">${t}</b>
        ${p.pid ? `<button type="button" class="linkish" data-profile="${p.pid}" data-team="${t}" data-gid="${esc(g.game_id || "")}"
          data-name="${esc(p.player)}" data-status="${esc(p.status)}" data-reason="${esc(p.reason || "")}" data-worth="${p.worth ?? ""}" data-opp="${t === g.home ? g.away : g.home}" data-date="${esc(g.date)}">${esc(p.player)}</button>` : esc(p.player)}</span>
        <span class="status s-${esc(p.status.toLowerCase())}" ${injTip(p)}>${esc(p.status)}${p.source === "carried" ? "*" : p.source === "manual" ? " (manual)" : ""}</span>
        <span class="num" title="Points of margin lost if out: ${fmt(p.worth)}; weighted by chance he sits">${p.expected ? "−" + fmt(p.expected) : "–"}</span></div>`;
  const availHtml = inj.length ? `<details class="disc"><summary>
      ${key.length ? `<span class="status s-out">${key.length} key absence${key.length > 1 ? "s" : ""}</span><span class="k">${impTxt ? "impact " + impTxt + " pts" : ""}</span>`
        : `<span class="k">${inj.length} listed · minimal projected impact</span>`}</summary>
      <div class="body avail">${key.map(injRow).join("")}
        ${minor.length ? `<div class="muted small" style="margin-top:4px">Other listed players (under 0.3 pts expected impact):</div>${minor.map(injRow).join("")}` : ""}</div></details>` : "";

  // market: one compact row; full detail behind a disclosure
  const m = g.market;
  let mktRow = `<span class="pill"><span class="k">No betting line yet</span></span>`;
  if (m) {
    const favHome = m.home_spread <= 0;
    const lineTxt = m.home_spread === 0 ? "PK" : `${favHome ? g.home : g.away} −${fmt(Math.abs(m.home_spread))}`;
    const sLean = Math.abs(m.spread_edge) >= LEAN_SPREAD, tLean = m.total_edge != null && Math.abs(m.total_edge) >= LEAN_TOTAL;
    mktRow = `<span class="pill" data-tip="${esc((m.provider || "Book") + " spread and total")}"><span class="k">${esc(m.provider || "Line")}</span><b>${lineTxt}</b><span class="k">O/U</span><b>${fmt(m.total)}</b></span>
      ${sLean ? `<span class="pill edge-on" data-tip="Model margin differs from the spread by ${fmt(Math.abs(m.spread_edge))} pts (${LEAN_SPREAD}+ is flagged)">${esc(m.ats_side)} <b>${fmt(Math.abs(m.spread_edge))}</b></span>` : ""}
      ${tLean && m.ou_side ? `<span class="pill edge-on" data-tip="Model total differs from the posted total by ${fmt(Math.abs(m.total_edge))} pts (${LEAN_TOTAL}+ is flagged)">${esc(m.ou_side)} <b>${fmt(Math.abs(m.total_edge))}</b></span>` : ""}
      ${moveSpark(g)}`;
  }

  const mc = matchColors(g.away, g.home);
  return `
  <article class="card game-card" style="--ca:${mc.away};--ch:${mc.home}">
    <div class="card-top"><span>${esc(tip)}${g.arena ? " · " + esc(g.arena) : ""}</span><span class="lbl">${esc(g.label)}</span></div>
    <div class="score">
      <div class="side ${!homeFav ? "fav" : ""}"><div class="abbr">${logoImg(g.away, 26)}${g.away}<small>away</small></div><div class="big">${fmt(g.proj_away_pts, 0)}</div></div>
      <div class="vs">@</div>
      <div class="side home ${homeFav ? "fav" : ""}"><div class="abbr"><small>${g.neutral ? "home*" : "home"}</small>${g.home}${logoImg(g.home, 26)}</div><div class="big">${fmt(g.proj_home_pts, 0)}</div></div>
    </div>
    <div class="wp" data-tip="Model win probability">
      <div class="wp-bar"><span class="a ${!homeFav ? "fav" : ""}" style="width:${(pAway * 100).toFixed(1)}%"></span><span class="h ${homeFav ? "fav" : ""}" style="flex:1"></span></div>
      <div class="wp-lab"><span><i class="wp-key" style="background:var(--ca)"></i>${!homeFav ? "<b>" : ""}${g.away} ${Math.round(pAway * 100)}%${!homeFav ? "</b>" : ""}</span><span>${homeFav ? "<b>" : ""}${g.home} ${Math.round(pHome * 100)}%${homeFav ? "</b>" : ""}<i class="wp-key" style="background:var(--ch)"></i></span></div>
    </div>
    <div class="proj-row">
      <span class="pill" data-tip="Model spread (favorite −points)"><span class="k">Model</span><b>${fav} −${fmt(Math.abs(g.pred_margin))}</b></span>
      <span class="pill" data-tip="Model total points"><span class="k">Total</span><b>${fmt(g.pred_total)}</b></span>
    </div>
    <div class="proj-row">${mktRow}</div>
    ${availHtml}
    ${m ? `<details class="disc"><summary><span class="k">Market details &amp; line movement</span></summary><div class="body">${marketHtml(g)}</div></details>` : ""}
    <details class="disc"><summary><span class="k">Why: rating breakdown</span></summary>
      <div class="body kv">
        <span>Net rating edge (${g.home})</span><span>${signed(f.net_diff)}</span>
        <span>Opp-adjusted net edge</span><span>${signed(f.adj_net_diff)}</span>
        <span>Last-10 net edge</span><span>${signed(f.net_last10_diff)}</span>
        <span>Elo edge (incl. home)</span><span>${signed(f.elo_diff, 0)}</span>
        <span>Home-court value</span><span>${signed(f.hca)}</span>
        <span>Rest days (home / away)</span><span>${f.home_rest} / ${f.away_rest}</span>
        <span>Expected pace</span><span>${fmt(f.exp_pace)}</span>
        ${inj.length ? `<span>Margin with full rosters</span><span>${signed(g.model_margin_pre_injury)}</span>
        <span>Injury swing (${g.home})</span><span>${signed(f.injury_swing)}</span>` : ""}
      </div>
    </details>
    ${chips.length ? `<div class="chips">${chips.map(([t, w]) => `<span class="chip ${w ? "warn" : ""}">${esc(t)}</span>`).join("")}</div>` : ""}
  </article>`;
}

// tiny line-movement sparkline for the compact market row (nothing when the line hasn't moved)
function moveSpark(g) {
  const m = g.market;
  const hist = (m.history || []).map((h) => h[1]).filter((v) => v != null);
  const series = m.open_home_spread != null ? [m.open_home_spread, ...hist] : hist;
  if (series.length < 2 || series[0] === m.home_spread) return "";
  const tw = m.toward_model ?? 0;
  const note = tw === 1 ? " (toward the model)" : tw === -1 ? " (away from the model)" : "";
  return `<span class="pill ${tw === 1 ? "good" : tw === -1 ? "bad" : ""}" data-tip="${esc(`Spread opened ${sideLine(g, series[0])}, now ${sideLine(g, m.home_spread)}${note}`)}">${sparkline(series)} ${sideLine(g, series[0])} → ${sideLine(g, m.home_spread)}</span>`;
}

async function loadGames() {
  const games = await api("/api/predictions");
  const el = $("#tab-games");
  if (!games.length) { el.innerHTML = `<div class="empty">No upcoming games in the next week.</div>`; return; }
  const byDay = {};
  games.forEach((g) => (byDay[g.date] ||= []).push(g));
  el.innerHTML = `<p class="note">Projected score and win probability, with the model's spread and total. Amber = the model differs from the book by ${LEAN_SPREAD}+ pts on the spread or ${LEAN_TOTAL}+ on the total. Open a card's sections for injuries, market detail and the rating breakdown.</p>` +
    Object.entries(byDay).map(([d, gs]) => `
      <div class="day"><h2 class="day-head">${dayLabel(d)}</h2>
      <div class="games">${gs.sort((a, b) => (a.tipoff_utc || "").localeCompare(b.tipoff_utc || "")).map(gameCard).join("")}</div></div>`).join("");
}

/* ---------------- sortable table helper ---------------- */
function renderTable(table, cols, rows, state) {
  const sorted = [...rows].sort((a, b) => {
    const va = a[state.key], vb = b[state.key];
    const r = typeof va === "string" ? va.localeCompare(vb) : (va ?? -1e9) - (vb ?? -1e9);
    return state.asc ? r : -r;
  });
  table.innerHTML = `<thead><tr>${cols.map((c) => `<th data-k="${c.k}" class="${c.k === state.key ? "sorted" : ""}" ${c.title ? `data-tip="${esc(c.title)}"` : ""}>${c.label}${c.k === state.key ? (state.asc ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead>
    <tbody>${sorted.map((r, i) => `<tr>${cols.map((c) => `<td class="${c.text ? "text" : ""} ${c.color ? cls(r[c.k]) : ""}">${c.f ? c.f(r[c.k], r, i) : esc(r[c.k])}</td>`).join("")}</tr>`).join("")}</tbody>`;
  table.querySelectorAll("th").forEach((th) => th.addEventListener("click", () => {
    const k = th.dataset.k;
    state.asc = state.key === k ? !state.asc : typeof rows[0][k] === "string";
    state.key = k;
    renderTable(table, cols, rows, state);
  }));
}



/* ---------------- player photos & team accents ---------------- */
const TEAM_ID = { ATL: 37, BOS: 38, CLE: 39, NOP: 40, CHI: 41, DAL: 42, DEN: 43, GSW: 44, HOU: 45, LAC: 46, LAL: 47, MIA: 48,
  MIL: 49, MIN: 50, BKN: 51, NYK: 52, ORL: 53, IND: 54, PHI: 55, PHX: 56, POR: 57, SAC: 58, SAS: 59, OKC: 60, TOR: 61,
  UTA: 62, MEM: 63, WAS: 64, DET: 65, CHA: 66 };
// accent candidates per team, best first; all readable on both the dark and light surfaces
const TEAM_COLORS = {
  ATL: ["#E03A3E", "#C1D32F"], BOS: ["#1E9E52", "#BA9653"], BKN: ["#A1A1A4", "#6B6B6E"], CHA: ["#00788C", "#5A4AA8", "#A1A1A4"],
  CHI: ["#CE1141", "#A1A1A4"], CLE: ["#B5304A", "#FDBB30"], DAL: ["#0064B1", "#B8C4CA"], DEN: ["#FEC524", "#4A78B5", "#8B2131"],
  DET: ["#C8102E", "#1D42BA"], GSW: ["#FFC72C", "#1D428A"], HOU: ["#CE1141", "#A1A1A4"], IND: ["#FDBB30", "#2A5BA8"],
  LAC: ["#C8102E", "#1D428A"], LAL: ["#FDB927", "#7A4BB5"], MEM: ["#5D76A9", "#F5B112"], MIA: ["#98002E", "#F9A01B"],
  MIL: ["#2C7A3F", "#EEE1C6", "#0077C0"], MIN: ["#78BE20", "#2E7BC0"], NOP: ["#B4975A", "#C8102E", "#2E5AA8"],
  NYK: ["#F58426", "#006BB6"], OKC: ["#007AC1", "#EF3B24"], ORL: ["#0077C0", "#C4CED4"], PHI: ["#006BB6", "#ED174C"],
  PHX: ["#E56020", "#6B4FBB"], POR: ["#E03A3E", "#A1A1A4"], SAC: ["#7B4BB0", "#A1A1A4"], SAS: ["#C4CED4", "#00B2A9", "#EF426F"],
  TOR: ["#CE1141", "#A1A1A4"], UTA: ["#753BBD", "#A1A1A4"], WAS: ["#E31837", "#2E5AA8"] };
const teamColor = (t) => (TEAM_COLORS[t] || ["var(--accent)"])[0];
function oklab(hex) {
  const n = parseInt(hex.slice(1), 16), c = [n >> 16, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  const l = Math.cbrt(0.4122214708 * c[0] + 0.5363325363 * c[1] + 0.0514459929 * c[2]);
  const m = Math.cbrt(0.2119034982 * c[0] + 0.6806995451 * c[1] + 0.1073969566 * c[2]);
  const q = Math.cbrt(0.0883024619 * c[0] + 0.2817188376 * c[1] + 0.6299787005 * c[2]);
  return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * q, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * q,
          0.0259040371 * l + 0.7827717662 * m - 0.808675766 * q];
}
const labDist = (a, b) => { const x = oklab(a), y = oklab(b); return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]); };
// colors for one matchup: home keeps its primary; the away team falls back to its next accent when the two
// would read as the same color (OKLab distance under 0.15, e.g. CHI vs HOU reds, MEM vs ORL blues)
function matchColors(away, home) {
  const h = teamColor(home), cands = TEAM_COLORS[away] || [teamColor(away)];
  if (!h.startsWith("#")) return { away: cands[0], home: h };
  let best = cands[0], bestD = -1;
  for (const c of cands) {
    const d = labDist(c, h);
    if (d >= 0.15) return { away: c, home: h };
    if (d > bestD) { best = c; bestD = d; }
  }
  return { away: best, home: h };
}
// logos: the NBA CDN has a version for light (L) and dark (D) backgrounds; CSS shows the one matching the theme
const teamLogo = (t) => (TEAM_ID[t] ? `https://cdn.nba.com/logos/nba/16106127${TEAM_ID[t]}/global/L/logo.svg` : "");
function logoImg(t, size = 24) {
  if (window.NBA_LOGOS && window.NBA_LOGOS[t]) return `<span class="tlogo" style="--lg:${size}px" aria-hidden="true"><img class="lg-d" src="${window.NBA_LOGOS[t]}" alt=""><img class="lg-l" src="${window.NBA_LOGOS[t]}" alt=""></span>`;
  if (!TEAM_ID[t]) return "";
  const u = (v) => `https://cdn.nba.com/logos/nba/16106127${TEAM_ID[t]}/global/${v}/logo.svg`;
  return `<span class="tlogo" style="--lg:${size}px" aria-hidden="true"><img class="lg-d" src="${u("D")}" alt="" loading="lazy" onerror="this.remove()">`
    + `<img class="lg-l" src="${u("L")}" alt="" loading="lazy" onerror="this.remove()"></span>`;
}
// headshot with initials fallback (no network data leaves the page except the image request to the NBA CDN)
function headshot(pid, name, size = 32, big = false) {
  const ini = esc(String(name || "?").split(" ").filter(Boolean).map((w) => w[0]).slice(0, 2).join(""));
  if (!pid) return `<span class="hs hs-fallback" style="--hs:${size}px">${ini}</span>`;
  const src = `https://cdn.nba.com/headshots/nba/latest/${big ? "1040x760" : "260x190"}/${pid}.png`;
  return `<span class="hs" style="--hs:${size}px"><img src="${src}" alt="" loading="lazy" decoding="async"
    onerror="this.parentNode.classList.add('hs-fallback');this.parentNode.textContent='${ini}'"></span>`;
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-profile]");
  if (!b || !window.openProfile) return;
  e.preventDefault(); e.stopPropagation();
  window.openProfile(+b.dataset.profile, b.dataset.gid || null, b.dataset);
});

/* ---------------- shared chart helpers ---------------- */
// diverging heatmap fill: t in [-1, 1]; + = soft / good (cool pole), - = tough / bad (warm pole), 0 = no fill
function heatBg(t) {
  if (t == null || !isFinite(t)) return "";
  const a = Math.min(1, Math.abs(t));
  if (a < 0.08) return "";
  return `background:color-mix(in oklab, var(${t > 0 ? "--div-pos" : "--div-neg"}) ${Math.round(10 + a * 48)}%, var(--surface));`;
}
function heatLegend(neg, pos) {
  return `<div class="hm-legend" aria-hidden="true"><span>${neg}</span><i class="hm-ramp"></i><span>${pos}</span></div>`;
}
// recent-form sparkline: one bar per game around zero (values = net rating or margin)
function formSpark(form, key = "adj") {
  if (!form || !form.length) return "–";
  const W = 74, H = 22, n = form.length, bw = W / n, mid = H / 2;
  const mx = 25;                      // fixed scale so teams compare; blowouts beyond ±25 are clipped
  const bars = form.map((g, i) => {
    const v = g[key] || 0, h = Math.max(1.5, (Math.min(Math.abs(v), mx) / mx) * (mid - 1));
    return `<rect x="${(i * bw + 1).toFixed(1)}" y="${(v >= 0 ? mid - h : mid).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${h.toFixed(1)}" rx="1"
      fill="var(${v >= 0 ? "--div-pos" : "--div-neg"})"></rect>`;
  }).join("");
  const tip = form.map((g) => `${g.d} ${g.h ? "vs" : "@"} ${g.opp}: ${g.pm > 0 ? "W" : "L"} by ${Math.abs(g.pm)} · adj net ${signed(g.adj)}`).join("\n");
  return `<svg class="form-spark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" data-tip="${esc("Last " + n + " games, oldest first\n" + tip)}" tabindex="0" role="img" aria-label="Recent form">
    <line x1="0" x2="${W}" y1="${mid}" y2="${mid}" stroke="var(--border)"/>${bars}</svg>`;
}

/* ---------------- teams ---------------- */
async function loadTeams() {
  const rows = await api("/api/teams");
  rows.forEach((r) => { r.record = `${r.w}-${r.l}`; r.form_sum = r.form ? r.form.reduce((a, g) => a + (g.adj || 0), 0) / r.form.length : r.net_last10; });
  const cols = [
    { k: "team", label: "Team", text: true, f: (v) => `<span class="team-cell" style="--tc:${teamColor(v)}">${logoImg(v, 22)}<b>${v}</b></span>` },
    { k: "w", label: "W-L", f: (_, r) => r.record },
    { k: "adj_net", label: "Adj Net", color: true, f: (v) => signed(v), title: "Adjusted net rating: points per 100 possessions better than an average team, after correcting for opponent strength and home/away" },
    { k: "net", label: "Net", color: true, f: (v) => signed(v), title: "Net rating: points scored minus allowed per 100 possessions" },
    { k: "ortg", label: "ORtg", f: (v) => fmt(v), title: "Offensive rating: points scored per 100 possessions" },
    { k: "drtg", label: "DRtg", f: (v) => fmt(v), title: "Defensive rating: points allowed per 100 possessions (lower is better)" },
    { k: "pace", label: "Pace", f: (v) => fmt(v), title: "Possessions per 48 minutes" },
    { k: "net_last10", label: "Net L10", color: true, f: (v) => signed(v), title: "Net rating over the last 10 games" },
    { k: "form_sum", label: "Form", f: (_, r) => formSpark(r.form), title: "Last 10 games, oldest to newest: each bar is that game's opponent-adjusted net rating (up = better). Hover for results. Sorts by the last-10 average." },
    { k: "sos", label: "SOS", color: true, f: (v) => signed(v), title: "Strength of schedule: average opponent net rating" },
    { k: "elo", label: "Elo", f: (v) => fmt(v, 0), title: "Elo rating (1500 = average), updated after every game using margin of victory" },
    { k: "efg", label: "eFG%", f: (v) => fmt(v), title: "Effective FG%: field-goal % with threes counted as 1.5 makes" },
    { k: "tov_pct", label: "TOV%", f: (v) => fmt(v), title: "Turnovers per 100 plays (lower is better)" },
    { k: "orb_pct", label: "ORB%", f: (v) => fmt(v), title: "Offensive rebound %: share of own misses rebounded" },
    { k: "ftr", label: "FT/FGA", f: (v) => fmt(v), title: "Free throws made per field-goal attempt" },
    { k: "opp_efg", label: "Opp eFG%", f: (v) => fmt(v), title: "Opponents' effective FG% (lower is better)" },
    { k: "drb_pct", label: "DRB%", f: (v) => fmt(v), title: "Defensive rebound %: share of opponent misses rebounded" },
    { k: "streak", label: "Streak", f: (v) => (v > 0 ? `W${v}` : v < 0 ? `L${-v}` : "–") },
  ];
  renderTable($("#teams-table"), cols, rows, { key: "adj_net", asc: false });
  // summary strip: top / bottom 5 by Adj Net with bars
  const byNet = [...rows].sort((a, b) => b.adj_net - a.adj_net);
  const mx = Math.max(...rows.map((r) => Math.abs(r.adj_net)), 1);
  const rr = (r) => `<div class="rank-row"><span class="i">${byNet.indexOf(r) + 1}</span><span class="t">${logoImg(r.team, 18)}${r.team}</span>
      <span class="track"><span class="fill" style="width:${(Math.abs(r.adj_net) / mx * 100).toFixed(0)}%;background:var(${r.adj_net >= 0 ? "--good" : "--bad"})"></span></span>
      <span class="v ${cls(r.adj_net)}">${signed(r.adj_net)}</span>${r.form ? formSpark(r.form) : ""}</div>`;
  $("#rank-strip").innerHTML = `<div class="rank-card"><h3>Top 5 · Adj Net</h3>${byNet.slice(0, 5).map(rr).join("")}</div>
    <div class="rank-card"><h3>Bottom 5 · Adj Net</h3>${byNet.slice(-5).reverse().map(rr).join("")}</div>`;
}

/* ---------------- injuries ---------------- */
let injRows = [];
function injRowHtml(p, i) {
  return `<tr data-i="${i}">
    <td class="text"><select data-f="team">${TEAMS.map((t) => `<option ${t === p.team ? "selected" : ""}>${t}</option>`).join("")}</select></td>
    <td class="text"><input data-f="player" value="${esc(p.player)}" placeholder="Player name"></td>
    <td class="text"><select data-f="status">${STATUSES.map((s) => `<option ${s.toLowerCase() === (p.status || "").toLowerCase() ? "selected" : ""}>${s}</option>`).join("")}</select></td>
    <td><input data-f="impact" type="number" step="0.5" min="-20" max="20" value="${p.impact ?? 2}"></td>
    <td><input data-f="game_date" type="date" value="${esc(p.game_date || "")}"></td>
    <td><button class="btn ghost small" data-del="${i}">Remove</button></td></tr>`;
}
function drawInj() {
  $("#inj-table").innerHTML = `<thead><tr><th>Team</th><th>Player</th><th>Status</th><th>Impact (pts)</th><th>Game date</th><th></th></tr></thead>
    <tbody>${injRows.length ? injRows.map(injRowHtml).join("") : `<tr><td class="text muted" colspan="6">No players listed. The model assumes full rosters.</td></tr>`}</tbody>`;
  $("#inj-table").querySelectorAll("input,select").forEach((el) => el.addEventListener("input", () => {
    const i = +el.closest("tr").dataset.i, f = el.dataset.f;
    injRows[i][f] = f === "impact" ? parseFloat(el.value) : el.value || null;
  }));
  $("#inj-table").querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => { injRows.splice(+b.dataset.del, 1); drawInj(); }));
}
async function loadInjuries() { injRows = await api("/api/injuries"); drawInj(); loadOfficial(); }

async function loadOfficial() {
  const [games, meta] = await Promise.all([api("/api/predictions"), api("/api/meta")]);
  const src = meta.injury_report_url;
  const when = meta.injuries_updated_utc ? new Date(meta.injuries_updated_utc).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "–";
  $("#off-meta").innerHTML = src ? `Source: <a href="${esc(src)}" target="_blank" rel="noopener">${esc(src.split("/").pop())}</a> · pulled ${when}` : "No report loaded yet.";
  const seen = new Set(), rows = [];
  games.forEach((g) => ["away", "home"].forEach((side) => g.injuries[side].forEach((p) => {
    if (p.source === "manual") return;
    const k = g[side] + "|" + p.player;
    if (seen.has(k)) return;
    seen.add(k);
    rows.push({ team: g[side], player: p.player, status: p.status, reason: p.reason || "", exp_min: p.exp_min ?? 0,
                worth: p.worth ?? 0, expected: p.expected ?? 0, p_out: p.p_out, game: `${g.date} ${g.away} @ ${g.home}`, carried: p.source === "carried" });
  })));
  if (!rows.length) { $("#off-table").innerHTML = `<tbody><tr><td class="text muted">No upcoming games on the report.</td></tr></tbody>`; return; }
  renderTable($("#off-table"), [
    { k: "team", label: "Team", text: true, f: (v) => `<b>${v}</b>` },
    { k: "player", label: "Player", text: true, f: (v) => esc(v) },
    { k: "status", label: "Status", text: true, f: (v, r) => `<span class="status s-${esc(v.toLowerCase())}" ${injTip(r)}>${esc(v)}${r.carried ? "*" : ""}</span>` },
    { k: "exp_min", label: "Exp min", f: (v) => fmt(v), title: "Average minutes over the team's last 10 games (0s for games missed)" },
    { k: "worth", label: "Worth if out", f: (v) => (v ? "−" + fmt(v) : "–"), title: "Points of margin the team loses with this player out" },
    { k: "expected", label: "Applied", f: (v) => (v ? "−" + fmt(v) : "–"), title: "Worth × chance he sits" },
    { k: "game", label: "Next game", text: true },
    { k: "reason", label: "Reason", text: true, f: (v) => `<span class="muted">${esc(v)}</span>` },
  ], rows, { key: "worth", asc: false });
}

$("#off-refresh").addEventListener("click", async (ev) => {
  ev.target.disabled = true; ev.target.textContent = "Fetching…";
  try { await api("/api/injuries/refresh", { method: "POST" }); await Promise.all([loadOfficial(), loadGames()]); }
  catch (e) { alert("Couldn't refresh: " + e.message); }
  ev.target.disabled = false; ev.target.textContent = "Fetch latest injuries & lines";
});
$("#inj-add").addEventListener("click", () => { injRows.push({ team: "ATL", player: "", status: "Out", impact: 2, game_date: null }); drawInj(); });
$("#inj-save").addEventListener("click", async () => {
  const msg = $("#inj-msg");
  const clean = injRows.filter((p) => p.player && p.player.trim()).map((p) => ({ ...p, impact: Number(p.impact) || 0, game_date: p.game_date || null }));
  msg.textContent = "Saving…";
  try {
    await api("/api/injuries", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(clean) });
    msg.textContent = `Saved ${clean.length} player(s); games re-projected.`;
    injRows = clean; drawInj(); loadGames();
  } catch (e) { msg.textContent = "Error: " + e.message; }
});

/* ---------------- model ---------------- */
function calibSvg(cal) {
  const W = 420, H = 300, P = 36, s = (v) => P + 14 + v * (W - 2 * P - 14), y = (v) => H - P - v * (H - 2 * P);
  const maxN = Math.max(...cal.map((c) => c.games));
  const pts = cal.map((c) => `<circle cx="${s(c.predicted)}" cy="${y(c.actual)}" r="${3 + 7 * Math.sqrt(c.games / maxN)}" fill="var(--bar-home)" fill-opacity=".75"><title>${Math.round(c.predicted * 100)}% predicted → ${Math.round(c.actual * 100)}% actual (${c.games} games)</title></circle>`).join("");
  const ticks = [0, .25, .5, .75, 1].map((t) => `<text x="${s(t)}" y="${H - P + 16}" font-size="10" text-anchor="middle" fill="var(--muted)">${t * 100}%</text><text x="${P + 8}" y="${y(t) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">${t * 100}%</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Calibration plot">
    <rect x="${P + 14}" y="${P}" width="${W - 2 * P - 14}" height="${H - 2 * P}" fill="none" stroke="var(--border)"/>
    <line x1="${s(0)}" y1="${y(0)}" x2="${s(1)}" y2="${y(1)}" stroke="var(--muted)" stroke-dasharray="4 4"/>
    ${ticks}${pts}
    <text x="${W / 2}" y="${H - 4}" font-size="11" text-anchor="middle" fill="var(--muted)">Predicted home win probability</text>
    <text x="12" y="${H / 2}" font-size="11" text-anchor="middle" fill="var(--muted)" transform="rotate(-90 12 ${H / 2})">Actual win rate</text>
  </svg>`;
}


/* ---------------- model-tab charts ---------------- */
// rolling Brier score of the game model this season (one series; dashed reference = coin flip 0.25)
function rollingBrier(results, win = 50) {
  const rs = [...results].filter((r) => r.home_win_prob != null).sort((a, b) => a.date.localeCompare(b.date));
  if (rs.length < win + 5) return "";
  const pts = [];
  for (let i = win; i <= rs.length; i++) {
    const s = rs.slice(i - win, i);
    const b = s.reduce((a, r) => a + (r.home_win_prob - (r.actual_margin > 0 ? 1 : 0)) ** 2, 0) / win;
    const acc = s.filter((r) => r.correct).length / win;
    pts.push({ d: rs[i - 1].date, b, acc });
  }
  const W = 640, H = 200, L = 44, R = 12, T = 12, B = 28;
  const lo = Math.min(0.15, ...pts.map((p) => p.b)) - 0.01, hi = Math.max(0.27, ...pts.map((p) => p.b)) + 0.01;
  const x = (i) => L + (i / (pts.length - 1)) * (W - L - R), y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const path = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.b).toFixed(1)}`).join("");
  const yt = [0.15, 0.2, 0.25].filter((v) => v > lo && v < hi);
  const grid = yt.map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" ${v === 0.25 ? 'stroke="var(--muted)" stroke-dasharray="4 4"' : 'stroke="var(--border-soft)"'}/>
    <text x="${L - 6}" y="${y(v) + 3}" font-size="10" text-anchor="end" fill="var(--muted)">${v.toFixed(2)}</text>`).join("");
  const xl = [0, Math.floor(pts.length / 2), pts.length - 1].map((i) => `<text x="${x(i)}" y="${H - 8}" font-size="10" text-anchor="${i ? (i === pts.length - 1 ? "end" : "middle") : "start"}" fill="var(--muted)">${pts[i].d.slice(5)}</text>`).join("");
  return `<div class="chart-card"><div class="chart-h"><b>Rolling Brier score, last ${win} games</b><span class="muted small">lower is better · dashed = coin flip (0.25)</span></div>
    <div class="xhair" data-pts='${JSON.stringify(pts.map((p, i) => [x(i) / W, y(p.b) / H, p.d, p.b.toFixed(3), Math.round(p.acc * 100)]))}'>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Rolling Brier score">${grid}${xl}
      <text x="${W - R}" y="${y(0.25) - 4}" font-size="10" text-anchor="end" fill="var(--muted)">coin flip</text>
      <path d="${path}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/></svg>
    <i class="xh-line"></i><i class="xh-dot"></i><div class="xh-tip"></div></div></div>`;
}
function wireCrosshair(root) {
  root.querySelectorAll(".xhair").forEach((box) => {
    const pts = JSON.parse(box.dataset.pts), line = box.querySelector(".xh-line"), dot = box.querySelector(".xh-dot"), tip = box.querySelector(".xh-tip");
    const show = (cx) => {
      const r = box.getBoundingClientRect(), fx = (cx - r.left) / r.width;
      let best = pts[0];
      pts.forEach((p) => { if (Math.abs(p[0] - fx) < Math.abs(best[0] - fx)) best = p; });
      box.classList.add("on");
      line.style.left = dot.style.left = best[0] * 100 + "%"; dot.style.top = best[1] * 100 + "%";
      tip.innerHTML = `<b>${best[2]}</b><br>Brier ${best[3]} · winners ${best[4]}%`;
      tip.style.left = Math.min(Math.max(best[0] * r.width, 70), r.width - 70) + "px";
    };
    box.addEventListener("pointermove", (e) => show(e.clientX));
    box.addEventListener("pointerleave", () => box.classList.remove("on"));
  });
}
// diverging ROI bars by minimum edge (0 = break-even)
function roiBars(title, rows, unit) {
  if (!rows || !rows.length) return "";
  const mx = Math.max(0.1, ...rows.map((r) => Math.abs(r.roi)));
  const body = rows.map((r) => {
    const w = (Math.abs(r.roi) / mx) * 50;
    return `<div class="roi-row" data-tip="${esc(`${r.label}: ${r.bets} bets · ${r.rec} · ${signed(r.units, 1)} units · ROI ${signed(r.roi * 100, 1)}%`)}" tabindex="0">
      <span class="k">${r.label}</span><span class="track"><i class="zero"></i>
      <i class="bar" style="${r.roi >= 0 ? `left:50%` : `right:50%`};width:${w.toFixed(1)}%;background:var(${r.roi >= 0 ? "--div-pos" : "--div-neg"})"></i></span>
      <span class="v">${signed(r.roi * 100, 1)}%</span><span class="n muted">${r.bets}</span></div>`;
  }).join("");
  return `<div class="chart-card"><div class="chart-h"><b>${title}</b><span class="muted small">ROI by minimum edge (${unit}) · bets</span></div>${body}</div>`;
}
// small multiples: reliability diagram per prop market (shared axes 0-100%)
function calibMultiples(stats) {
  const S = 120, P = 14, sc = (v) => P + v * (S - 2 * P), sy = (v) => S - P - v * (S - 2 * P);
  return `<div class="calib-grid">${stats.map((s) => {
    const cal = s.calibration.filter((c) => c.n >= 50), maxN = Math.max(...cal.map((c) => c.n), 1);
    const err = cal.reduce((a, c) => a + c.n * Math.abs(c.p - c.actual), 0) / Math.max(1, cal.reduce((a, c) => a + c.n, 0));
    const path = cal.map((c, i) => `${i ? "L" : "M"}${sc(c.p).toFixed(1)},${sy(c.actual).toFixed(1)}`).join("");
    const dots = cal.map((c) => `<circle cx="${sc(c.p).toFixed(1)}" cy="${sy(c.actual).toFixed(1)}" r="${(2.5 + 3.5 * Math.sqrt(c.n / maxN)).toFixed(1)}" fill="var(--accent)" stroke="var(--surface)" stroke-width="1.5"
      data-tip="${esc(`${s.label}: predicted ${Math.round(c.p * 100)}% → went over ${Math.round(c.actual * 100)}% (${c.n.toLocaleString()} props)`)}"></circle>`).join("");
    return `<div class="calib-cell"><div class="chart-h"><b>${esc(s.label)}</b><span class="muted small">±${(err * 100).toFixed(1)} pts</span></div>
      <svg viewBox="0 0 ${S} ${S}" role="img" aria-label="${esc(s.label)} calibration">
      <rect x="${P}" y="${P}" width="${S - 2 * P}" height="${S - 2 * P}" fill="none" stroke="var(--border-soft)"/>
      <line x1="${sc(0)}" y1="${sy(0)}" x2="${sc(1)}" y2="${sy(1)}" stroke="var(--muted)" stroke-dasharray="3 3"/>
      <path d="${path}" fill="none" stroke="var(--accent)" stroke-width="1.5" stroke-opacity=".6"/>${dots}</svg></div>`;
  }).join("")}</div>`;
}

async function loadModel() {
  const [bt, meta, mk] = await Promise.all([api("/api/backtest"), api("/api/meta"), api("/api/market")]);
  const [pbt, prec] = await Promise.all([api("/api/props/backtest").catch(() => null), api("/api/props/record").catch(() => null)]);
  const atsRows = (mk.spread && mk.spread.ats || []).map((r) => ({ label: r.min_edge ? r.min_edge + "+ pts" : "All", bets: r.bets, roi: r.roi, units: r.units, rec: `${r.wins}-${r.losses}` }));
  const ouRows = (mk.total && mk.total.ou || []).map((r) => ({ label: r.min_edge ? r.min_edge + "+ pts" : "All", bets: r.bets, roi: r.roi, units: r.units, rec: `${r.wins}-${r.losses}` }));
  const propRows = (prec && prec.by_edge || []).map((r) => ({ label: r.min_edge ? Math.round(r.min_edge * 100) + "+ pts" : "All", bets: r.bets, roi: r.roi, units: r.units, rec: `${r.wins}-${r.losses}` }));
  const o = bt.overall;
  const tile = (label, value, hint) => `<div class="tile"><div class="label">${label}</div><div class="value">${value}</div><div class="hint">${hint}</div></div>`;
  const seasons = bt.per_season.map((r) => ({
    season: r.season, games: r.ensemble.games, acc: r.ensemble.win_accuracy * 100, elo_acc: r.elo_baseline.win_accuracy * 100,
    mae: r.ensemble.margin_mae, elo_mae: r.elo_baseline.margin_mae, ll: r.ensemble.log_loss, elo_ll: r.elo_baseline.log_loss,
    tmae: r.ensemble.total_mae, tbase: r.total_baseline_mae, home: r.home_win_rate * 100,
  }));
  const recent = bt.recent_results.slice(0, 40);
  const recAcc = recent.length ? recent.filter((r) => r.correct).length / recent.length : 0;

  $("#tab-model").innerHTML = `
    <p class="note">Walk-forward backtest: each season is predicted by a model trained only on earlier seasons, using only pre-game information.
      Ensemble = ${Object.entries(meta.ensemble_weights).map(([k, v]) => `${Math.round(v * 100)}% ${k}`).join(" + ")}, trained on ${meta.training_games.toLocaleString()} games.
      Current league home-court edge: <b>${signed(meta.league_hca)}</b> pts.</p>
    <div class="tiles">
      ${tile("Winners picked", fmt(o.win_accuracy * 100) + "%", `${o.games.toLocaleString()} games since 2018-19`)}
      ${tile("Margin error (MAE)", fmt(o.margin_mae, 2), "points per game")}
      ${tile("Total error (MAE)", fmt(o.total_mae, 2), "points per game")}
      ${tile("Log loss", fmt(o.log_loss, 3), "win probability; lower is better")}
      ${tile("Brier score", fmt(o.brier, 3), "0.25 = coin flip")}
      ${tile("Last 40 games", fmt(recAcc * 100) + "%", "winners picked this season")}
    </div>
    ${marketSection(mk)}
    ${clvSection(mk.clv)}
    <h2>By season vs. Elo baseline</h2>
    <div class="table-wrap"><table id="season-table" class="data"></table></div>
    <h2>Calibration</h2>
    <p class="note">When the model says a team wins X% of the time, how often does it? Dots on the dashed line = well calibrated. Dot size = games.</p>
    <div class="chart-row"><div class="calib">${calibSvg(bt.calibration)}</div>${rollingBrier(bt.recent_results)}</div>
    <h2>Edge size vs. results</h2>
    <p class="note">Return on investment when betting only games or props where the model's edge is at least the size shown. Bars right of center made money,
      left lost money. Hover for the record. Spread and total use historical lines at −110; props use the live paper-trading log.
      <i>Bigger edges should earn more if the model has real signal. Over thousands of games they don't for spreads and totals; the prop log is young,
      graded on only a few days of games, so its numbers can still swing a lot.</i></p>
    <div class="chart-row three">${roiBars("Spread (ATS)", atsRows, "pts")}${roiBars("Total (O/U)", ouRows, "pts")}${roiBars("Player props (live)", propRows, "prob. pts")}</div>
    ${pbt ? `<h2>Player-prop calibration by market</h2>
    <p class="note">Each panel: predicted chance of going over (x) against how often it actually went over (y) in the walk-forward test,
      ${pbt.games.toLocaleString()} player-games. Dots on the dashed diagonal = well calibrated; dot size = sample; the figure top right is the average miss in probability points.</p>
    ${calibMultiples(pbt.stats)}` : ""}
    <h2>Recent results (${bt.per_season.at(-1).season})</h2>
    <div class="table-wrap"><table id="recent-table" class="data"></table></div>`;

  renderTable($("#season-table"), [
    { k: "season", label: "Season", text: true },
    { k: "games", label: "Games" },
    { k: "acc", label: "Win acc", f: (v) => fmt(v) + "%" },
    { k: "elo_acc", label: "Elo acc", f: (v) => fmt(v) + "%" },
    { k: "mae", label: "Margin MAE", f: (v) => fmt(v, 2) },
    { k: "elo_mae", label: "Elo MAE", f: (v) => fmt(v, 2) },
    { k: "ll", label: "Log loss", f: (v) => fmt(v, 3) },
    { k: "elo_ll", label: "Elo LL", f: (v) => fmt(v, 3) },
    { k: "tmae", label: "Total MAE", f: (v) => fmt(v, 2) },
    { k: "tbase", label: "Lg-avg MAE", f: (v) => fmt(v, 2), title: "Total error if you always guessed the league average" },
    { k: "home", label: "Home win %", f: (v) => fmt(v) + "%" },
  ], seasons, { key: "season", asc: false });

  wireCrosshair($("#tab-model"));
  if (mk.games_with_lines) renderMarketTables(mk);
  renderClvTables(mk.clv);
  const lineByGame = Object.fromEntries((mk.recent || []).map((r) => [`${r.date}|${r.home}|${r.away}`, r]));
  recent.forEach((r) => { const l = lineByGame[`${r.date}|${r.home}|${r.away}`] || {}; r.home_spread = l.home_spread; r.total_line = l.total_line; r.ats = l.ats; r.ou = l.ou; });
  const mark = (v) => (v === true ? `<span class="ok">✓</span>` : v === false ? `<span class="miss">✗</span>` : `<span class="muted">–</span>`);
  renderTable($("#recent-table"), [
    { k: "date", label: "Date", text: true },
    { k: "away", label: "Matchup", text: true, f: (_, r) => `${r.away} @ ${r.home}` },
    { k: "pred_margin", label: "Pred margin", f: (v) => signed(v) },
    { k: "actual_margin", label: "Actual", f: (v) => signed(v, 0) },
    { k: "home_win_prob", label: "Home win %", f: (v) => fmt(v * 100, 0) + "%" },
    { k: "pred_total", label: "Pred total", f: (v) => fmt(v) },
    { k: "actual_total", label: "Actual total", f: (v) => fmt(v, 0) },
    { k: "correct", label: "Winner", f: (v) => mark(v) },
    { k: "home_spread", label: "Line", f: (v) => (v == null ? "–" : signed(v)), title: "Home spread" },
    { k: "ats", label: "ATS", f: (v) => mark(v), title: "Did the model's side cover?" },
    { k: "total_line", label: "O/U", f: (v) => fmt(v) },
    { k: "ou", label: "O/U pick", f: (v) => mark(v) },
  ], recent, { key: "date", asc: false });
}

/* ---------------- vs market ---------------- */
function marketSection(mk) {
  if (!mk.games_with_lines) return `<h2>Vs. the betting market</h2><p class="note">No historical lines loaded yet.</p>`;
  const tile = (label, value, hint) => `<div class="tile"><div class="label">${label}</div><div class="value">${value}</div><div class="hint">${hint}</div></div>`;
  const a0 = mk.spread.ats[0], o0 = mk.total.ou[0];
  const pct = (x) => (x == null ? "–" : fmt(x * 100) + "%");
  return `<h2>Vs. the betting market</h2>
    <p class="note">The same walk-forward predictions compared with betting lines (DraftKings or consensus) for ${mk.games_with_lines.toLocaleString()} games
      in seasons where historical lines are available. Records assume a bet on the model's side of every line at −110 (break-even ${pct(mk.break_even_pct)}).
      The market is a very strong benchmark. <i>For analysis only, not betting advice.</i></p>
    <div class="tiles">
      ${tile("Margin MAE: model / market", `${fmt(mk.spread.model_mae, 2)} / ${fmt(mk.spread.market_mae, 2)}`, "lower is better")}
      ${tile("Total MAE: model / market", `${fmt(mk.total.model_mae, 2)} / ${fmt(mk.total.market_mae, 2)}`, "lower is better")}
      ${tile("Win prob log loss", `${fmt(mk.moneyline.model_log_loss, 3)} / ${fmt(mk.moneyline.market_log_loss, 3)}`, "model / moneyline")}
      ${tile("Against the spread", pct(a0.win_pct), `${a0.wins}-${a0.losses}-${a0.pushes} · ${signed(a0.units)}u`)}
      ${tile("Over / under", pct(o0.win_pct), `${o0.wins}-${o0.losses}-${o0.pushes} · ${signed(o0.units)}u`)}
      ${tile("Best blend weight", Math.round(mk.spread.blend_weight_model * 100) + "%", "on model vs. market spread (0% = market alone)")}
    </div>
    <div class="two-col">
      <div><h3 class="sub-h">Spread record by model edge</h3><div class="table-wrap"><table id="ats-table" class="data"></table></div></div>
      <div><h3 class="sub-h">Totals record by model edge</h3><div class="table-wrap"><table id="ou-table" class="data"></table></div></div>
    </div>
    <h3 class="sub-h">By season</h3><div class="table-wrap"><table id="mkt-season-table" class="data"></table></div>`;
}

function renderMarketTables(mk) {
  const pct = (v) => (v == null ? "–" : fmt(v * 100) + "%");
  const cols = [
    { k: "min_edge", label: "Edge", text: true, f: (v) => (v ? v + "+ pts" : "All games") },
    { k: "bets", label: "Bets" },
    { k: "wins", label: "W-L-P", f: (_, r) => `${r.wins}-${r.losses}-${r.pushes}` },
    { k: "win_pct", label: "Win %", f: (v) => pct(v) },
    { k: "units", label: "Units", color: true, f: (v) => signed(v) },
    { k: "roi", label: "ROI", color: true, f: (v) => (v == null ? "–" : signed(v * 100) + "%") },
  ];
  renderTable($("#ats-table"), cols, mk.spread.ats, { key: "min_edge", asc: true });
  renderTable($("#ou-table"), cols, mk.total.ou, { key: "min_edge", asc: true });
  renderTable($("#mkt-season-table"), [
    { k: "season", label: "Season", text: true }, { k: "games", label: "Games" },
    { k: "model_mae", label: "Model MAE", f: (v) => fmt(v, 2) }, { k: "market_mae", label: "Market MAE", f: (v) => fmt(v, 2) },
    { k: "ats_pct", label: "ATS %", f: (v) => pct(v) }, { k: "ou_pct", label: "O/U %", f: (v) => pct(v) },
  ], mk.by_season, { key: "season", asc: false });
}

/* ---------------- line movement / CLV ---------------- */
function clvSection(clv) {
  if (!clv || !clv.historical_no_players || !clv.historical_no_players.games) return "";
  const h = clv.historical_no_players, hp = clv.historical, live = clv.live || {};
  const pct = (x) => (x == null ? "–" : fmt(x * 100, 0) + "%");
  const tile = (label, value, hint) => `<div class="tile"><div class="label">${label}</div><div class="value">${value}</div><div class="hint">${hint}</div></div>`;
  const s0 = h.spread[0], t0 = (h.total || [])[0] || {};
  const t5 = (h.total || []).find((r) => r.min_edge === 5) || {};
  const ls = live.spread ? live.spread[0] : null;
  return `<h2>Line movement (closing-line value)</h2>
    <p class="note">When the model disagrees with the <b>opening</b> line, does the market move toward the model by tip-off?
      Beating the closing line is the standard test of a real edge. Tested on ${h.games.toLocaleString()} games (${h.seasons.join(", ")})
      where ESPN has both opening and closing lines, using the model <b>without player-availability data</b>.
      (With it, spreads look much better: ${pct(hp.spread[0].toward_pct)} toward vs ${pct(hp.spread[0].away_pct)} away. But historical absences include
      late scratches the market only learned about later, so that number is inflated.)</p>
    <div class="tiles">
      ${tile("Totals: moved toward model", pct(t0.toward_pct), `vs ${pct(t0.away_pct)} away · avg ${signed(t0.avg_clv)} pts`)}
      ${tile("Totals, edge 5+ pts", pct(t5.toward_pct), `vs ${pct(t5.away_pct)} away · avg ${signed(t5.avg_clv)} pts`)}
      ${tile("Spreads: moved toward model", pct(s0.toward_pct), `vs ${pct(s0.away_pct)} away · avg ${signed(s0.avg_clv)} pts`)}
      ${tile("Typical move", fmt(h.avg_abs_spread_move) + " / " + fmt(h.avg_abs_total_move), "pts, spread / total, open to close")}
      ${tile("Live tracking", ls ? pct(ls.toward_pct) : "–", ls ? `toward model · ${live.games} games graded, ${live.pending} pending`
                                                            : `${live.pending || 0} games logged, graded after they close`)}
    </div>
    <div class="two-col">
      <div><h3 class="sub-h">Totals: open → close</h3><div class="table-wrap"><table id="clv-total" class="data"></table></div></div>
      <div><h3 class="sub-h">Spreads: open → close</h3><div class="table-wrap"><table id="clv-spread" class="data"></table></div></div>
    </div>
    <p class="note" style="margin-top:10px">"Win % at open" = record if every game were taken at the opening number on the model's side (−110 break-even is 52.4%).
      Live tracking compares the model's first logged view of each upcoming game with that game's closing line. It builds up while the site auto-refreshes.</p>`;
}

function renderClvTables(clv) {
  if (!clv || !clv.historical_no_players || !clv.historical_no_players.games) return;
  const pct = (v) => (v == null ? "–" : fmt(v * 100) + "%");
  const cols = [
    { k: "min_edge", label: "Edge", text: true, f: (v) => (v ? v + "+ pts" : "All games") },
    { k: "games", label: "Games" },
    { k: "toward_pct", label: "Toward", f: (v) => pct(v) },
    { k: "away_pct", label: "Away", f: (v) => pct(v) },
    { k: "flat_pct", label: "No move", f: (v) => pct(v) },
    { k: "avg_clv", label: "Avg CLV", color: true, f: (v) => signed(v, 2), title: "Average points of line value from taking the model's side at the open" },
    { k: "ats_pct_at_bet_line", label: "Win % at open", f: (v) => pct(v) },
  ];
  renderTable($("#clv-total"), cols, clv.historical_no_players.total || [], { key: "min_edge", asc: true });
  renderTable($("#clv-spread"), cols, clv.historical_no_players.spread, { key: "min_edge", asc: true });
}

/* ---------------- tooltip ---------------- */
const tipEl = Object.assign(document.createElement("div"), { id: "tooltip", role: "tooltip" });
document.body.appendChild(tipEl);
function showTip(el) {
  tipEl.textContent = el.dataset.tip;
  tipEl.classList.add("show");
  const r = el.getBoundingClientRect(), t = tipEl.getBoundingClientRect();
  let x = Math.min(Math.max(8, r.left + r.width / 2 - t.width / 2), window.innerWidth - t.width - 8);
  let y = r.top - t.height - 8;
  if (y < 8) y = r.bottom + 8;
  tipEl.style.left = x + "px"; tipEl.style.top = y + "px";
}
const hideTip = () => tipEl.classList.remove("show");
document.addEventListener("mouseover", (e) => { const el = e.target.closest("[data-tip]"); el ? showTip(el) : hideTip(); });
document.addEventListener("focusin", (e) => { const el = e.target.closest("[data-tip]"); if (el) showTip(el); });
document.addEventListener("focusout", hideTip);
window.addEventListener("scroll", hideTip, true);

/* ---------------- boot ---------------- */
function loadAll() {
  const safe = (fn, sel) => fn().catch((e) => { const el = $(sel); if (el) el.innerHTML = `<p class="note">Couldn't load: ${esc(e.message)}</p>`; });
  safe(loadMeta, "#meta-line"); safe(loadGames, "#tab-games"); safe(loadTeams, "#tab-teams");
  safe(loadInjuries, "#inj-table"); safe(loadModel, "#tab-model");
  if (window.loadProps) window.loadProps();
}
loadAll();
