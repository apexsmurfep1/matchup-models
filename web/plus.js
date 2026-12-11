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

  // ---------- renames ----------
  wrap("tapeCard", (f, ...a) => f(...a).replace(/Tale of the tape/i, "Down to the Numbers"));
  wrap("hurtsCard", (f, ...a) => f(...a).replace(/<div class="kicker"[^>]*>\s*Where it hurts\s*<\/div>/i, '<div class="h2">Depth chart</div>').replace(/Where it hurts/i, "Depth chart"));

  // ---------- logos ----------
  wrap("header", (f, g, ...rest) => {
    let html = f(g, ...rest), i = 0;
    const logo = t => t.logo ? `<img class="tlogo" src="${H(t.logo)}" alt="${H(t.abbr)}">` : null;
    return html.replace(/<svg class="(jersey|helmet)"[\s\S]*?<\/svg>/g, m => { const t = i++ === 0 ? g.away : g.home; return logo(t) || m; });
  });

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
    return `<div class="card sec"><div class="h2">${H(words.units_heading || "Unit vs unit")}</div>${tempo}<div class="tors">${side("away", "home")}${side("home", "away")}</div>
      <div class="note">League percentile, opponent-adjusted; a longer bar is better for that side and the solid bar holds the edge. Tap a row for the detail.</div></div>`;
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
