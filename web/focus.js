/* "Today's Focus" card for the Games tab of the holic / NBAholic pages (added by enhance.py).
   Surfaces only the strongest model-vs-market gaps on the next slate, with one line of why. */
(function () {
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const get = async n => { try { const r = await fetch("data/" + n, {cache: "no-store"}); return r.ok ? r.json() : null; } catch (e) { return null; } };
  const sg = (x, d = 1) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(d);
  const ML = v => v == null ? "" : (v > 0 ? "+" : "") + v;
  let html = null;

  function build(games, meta) {
    const T = (meta && meta.teams) || {}, ab = t => (T[t] && T[t].abbr) || t;
    const sport = (meta && meta.sport) || "nba", goals = ["nhl", "soccer"].includes(sport), unit = goals ? 0.15 : sport === "tennis" ? 0.8 : 1.5;
    const now = new Date(), today = new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10), dates = [...new Set(games.map(g => g.date).filter(d => d >= today))].sort();
    const slate = games.filter(g => g.date === dates[0]);
    const why = g => {
      const f = g.factors || {}, H = ab(g.home), A = ab(g.away), out = [];
      if (Math.abs(f.injury_swing || 0) >= unit) out.push([Math.abs(f.injury_swing) / unit, `Injuries swing ${Math.abs(f.injury_swing).toFixed(goals ? 2 : 1)} toward ${f.injury_swing > 0 ? H : A}`]);
      if (f.home_b2b && !f.away_b2b) out.push([1.4, `${H} on the second night of a back-to-back`]);
      if (f.away_b2b && !f.home_b2b) out.push([1.4, `${A} on the second night of a back-to-back`]);
      if (f.net_last10_diff != null && Math.abs(f.net_last10_diff) > Math.abs(f.adj_net_diff || 0) * 1.3) out.push([Math.abs(f.net_last10_diff) / (unit * 3), `${f.net_last10_diff > 0 ? H : A} has been ${Math.abs(f.net_last10_diff).toFixed(goals ? 2 : 1)} better over the last 10`]);
      if (f.adj_net_diff != null) out.push([Math.abs(f.adj_net_diff) / (unit * 4), `${f.adj_net_diff > 0 ? H : A} rates ${Math.abs(f.adj_net_diff).toFixed(goals ? 2 : 1)} better once schedule is adjusted for`]);
      out.sort((a, b) => b[0] - a[0]);
      return out.length ? out[0][1] + "." : "";
    };
    const rows = [];
    for (const g of slate) {
      const m = g.market; if (!m) continue;
      const H = ab(g.home), A = ab(g.away), tip = g.tipoff_utc ? new Date(g.tipoff_utc).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}) : "";
      const base = {g, H, A, tip};
      if (["nba", "cbb", "cfb"].includes(sport) && m.home_spread != null && g.pred_margin != null) {
        const fair = -g.pred_margin, d = fair - m.home_spread, home = d < 0, e = Math.abs(d);
        rows.push({...base, s: e / 4, big: `${home ? H : A} ${sg(home ? m.home_spread : -m.home_spread)}`, edge: `${e.toFixed(1)} pts`,
          vs: `Model ${H} ${sg(fair)} · book ${sg(m.home_spread)}`, p: `${H} ${Math.round(g.home_win_prob * 100)}% to win${m.home_prob != null ? ` (book ${Math.round(m.home_prob * 100)}%)` : ""}`});
      } else if (m.home_prob != null) {
        const pa = meta && meta.draws ? g.away_win_prob : 1 - g.home_win_prob, pd = meta && meta.draws ? g.draw_prob : 0;
        const c = [["home", g.home_win_prob - m.home_prob, H, m.home_ml, g.home_win_prob, m.home_prob], ["away", pa - m.away_prob, A, m.away_ml, pa, m.away_prob]];
        if (meta && meta.draws && m.draw_prob != null) c.push(["draw", pd - m.draw_prob, "Draw", m.draw_ml, pd, m.draw_prob]);
        c.sort((x, y) => y[1] - x[1]); const [, e, who, price, mp, bp] = c[0];
        if (e > 0) rows.push({...base, s: e * 100 / 6, big: `${who} ${ML(price)}`, edge: `+${(e * 100).toFixed(1)} win %`, vs: `Model ${Math.round(mp * 100)}% · book ${Math.round(bp * 100)}% (no-vig)`, p: ""});
      }
    }
    rows.sort((a, b) => b.s - a.s);
    const top = rows.filter(r => r.s >= 0.6).slice(0, 3);
    const when = dates[0] ? new Date(dates[0] + "T12:00").toLocaleDateString([], {weekday: "long", month: "short", day: "numeric"}) : "";
    return `<section class="focus" id="focus"><div class="fh"><b>Today's Focus</b><span>${esc(when)} · the strongest model-vs-market gaps; everything else is below</span></div>
      ${top.length ? `<div class="fl">${top.map((r, i) => `<div class="fi ${i === 0 ? "f1" : ""}"><div class="fb">${esc(r.big)}<span>${esc(r.edge)}</span></div>
        <div class="fm">${esc(r.A)} at ${esc(r.H)}${r.tip ? " · " + esc(r.tip) : ""}</div><div class="fv">${esc(r.vs)}${r.p ? " · " + esc(r.p) : ""}</div><div class="fw">${esc(why(r.g))}</div></div>`).join("")}</div>`
      : `<div class="fe">No high-edge plays on this slate. The model is selective.</div>`}</section>`;
  }
  const CSS = `.focus{border:1px solid var(--border,var(--line,#dde2ee));border-left:3px solid var(--accent,#1240e0);border-radius:8px;padding:12px 14px;margin:4px 0 18px;background:var(--surface,var(--card,#fff));color:var(--text,inherit)}
.focus .fh{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:8px}.focus .fh b{font-size:16px;letter-spacing:-.01em}.focus .fh span{font-size:12.5px;opacity:.7}
.focus .fl{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}
.focus .fi{padding:8px 10px;border-radius:6px;background:var(--surface-2,color-mix(in srgb,#1240e0 5%,transparent))}.focus .fi.f1{background:var(--accent-soft,color-mix(in srgb,#1240e0 11%,transparent))}
.focus .fb{font-size:20px;font-weight:800;letter-spacing:-.01em;display:flex;justify-content:space-between;align-items:baseline;gap:8px}.focus .fb span{font-size:13px;font-weight:800;color:var(--accent,#1240e0)}
.focus .fm{font-size:13px;font-weight:600;margin-top:2px}.focus .fv{font-size:12.5px;opacity:.8;margin-top:2px}.focus .fw{font-size:12.5px;margin-top:4px;opacity:.9}
.focus .fe{font-size:14px;opacity:.8;padding:6px 0}
@media (prefers-reduced-motion:no-preference){.focus{animation:fin .18s ease}@keyframes fin{from{opacity:0}to{opacity:1}}}`;
  function place() {
    const el = document.getElementById("tab-games");
    if (!el || !html || el.querySelector("#focus") || el.querySelector(".loading")) return;
    const after = el.querySelector(".prop-controls") || el.querySelector("p.note");
    const box = document.createElement("div"); box.innerHTML = html;
    after ? after.after(box.firstElementChild) : el.prepend(box.firstElementChild);
  }
  (async () => {
    const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
    const [pr, meta] = await Promise.all([get("predictions.json"), get("meta.json")]);
    const games = pr ? (Array.isArray(pr) ? pr : pr.games || []) : [];
    if (!games.length) return;
    let mk = null;
    if (!games.some(g => g.market)) mk = await get("market.json");   // NBAholic keeps lines in market.json
    if (mk) { const by = {}; (Array.isArray(mk) ? mk : mk.games || []).forEach(m => { by[m.game_id] = m; }); games.forEach(g => { if (!g.market && by[g.game_id]) g.market = by[g.game_id]; }); }
    html = build(games, meta);
    place();
    const el = document.getElementById("tab-games");
    if (el) new MutationObserver(place).observe(el, {childList: true, subtree: false});
  })();
})();
