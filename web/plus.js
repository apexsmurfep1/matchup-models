/* Shared redesign layer for every matchup page (added by enhance.py, loaded after the page's own script).
   Wraps the page's card builders: real logos, collapsible "What's at stake" and "History",
   renamed sections, public betting meters, a moneyline signal and a tornado chart for unit vs unit. */
(function () {
  if (typeof DATA === "undefined" || !DATA || typeof render !== "function") return;
  const H = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const P = p => p == null ? "–" : Math.round(p * 100) + "%";
  const ML = v => v == null ? "–" : (v > 0 ? "+" : "") + v;
  const OPEN = window.__plusOpen = window.__plusOpen || new Set();
  const G = () => (typeof game === "function" ? game() : DATA.games[state.gi]);
  const wrap = (name, fn) => { if (typeof window[name] === "function") { const orig = window[name]; window[name] = (...a) => fn(orig, ...a); } };

  const hex2 = h => { const n = parseInt(String(h).slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
  const lighten = (h, w) => { const [r, g, b] = hex2(h); const m = c => Math.round(c + (255 - c) * w); return `rgb(${m(r)},${m(g)},${m(b)})`; };
  const near = (a, b) => { if (!/^#[0-9a-f]{6}$/i.test(a) || !/^#[0-9a-f]{6}$/i.test(b)) return false; const x = hex2(a), y = hex2(b); return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]) < 90; };
  const pairCols = (g, c) => near(c.away, c.home) ? {away: c.away, home: lighten(c.home, .55)} : c;
  // ---------- collapsible cards ----------
  function dropdown(html, key, title) {
    const m = html.match(/^\s*<div class="card ([^"]*)"([^>]*)>/);
    if (!m) return html;
    let body = html.slice(m[0].length).replace(/<\/div>\s*$/, "");
    body = body.replace(/^\s*<div class="(h2|kicker)"[^>]*>[\s\S]*?<\/div>/, "");
    const open = OPEN.has(key) ? " open" : "";
    return `<details class="card ${m[1].replace(/\bsec\b/, "")} dd" data-dd="${key}"${open}><summary><span class="ddt">${title}</span><span class="ddh">${open ? "Hide" : "Show"}</span></summary><div class="ddb">${body}</div></details>`;
  }
  wrap("stakesCard", (f, ...a) => dropdown(f(...a), "stakes", "What's at stake"));
  wrap("historyCard", (f, ...a) => dropdown(f(...a), "history", "History"));
  wrap("standingsCard", (f, m, ...a) => { const h = f(m, ...a); return h ? dropdown(h, "standings", H((m && m.standings_title) || "Standings")) : h; });
  wrap("lineupCard", (f, ...a) => { const h = f(...a); return h ? dropdown(h, "lineups", "Lineups") : h; });

  // ---------- renames ----------
  wrap("tapeCard", (f, ...a) => {
    const h = f(...a).replace(/Tale of the tape/i, "Down to the Numbers");
    if (!DATA.details) return h;
    return h.replace(/<\/div>\s*$/, `<button class="dtl-open" type="button">The Details <span>· every offensive and defensive stat, ranked</span></button></div>`);
  });
  // ---------- The Details popover (NFL) ----------
  const DTL = {side: "off", grp: "Passing"};
  const ALIAS = {LAR: "LA", WSH: "WAS", JAC: "JAX"};
  const tdet = ab => DATA.details.teams[ab] || DATA.details.teams[ALIAS[ab]];
  function fmtv(v, f) {
    if (v == null) return "–";
    if (f === "%") return (v * 100).toFixed(1) + "%";
    if (f === "top") { const m = Math.floor(v / 60), s = Math.round(v % 60); return `${m}:${String(s).padStart(2, "0")}`; }
    return v.toFixed(+f);
  }
  const lab = (s, side) => side === "off" ? s.label.replace(/^Sacks per game/, "Sacks taken per game").replace(/^Sack %/, "Sack % allowed").replace(/^Tackles per game/, "Tackles made by its defense") : s.label.replace(/^Turnovers per game/, "Takeaways per game").replace(/^Penalty yards per game/, "Opponent penalty yards per game");
  function detailsHTML() {
    const g = G(), D = DATA.details, A = tdet(g.away.abbr), B = tdet(g.home.abbr);
    if (!A || !B) return `<div class="micro muted">No season stats for one of these teams yet.</div>`;
    const ca = (g.away.colors || [])[0] || "#888", ch = (g.home.colors || [])[0] || "#888";
    const groups = [...new Set(D.stats.map(s => s.group))];
    const sideTxt = {off: "Offense", def: "Defense (what they allow)", mu: "Matchup"};
    const n = D.n_teams;
    const tier = rk => rk <= 5 ? "r1" : rk <= 10 ? "r2" : rk <= 22 ? "r3" : rk <= 27 ? "r4" : "r5";
    const cell = (v, rk, best, col, neutral) => `<td class="${best ? "best" : ""}"><b>${v}</b>${rk ? `<span class="rk ${neutral ? "rn" : tier(rk)}">${rk}${rk % 10 === 1 && rk !== 11 ? "st" : rk % 10 === 2 && rk !== 12 ? "nd" : rk % 10 === 3 && rk !== 13 ? "rd" : "th"}</span>` : ""}</td>`;
    const edge = (o, d, oab, dab, neutral) => {
      if (neutral || !o[1] || !d[1]) return `<td class="eg"></td>`;
      const diff = d[1] - o[1], m = Math.abs(diff);
      if (m < 6) return `<td class="eg"><span class="eg0">Even</span></td>`;
      const who = diff > 0 ? `${oab} O` : `${dab} D`;
      return `<td class="eg"><span class="${diff > 0 ? "ego" : "egd"} ${m >= 16 ? "egb" : ""}">${diff > 0 ? "▲" : "▼"} ${who} +${m}</span></td>`;
    };
    let head, rows;
    if (DTL.side === "mu") {
      head = `<tr><th>Stat</th><th>${H(g.away.abbr)} offense</th><th>${H(g.home.abbr)} defense</th><th>Edge</th><th class="sep">${H(g.home.abbr)} offense</th><th>${H(g.away.abbr)} defense</th><th>Edge</th></tr>`;
      rows = D.stats.filter(s => s.group === DTL.grp).map(s => {
        const ao = A.off[s.k], hd = B.def[s.k], ho = B.off[s.k], ad = A.def[s.k];
        return `<tr><td class="lb">${H(s.label.replace(/^Sacks per game/, "Sacks (taken by O / made by D)").replace(/^Turnovers per game/, "Turnovers (given by O / forced by D)"))}</td>${cell(fmtv(ao[0], s.fmt), ao[1], false, ca, s.dir == null)}${cell(fmtv(hd[0], s.fmt), hd[1], false, ch, s.dir == null)}${edge(ao, hd, g.away.abbr, g.home.abbr, s.dir == null)}${cell(fmtv(ho[0], s.fmt), ho[1], false, ch, s.dir == null).replace('<td class="', '<td class="sep ')}${cell(fmtv(ad[0], s.fmt), ad[1], false, ca, s.dir == null)}${edge(ho, ad, g.home.abbr, g.away.abbr, s.dir == null)}</tr>`;
      }).join("");
    } else {
      head = `<tr><th>Stat</th><th><i style="background:${ca}"></i>${H(g.away.abbr)}</th><th><i style="background:${ch}"></i>${H(g.home.abbr)}</th></tr>`;
      rows = D.stats.filter(s => s.group === DTL.grp).map(s => {
        const a = A[DTL.side][s.k], b = B[DTL.side][s.k], ranked = s.dir != null && a[1] && b[1];
        return `<tr><td class="lb">${H(lab(s, DTL.side))}</td>${cell(fmtv(a[0], s.fmt), a[1], ranked && a[1] < b[1], ca, s.dir == null)}${cell(fmtv(b[0], s.fmt), b[1], ranked && b[1] < a[1], ch, s.dir == null)}</tr>`;
      }).join("");
    }
    return `<div class="dtl-bar"><div class="seg">${["off", "def", "mu"].map(k => `<button data-side="${k}" class="${DTL.side === k ? "on" : ""}">${sideTxt[k]}</button>`).join("")}</div>
      <div class="seg">${groups.map(k => `<button data-grp="${k}" class="${DTL.grp === k ? "on" : ""}">${k}</button>`).join("")}</div></div>
      <div class="dtl-tw"><table class="dtl-t"><thead>${head}</thead><tbody>${rows}</tbody></table></div>
      <div class="micro muted" style="margin-top:8px">${D.season} regular season through week ${D.games_through}, from nflverse play-by-play. Ranks are 1st (best) to ${n}th among ${n} teams; for neutral stats like plays per game or pass rate, 1st means the most. Defense columns are what a team allows its opponents. Rank colors: <span class="rk r1">1–5</span> <span class="rk r2">6–10</span> <span class="rk r3">11–22</span> <span class="rk r4">23–27</span> <span class="rk r5">28–32</span>. ${DTL.side === "mu" ? "Edge compares an offense's rank with the defense it faces: ▲ offense advantage, ▼ defense advantage, by how many ranks (bold at 16+); within 5 ranks is Even." : "The better rank is shaded."}${DTL.grp === "Tackles" ? " Offense tackles are the tackles a team's defense makes; defense tackles are its opponents'." : ""}</div>`;
  }
  function openDetails() {
    let ov = document.getElementById("dtl-ov");
    if (!ov) { ov = document.createElement("div"); ov.id = "dtl-ov"; document.body.appendChild(ov); }
    const g = G();
    ov.innerHTML = `<div class="dtl-pop" role="dialog" aria-modal="true" aria-label="The Details"><div class="dtl-h"><div><div class="dtl-k">The Details</div><div class="dtl-tt">${H(g.away.name || g.away.abbr)} at ${H(g.home.name || g.home.abbr)}</div></div><button class="dtl-x" aria-label="Close">×</button></div><div id="dtl-b">${detailsHTML()}</div></div>`;
    ov.hidden = false; document.body.style.overflow = "hidden";
    const close = () => { ov.hidden = true; document.body.style.overflow = ""; };
    ov.onclick = e => {
      if (e.target === ov || e.target.closest(".dtl-x")) return close();
      const b = e.target.closest("button[data-side],button[data-grp]");
      if (b) { if (b.dataset.side) DTL.side = b.dataset.side; if (b.dataset.grp) DTL.grp = b.dataset.grp; document.getElementById("dtl-b").innerHTML = detailsHTML(); }
    };
    document.onkeydown = e => { if (e.key === "Escape" && !ov.hidden) close(); };
  }
  document.addEventListener("click", e => { if (e.target.closest(".dtl-open")) openDetails(); });
  wrap("hurtsCard", (f, ...a) => f(...a).replace(/<div class="kicker"[^>]*>\s*Where it hurts\s*<\/div>/i, '<div class="h2">Depth chart</div>').replace(/Where it hurts/i, "Depth chart"));

  // ---------- logos + focus strip ----------
  function focus(g) {
    const o = g.odds || {}, md = o.model || {}; if (md.p_home == null) return "";
    const A = g.away.abbr, Hm = g.home.abbr, sgn = x => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(1).replace(/\.0$/, "");
    const goals = typeof S !== "undefined" && S && ["goals", "games"].includes(S.unit);
    const pd = md.p_draw || 0, pa = 1 - md.p_home - pd;
    const imp = v => v < 0 ? -v / (-v + 100) : 100 / (v + 100);
    let ih = o.implied_home, ia = o.implied_away;
    if (ih == null && o.ml_home != null && o.ml_away != null) { const a = imp(o.ml_home), b = imp(o.ml_away); ih = a / (a + b); ia = b / (a + b); }
    let lead, sub, edgeTxt = "";
    if (!goals && o.spread_home != null && md.margin_home != null) {
      const fair = -md.margin_home, d = fair - o.spread_home, home = d < 0, e = Math.abs(d);
      lead = e < 1 ? `Model agrees with the line` : `${home ? Hm : A} ${sgn(home ? o.spread_home : -o.spread_home)}`;
      edgeTxt = e < 1 ? "" : `${e.toFixed(1)} pts of value`;
      sub = `Fair line ${md.margin_home >= 0 ? Hm : A} −${Math.abs(md.margin_home).toFixed(1)} vs book ${o.favorite ? o.favorite + " −" + o.spread_pts : "PK"}`;
    } else if (ih != null) {
      const c = [[Hm, md.p_home - ih, md.p_home, ih, o.ml_home], [A, pa - ia, pa, ia, o.ml_away]].sort((x, y) => y[1] - x[1]);
      const [who, e, mp, bp, price] = c[0];
      lead = e < 0.03 ? `Model agrees with the price` : `${who} ${price != null ? (price > 0 ? "+" : "") + price : ""}`;
      edgeTxt = e < 0.03 ? "" : `+${(e * 100).toFixed(1)} pts of win %`;
      sub = `Model ${Math.round(mp * 100)}% vs ${Math.round(bp * 100)}% no-vig for ${who}`;
    } else {
      lead = `${md.p_home >= pa ? Hm : A} ${Math.round(Math.max(md.p_home, pa) * 100)}% to win`; sub = "No line posted yet; this is the model's own number";
    }
    const units = Object.values(g.units || {}).flat().filter(u => u && u.off_pct != null);
    const km = units.sort((a, b) => Math.abs(b.off_pct - b.def_pct) - Math.abs(a.off_pct - a.def_pct))[0];
    const ord = n => { const v = n % 100, x = ["th", "st", "nd", "rd"]; return n + (x[(v - 20) % 10] || x[v] || x[0]); };
    const why = km ? `Key mismatch: ${km.off} ${String(km.title).toLowerCase()} (${ord(km.off_pct)} percentile) vs ${km.def} (${ord(km.def_pct)}).` : "";
    const wp = `${A} ${Math.round(pa * 100)}%${pd ? ` · draw ${Math.round(pd * 100)}%` : ""} · ${Hm} ${Math.round(md.p_home * 100)}%`;
    return `<div class="card focus2"><div class="f2l"><div class="f2k">Model pick</div><div class="f2b">${H(lead)}${edgeTxt ? `<span>${H(edgeTxt)}</span>` : ""}</div></div>
      <div class="f2r"><div class="f2s">${H(sub)}</div><div class="f2p">Win probability · ${H(wp)}</div>${why ? `<div class="f2w">${H(why)}</div>` : ""}</div></div>`;
  }
  wrap("header", (f, g, ...rest) => {
    let html = f(g, ...rest), i = 0;
    const logo = t => t.logo ? `<img class="tlogo" src="${H(t.logo)}" alt="${H(t.abbr)}">` : null;
    html = html.replace(/<svg class="(jersey|helmet)"[\s\S]*?<\/svg>/g, m => { const t = i++ === 0 ? g.away : g.home; return logo(t) || m; });
    return html + focus(g) + conditions(g);
  });
  // ---------- weather + home/away ----------
  function conditions(g) {
    const w = g.weather, ha = g.ha;
    if (!w && !ha) return "";
    const rec = r => `${r.w}-${r.l}${r.t ? "-" + r.t : ""}`;
    const line = (t, r, where, col) => r ? `<div class="har"><span class="hat" style="border-color:${col}">${H(t.abbr)} ${where}</span><span><b>${rec(r)}</b></span><span>${r.pf.toFixed(1)} – ${r.pa.toFixed(1)}</span><span>${r.pf - r.pa >= 0 ? "+" : ""}${(r.pf - r.pa).toFixed(1)}</span><span>${r.ats_w}-${r.ats_l}</span></div>` : "";
    const ca = (g.away.colors || [])[0] || "#888", ch = (g.home.colors || [])[0] || "#888";
    const wx = w ? (w.indoor ? `<div class="wxv">Indoors</div><div class="wxs">${H(w.venue || "")} · weather won't be a factor</div>`
      : `<div class="wxv">${w.temp != null ? w.temp + "°F" : "–"}<span>${H(w.text || "")}</span></div><div class="wxs">${H(w.venue || "")} · ${w.hours ? `wind up to ${w.max_wind} mph, gusts ${w.max_gust}` : "forecast at kickoff"}</div>
        ${w.hours ? `<div class="wxh"><div class="wxr wxhd"><span>Game time</span><span>Temp</span><span>Wind</span><span>Gusts</span><span>Precip</span></div>${w.hours.map(h => `<div class="wxr"><span><b>${H(h.t)}</b> ${H(h.tag)}</span><span>${h.temp}° <i>feels ${h.feel}°</i></span><span>${H(h.dir)} ${h.wind}</span><span class="${h.gust >= 25 ? "hi" : ""}">${h.gust}</span><span>${h.precip}%</span></div>`).join("")}</div>` : ""}
        ${w.note ? `<div class="wxn">${H(w.note)}</div>` : ""}${w.wind_note ? `<div class="wxn">${H(w.wind_note)}</div>` : ""}<div class="wxs" style="margin-top:4px">Source: ${H(w.source || "ESPN / AccuWeather")}</div>`) : `<div class="wxs">No forecast posted yet.</div>`;
    const sp = ha ? `<div class="hah"><span></span><span>Record</span><span>PF – PA</span><span>Margin</span><span>ATS</span></div>${line(g.away, ha.away.away, "on the road", ca)}${line(g.home, ha.home.home, "at home", ch)}
      <div class="ham">Other side: ${H(g.away.abbr)} at home ${ha.away.home ? rec(ha.away.home) : "–"} · ${H(g.home.abbr)} on the road ${ha.home.away ? rec(ha.home.away) : "–"}</div>` : "";
    return `<div class="card cond2"><div class="cwx"><div class="f2k">Weather</div>${wx}</div><div class="cha"><div class="f2k">Home / away this season</div>${sp}</div></div>`;
  }

  // ---------- public meters ----------
  function meter(label, sides, row) {
    const bar = (k, ttl) => {
      const a = row[sides[0][0]][k], b = row[sides[1][0]][k], tot = a + b || 1, pa = a / tot * 100;
      const lead = Math.abs(a - b) < 6 ? "Split" : (a > b ? sides[0][1] : sides[1][1]);
      return `<div class="pm"><span class="pmk">${ttl}</span><div class="pbar2"><div style="width:${pa}%;background:${sides[0][2]}"></div><div style="width:${100 - pa}%;background:${sides[1][2]}"></div></div>
        <span class="pmv">${a}% · ${b}%</span><span class="pml">${H(lead)}</span></div>`;
    };
    return `<div class="pgrp"><div class="pgh"><b>${label}</b><span><i style="background:${sides[0][2]}"></i>${H(sides[0][1])} <i style="background:${sides[1][2]}"></i>${H(sides[1][1])}</span></div>${bar("bets", "Bets")}${bar("money", "Money")}</div>`;
  }
  function sharpNote(row, names) {
    const [x, y] = Object.keys(row).filter(k => row[k] && row[k].bets != null);
    for (const k of [x, y]) { const r = row[k]; if (r.money - r.bets >= 10) return `${names[k]} draws ${r.money}% of the money on ${r.bets}% of bets, a sign of bigger (often sharper) bets.`; }
    return "";
  }
  wrap("oddsCard", (f, g, ...rest) => {
    const html = f(g, ...rest), pub = g.public;
    if (!pub) return html.replace(/<\/div>\s*$/, `<div class="pub"><div class="pubh">Public vs books</div><div class="micro muted">No public betting splits posted for this game yet.</div></div></div>`);
    const c = pairCols(g, typeof teamColors === "function" ? teamColors(g) : (typeof cols === "function" ? cols(g) : {away: "#334455", home: "#889999"}));
    const A = g.away.abbr, Hm = g.home.abbr;
    const M = {
      spread: pub.spread && meter("Public · spread", [["away", A, c.away], ["home", Hm, c.home]], pub.spread),
      total: pub.total && meter("Public · total", [["over", "Over", "#2f7d4a"], ["under", "Under", "#b54a3c"]], pub.total),
      ml: pub.ml && meter("Public · moneyline", [["away", A, c.away], ["home", Hm, c.home]], pub.ml)};
    const used = new Set();
    const rows = [...html.matchAll(/<div class="r">[\s\S]*?<\/div>/g)].map(m => m[0]);
    const kind = r => { const t = r.replace(/<[^>]+>/g, " ").toLowerCase();
      return /moneyline/.test(t) ? "ml" : /^\s*total/.test(t) ? "total" : /implied|draw/.test(t) ? "" : "spread"; };
    let out = html, lastMl = null;
    rows.forEach(r => { if (kind(r) === "ml") lastMl = r; });
    rows.forEach(r => { const k = kind(r); if (!k || used.has(k) || !M[k]) return; if (k === "ml" && r !== lastMl) return;
      out = out.replace(r, r + `<div class="pin">${M[k]}</div>`); used.add(k); });
    const extra = Object.keys(M).filter(k => M[k] && !used.has(k)).map(k => M[k]).join("");
    const notes = [pub.ml && sharpNote(pub.ml, {away: A, home: Hm}), pub.total && sharpNote(pub.total, {over: "The over", under: "The under"})].filter(Boolean);
    return out.replace(/<\/div>\s*$/, `<div class="pub">${extra}${notes.length ? `<div class="micro">${H(notes.join(" "))}</div>` : ""}<div class="note">Public = share of bets (tickets) and of money wagered${pub.n_bets ? ` across ${Number(pub.n_bets).toLocaleString()} tracked bets` : ""}, via Action Network, at build time.</div></div></div>`);
  });

  // ---------- moneyline signal ----------
  wrap("modelCard", (f, g, ...rest) => {
    const html = f(g, ...rest);
    if (typeof S !== "undefined" && S && S.metrics) return html;            // these pages already price the moneyline
    const o = g.odds || {}, md = o.model || {};
    if (o.ml_home == null || o.ml_away == null || md.p_home == null) return html;
    const imp = v => v < 0 ? -v / (-v + 100) : 100 / (v + 100);
    const ih = imp(o.ml_home), ia = imp(o.ml_away), nh = ih / (ih + ia), na = 1 - nh;
    const eh = md.p_home - nh, ea = (1 - md.p_home) - na, side = eh >= ea ? "home" : "away", e = Math.max(eh, ea);
    const t = g[side], mp = side === "home" ? md.p_home : 1 - md.p_home, np = side === "home" ? nh : na, price = side === "home" ? o.ml_home : o.ml_away;
    const pill = e < 0.03 ? `<span class="edgepill none">ML in line</span> Model and moneyline agree within 3 points of win probability.`
      : `<span class="edgepill">${e >= 0.07 ? "ML value" : "ML lean"} ${H(t.abbr)}</span> Model gives ${H(t.abbr)} ${P(mp)} to win; ${ML(price)} implies ${P(np)} (no-vig).`;
    return html.replace(/(<div class="note">)/, `<div class="micro mlsig">${pill}</div>$1`);
  });

  // ---------- tornado chart ----------
  wrap("unitsCard", (f, g, col, ...rest) => {
    if (!g.units) return f(g, col, ...rest);
    const c = pairCols(g, col || (typeof teamColors === "function" ? teamColors(g) : cols(g)));
    const words = typeof S !== "undefined" && S ? S : {};
    const side = (k, other) => {
      const list = g.units[k + "_ball"] || [];
      if (!list.length) return "";
      return `<div class="tor"><div class="torh"><span style="color:${c[k]}">${H(g[k].abbr)} ${H(words.off_word || "offense")}</span><span class="muted">${H(words.side_word || "When")} ${H(g[k].abbr)} ${H(words.side_suffix || "has the ball")}</span><span style="color:${c[other]}">${H(g[other].abbr)} ${H(words.def_word || "defense")}</span></div>
        ${list.map((u, i) => { const oh = u.holder && u.holder === u.off, dh = u.holder && u.holder === u.def;
          const who = (arr, stat) => (arr || []).map(p => `${H(p.name)}${stat && p[stat] != null ? ` <span class="muted">${p[stat]}</span>` : ""}`).join(", ");
          const pl = (u.off_players || u.def_players) ? `<div class="torw"><div><b>${H(u.off)}</b> ${who(u.off_players, u.off_stat)}</div><div><b>${H(u.def)}</b> ${who(u.def_players, u.def_stat)}</div></div>` : "";
          return `<div class="trow" data-t="${k}${i}"><div class="tl"><span class="tn ${oh ? "hold" : ""}">${u.off_pct}</span><div class="tb" style="width:${u.off_pct / 2}%;background:${c[k]};opacity:${oh ? 1 : .55}"></div></div>
            <div class="tm">${H(u.title)}</div><div class="tr"><div class="tb" style="width:${u.def_pct / 2}%;background:${c[other]};opacity:${dh ? 1 : .55}"></div><span class="tn ${dh ? "hold" : ""}">${u.def_pct}</span></div>
            <div class="tx">${H(u.text)}${u.injury_note ? ` <span class="inj2">${H(u.injury_note)}</span>` : ""}${pl}</div></div>`; }).join("")}</div>`;
    };
    const P2 = g.pace;
    const tempo = P2 && P2.text ? `<div class="micro" style="margin:2px 0 8px"><b style="font-family:var(--cond)">Tempo</b> ${H(g.away.abbr)} ${P2.away?.toFixed?.(1) ?? ""} · ${H(g.home.abbr)} ${P2.home?.toFixed?.(1) ?? ""} poss. ${H(P2.text)}</div>` : "";
    return dropdown(`<div class="card sec"><div class="h2">x</div>${tempo}<div class="tors">${side("away", "home")}${side("home", "away")}</div>
      <div class="note">League percentile, opponent-adjusted; a longer bar is better for that side and the solid bar holds the edge. Tap a row for the detail.</div></div>`, "units", H(words.units_heading || "Unit vs unit"));
  });

  // ---------- wiring ----------
  const origWire = typeof wire === "function" ? wire : null;
  if (origWire) window.wire = (...a) => {
    origWire(...a);
    document.querySelectorAll("details.dd").forEach(d => d.addEventListener("toggle", () => {
      d.open ? OPEN.add(d.dataset.dd) : OPEN.delete(d.dataset.dd);
      const h = d.querySelector(".ddh"); if (h) h.textContent = d.open ? "Hide" : "Show";
    }));
    document.querySelectorAll("details.dd").forEach(d => {
      const grid = d.closest(".grid2"); if (!grid) return;
      let anchor = grid; while (anchor.nextElementSibling && anchor.nextElementSibling.matches("details.dd")) anchor = anchor.nextElementSibling;
      anchor.after(d);
      [...grid.children].forEach(ch => { if (!ch.classList.contains("card") && ch.children.length > 1) ch.style.display = "contents"; else if (!ch.classList.contains("card") && !ch.children.length) ch.remove(); });
      const n = [...grid.children].reduce((k, ch) => k + (ch.style.display === "contents" ? ch.children.length : 1), 0);
      if (n === 1) grid.style.gridTemplateColumns = "1fr";
    });
    document.querySelectorAll(".trow").forEach(r => r.onclick = () => r.classList.toggle("open"));
  };
  render();
})();
/* ---------- Play Book (NFL) ---------- */
(function () {
  if (typeof DATA === "undefined" || !DATA || !DATA.playbook || typeof window.unitsCard !== "function") return;
  const PB = DATA.playbook, H = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const AL = {LAR: "LA", WSH: "WAS", JAC: "JAX"}, T = ab => PB.teams[ab] || PB.teams[AL[ab]];
  const ST = {tab: "ref", dir: 0};
  const pc = (v, d = 1) => v == null ? "–" : (v * 100).toFixed(d) + "%";
  const sg = v => (v > 0 ? "+" : "") + v;
  const col = t => (t.colors || [])[0] || "#64748b";
  const TABS = [["ref", "Officiating"], ["how", "How they play"], ["who", "Who gets the ball"], ["map", "Attack map"], ["vol", "Volume mismatch"],
    ["bend", "Where the defense bends"], ["sit", "Situational"], ["opp", "By opponent type"], ["trench", "Trenches"], ["kick", "Kicking"]];
  const pair = g => { const A = T(g.away.abbr), B = T(g.home.abbr); return ST.dir ? {o: g.home, d: g.away, O: B, D: A} : {o: g.away, d: g.home, O: A, D: B}; };
  const dirBar = g => `<div class="pb-dir">${[0, 1].map(i => { const o = i ? g.home : g.away, d = i ? g.away : g.home; return `<button data-pbdir="${i}" class="${ST.dir === i ? "on" : ""}">${H(o.abbr)} offense vs ${H(d.abbr)} defense</button>`; }).join("")}</div>`;
  const projPlays = (O, D) => ((O.sit.plays_g || 0) + (D.sit.plays_g_d || 0)) / 2;
  function sec(g) {
    const A = T(g.away.abbr), B = T(g.home.abbr);
    if (!A || !B) return `<div class="micro muted">No play-by-play for one of these teams yet.</div>`;
    const {o, d, O, D} = pair(g);
    switch (ST.tab) {
      case "ref": {
        const name = PB.assigned[g.game_id], R = name && PB.refs[name], L = PB.ref_league;
        if (!R) return `<div class="pb-note">${name ? `${H(name)} is assigned, but there's no history for him in the data yet.` : "No crew-chief assignment published for this game yet. Assignments usually come out midweek."}</div>`;
        const tile = (lab, v, lg) => `<div class="pb-tile"><div class="k">${lab}</div><div class="v">${v}</div><div class="s">${sg(Math.round((v / lg - 1) * 100))}% vs league · lg ${lg}</div></div>`;
        return `<div class="pb-ref"><div><div class="pb-k">Crew chief · assigned, can change</div><div class="pb-big">${H(name)}</div><div class="pb-s">${R.games} regular-season games, ${R.first}–${R.last}</div></div>
          <div class="pb-tiles">${tile("Flags / game", R.flags, L.flags)}${tile("Penalty yards / game", R.yards, L.yards)}${tile("Auto first downs / game", R.auto1, L.auto1)}</div></div>
          <div class="pb-h">Calls he makes most and least, vs the league</div>
          <div class="pb-rows">${R.calls.map(c => `<div class="pb-row"><b>${H(c.type)}</b><span>${c.rate}/g · league ${c.league}</span><span>${c.rank}${["th","st","nd","rd"][(c.rank % 100 - 20) % 10] || ["th","st","nd","rd"][c.rank % 100] || "th"} of ${c.of}</span><span class="${c.idx >= 100 ? "up" : "dn"}">${sg(Math.round(c.idx - 100))}% vs league</span></div>`).join("")}</div>
          <div class="pb-s" style="margin-top:6px">Home teams drew ${pc(R.home_share, 0)} of his flags · his games averaged ${R.total_pts} total points.</div>
          <div class="pb-note">Crew tendencies describe which flags get thrown, not whether they were right, and they are noisy from season to season. They say nothing about which team gets flagged.</div>`;
      }
      case "how": return `<div class="pb-2">${[[g.away, A], [g.home, B]].map(([t, X]) => `<div><div class="pb-th" style="border-color:${col(t)}">${H(t.abbr)} offense · ${H(X.style)}</div>
          ${X.how.map(h => { const v = h.fmt === "%" ? pc(h.v) : h.fmt === "pp" ? sg(h.v?.toFixed(1)) + "pp" : h.v?.toFixed(3); const lgv = h.fmt === "%" ? pc(h.lg) : h.fmt === "pp" ? "" : h.lg?.toFixed(3);
            const w = Math.min(Math.abs(h.z || 0) / 2.5, 1) * 50; return `<div class="pb-hw"><span>${h.label}</span><b>${v}</b><span class="zb"><i style="${h.z >= 0 ? `left:50%;width:${w}%` : `left:${50 - w}%;width:${w}%`};background:${col(t)}"></i></span><span class="pb-s">${sg(h.z)}σ${lgv ? ` · lg ${lgv}` : ""}</span></div>`; }).join("")}</div>`).join("")}</div>
          <div class="pb-note">σ is how far from the league average each team sits, in standard deviations across the 32 teams.</div>`;
      case "who": return `<div class="pb-2">${[[g.away, A], [g.home, B]].map(([t, X]) => `<div><div class="pb-th" style="border-color:${col(t)}">${H(t.abbr)} offense · touches this season</div>
          ${X.who.map(p => `<div class="pb-who"><b>${H(p.name)}</b><span>${p.ru} rush · ${p.tg} tgt</span><span class="pb-pill" style="background:${col(t)}">${pc(p.share, 0)} of ${p.of}</span><span class="pb-s">most often ${H((p.spot || "").toLowerCase())} (${pc(p.spot_pct, 0)})</span></div>`).join("")}</div>`).join("")}</div>`;
      case "map": {
        const lgS = PB.lg_share, n = projPlays(O, D), cell = z => { const a = O.zones_off[z] || 0, b = D.zones_def[z] || 0, dlt = a - b, s = Math.min(Math.abs(dlt) / 0.03, 1);
          return `<div class="pb-z" style="background:${dlt >= 0 ? `color-mix(in srgb, ${col(o)} ${Math.round(s * 55)}%, #fff)` : `color-mix(in srgb, ${col(d)} ${Math.round(s * 55)}%, #fff)`}"><div class="zl">${H(PB.zlab[z])}</div><div class="zv">${pc(a, 0)} <span>vs ${pc(b, 0)}</span></div><div class="zs">~${(n * (a + b) / 2).toFixed(1)} snaps</div></div>`; };
        return `${dirBar(g)}<div class="pb-map"><div class="pb-mh">Pass game · by depth and side</div>${["deep", "intermediate", "short", "screen"].map(dp => `<div class="pb-mr">${["left", "middle", "right"].map(l => cell(dp + " " + l)).join("")}</div>`).join("")}
          <div class="pb-mh">Run game · by gap, left to right</div><div class="pb-mr pb-run">${PB.run_z.map(cell).join("")}</div></div>
          <div class="pb-note">Each cell: share of ${H(o.abbr)}'s plays that go there vs share of plays ${H(d.abbr)}'s defense has faced there. Tinted ${H(o.abbr)} where the offense goes more, ${H(d.abbr)} where the defense sees more. About ${n.toFixed(0)} plays projected.</div>`;
      }
      case "vol": {
        const lgS = PB.lg_share, n = projPlays(O, D), zs = Object.keys(lgS);
        const raw = zs.map(z => [z, (O.zones_off[z] || 0) * ((D.zones_def[z] || 0) / (lgS[z] || 1))]), tot = raw.reduce((s, x) => s + x[1], 0) || 1;
        const rows = raw.map(([z, v]) => { const exp = v / tot; return {z, offR: (O.zones_off[z] || 0) / lgS[z], defR: (D.zones_def[z] || 0) / lgS[z], pp: (exp - lgS[z]) * 100, snaps: n * exp}; })
          .sort((a, b) => Math.abs(b.pp) - Math.abs(a.pp)).slice(0, 8);
        return `${dirBar(g)}<div class="pb-rows">${rows.map(x => `<div class="pb-row"><b>${H(PB.zlab[x.z])}</b><span>Offense ${x.offR.toFixed(2)}× · defense sees ${x.defR.toFixed(2)}×</span><span class="${x.pp >= 0 ? "up" : "dn"}">${sg(x.pp.toFixed(2))}pp</span><span>~${x.snaps.toFixed(1)} snaps</span></div>`).join("")}</div>
          <div class="pb-note">Where this offense goes (vs league) combined with how often this defense sees it (vs league), as the expected share of plays above or below league average.</div>`;
      }
      case "bend": {
        const soft = D.bends.filter(b => b.zscore >= 1).sort((a, b) => b.zscore - a.zscore), stiff = D.bends.filter(b => b.zscore <= -1).sort((a, b) => a.zscore - b.zscore);
        const li = (b, cls) => `<div class="pb-row"><b>${H(b.label)}</b><span>Success allowed ${pc(b.sr)} · lg ${pc(b.lg)}</span><span class="${cls}">${sg((b.diff * 100).toFixed(1))}pp · ${sg(b.zscore)}σ</span><span>${b.n} plays · ${H(o.abbr)} goes there ${pc(O.zones_off[b.z], 0)}</span></div>`;
        return `${dirBar(g)}<div class="pb-h">Where ${H(d.abbr)}'s defense gives (1σ+ worse than league)</div>${soft.length ? `<div class="pb-rows">${soft.map(b => li(b, "up")).join("")}</div>` : `<div class="pb-s">No spot qualifies.</div>`}
          <div class="pb-h">Where it holds (1σ+ better)</div>${stiff.length ? `<div class="pb-rows">${stiff.map(b => li(b, "dn")).join("")}</div>` : `<div class="pb-s">No spot qualifies.</div>`}
          <div class="pb-note">Defensive success allowed by zone is a noisy signal; only spots a full standard deviation from average are listed.</div>`;
      }
      case "sit": {
        const L = PB.league, row = (lab, a, b, fmt, lgv) => `<div class="pb-sit"><span>${lab}</span><b style="color:${col(o)}">${fmt(a)}</b><span class="pb-s">${H(o.abbr)} off</span><span class="pb-s">${b == null ? "lg " + fmt(lgv) : "vs"}</span>${b == null ? "" : `<b style="color:${col(d)}">${fmt(b)}</b><span class="pb-s">${H(d.abbr)} def allows</span>`}</div>`;
        return `${dirBar(g)}${row("3rd-down conversion", O.sit.third, D.sit.third_d, v => pc(v))}${row("Sack rate", O.sit.sack, D.sit.sack_d, v => pc(v))}${row("Red-zone snaps / game", O.sit.rz_g, D.sit.rz_g_d, v => v?.toFixed(1))}
          ${row("Plays / game", O.sit.plays_g, D.sit.plays_g_d, v => v?.toFixed(1))}${row("Penalties / game", O.sit.pen_g, null, v => v?.toFixed(1), L.pen_g)}${row("Penalty yards / game", O.sit.pen_y, null, v => v?.toFixed(1), L.pen_y)}`;
      }
      case "opp": return `${dirBar(g)}<div class="pb-h">${H(d.abbr)} defense · success rate allowed by offense style, vs its own average. ${H(o.abbr)} profiles as ${H(O.style.toLowerCase())}.</div>
          <div class="pb-rows">${(D.vs_type.some(x => x.type === O.style) ? D.vs_type : [...D.vs_type, {type: O.style, none: true}]).map(x => x.none ? `<div class="pb-row this"><b>${H(x.type)} · this week</b><span class="pb-s">No games against this style yet</span><span></span><span></span></div>` : `<div class="pb-row ${x.type === O.style ? "this" : ""}"><b>${H(x.type)}${x.type === O.style ? " · this week" : ""}</b><span>${pc(x.sr)}</span><span class="${x.diff > 0 ? "up" : "dn"}">${sg((x.diff * 100).toFixed(1))}pp</span><span>${x.games} games · ${x.opps} opponents · ${x.snaps} snaps</span></div>`).join("")}</div>
          <div class="pb-note">Styles: deep-shot = share of throws 20+ air yards a standard deviation above the league; pass-heavy or run-heavy = dropback rate 0.75 standard deviations above or below; everything else balanced.</div>`;
      case "trench": return `${dirBar(g)}<div class="pb-h">${H(o.abbr)} OL vs ${H(d.abbr)} DL · line yards per gap, 100 = league average, higher is better for that unit</div>
          <div class="pb-rows">${PB.run_z.map(z => { const a = O.ol[z], b = D.dl[z]; if (!a || !b) return ""; const e = a.idx - b.idx;
            return `<div class="pb-tr"><b>${H(PB.zlab[z])}</b><span class="tb"><i style="width:${Math.min(a.idx, 180) / 1.8}%;background:${col(o)}"></i></span><span>${a.idx} · ${b.idx}</span><span class="tb"><i style="width:${Math.min(b.idx || 0, 180) / 1.8}%;background:${col(d)}"></i></span><span class="${e >= 0 ? "up" : "dn"}">${sg(e)}</span><span class="pb-s">${a.ypc} ypc on ${a.n} · ${b.ypc} allowed</span></div>`; }).join("")}</div>
          <div class="pb-note">Line yards credit the blockers for the first yards of a run (losses count 120%, 5–10 yards 50%, beyond 10 nothing).</div>`;
      case "kick": return `<div class="pb-2">${[[g.away, A], [g.home, B]].map(([t, X]) => { const k = X.kick; return `<div><div class="pb-th" style="border-color:${col(t)}">${H(t.abbr)}${k ? " · " + H(k.name) : ""}</div>${k ? `<div class="pb-big">${k.made}/${k.att} <span class="pb-s">long ${k.long ?? "–"} · XP ${k.xp}</span></div>
          <div class="pb-kb">${k.bands.map(b => `<div><span>${b.b}</span><b>${b.m}/${b.a}</b></div>`).join("")}</div>` : `<div class="pb-s">No field-goal tries yet.</div>`}</div>`; }).join("")}</div><div class="pb-note">What each kicker has done this season, not a forecast; field-goal rates barely repeat year to year.</div>`;
    }
    return "";
  }
  function card(g) {
    return `<div class="card pbk" id="pbcard"><div class="pb-top"><div class="h2">Play Book</div><button class="pb-teams" type="button">Teams ↗</button></div>
      <div class="pb-tabs">${TABS.map(([k, n]) => `<button data-pbtab="${k}" class="${ST.tab === k ? "on" : ""}">${n}</button>`).join("")}</div><div id="pbbody">${sec(g)}</div>
      <div class="micro muted" style="margin-top:8px">${PB.season} regular season through week ${PB.through}, from nflverse play-by-play. Referee history covers ${PB.season - 3}–${PB.season}.</div></div>`;
  }
  const prevU = window.unitsCard;
  window.unitsCard = (g, ...a) => prevU(g, ...a) + card(g);
  // teams popover
  const COLS = [["team", "Team"], ["rec", "Record"], ["pf", "PF/G"], ["pa", "PA/G"], ["off_epa", "Off EPA"], ["def_epa", "Def EPA"], ["off_sr", "Off SR"], ["def_sr", "Def SR"],
    ["dropback", "Dropback"], ["proe", "PROE"], ["explosive", "Explosive"], ["plays_g", "Plays/G"], ["sack", "Sack% allowed"], ["sack_d", "Sack% made"], ["third", "3rd%"], ["third_d", "3rd% allowed"], ["style", "Style"]];
  const TS = {k: "off_epa", dir: -1};
  function teamsHTML() {
    const rows = Object.entries(PB.teams).map(([t, X]) => ({team: t, rec: X.row.w - X.row.l + X.row.w / 100, ...X.row}));
    rows.sort((a, b) => { const x = a[TS.k], y = b[TS.k]; return (typeof x === "string" ? String(x).localeCompare(y) : (x ?? -9) - (y ?? -9)) * TS.dir; });
    const f = (k, v, r) => k === "team" ? `<b>${H(v)}</b>` : k === "rec" ? `${r.w}-${r.l}` : k === "style" ? H(v) : ["off_epa", "def_epa"].includes(k) ? v?.toFixed(3) : ["pf", "pa", "plays_g"].includes(k) ? v?.toFixed(1) : k === "proe" ? sg(v?.toFixed(1)) : pc(v);
    return `<div class="dtl-tw"><table class="dtl-t pb-tt"><thead><tr>${COLS.map(([k, n]) => `<th data-tk="${k}" style="cursor:pointer">${n}${TS.k === k ? (TS.dir < 0 ? " ↓" : " ↑") : ""}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(r => `<tr>${COLS.map(([k]) => `<td class="${k === "team" ? "lb" : ""}">${f(k, r[k], r)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <div class="micro muted" style="margin-top:8px">EPA = expected points added per play (defense: allowed, lower is better). SR = success rate. PROE = pass rate over expected. Click a column to sort.</div>`;
  }
  function openTeams() {
    let ov = document.getElementById("dtl-ov");
    if (!ov) { ov = document.createElement("div"); ov.id = "dtl-ov"; document.body.appendChild(ov); }
    ov.innerHTML = `<div class="dtl-pop" style="max-width:1200px"><div class="dtl-h"><div><div class="dtl-k">Teams</div><div class="dtl-tt">All 32 teams · ${PB.season} through week ${PB.through}</div></div><button class="dtl-x" aria-label="Close">×</button></div><div id="pbt">${teamsHTML()}</div></div>`;
    ov.hidden = false; document.body.style.overflow = "hidden";
    ov.onclick = e => { if (e.target === ov || e.target.closest(".dtl-x")) { ov.hidden = true; document.body.style.overflow = ""; return; }
      const th = e.target.closest("th[data-tk]"); if (th) { const k = th.dataset.tk; TS.dir = TS.k === k ? -TS.dir : (["team", "style"].includes(k) ? 1 : -1); TS.k = k; document.getElementById("pbt").innerHTML = teamsHTML(); } };
  }
  document.addEventListener("click", e => {
    const G = () => (typeof game === "function" ? game() : DATA.games[state.gi]);
    const t = e.target.closest("[data-pbtab]"), d = e.target.closest("[data-pbdir]");
    if (t) { ST.tab = t.dataset.pbtab; document.querySelectorAll("[data-pbtab]").forEach(b => b.classList.toggle("on", b === t)); document.getElementById("pbbody").innerHTML = sec(G()); }
    else if (d) { ST.dir = +d.dataset.pbdir; document.getElementById("pbbody").innerHTML = sec(G()); }
    else if (e.target.closest(".pb-teams")) openTeams();
  });
  if (typeof render === "function") render();
})();
/* ---------- Deep analysis (separate engine; never feeds the model) + chat ---------- */
(function () {
  if (typeof DATA === "undefined" || !DATA || !DATA.deep || typeof window.commonCard !== "function") return;
  const H = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const G = () => (typeof game === "function" ? game() : DATA.games[state.gi]);
  const col = t => (t.colors || [])[0] || "#64748b";
  const LAB = {pass_att: "Att", pass_cmp: "Cmp", pass_yds: "Pass yds", pass_td: "Pass TD", int: "INT", targets: "Tgt", rec: "Rec", rec_yds: "Rec yds",
    carries: "Car", rush_yds: "Rush yds", rush_rec: "Rush+rec", anytime_td: "TD prob", min: "Min", pts: "Pts", reb: "Reb", ast: "Ast", fg3m: "3PM", pra: "P+R+A"};
  const SPORT = (Object.values(DATA.deep)[0] || {}).sport || "nfl";
  const SNAME = {nfl: "NFL", nba: "NBA", cbb: "college basketball", cfb: "college football"}[SPORT] || "";
  const TAG = {"Elevated role": "tg-up", "Efficient": "tg-up", "Neutral": "tg-n", "Reduced role": "tg-dn", "Inefficient": "tg-dn", "Role unclear": "tg-q", "Hot stretch": "tg-up", "Cold stretch": "tg-dn"};
  const FOOT = {
    nfl: "A separate engine that only reads what is on this page (The Details, Play Book, weather and posted props) plus this season's usage. It never feeds the matchup model above, and its numbers can disagree with it. Leans: 8%+ from the line; TD leans compare the TD chance with the book's implied price.",
    nba: "A separate engine that only reads what is on this page (ratings, pace, Unit vs Unit, rotation and injuries) plus posted props and recent minutes. It never feeds the matchup model above, and its numbers can disagree with it. Player points add up to the team's projected score. Leans: 8%+ from the line.",
    cbb: "A separate engine that only reads what is on this page (ratings, pace, Unit vs Unit, rotation and injuries) plus recent minutes. It never feeds the matchup model above, and its numbers can disagree with it. Player points add up to the team's projected score. Leans show only when a book posts player lines (8%+ from the line).",
    cfb: "A separate engine that reads this page's teams plus this season's team and player game logs. It never feeds the matchup model above, and its numbers can disagree with it. Players' shares weight the last 4 games 60% and the season 40%. Sportsbooks rarely post college player props, so most players show no lines."};
  function card(g) {
    const D = DATA.deep[g.game_id];
    if (!D) return "";
    const A = g.away, B = g.home, TA = D.teams[A.abbr], TB = D.teams[B.abbr];
    const gteam = (t, X) => { const tot = X.mix.reduce((s, m) => s + (m.v || 0), 0) || 1;
      return `<div class="dp-t"><div class="dp-th" style="border-color:${col(t)}">${H(t.abbr)}</div>
        <div class="dp-kv">${X.kv.map(([k, v]) => `<span>${H(k)}</span><b>${H(v)}</b>`).join("")}</div>
        <div class="dp-dr">${X.mix.map(m => `<i style="width:${(m.v || 0) / tot * 100}%;background:${m.c}" title="${H(m.label)} ${m.v}"></i>`).join("")}</div>
        <div class="dp-s">${H(X.mix_note)}</div></div>`; };
    const team = (t, X) => X.kv ? gteam(t, X) : nteam(t, X);
    const nteam = (t, X) => { const dr = X.drives, tot = Object.values(dr).reduce((s, v) => s + (v || 0), 0) || 1;
      const seg = (k, c, lab) => `<i style="width:${(dr[k] || 0) / tot * 100}%;background:${c}" title="${lab} ${dr[k]}"></i>`;
      return `<div class="dp-t"><div class="dp-th" style="border-color:${col(t)}">${H(t.abbr)}</div>
        <div class="dp-kv"><span>Plays</span><b>${X.plays}</b><span>Call mix</span><b>${Math.round(X.pass_rate * 100)}% pass · ${Math.round((1 - X.pass_rate) * 100)}% run</b>
        <span>Dropbacks / runs</span><b>${X.dropbacks} / ${X.rushes}</b><span>Explosive plays</span><b>${X.explosive}</b><span>Turnovers</span><b>${X.turnovers}</b></div>
        <div class="dp-dr">${seg("td", "#1c7c4a", "TD")}${seg("fg", "#7fb89a", "FG")}${seg("punt", "#c8d0e0", "Punt")}${seg("to", "#c2362b", "Turnover")}${seg("downs", "#f2b544", "Downs")}</div>
        <div class="dp-s">~${X.n_drives} drives: ${dr.td} TD · ${dr.fg} FG · ${dr.punt} punt · ${dr.to} TO · ${dr.downs} downs</div></div>`; };
    const pl = D.players.map(p => `<tr><td><b>${H(p.name)}</b> <span class="dp-s">${H(p.team)} ${H(p.pos)}</span><div><span class="dp-tag ${TAG[p.tag] || "tg-n"}">${H(p.tag)}</span>${p.why ? ` <span class="dp-s">${H(p.why)}</span>` : ""}</div></td>
      <td>${Object.entries(p.proj).map(([k, v]) => `<span class="dp-st"><i>${LAB[k] || k}</i>${k === "anytime_td" ? Math.round(v * 100) + "%" : v}</span>`).join("")}</td>
      <td>${(p.leans || []).map(l => `<span class="dp-ln ${l.lean === "Over" || l.lean === "Yes" ? "ln-o" : l.lean === "Under" || l.lean === "No" ? "ln-u" : "ln-n"}">${LAB[l.stat] || l.stat} ${l.stat === "anytime_td" ? "" : l.line + " "}${H(l.lean)}</span>`).join("") || `<span class="dp-s">${SPORT === "cfb" || SPORT === "cbb" ? "No lines posted" : "No posted lines"}</span>`}</td></tr>`).join("");
    return `<details class="card dd dp" data-dd="deep" ${window.__plusOpen && !window.__plusOpen.has("deep") && window.__deepSeen ? "" : "open"}><summary><span class="ddt">Deep analysis</span><span class="ddh">Projected game script</span></summary><div class="ddb">
      <div class="dp-score"><div><span style="color:${col(A)}">${H(A.abbr)}</span> <b>${D.score[A.abbr]}</b></div><div class="dp-vs">–</div><div><b>${D.score[B.abbr]}</b> <span style="color:${col(B)}">${H(B.abbr)}</span></div>
        <div class="dp-sm">Total ${D.total} · ${H(D.fav)} by ${Math.abs(D.margin)} · 1st half ${D.h1.total} (${H(A.abbr)} ${D.h1[A.abbr]}, ${H(B.abbr)} ${D.h1[B.abbr]})</div></div>
      <div class="dp-2">${team(A, TA)}${team(B, TB)}</div>
      <ul class="dp-notes">${D.notes.map(n => `<li>${H(n)}</li>`).join("")}</ul>
      <div class="dp-h">${D.players.length ? "Players · projected box score and leans vs posted lines" : ""}</div>
      <div class="dtl-tw"><table class="dp-pt"><thead><tr><th>Player · role</th><th>Projection</th><th>Vs lines</th></tr></thead><tbody>${pl}</tbody></table></div>
      <div class="micro muted" style="margin-top:8px">${H(FOOT[SPORT] || FOOT.nfl)}</div></div></details>`;
  }
  setTimeout(() => { window.__deepSeen = true; if (window.__plusOpen) window.__plusOpen.add("deep"); }, 0);
  const prevC = window.commonCard;
  window.commonCard = (g, ...a) => { const h = prevC(g, ...a); return h + card(g); };

  // ---------- chat bar ----------
  const getClaude = () => window.claude || (window.parent && window.parent !== window && window.parent.claude) || null;
  let sample = null, busy = false, ctrl = null;
  function context(g) {
    const ab = t => ({LAR: "LA", WSH: "WAS"}[t] || t);
    const pick = (o, keys) => Object.fromEntries(keys.filter(k => o && k in o).map(k => [k, o[k]]));
    const det = DATA.details && DATA.details.teams ? Object.fromEntries([g.away.abbr, g.home.abbr].map(t => [t, DATA.details.teams[ab(t)]])) : null;
    const pb = DATA.playbook && DATA.playbook.teams ? Object.fromEntries([g.away.abbr, g.home.abbr].map(t => { const X = DATA.playbook.teams[ab(t)] || {}; return [t, pick(X, ["style", "how", "who", "sit", "vs_type", "ol", "dl", "kick", "row"])]; })) : null;
    const strip = t => t && Object.fromEntries(Object.entries(t).filter(([k]) => k !== "logo"));
    if (SPORT !== "nfl") return JSON.stringify({game: {away: strip(g.away), home: strip(g.home), when: g.when || g.date, neutral: g.neutral, odds: g.odds, public_betting: g.public,
      pace: g.pace, tale_of_the_tape: g.tape, unit_vs_unit: g.units, rotation: g.rotation}, deep_analysis: DATA.deep[g.game_id]});
    return JSON.stringify({game: {away: g.away, home: g.home, kickoff: g.kickoff, odds: g.odds, weather: g.weather, home_away: g.ha, public_betting: g.public},
      deep_analysis: DATA.deep[g.game_id], team_stats_value_rank: det, playbook: pb, detail_stat_labels: DATA.details && DATA.details.stats.map(s => [s.k, s.label])});
  }
  const CHIPS = {nfl: ["1st-half total over/under?", "QB completions projection?", "Who's the best receiving prop?", "Will this game go over?"],
    nba: ["1st-half total over/under?", "Best points prop?", "Who benefits from the injuries?", "Will this game go over?"],
    cbb: ["1st-half total over/under?", "Who leads in scoring?", "Where's the biggest edge?", "Will this game go over?"],
    cfb: ["1st-half total over/under?", "QB passing yards projection?", "Who gets the carries?", "Will this game go over?"]};
  function bar() {
    if (document.getElementById("dpchat")) return;
    const el = document.createElement("div"); el.id = "dpchat";
    el.innerHTML = `<div id="dpans" hidden></div><form id="dpform"><input id="dpq" autocomplete="off" placeholder="${SPORT === "nba" || SPORT === "cbb" ? "Ask about this game: a player's points, 1st-half total, who wins the glass…" : "Ask about this game: a player's completions, 1st-half total, who gets the carries…"}"><button type="submit">Ask</button></form>
      <div class="dp-chips">${(CHIPS[SPORT] || CHIPS.nfl).map(c => `<button type="button" data-q="${H(c)}">${H(c)}</button>`).join("")}</div>`;
    document.body.appendChild(el); document.body.classList.add("has-dpchat");
    const ans = el.querySelector("#dpans");
    async function ask(q) {
      if (!sample || busy || !q.trim()) return;
      busy = true; ans.hidden = false; ans.textContent = "Thinking…"; ctrl = new AbortController();
      const g = G();
      const prompt = `You answer betting-analysis questions about ONE ${SNAME} game using ONLY the JSON below, which is everything shown on the page (${SPORT === "nfl" ? "team stats with league ranks, play-book tendencies, weather" : "ratings, pace, tale of the tape, unit-vs-unit edges, rotations with per-game stats and injury status"}, odds, public betting, and a separate "deep_analysis" game-script projection with player projections and leans vs posted prop lines). Rules: answer the question directly first with a number or lean, then 2-4 short bullet reasons citing figures from the data. If the data doesn't cover something, say so and give your best estimate from related numbers, labelled as an estimate. For 1st-half or quarter questions use deep_analysis.h1 and h1_share. Keep it under 140 words, plain text with simple dashes for bullets. Never claim certainty; this is model output, not betting advice.\n\nQUESTION: ${q}\n\nDATA: ${context(g)}`;
      try {
        const res = await sample(prompt, {cache: false, signal: ctrl.signal, onText: ({text}) => { ans.textContent = text; }});
        ans.textContent = res.text;
      } catch (e) {
        ans.textContent = e && e.code === "rate_limited" ? "Too many questions at once. Try again in a minute." : e && e.code === "not_granted" ? "The chat needs permission to ask Claude." : "Couldn't get an answer right now.";
      } finally { busy = false; }
    }
    el.querySelector("#dpform").onsubmit = e => { e.preventDefault(); const q = el.querySelector("#dpq").value; ask(q); };
    el.querySelectorAll("[data-q]").forEach(b => b.onclick = () => { el.querySelector("#dpq").value = b.dataset.q; ask(b.dataset.q); });
  }
  const c = getClaude();
  if (c && typeof c.use === "function") c.use("sample").then(s => { if (s) { sample = s; bar(); } }).catch(() => {});
  if (typeof render === "function") render();
})();
/* ---------- Unit vs Unit player popups (CFB) ---------- */
(function () {
  if (typeof DATA === "undefined" || !DATA || !DATA.unit_players) return;
  const H = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const G = () => (typeof game === "function" ? game() : DATA.games[state.gi]);
  const LG = ((typeof S !== "undefined" && S && S.key) || (DATA.meta && DATA.meta.key)) === "cfb" || location.pathname.includes("/cfb") ? "FBS" : "league";
  // which players stand behind each unit: [offense slots, defense slots, offense metric, defense metric]
  const MAP = {
    ypp: [["QB", "RB1", "WR1", "WR2", "TE1"], ["DL1", "LB1", "LB2", "CB1", "S1"], "Yards per play", "Yards allowed per play"],
    pass: [["QB", "WR1", "WR2", "WR3", "TE1"], ["CB1", "CB2", "S1", "RUSH1"], "Passing efficiency", "Pass defense"],
    rush: [["RB1", "RB2", "QB"], ["DL1", "DL2", "LB1", "LB2"], "Rushing efficiency", "Run defense"],
    third: [["QB", "WR1", "TE1", "RB1"], ["RUSH1", "RUSH2", "LB1", "CB1"], "Third-down conversions", "Third-down stops"],
    turnovers: [["QB", "RB1", "WR1"], ["BALL1", "BALL2", "BALL3"], "Giveaways", "Takeaways"],
  };
  const LBL = s => s === "TE1" ? "TE" : s === "QB" ? "QB" : s.startsWith("RUSH") ? "EDGE" + s.slice(4) : s.startsWith("BALL") ? "DB/LB" : s;
  const ov = () => {
    let o = document.getElementById("uv-ov");
    if (!o) { o = document.createElement("div"); o.id = "uv-ov"; o.hidden = true; document.body.appendChild(o);
      o.addEventListener("click", e => { if (e.target === o || e.target.closest(".uv-x")) o.hidden = true; });
      document.addEventListener("keydown", e => { if (e.key === "Escape") o.hidden = true; }); }
    return o;
  };
  function open(k, i) {
    const g = G(), other = k === "away" ? "home" : "away", u = (g.units[k + "_ball"] || [])[i];
    if (!u) return;
    const m = MAP[u.unit] || [["QB", "RB1", "WR1"], ["LB1", "CB1", "S1"], "Offense", "Defense"];
    const tc = typeof teamColors === "function" ? teamColors(g) : null;
    const co = (tc && tc[k]) || (g[k].colors || [])[0] || "#0b1020", cd = (tc && tc[other]) || (g[other].colors || [])[0] || "#9b1c2c";
    const oP = DATA.unit_players[g[k].abbr] || {}, dP = DATA.unit_players[g[other].abbr] || {};
    const rows = (P, list) => { const seen = new Set(); return list.map(s => P[s] && !seen.has(P[s].name) && seen.add(P[s].name) ? `<div class="uv-r"><div class="uv-s">${H(LBL(s))}</div><div><div class="uv-n"><span class="uv-no">${P[s].no ? "#" + H(P[s].no) : ""}</span>${H(P[s].name)}</div><div class="uv-l">${H(P[s].line)}</div></div></div>` : "").join("") || `<div class="uv-l" style="padding:10px 0">No player stats posted yet.</div>`; };
    const OFFP = /\((QB|RB|FB|WR|TE|ATH)\)$/;
    const gone = (P, off) => { const l = (P._gone || []).filter(x => OFFP.test(x) === off); return l.length ? `<div class="uv-g">Not on the current roster (opt-out, transfer portal or injury): ${H(l.join(", "))}</div>` : ""; };
    const lo = Math.min(u.off_pct, u.def_pct), hi = Math.max(u.off_pct, u.def_pct);
    const dot = (v, c, lab, hold, up) => `<div class="uv-dot${hold ? " hold" : ""}" style="left:${v}%;background:${c}"><span class="${up ? "up" : "dn"}">${H(lab)}</span></div>`;
    const oh = u.holder === u.off, dh = u.holder === u.def;
    const o = ov();
    o.innerHTML = `<div class="uv-pop" role="dialog" aria-modal="true"><button class="uv-x" aria-label="Close">×</button>
      <div class="uv-k">When ${H(g[k].abbr)} has the ball</div><div class="uv-t">${H(u.title)}</div>
      <div class="uv-e">${H(u.text)}</div>
      <div class="uv-tr"><div class="uv-fill" style="left:${lo}%;width:${hi - lo}%"></div>${dot(u.off_pct, co, g[k].abbr, oh, u.off_pct >= u.def_pct)}${dot(u.def_pct, cd, g[other].abbr, dh, u.def_pct > u.off_pct)}</div>
      <div class="uv-note">Percentile among ${LG} teams, adjusted for who they've played. 50 is average; higher is better for that side.</div>
      <div class="uv-h">${H(g[k].abbr)} offense</div><div class="uv-m"><span>${H(m[2])} <i>${H(u.off_val || "")}</i></span><b>${u.off_pct}<small>pctl</small></b></div>${rows(oP, m[0])}${gone(oP, true)}
      <div class="uv-h">${H(g[other].abbr)} defense</div><div class="uv-m"><span>${H(m[3])} <i>${H(u.def_val || "")}</i></span><b>${u.def_pct}<small>pctl</small></b></div>${rows(dP, m[1])}${gone(dP, false)}
      ${u.injury_note ? `<div class="uv-g">${H(u.injury_note)}</div>` : ""}
      <div class="uv-note" style="margin-top:12px">Season stats from ESPN. ESPN doesn't publish college depth charts, so offensive linemen aren't listed and slots go by production.</div></div>`;
    o.hidden = false;
    const p = o.querySelector(".uv-pop"); p.scrollTop = 0; o.querySelector(".uv-x").focus();
  }
  const prevWire = window.wire;
  window.wire = (...a) => {
    if (prevWire) prevWire(...a);
    document.querySelectorAll(".trow[data-t]").forEach(r => {
      r.classList.add("uv-click"); r.title = "Tap for the players behind this matchup";
      r.onclick = () => { const m = /^(away|home)(\d+)$/.exec(r.dataset.t); if (m) open(m[1], +m[2]); };
    });
    document.querySelectorAll(".tors + .note, .card .note").forEach(n => { if (/Tap a row for the detail/.test(n.textContent)) n.textContent = n.textContent.replace("Tap a row for the detail.", "Tap a matchup for the players behind it."); });
  };
  if (typeof render === "function") render();
})();
