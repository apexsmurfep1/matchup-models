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
  wrap("lineupCard", (f, ...a) => { const h = f(...a); return h ? dropdown(h, "lineups", "Lineups") : h; });

  // ---------- renames ----------
  wrap("tapeCard", (f, ...a) => f(...a).replace(/Tale of the tape/i, "Down to the Numbers"));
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
