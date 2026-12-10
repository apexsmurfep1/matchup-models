/* Player props tab. Depends on helpers from app.js ($, esc, fmt, signed, api, injTip). */
(function () {
  const SHORT = { PTS: "Points", REB: "Rebounds", AST: "Assists", FG3M: "Threes", PRA: "P+R+A", PR: "P+R", PA: "P+A",
    RA: "R+A", STL: "Steals", BLK: "Blocks", SB: "Stl+Blk", TOV: "Turnovers" };
  const STAT_ORDER = ["PTS", "REB", "AST", "FG3M", "PRA", "PR", "PA", "RA", "STL", "BLK", "SB", "TOV"];
  const EDGE_FLAG = 0.05;           // highlight when model probability beats the de-vigged price by 5+ pts
  let D = null, ACC = null;
  const userLines = {};             // `${player_id}|${game_id}|${stat}` -> line typed by the user
  const state = { date: null, game: "all", stat: "PTS", q: "", lined: false, sort: "proj", asc: false, open: null,
                  minf: 0, edgef: 0, soft: false, more: false, aligned: false };
  state.more = true;                // all columns always shown (the old "More columns" toggle was removed)

  // negative binomial: P(X > line), P(X == line)
  function nbOver(mu, r, line) {
    mu = Math.max(mu, 1e-6);
    const p = r / (r + mu), k = Math.floor(line);
    let pmf = Math.exp(r * Math.log(p)), cdf = pmf;
    for (let i = 0; i < k; i++) { pmf *= ((i + r) / (i + 1)) * (1 - p); cdf += pmf; }
    const push = line === k ? pmf : 0;
    return [Math.max(0, 1 - cdf), push];
  }
  function probs(pl, stat, line) {
    const [o, push] = nbOver(pl.proj[stat], D.dispersion[stat], line);
    const k = D.shrink[stat] ?? 1;
    const over = 0.5 + k * (o - 0.5);
    return { over, under: Math.max(0, 1 - over - push) };
  }
  const val = (g, stat) => (D.combos[stat] || [stat]).reduce((a, s) => a + (g[s] ?? 0), 0);
  const seasonVal = (pl, stat) => (pl.season ? (D.combos[stat] || [stat]).reduce((a, s) => a + (pl.season[s] ?? 0), 0) : null);
  const odds = (x) => (x == null ? "–" : x > 0 ? "+" + x : String(x));
  const pct = (x) => (x == null ? "–" : Math.round(x * 100) + "%");

  function lineFor(pl, stat) {
    const key = `${pl.player_id}|${pl.game_id}|${stat}`;
    if (userLines[key] != null) return { line: userLines[key], src: "user" };
    if (pl.lines[stat]) return { line: pl.lines[stat].line, src: "book" };
    const base = seasonVal(pl, stat) ?? pl.proj[stat];
    return { line: Math.max(0.5, Math.floor(base) + 0.5), src: "avg" };
  }

  function rows() {
    const st = state.stat;
    return D.players
      .filter((p) => p.date === state.date && (state.game === "all" || p.game_id === state.game))
      .filter((p) => !state.q || p.player.toLowerCase().includes(state.q))
      .filter((p) => !state.lined || p.lines[st])
      .filter((p) => p.proj_min >= state.minf)
      .filter((p) => !state.soft || isSoft(p, st))
      .map((p) => {
        const L = lineFor(p, st), pr = probs(p, st, L.line), book = p.lines[st];
        const rec = p.recent.slice(-10), vals = rec.map((g) => val(g, st));
        const hits = vals.filter((v) => v > L.line).length;
        const imp = book && L.src === "book" ? book.implied_over : null;
        const edgeOver = imp != null ? pr.over - imp : null, edgeUnder = imp != null ? pr.under - (1 - imp) : null;
        const best = edgeOver == null ? null : edgeOver >= edgeUnder ? ["Over", edgeOver] : ["Under", edgeUnder];
        return { p, L, pr, book, vals, hits, n: vals.length, proj: p.proj[st], best,
                 l10: vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null, season: seasonVal(p, st),
                 diff: p.proj[st] - L.line };
      })
      .filter((r) => !state.edgef || (r.best && r.best[1] * 100 >= state.edgef))
      .map((r) => Object.assign(r, { sig: r.L.src === "book" ? signals(r.p, st) : null }))
      .filter((r) => !state.aligned || (r.sig && r.sig.aligned));
  }

  // soft matchup: the opponent raises this projection by a visible amount (same rule that colors the matchup cell)
  function isSoft(p, st) {
    const e = p.matchup && p.matchup.effect ? p.matchup.effect[st] : null;
    return e != null && e >= 0.15 * Math.max(1, p.proj[st] / 10);
  }

  // best book-line edge for every market a player has, on the selected date / game
  function topEdges() {
    const out = [];
    D.players.filter((p) => p.date === state.date && (state.game === "all" || p.game_id === state.game)).forEach((p) => {
      Object.entries(p.lines || {}).forEach(([mk, b]) => {
        if (b.implied_over == null || b.p_over == null) return;
        const eo = b.p_over - b.implied_over, eu = b.p_under - (1 - b.implied_over);
        const [side, e, prob] = eo >= eu ? ["Over", eo, b.p_over] : ["Under", eu, b.p_under];
        out.push({ p, mk, b, side, e, prob });
      });
    });
    return out.sort((a, b) => b.e - a.e).slice(0, 8);
  }

  function renderTop() {
    const top = topEdges().filter((x) => x.e >= 0.03);
    $("#pp-top-note").textContent = top.length ? "Every market, ranked by model probability minus the book's no-vig price. Click a card to open it." : "";
    $("#pp-top").innerHTML = top.length ? top.map((x, i) => `<button type="button" class="edge-card" data-i="${i}">
        <span class="who">${headshot(x.p.player_id, x.p.player, 28)}<span>${esc(x.p.player)} <span class="muted">${x.p.team} ${x.p.home ? "vs" : "@"} ${x.p.opp}</span></span></span>
        <span class="what">${x.side} ${x.b.line} ${esc(D.labels[x.mk])} · ${odds(x.side === "Over" ? x.b.over : x.b.under)}</span>
        ${(() => { const s = signals(x.p, x.mk), b = bestProp(x.p); return s && s.aligned ? alignBadge(s, b && b.st === x.mk) : ""; })()}
        <span class="big">+${Math.round(x.e * 100)} <span class="muted" style="font-size:12px;font-weight:600">pts edge</span></span>
        <span class="muted">model ${pct(x.prob)} · proj ${fmt(x.p.proj[x.mk], 1)}</span></button>`).join("")
      : `<div class="empty" style="grid-column:1/-1">No edges of 3+ points against posted lines for this date.</div>`;
    $("#pp-top").querySelectorAll(".edge-card").forEach((el) => el.addEventListener("click", () => {
      const x = top[+el.dataset.i];
      state.stat = x.mk; state.open = `${x.p.player_id}|${x.p.game_id}`; state.q = ""; $("#pp-search").value = "";
      fillControls(); render();
      const row = document.querySelector(`#pp-table tr[data-pid="${state.open}"]`);
      if (row) row.scrollIntoView({ behavior: "smooth", block: "center" });
    }));
  }


  // diverging edge bar: center = no edge, right = model beats the no-vig price, left = it doesn't (scale caps at 15 pts)
  function edgeBar(best, flag) {
    const e = best[1] * 100, w = Math.min(Math.abs(e), 15) / 15 * 50;
    return `<span class="ebar" data-tip="${esc(`${best[0]}: model ${signed(e, 1)} pts vs the no-vig price${flag ? " (flagged: 5+)" : ""}`)}">
      <span class="eb-track"><i class="eb-zero"></i><i class="eb-fill ${flag ? "hot" : ""}" style="${e >= 0 ? "left:50%" : "right:50%"};width:${w.toFixed(1)}%"></i></span>
      <span class="eb-txt">${best[0][0]} ${signed(e, 1)}</span></span>`;
  }

  // full projected distribution (negative binomial) with the line, season average and last-10 average marked
  function distChart(p, st, line, l10, season) {
    const mu = Math.max(p.proj[st], 0.05), r = D.dispersion[st];
    if (!r) return "";
    const pr = r / (r + mu), sd = Math.sqrt(mu + mu * mu / r);
    const hiK = Math.max(4, Math.ceil(Math.max(mu + 3.2 * sd, line + 2, (season || 0) + 2, (l10 || 0) + 2)));
    const pm = []; let v = Math.exp(r * Math.log(pr));
    for (let k = 0; k <= hiK; k++) { pm.push(v); v *= ((k + r) / (k + 1)) * (1 - pr); }
    const W = 360, H = 120, L = 6, R = 6, T = 18, B = 20, bw = (W - L - R) / (hiK + 1), mx = Math.max(...pm);
    const x = (k) => L + (k + 0.5) * bw, y = (q) => T + (1 - q / mx) * (H - T - B);
    const step = hiK > 40 ? 10 : hiK > 16 ? 5 : hiK > 8 ? 2 : 1;
    const barsSvg = pm.map((q, k) => `<rect x="${(L + k * bw + (bw > 5 ? 1 : 0)).toFixed(1)}" y="${y(q).toFixed(1)}" width="${Math.max(1, bw - (bw > 5 ? 2 : 0.5)).toFixed(1)}" height="${(H - B - y(q)).toFixed(1)}"
      fill="var(${k > line ? "--bar-home" : "--muted"})" fill-opacity="${k > line ? 0.9 : 0.45}" data-tip="${esc(`${k} ${SHORT[st].toLowerCase()}: ${(q * 100).toFixed(1)}%`)}"></rect>`).join("");
    const ticks = pm.map((_, k) => (k % step ? "" : `<text x="${x(k)}" y="${H - 6}" font-size="9.5" text-anchor="middle" fill="var(--muted)">${k}</text>`)).join("");
    const xv = (val) => L + (val + 0.5) * bw;
    // labels sit on the outer side of each marker so "proj" and "line" never overlap
    const mark = (val, lab, cls, right) => (val == null ? "" : (right = xv(val) < 60 || (right && xv(val) < W - 60), `<line x1="${xv(val)}" x2="${xv(val)}" y1="${T - 4}" y2="${H - B}" class="${cls}"/>
      <text x="${xv(val) + (right ? 4 : -4)}" y="${T - 6}" font-size="10" text-anchor="${right ? "start" : "end"}" class="${cls}-t">${lab}</text>`));
    const o = probs(p, st, line);
    return `<div class="dist"><div class="chart-h"><b>Projected ${esc(SHORT[st].toLowerCase())} distribution</b>
      <span class="muted small"><span class="key over"></span>over ${line} = ${pct(o.over)} <span class="key under"></span>under</span></div>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Projected distribution">${barsSvg}${ticks}
      ${mark(line, "line " + line, "mk-line", line >= mu)}${mark(mu, "proj " + fmt(mu, 1), "mk-proj", mu > line)}</svg>
      <div class="muted small">Season avg ${fmt(season, 1)} · last-10 avg ${fmt(l10, 1)} · bars = model chance of each exact total (before the calibration shrink used for Over %).</div></div>`;
  }



  /* ---------------- multi-signal alignment ----------------
     Scores each posted line on five lenses, 0-3 each, counting a lens only when it points the same way as the
     edge (Over or Under). A display heuristic layered on the model, NOT a separately validated predictor:
     matchup and similar-player effects are already inside the projection, so this answers "do the independent
     views agree?" rather than adding new information. */
  const SIG_KEYS = ["edge", "matchup", "pt", "similar", "form"];
  const SIG_LABEL = { edge: "Edge", matchup: "Matchup", pt: "Play type", similar: "Similar", form: "Form" };
  const ALIGN_MIN = 0.5;            // composite needed for the ALIGNED badge (tuned so ~5-10% of posted lines qualify)
  const SCORING = { PTS: 1, FG3M: 1, PRA: 0.6, PR: 0.7, PA: 0.7 };   // markets where shot/play-type matters (weight)
  const clamp3 = (x) => Math.max(0, Math.min(3, Math.floor(x)));
  const sigCache = new Map();

  function comboRatio(p, st, src) {
    const parts = D.combos[st] || [st];
    let num = 0, den = 0;
    parts.forEach((s) => { const w = p.proj[s] || 0, r = src && src[s]; if (w > 0) { num += w * (r ?? 1); den += w; } });
    const anyData = parts.some((s) => src && src[s] != null);
    return anyData && den ? num / den : null;
  }

  function signals(p, st) {
    const key = `${p.player_id}|${p.game_id}|${st}`;
    if (sigCache.has(key)) return sigCache.get(key);
    const b = p.lines[st];
    let out = null;
    if (b && b.implied_over != null && b.p_over != null) {
      const eo = b.p_over - b.implied_over, eu = b.p_under - (1 - b.implied_over);
      const side = eo >= eu ? 1 : -1, edge = Math.max(eo, eu) * 100;
      const sc = {}, why = {};
      // 1. edge: model probability vs no-vig price
      sc.edge = edge >= 8 ? 3 : edge >= 5 ? 2 : edge >= 3 ? 1 : 0;
      why.edge = `${signed(edge, 1)} pts vs the no-vig price`;
      // 2. matchup: opponent's effect on this stat, in units of the "visible effect" threshold
      const eff = p.matchup && p.matchup.effect ? p.matchup.effect[st] : null;
      if (eff != null) {
        const thr = 0.15 * Math.max(1, p.proj[st] / 10);
        sc.matchup = clamp3((side * eff) / thr);
        why.matchup = `${p.opp} moves the projection ${signed(eff, 1)}${side * eff > 0 ? " (with the pick)" : side * eff < 0 ? " (against it)" : ""}`;
      }
      // 3. play type: opponent PPP allowed in his actions vs league, per 100 (scoring markets only)
      const pt = p.playtypes, def = D.pt_defense && D.pt_defense[p.opp];
      if (SCORING[st] && pt && pt.now && pt.now.length && def) {
        let e = 0; pt.now.forEach((x) => { const d = def[x.pt]; if (d) e += x.freq * (d.ppp - d.lg); });
        const per100 = e * 100;
        sc.pt = clamp3((side * per100 * SCORING[st]) / 2);
        why.pt = `${signed(per100, 1)} pts per 100 of his play types vs league`;
      }
      // 4. similar players vs this opponent (shrunk model factor; raw comps only if no factor)
      const c = p.comps;
      if (c) {
        const r = comboRatio(p, st, c.model) ?? (c.games >= 4 ? comboRatio(p, st, c.summary) : null);
        if (r != null) {
          sc.similar = clamp3((side * (r - 1)) / 0.04);
          why.similar = `similar players ${signed((r - 1) * 100, 0)}% vs expected against ${p.opp}`;
        }
      }
      // 5. form: last-10 results on the pick's side of tonight's line, minus a step for unstable minutes
      const rec = p.recent.slice(-10), vals = rec.map((g) => val(g, st));
      if (vals.length >= 5) {
        const won = vals.filter((v) => (side > 0 ? v > b.line : v < b.line)).length / vals.length;
        const mins = rec.map((g) => g.min || 0), mu = mins.reduce((a, x) => a + x, 0) / mins.length;
        const sd = Math.sqrt(mins.reduce((a, x) => a + (x - mu) ** 2, 0) / mins.length);
        sc.form = Math.max(0, (won >= 0.8 ? 3 : won >= 0.7 ? 2 : won >= 0.6 ? 1 : 0) - (sd > 6 ? 1 : 0));
        why.form = `${Math.round(won * 100)}% of last ${vals.length} on the ${side > 0 ? "over" : "under"} · minutes ±${fmt(sd, 1)}`;
      }
      const others = SIG_KEYS.slice(1).filter((k) => sc[k] != null);
      const composite = (2 * sc.edge + others.reduce((a, k) => a + sc[k], 0)) / (3 * (2 + others.length));
      const agree = others.filter((k) => sc[k] >= 1).length;
      const eligible = (p.p_out || 0) < 0.3 && p.proj_min >= 20 && vals.length >= 5;
      const aligned = eligible && sc.edge >= 1 && agree >= 2 && composite >= ALIGN_MIN;
      // strength dots = how strongly the non-edge lenses back it (average of their 0-3 scores), so a moderate edge
      // with a soft matchup, strong comps and steady form shows more dots than a big edge with thin support
      const support = others.length ? others.reduce((a, k) => a + sc[k], 0) / (3 * others.length) : 0;
      const dots = !aligned ? 0 : support >= 0.5 ? 3 : support >= 0.33 ? 2 : 1;
      out = { st, side: side > 0 ? "Over" : "Under", line: b.line, price: side > 0 ? b.over : b.under, edge, sc, why,
              composite, support, agree, n: others.length, aligned, dots, eligible };
    }
    sigCache.set(key, out);
    return out;
  }

  // the player's strongest market by composite (aligned ones first)
  function bestProp(p) {
    const all = STAT_ORDER.map((s) => signals(p, s)).filter(Boolean);
    if (!all.length) return null;
    all.sort((a, b) => (b.aligned - a.aligned) || (b.dots - a.dots) || (b.composite - a.composite));
    return all[0];
  }

  const dotStr = (n) => "●".repeat(n) + "○".repeat(3 - n);
  function alignBadge(s, best) {
    if (!s || !s.aligned) return "";
    const tip = `${best ? "Best prop for this player. " : ""}${s.side} ${s.line}: ${s.agree} of ${s.n} supporting signals agree with the edge.\n`
      + SIG_KEYS.filter((k) => s.sc[k] != null).map((k) => `${SIG_LABEL[k]} ${dotStr(s.sc[k])} · ${s.why[k]}`).join("\n");
    return `<span class="align-badge ${best ? "best" : ""}" data-tip="${esc(tip)}">${best ? "BEST" : "ALIGNED"} <span class="dots">${dotStr(s.dots)}</span></span>`;
  }
  function sigRow(s) {
    return `<div class="sig-row">${SIG_KEYS.map((k) => `<div class="sig ${s.sc[k] == null ? "na" : ""}" data-tip="${esc(s.sc[k] == null ? SIG_LABEL[k] + ": not applicable for this market" : SIG_LABEL[k] + ": " + s.why[k])}">
      <span class="muted small">${SIG_LABEL[k]}</span><span class="dots d${s.sc[k] ?? 0}">${s.sc[k] == null ? "n/a" : dotStr(s.sc[k])}</span></div>`).join("")}</div>`;
  }
  function bestHero(p) {
    const s = bestProp(p);
    if (!s) return `<div class="best-hero none"><span class="muted small">No posted lines for this player yet, so there is no best prop.</span></div>`;
    const reasons = SIG_KEYS.slice(1).filter((k) => (s.sc[k] || 0) >= 1).map((k) => s.why[k]);
    return `<div class="best-hero ${s.aligned ? "" : "weak"}">
      <div class="bh-top"><span class="bh-kicker">${s.aligned ? "Best prop tonight" : "Strongest signal mix (below the standout bar)"}</span>
        ${s.aligned ? `<span class="align-badge best">${dotStr(s.dots)} multi-signal</span>` : ""}</div>
      <div class="bh-main"><b>${esc(SHORT[s.st])} ${s.side} ${s.line}</b> <span class="muted">${odds(s.price)}</span>
        <span class="bh-edge">${signed(s.edge, 1)} edge</span></div>
      <div class="muted small">${reasons.length ? esc(reasons.join(" · ")) : "Only the price edge supports it; matchup, similar players and form are neutral or against."}</div>
      ${sigRow(s)}
      <div class="muted small bh-note">Agreement across lenses, not a guarantee: the matchup and similar-player effects are already part of the projection.
        Not betting advice.</div></div>`;
  }

  /* ---------------- player profile drawer ---------------- */
  const PROFILE_MKTS = ["PTS", "REB", "AST", "FG3M", "PRA"];
  const MIN_SHOW = 10;              // props_live.MIN_SHOW_MINUTES
  const prof = { p: null, st: "PTS", last: null };

  function findPlayer(pid, gid) {
    const all = D.players.filter((x) => x.player_id === pid);
    if (!all.length) return null;
    return all.find((x) => x.game_id === gid) || all.find((x) => x.date === state.date) || all.sort((a, b) => a.date.localeCompare(b.date))[0];
  }

  function statSpark(p, st, line) {
    const vs = p.recent.slice(-10).map((g) => val(g, st));
    if (vs.length < 2) return "";
    const W = 96, H = 26, mx = Math.max(...vs, line, 1) * 1.08, bw = W / vs.length;
    const y = (v) => H - (v / mx) * H;
    return `<svg class="mk-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
      ${vs.map((v, i) => `<rect x="${(i * bw + 1).toFixed(1)}" y="${y(v).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${(H - y(v)).toFixed(1)}" rx="1"
        fill="var(${v > line ? "--div-pos" : "--muted"})" fill-opacity="${v > line ? 1 : 0.45}"></rect>`).join("")}
      <line x1="0" x2="${W}" y1="${y(line).toFixed(1)}" y2="${y(line).toFixed(1)}" stroke="var(--text)" stroke-dasharray="3 2" stroke-width="1"/></svg>`;
  }

  function profileMkts(p) {
    const bp = bestProp(p);
    return bp && bp.aligned && !PROFILE_MKTS.includes(bp.st) ? [...PROFILE_MKTS, bp.st] : PROFILE_MKTS;
  }

  function mktCard(p, st) {
    const L = lineFor(p, st), pr = probs(p, st, L.line), book = p.lines[st];
    const imp = book && L.src === "book" ? book.implied_over : null;
    const eo = imp != null ? pr.over - imp : null, eu = imp != null ? pr.under - (1 - imp) : null;
    const best = eo == null ? null : eo >= eu ? ["Over", eo] : ["Under", eu];
    const hot = best && best[1] >= EDGE_FLAG;
    const vs = p.recent.slice(-10).map((g) => val(g, st)), hits = vs.filter((v) => v > L.line).length;
    const sg = signals(p, st), bp = bestProp(p), isBest = sg && sg.aligned && bp && bp.st === st;
    return `<button type="button" class="mkt-card ${prof.st === st ? "on" : ""} ${isBest ? "best" : ""}" data-st="${st}">
      <span class="mk-h">${esc(SHORT[st])}</span>
      <span class="mk-proj">${fmt(p.proj[st], 1)}</span>
      <span class="mk-line">${L.src === "book" ? "line " + L.line : "avg " + L.line}${best ? ` · <b class="${hot ? "edge-txt" : ""}">${best[0][0]} ${signed(best[1] * 100, 1)}</b>` : ""}</span>
      ${statSpark(p, st, L.line)}
      <span class="muted small">over ${pct(pr.over)} · L10 ${hits}/${vs.length}</span>
      ${sg && sg.aligned ? alignBadge(sg, isBest) : ""}</button>`;
  }

  function gameLog(p, st) {
    const L = lineFor(p, st);
    const rows = p.recent.slice().reverse().map((g) => {
      const v = val(g, st);
      return `<tr><td class="text">${g.date}</td><td class="text">${g.home ? "vs" : "@"} ${g.opp}</td><td>${g.min}</td>
        <td>${g.PTS}</td><td>${g.REB}</td><td>${g.AST}</td><td>${g.FG3M}</td>
        <td class="${v > L.line ? "pos" : "neg"}"><b>${v}</b></td></tr>`;
    }).join("");
    return `<div class="table-wrap"><table class="data"><thead><tr><th class="text">Date</th><th class="text">Opp</th><th>Min</th><th>Pts</th><th>Reb</th><th>Ast</th><th>3PM</th>
      <th data-tip="Green = over tonight's line (${L.line})">${esc(SHORT[st])}</th></tr></thead><tbody>${rows || `<tr><td class="text muted" colspan="8">No games this season yet.</td></tr>`}</tbody></table></div>`;
  }

  function profileHtml(p) {
    const st = prof.st, s = p.season || {}, tc = teamColor(p.team);
    const L = lineFor(p, st), l10v = p.recent.slice(-10).map((g) => val(g, st));
    const l10 = l10v.length ? l10v.reduce((a, b) => a + b, 0) / l10v.length : null;
    const statusB = p.status ? `<span class="status s-${esc(p.status.toLowerCase())}" ${injTip({ reason: p.reason, p_out: p.p_out, source: "official" })}>${esc(p.status)}</span>` : `<span class="status s-available">Active</span>`;
    const rest = p.context && p.context.rest_days != null ? `<span class="chip">${p.context.b2b ? "Back-to-back" : p.context.rest_days + " day" + (p.context.rest_days === 1 ? "" : "s") + " rest"}</span>` : "";
    const rate = (k, lab, v, d = 1) => `<div class="rate"><span class="muted small">${lab}</span><b>${v == null ? "–" : fmt(v, d)}</b></div>`;
    const sec = (title, body, open) => (body ? `<details class="disc pf-sec" ${open ? "open" : ""}><summary>${title}</summary><div class="body">${body}</div></details>` : "");
    const others = D.players.filter((x) => x.player_id === p.player_id && x.game_id !== p.game_id).sort((a, b) => a.date.localeCompare(b.date));
    return `<div class="pf-hero" style="--tc:${tc}">
        <div class="pf-photo">${headshot(p.player_id, p.player, 132, true)}</div>
        <div class="pf-id">
          <div class="pf-team">${logoImg(p.team, 22)}<span>${esc(p.team)} · ${esc(p.pos)}</span></div>
          <h2 id="pf-title">${esc(p.player)}</h2>
          <div class="pf-game">${p.date} · ${p.home ? "vs" : "@"} ${esc(p.opp)} ${oppTag(p, st)}</div>
          <div class="pf-badges">${statusB}${rest}<span class="chip">${fmt(p.proj_min)} proj min</span></div>
        </div>
      </div>
      ${bestHero(p)}
      <div class="pf-rates">${rate("PTS", "PTS", s.PTS)}${rate("REB", "REB", s.REB)}${rate("AST", "AST", s.AST)}${rate("FG3M", "3PM", s.FG3M)}
        ${rate("MIN", "MIN", s.MIN)}${rate("USG", "USG%", p.usg)}<div class="rate"><span class="muted small">GP</span><b>${s.GP ?? "–"}</b></div></div>
      <div class="muted small pf-caption">Season averages. Tonight's projections (tap a market for the deep dive):</div>
      <div class="pf-mkts">${profileMkts(p).map((m) => mktCard(p, m)).join("")}</div>
      <div class="pf-focus">${distChart(p, st, L.line, l10, seasonVal(p, st))}${minSpark(p)}</div>
      ${sec("Matchup: defense vs position &amp; who's on the floor", matchupPanel(p, st), true)}
      ${sec("Play types vs " + esc(p.opp), playtypeHtml(p), false)}
      ${sec("Similar players vs " + esc(p.opp), compsHtml(p, st), false)}
      ${sec("Context: rest, pace, role, tracking", contextHtml(p), false)}
      ${sec("Game log (this season)", gameLog(p, st), true)}
      ${others.length ? `<div class="pf-other"><span class="muted small">Other upcoming games:</span>
        ${others.map((x) => `<button type="button" class="chip linkish" data-profile="${x.player_id}" data-gid="${x.game_id}">${x.date.slice(5)} ${x.home ? "vs" : "@"} ${x.opp}</button>`).join("")}</div>` : ""}
      <div class="pf-foot"><button type="button" class="btn ghost small" id="pf-copy">Copy summary</button>
        <button type="button" class="btn ghost small" id="pf-row">Show in props table</button>
        <span class="muted small">For analysis only, not betting advice.</span></div>`;
  }

  function summaryText(p) {
    const parts = PROFILE_MKTS.map((m) => {
      const L = lineFor(p, m), pr = probs(p, m, L.line);
      return `${SHORT[m]} ${fmt(p.proj[m], 1)} (${L.src === "book" ? "line" : "avg"} ${L.line}, over ${pct(pr.over)})`;
    });
    return `${p.player} (${p.team}) ${p.home ? "vs" : "@"} ${p.opp}, ${p.date}: ${fmt(p.proj_min)} min. ${parts.join(" · ")}. NBAholic projection, not betting advice.`;
  }

  function drawProfile() {
    const p = prof.p, el = $("#pdrawer .pd-body");
    el.innerHTML = profileHtml(p);
    $("#pdrawer").style.setProperty("--tc", teamColor(p.team));
    el.querySelectorAll(".mkt-card").forEach((b) => b.addEventListener("click", () => { prof.st = b.dataset.st; const y = el.scrollTop; drawProfile(); el.scrollTop = y; }));
    $("#pf-copy").addEventListener("click", async (e) => {
      try { await navigator.clipboard.writeText(summaryText(p)); e.target.textContent = "Copied"; } catch (err) { e.target.textContent = "Copy failed"; }
    });
    $("#pf-row").addEventListener("click", () => {
      closeProfile();
      state.date = p.date; state.game = "all"; state.stat = prof.st; state.q = p.player.toLowerCase(); state.open = `${p.player_id}|${p.game_id}`;
      $("#pp-search").value = p.player; fillControls(); render();
      document.querySelector('[data-tab="props"]').click();
      const row = document.querySelector(`#pp-table tr[data-pid="${state.open}"]`);
      if (row) row.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  }

  // players with no projection (listed Out, or below the minutes cut): photo, status and reason only
  function stubProfile(pid, info) {
    const t = info.team || "", tc = teamColor(t);
    $("#pdrawer").style.setProperty("--tc", tc);
    $("#pdrawer .pd-body").innerHTML = `<div class="pf-hero" style="--tc:${tc}">
        <div class="pf-photo">${headshot(pid, info.name, 132, true)}</div>
        <div class="pf-id"><div class="pf-team">${logoImg(t, 22)}<span>${esc(t)}</span></div>
          <h2 id="pf-title">${esc(info.name || "Player")}</h2>
          <div class="pf-game">${esc(info.date || "")}${info.opp ? ` · vs ${esc(info.opp)}` : ""}</div>
          <div class="pf-badges">${info.status ? `<span class="status s-${esc(info.status.toLowerCase())}">${esc(info.status)}</span>` : ""}</div></div></div>
      <div class="empty" style="margin-top:16px">${info.reason ? `<b>${esc(info.reason)}</b><br>` : ""}No prop projection for this game: the model only projects players expected to play
        (listed Out players and those under ${MIN_SHOW} projected minutes are left out).${info.worth ? `<br>Worth about ${esc(info.worth)} pts of margin to ${esc(t)} when he plays.` : ""}</div>`;
  }

  function openProfile(pid, gid, info) {
    if (!D && !info) return;
    const p = D ? findPlayer(pid, gid) : null;
    prof.last = document.activeElement;
    if (p) {
      const bp = bestProp(p);
      prof.p = p; prof.st = bp && bp.aligned ? bp.st : PROFILE_MKTS.includes(state.stat) ? state.stat : "PTS";
      drawProfile();
    } else if (info && info.name) {
      stubProfile(pid, info);
    } else return;
    const d = $("#pdrawer");
    d.hidden = false; requestAnimationFrame(() => d.classList.add("open"));
    document.body.classList.add("drawer-open");
    $("#pdrawer .pd-body").scrollTop = 0;
    $("#pdrawer .pd-close").focus();
  }
  function closeProfile() {
    const d = $("#pdrawer");
    if (d.hidden) return;
    d.classList.remove("open"); document.body.classList.remove("drawer-open");
    setTimeout(() => { d.hidden = true; }, 220);
    if (prof.last && prof.last.focus) prof.last.focus();
  }
  window.openProfile = openProfile;
  window.__propSignals = () => D.players.flatMap((p) => STAT_ORDER.map((s) => signals(p, s)).filter(Boolean));
  $("#pdrawer .pd-close").addEventListener("click", closeProfile);
  $("#pdrawer .pd-backdrop").addEventListener("click", closeProfile);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeProfile(); });

  function minSpark(p) {
    const ms = p.recent.map((g) => g.min).filter((v) => v != null);
    if (ms.length < 2) return "";
    const all = [...ms, p.proj_min], lo = Math.min(...all) - 2, hi = Math.max(...all) + 2, W = 140, H = 30;
    const x = (i) => (i / ms.length) * W, y = (v) => H - 3 - ((v - lo) / (hi - lo)) * (H - 6);
    const pts = ms.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    return `<div class="muted small" style="margin-top:8px">Minutes, last ${ms.length} games → projected ${fmt(p.proj_min)}</div>
      <svg class="mins-spark" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Recent minutes trend">
      <polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="1.6"/>
      <line x1="${x(ms.length - 1).toFixed(1)}" y1="${y(ms.at(-1)).toFixed(1)}" x2="${W - 2}" y2="${y(p.proj_min).toFixed(1)}" stroke="var(--edge)" stroke-width="1.6" stroke-dasharray="3 2"/>
      <circle cx="${W - 2}" cy="${y(p.proj_min).toFixed(1)}" r="2.6" fill="var(--edge)"/></svg>`;
  }

  function bars(vals, line) {
    if (!vals.length) return "";
    const mx = Math.max(line * 1.6, ...vals, 1);
    return `<span class="bars" aria-hidden="true">${vals.map((v) =>
      `<i class="${v > line ? "hit" : v === line ? "push" : ""}" style="height:${Math.max(6, (v / mx) * 100)}%"></i>`).join("")}
      <b style="bottom:${(line / mx) * 100}%"></b></span>`;
  }

  function oppTag(p, stat) {
    const s = (D.dvp_stats || ["PTS", "REB", "AST", "FG3M"]).includes(stat) ? stat : (D.combos[stat] ? "PTS" : null);
    if (!s || !p.opp_pos) return "";
    const r = p.opp_pos[s];
    const d = Math.round((r - 1) * 100);
    if (Math.abs(d) < 3) return "";
    if (s === "TS") return "";
    return `<span class="opp-tag ${d > 0 ? "soft" : "tough"}" data-tip="${esc(p.opp)} allows ${d > 0 ? "+" : ""}${d}% ${esc(D.labels[s].toLowerCase())} per minute to ${p.pos === "G" ? "guards" : p.pos === "C" ? "centers" : "forwards"} vs league average (season to date)">${d > 0 ? "+" : ""}${d}%</span>`;
  }

  const POS_NAME = { G: "guards", F: "forwards", C: "centers" };
  const PRES_LABEL = { rim: "rim protection", dreb: "defensive rebounding" };

  function effectCell(p, st) {
    const m = p.matchup;
    if (!m) return "–";
    const e = m.effect[st], a = m.absence[st];
    if (e == null) return "–";
    const parts = [`Projection vs an average opponent: ${signed(e, 1)} ${D.labels[st].toLowerCase()}.`,
      `Includes ${p.opp}'s defense vs ${POS_NAME[p.pos]} (season to date, shrunk toward last season) and who is on the floor for them tonight.`];
    if (Math.abs(a) >= 0.05) parts.push(`Of that, ${signed(a, 1)} comes from ${p.opp} players missing tonight.`);
    const pres = m.opp_presence || {};
    const moves = Object.keys(PRES_LABEL).filter((k) => Math.abs(pres[k] || 0) >= 0.08)
      .map((k) => `${p.opp} ${PRES_LABEL[k]} ${signed((pres[k]) * 100, 0)}% vs its last 10 games`);
    if (moves.length) parts.push(moves.join("\n"));
    const cls = Math.abs(e) < 0.15 * Math.max(1, p.proj[st] / 10) ? "muted" : e > 0 ? "pos" : "neg";
    const absTag = Math.abs(a) >= Math.max(0.3, 0.04 * p.proj[st]) ? ` <span class="abs-tag" title="">abs</span>` : "";
    return `<span class="${cls}" data-tip="${esc(parts.join("\n"))}">${signed(e, 1)}</span>${absTag}`;
  }

  function rankOf(pos, team, stat) {
    const tab = (D.dvp || {})[pos] || {};
    const vals = Object.entries(tab).map(([t, v]) => [t, v[stat]]).filter((x) => x[1] != null).sort((a, b) => a[1] - b[1]);
    const i = vals.findIndex((x) => x[0] === team);
    return i < 0 ? null : { rank: i + 1, of: vals.length };   // 1 = allows the least (toughest)
  }

  function personRow(x, kind) {
    const st = x.status ? ` <span class="status s-${esc(x.status.toLowerCase())}" ${injTip({ reason: x.reason, p_out: x.p_out, source: "official" })}>${esc(x.status)}</span>` : "";
    const dfg = x.dfg == null ? "" : ` · opp FG% <span class="${x.dfg <= -2 ? "neg" : x.dfg >= 2 ? "pos" : ""}" data-tip="FG% opponents shot with him as the closest defender, minus their normal FG% on those shots (NBA tracking, season to date). Negative = tougher.">${x.dfg > 0 ? "+" : ""}${fmt(x.dfg, 1)}</span> vs normal`;
    const rate = kind === "dreb" ? `${fmt(x.dreb36, 1)} dreb/36`
      : x.cpg != null ? `${fmt(x.cpg, 1)} ${kind === "rim" ? "rim" : "3PT"} contests/g${dfg}`
      : `${fmt(x.blk36, 1)} blk/36`;
    return `<li><b>${esc(x.name)}</b> <span class="muted">${x.pos} · ${fmt(x.mpg, 0)} mpg · ${rate} · ${Math.round(x.share * 100)}% of team</span>${st}</li>`;
  }

  function matchupPanel(p, st) {
    const m = p.matchup || {}, pos = POS_NAME[p.pos];
    const stats = D.dvp_stats || [];
    const dvpCells = stats.map((s) => {
      const r = p.opp_pos[s]; if (r == null) return "";
      const d = Math.round((r - 1) * 100), rk = rankOf(p.pos, p.opp, s);
      const lab = s === "TS" ? "Efficiency (TS)" : D.labels[s];
      return `<span>${esc(lab)}</span><span class="${d >= 4 ? "pos" : d <= -4 ? "neg" : ""}">${d > 0 ? "+" : ""}${d}%${rk ? ` <span class="muted">(${ordinal(rk.of + 1 - rk.rank)} most)</span>` : ""}</span>`;
    }).join("");
    const defs = (D.defenders || {})[`${p.game_id}|${p.opp}`] || {};
    const pres = m.opp_presence || {};
    const presLine = (k) => pres[k] == null ? "" : `<span>${esc(PRES_LABEL[k][0].toUpperCase() + PRES_LABEL[k].slice(1))} tonight</span><span class="${pres[k] <= -0.08 ? "pos" : pres[k] >= 0.08 ? "neg" : ""}">${signed(pres[k] * 100, 0)}%</span>`;
    const mates = m.mates || {};
    const mateTxt = [["reb", "rebounding"], ["ast", "playmaking"], ["fga", "shot volume"]]
      .filter(([k]) => Math.abs(mates[k] || 0) >= (k === "fga" ? 4 : 1.5))
      .map(([k, l]) => `teammates' ${l} ${mates[k] < 0 ? "down" : "up"} ${fmt(Math.abs(mates[k]), 1)}/game vs usual`);
    return `<div><h3 class="sub-h">Matchup: ${esc(p.opp)} vs ${pos}</h3>
      <div class="kv">${dvpCells}</div>
      <p class="muted small">Stats ${esc(p.opp)} allows per minute to ${pos} vs league average, season to date (blended with last season early on). Rank: 1st most = softest of 30.</p>
      <div class="kv">${presLine("rim")}${presLine("dreb")}${pres.big_now == null ? "" :
        `<span>Minutes from centers</span><span>${Math.round(pres.big_now * 100)}% <span class="muted">(usual ${Math.round(pres.big_now / (1 + (pres.big || 0)) * 100)}%)</span></span>`}
        <span>Effect on ${esc(D.labels[st].toLowerCase())}</span><span><b>${signed((m.effect || {})[st], 1)}</b></span>
        <span>…from ${esc(p.opp)} absences</span><span>${signed((m.absence || {})[st], 1)}</span></div>
      ${contestHtml(p, pres, m.shooter)}
      ${defs.rim && defs.rim.length ? `<h4 class="mini-h">${esc(p.opp)} rim protection</h4><ul class="def-list">${defs.rim.map((x) => personRow(x, "rim")).join("")}</ul>` : ""}
      ${defs.p3 && defs.p3.length && ["FG3M", "PTS", "PA", "PR", "PRA"].includes(st) ? `<h4 class="mini-h">${esc(p.opp)} three-point contests</h4><ul class="def-list">${defs.p3.map((x) => personRow(x, "p3")).join("")}</ul>` : ""}
      ${defs.dreb && defs.dreb.length ? `<h4 class="mini-h">${esc(p.opp)} defensive rebounding</h4><ul class="def-list">${defs.dreb.map((x) => personRow(x, "dreb")).join("")}</ul>` : ""}
      ${mateTxt.length ? `<p class="muted small">Own team: ${mateTxt.join("; ")}.</p>` : ""}
    </div>`;
  }

  function contestHtml(p, pres, sh) {
    if (pres.trk_tight == null && !sh) return "";
    const rel = (v) => { const d = Math.round((v - 1) * 100); return `${d > 0 ? "+" : ""}${d}%`; };
    const cls = (v, goodHigh) => (Math.abs(v - 1) < 0.03 ? "" : (v > 1) === goodHigh ? "pos" : "neg");
    let h = `<h4 class="mini-h">Shot contests (NBA tracking)</h4><div class="kv">`;
    if (pres.trk_tight != null) {
      h += `<span data-tip="Share of opponents' shots with the closest defender within 4 ft, vs league average">${esc(p.opp)} contests tightly (0-4 ft)</span><span class="${cls(pres.trk_tight, false)}">${rel(pres.trk_tight)}</span>`;
      h += `<span>…on threes</span><span class="${cls(pres.trk_tight3, false)}">${rel(pres.trk_tight3)}</span>`;
      h += `<span>Wide-open shots allowed (6+ ft)</span><span class="${cls(pres.trk_wide, true)}">${rel(pres.trk_wide)}</span>`;
    }
    if (pres.rimq != null) {
      h += `<span data-tip="Contest-weighted FG% opponents shoot at the rim vs their normal FG%, using tonight's available defenders">Rim FG% allowed vs normal</span><span class="${pres.rimq <= -1 ? "neg" : pres.rimq >= 1 ? "pos" : ""}">${signed(pres.rimq, 1)}${Math.abs(pres.rimq_d || 0) >= 0.3 ? ` <span class="muted">(${signed(pres.rimq_d, 1)} vs usual)</span>` : ""}</span>`;
    }
    if (sh && sh.open != null && !Number.isNaN(sh.open)) {
      h += `<span data-tip="Share of ${esc(p.player)}'s shots with no defender within 4 ft">${esc(p.player.split(" ").slice(-1)[0])}: shots open (4+ ft)</span><span>${Math.round(sh.open * 100)}%</span>`;
      h += `<span>…threes wide open (6+ ft)</span><span>${Math.round(sh.wide3 * 100)}%</span>`;
      h += `<span data-tip="eFG% on shots with a defender within 4 ft, vs league average (shrunk)">…eFG on contested shots</span><span class="${sh.tight_efg >= 1.5 ? "pos" : sh.tight_efg <= -1.5 ? "neg" : ""}">${signed(sh.tight_efg, 1)}</span>`;
    }
    return h + `</div>`;
  }

  function contextHtml(p) {
    const c = p.context;
    if (!c) return "";
    const kv = (k, v, tip) => `<span${tip ? ` data-tip="${esc(tip)}"` : ""}>${k}</span><span>${v}</span>`;
    const sched = [c.b2b ? "back-to-back" : null, c.three_in_four ? "3 games in 4 nights" : null,
      c.trip_game ? `road trip game ${c.trip_game}` : null].filter(Boolean).join(" · ") || (c.rest_days != null ? `${c.rest_days} days rest` : "–");
    const oo = c.oo || {};
    const ooTxt = ["PTS", "REB", "AST"].filter((s) => Math.abs(oo[s] || 0) >= 0.15).map((s) => `${signed(oo[s], 1)} ${D.labels[s].toLowerCase()}`);
    return `<div><h3 class="sub-h">Game environment & role</h3><div class="kv">
      ${kv("Vegas total / team total", c.mkt_total != null ? `${fmt(c.mkt_total, 1)} / ${fmt(c.team_total, 1)}` : "–", "DraftKings total and this team's implied points (total/2 + expected margin/2)")}
      ${kv("Vegas spread (team)", c.mkt_margin != null ? signed(-c.mkt_margin, 1) : "–", "Bigger spreads = more blowout risk = fewer 4th-quarter minutes for starters")}
      ${kv("Model total / pace", `${fmt(c.model_total, 1)} / ${fmt(c.exp_pace, 1)}`)}
      ${kv("Schedule", sched)}
      ${kv("Starts (season)", Number.isFinite(c.starter_share) ? Math.round(c.starter_share * 100) + "%" : "–", "Share of games started, NBA tracking")}
      ${kv("Fouls per 36", fmt(c.fouls36, 1), "Foul-trouble risk feeds the minutes model")}
      ${c.g_since_return < 5 ? kv("Games since return", c.g_since_return, "Games since coming back from a 10+ day absence (minutes often ramp up)") : ""}
      ${kv("Teammates out: minutes", c.oo_min ? signed(c.oo_min, 1) : "–", "His minutes change in past games without tonight's absent teammates (shrunk)")}
      ${ooTxt.length ? kv("Teammates out: production", ooTxt.join(", "), "From his own with/without splits for each teammate on the injury report, x projected minutes") : ""}
      ${kv("Touches / time of poss (per 36)", `${fmt(c.touch36, 0)} / ${fmt(c.tposs36, 1)} min`, "NBA tracking, season to date")}
      ${kv("Potential assists / rebound chances (per 36)", `${fmt(c.potast36, 1)} / ${fmt(c.rebch36, 1)}`, "Opportunity stats: passes that would be assists if the shot went in; rebounds within reach")}
      ${kv("Drives per 36", fmt(c.drive36, 1))}
    </div></div>`;
  }

  async function loadRecord() {
    let R;
    try { R = await api("/api/props/record"); } catch (e) { $("#pp-record").innerHTML = `<p class="note">No graded props yet: the record builds as games finish.</p>`; return; }
    const pct = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
    const rows = (R.by_edge || []).map((r) => `<tr><td class="text">${r.min_edge ? Math.round(r.min_edge * 100) + "+ pts" : "All"}</td><td>${r.bets}</td>
      <td>${r.wins}-${r.losses}${r.pushes ? `-${r.pushes}` : ""}</td><td class="${r.units > 0 ? "pos" : r.units < 0 ? "neg" : ""}">${signed(r.units, 1)}</td>
      <td>${signed(r.roi * 100, 1)}%</td><td>${pct(r.clv_toward)} / ${pct(r.clv_away)}</td></tr>`).join("");
    const pr = R.probability;
    const ab = (R.by_align || []);
    const alignTbl = `<h3 class="sub-h">Does multi-signal alignment help?</h3>
      <p class="note">Alignment scores are logged with every prop view since Nov 24, 2026 (${R.align_tracked || 0} graded so far), and each prop is graded here on its first view that had a score, at that price. The fair test is the first two rows:
        props with the same 3+ pt edge, with and without the ALIGNED badge. Expect noise for weeks; a few hundred graded props per group are needed before the gap means anything.</p>
      ${ab.some((r) => r.bets) ? `<div class="table-wrap"><table class="data"><thead><tr><th class="text">Group</th><th>Bets</th><th>W-L-P</th><th>Units</th><th>ROI</th><th>Avg edge</th></tr></thead><tbody>
        ${ab.map((r) => `<tr><td class="text">${esc(r.group)}</td><td>${r.bets}</td><td>${r.bets ? `${r.wins}-${r.losses}${r.pushes ? "-" + r.pushes : ""}` : "–"}</td>
          <td class="${r.units > 0 ? "pos" : r.units < 0 ? "neg" : ""}">${r.bets ? signed(r.units, 1) : "–"}</td><td>${r.bets ? signed(r.roi * 100, 1) + "%" : "–"}</td>
          <td>${r.avg_edge != null ? signed(r.avg_edge * 100, 1) : "–"}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="muted small">Nothing graded with an alignment score yet: results appear after tonight's games finish.</p>`}`;
    const recent = (R.recent || []).slice(0, 25).map((r) => `<tr><td class="text">${r.date}</td><td class="text">${esc(r.player)}</td><td class="text">${esc(D.labels[r.market] || r.market)}</td>
      <td class="text">${r.side} ${r.line}${r.close !== r.line ? ` <span class="muted">(close ${r.close})</span>` : ""}</td><td>${r.odds > 0 ? "+" + r.odds : r.odds}</td>
      <td>${signed(r.edge * 100, 0)}</td><td>${r.actual}</td><td class="${r.units > 0 ? "pos" : r.units < 0 ? "neg" : ""}">${signed(r.units, 2)}</td></tr>`).join("");
    $("#pp-record").innerHTML = `<p class="note">Every posted DraftKings prop is logged with the model's view before tip-off. Each one is graded on the
      <b>first</b> view: the model's side (whichever beats the de-vigged price more), 1 unit at the posted odds.
      ${R.graded} graded · ${R.pending} pending. Small samples swing wildly: treat this as a running check, not proof.</p>
      ${pr ? `<p class="note">Probability quality (${pr.n} props): log loss model ${fmt(pr.logloss_model, 4)} vs market ${fmt(pr.logloss_market, 4)} ·
        Brier ${fmt(pr.brier_model, 4)} vs ${fmt(pr.brier_market, 4)} (lower is better).</p>` : ""}
      ${rows ? `<div class="table-wrap"><table class="data"><thead><tr><th class="text">Edge</th><th>Bets</th><th>W-L-P</th><th>Units</th><th>ROI</th><th title="Did the line move toward the model's side by the last pre-tip view?">CLV toward / away</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
      ${alignTbl}
      ${recent ? `<h3 class="sub-h">Latest graded</h3><div class="table-wrap"><table class="data"><thead><tr><th class="text">Date</th><th class="text">Player</th><th class="text">Prop</th><th class="text">Pick</th><th>Odds</th><th>Edge</th><th>Actual</th><th>Units</th></tr></thead><tbody>${recent}</tbody></table></div>` : ""}`;
  }

  function playtypeHtml(p) {
    const pt = p.playtypes;
    if (!pt || !pt.now || !pt.now.length || !D.pt_defense) return "";
    const def = D.pt_defense[p.opp] || {};
    const nTeams = Object.keys(D.pt_defense).length;
    let edge = 0, w = 0;
    const rows = pt.now.map((x) => {
      const d = def[x.pt];
      if (d) { edge += x.freq * (d.ppp - d.lg); w += x.freq; }
      const tough = d && d.rank <= 10, soft = d && d.rank > nTeams - 10;
      return `<tr><td class="text">${esc(D.pt_labels[x.pt] || x.pt)}</td><td>${Math.round(x.freq * 100)}%</td><td>${fmt(x.ppp, 2)}</td>
        <td>${d ? fmt(d.ppp, 2) : "–"} <span class="muted">(lg ${d ? fmt(d.lg, 2) : "–"})</span></td>
        <td class="${tough ? "neg" : soft ? "pos" : ""}">${d ? `${ordinal(d.rank)} of ${nTeams}` : "–"}</td></tr>`;
    }).join("");
    const per100 = edge * 100;
    return `<div class="pp-comps"><h3 class="sub-h">Play types vs ${esc(p.opp)} (this season, Synergy)</h3>
      <p class="muted small">His most-used actions and points per possession, against what ${esc(p.opp)} allows in each (rank 1 = stingiest).
        Weighted by his mix, ${esc(p.opp)}'s defense is worth <b class="${per100 >= 2 ? "pos" : per100 <= -2 ? "neg" : ""}">${signed(per100, 1)} pts per 100</b> of his play-type possessions vs league average.
        Shown for context: play-type data has no date filter, so the model only uses last season's (edge ${signed((pt.model_edge || 0) * 100, 1)} per 100).</p>
      <div class="table-wrap"><table class="data"><thead><tr><th class="text">Play type</th><th>His freq</th><th>His PPP</th><th>${esc(p.opp)} allows</th><th>${esc(p.opp)} D rank</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
  }

  const PT_ORDER = ["iso", "prbh", "roll", "post", "spot", "trans", "cut", "hand", "offscr", "putback"];

  function ptTeams() { return Object.keys(D.pt_defense || {}).filter((t) => !t.startsWith("_")); }

  function ptTable() {
    if (!D.pt_defense) return;
    const teams = ptTeams();
    const anyRecent = teams.some((t) => D.pt_defense[t]._recent);
    const modeSel = $("#ptd-mode");
    if (anyRecent && modeSel.options.length < 2) {
      const days = D.pt_defense[teams.find((t) => D.pt_defense[t]._recent)]._recent.days;
      modeSel.insertAdjacentHTML("beforeend", `<option value="recent">Last ${days} days</option>`);
    }
    $("#ptd-recent-note").textContent = anyRecent ? "" : "A last-10-days view appears automatically once 10 days of daily snapshots have built up.";
    const mode = modeSel.value || "season";
    const src = (t) => (mode === "recent" ? D.pt_defense[t]._recent || {} : D.pt_defense[t]);
    const sortKey = ptTable.sort || "_overall";
    const n = teams.length;
    const rk = (t, k) => (src(t)[k] || {}).rank ?? 99;
    teams.sort((a, b) => rk(a, sortKey) - rk(b, sortKey));
    const cell = (t, k) => {
      const d = src(t)[k];
      if (!d) return "<td>–</td>";
      const lg = D.pt_defense[t][k] && D.pt_defense[t][k].lg;
      const t01 = lg ? (d.ppp - lg) / lg / 0.12 : (d.rank - (n + 1) / 2) / ((n - 1) / 2);
      const tip = k === "_overall" ? "Points per possession allowed, weighted by the league-wide play-type mix"
        : `${fmt(d.ppp, 3)} PPP allowed on ${d.poss} possessions${D.pt_defense[t][k] && D.pt_defense[t][k].lg ? ` (league ${fmt(D.pt_defense[t][k].lg, 3)})` : ""}${d.freq != null ? ` · ${Math.round(d.freq * 100)}% of opponents' play-type possessions` : ""}`;
      return `<td class="hm" style="${heatBg(t01)}" data-tip="${esc(tip + " · rank " + d.rank + " of " + n + " (1 = stingiest)")}">${fmt(d.ppp, 2)} <span class="rk">${d.rank}</span></td>`;
    };
    const cols = ["_overall", ...PT_ORDER];
    const lab = (k) => (k === "_overall" ? "Overall" : D.pt_labels[k] || k);
    $("#ptd-table").innerHTML = `<thead><tr><th class="text">Team</th>${cols.map((k) => `<th data-k="${k}" class="${k === sortKey ? "sorted" : ""}">${esc(lab(k))}${k === sortKey ? " ▲" : ""}</th>`).join("")}</tr></thead>
      <tbody>${teams.map((t) => `<tr><td class="text"><b>${t}</b></td>${cols.map((k) => cell(t, k)).join("")}</tr>`).join("")}</tbody>`;
    $("#ptd-legend").innerHTML = heatLegend("Stingy (fewer PPP)", "Soft (more PPP)");
    $("#ptd-table").querySelectorAll("th[data-k]").forEach((h) => h.addEventListener("click", () => { ptTable.sort = h.dataset.k; ptTable(); }));
  }

  function ptScreen() {
    if (!D.pt_defense) return;
    const n = ptTeams().length;
    const rows = D.players.filter((p) => p.date === state.date && p.proj_min >= 20 && p.playtypes && p.playtypes.now && p.playtypes.now.length)
      .map((p) => {
        const def = D.pt_defense[p.opp] || {};
        let edge = 0;
        p.playtypes.now.forEach((x) => { const d = def[x.pt]; if (d) edge += x.freq * (d.ppp - d.lg); });
        return { p, edge: edge * 100, acts: p.playtypes.now.slice(0, 3).map((x) => ({ x, d: def[x.pt] })) };
      });
    const line = (r) => {
      const p = r.p, L = lineFor(p, "PTS");
      return `<tr><td class="text"><b>${esc(p.player)}</b> <span class="muted">${p.team}</span></td><td class="text">${p.home ? "vs" : "@"} ${p.opp}</td>
        <td class="text small">${r.acts.map(({ x, d }) => `${esc(D.pt_labels[x.pt])} ${Math.round(x.freq * 100)}%${d ? ` <span class="${d.rank <= 5 ? "neg" : d.rank > n - 5 ? "pos" : "muted"}">(${ordinal(d.rank)})</span>` : ""}`).join(" · ")}</td>
        <td class="${r.edge >= 2 ? "pos" : r.edge <= -2 ? "neg" : ""}">${signed(r.edge, 1)}</td><td>${fmt(p.proj.PTS, 1)}</td><td>${L.src === "book" ? L.line : "–"}</td></tr>`;
    };
    const head = `<thead><tr><th class="text">Player</th><th class="text">Opp</th><th class="text">Main actions (opp D rank)</th><th title="Opponent's PPP allowed vs league in his actions, weighted by his mix, per 100 possessions">Edge /100</th><th>Proj pts</th><th>Pts line</th></tr></thead>`;
    rows.sort((a, b) => b.edge - a.edge);
    $("#pts-soft").innerHTML = head + `<tbody>${rows.slice(0, 10).map(line).join("") || `<tr><td class="text muted" colspan="6">No data.</td></tr>`}</tbody>`;
    $("#pts-tough").innerHTML = head + `<tbody>${rows.slice(-10).reverse().map(line).join("") || `<tr><td class="text muted" colspan="6">No data.</td></tr>`}</tbody>`;
  }

  function compsHtml(p, st) {
    const c = p.comps;
    if (!c) return "";
    const base = ["PTS", "REB", "AST", "FG3M"].includes(st) ? st : "PTS";
    const pctTxt = (r) => (r == null ? "–" : `${r >= 1 ? "+" : ""}${Math.round((r - 1) * 100)}%`);
    const cls = (r) => (r == null || Math.abs(r - 1) < 0.05 ? "" : r > 1 ? "pos" : "neg");
    const model = c.model || {};
    const head = `<p class="muted small">How players with a similar style and usage did against ${esc(p.opp)}, vs their own expected production
      (season per-minute rate × minutes played). <b>Model factor</b> = the shrunk version used in the projection: all players of
      ${esc(p.player.split(" ").slice(-1)[0])}'s archetypes vs ${esc(p.opp)} this season (30% of last season carried over).</p>
      <div class="kv">${["PTS", "REB", "AST", "FG3M"].map((s) => `<span>${esc(D.labels[s])}: comps' games / model factor</span>
        <span><span class="${cls(c.summary && c.summary[s])}">${pctTxt(c.summary && c.summary[s])}</span> / <b class="${cls(model[s])}">${pctTxt(model[s])}</b></span>`).join("")}</div>`;
    if (!c.players || !c.players.length) return `<div class="pp-comps"><h3 class="sub-h">Similar players vs ${esc(p.opp)}</h3>${head}<p class="muted small">No similar players have faced ${esc(p.opp)} yet.</p></div>`;
    const rows = c.players.map((x) => `<tr><td class="text"><b>${esc(x.name)}</b> <span class="muted">${esc(x.team)}</span></td>
      <td>${Math.round(x.sim * 100)}</td>
      <td class="text small">${x.games.map((g) => `${g.date}: ${g.min}m, ${g.PTS}p ${g.REB}r ${g.AST}a ${g.FG3M}×3`).join("<br>")}</td>
      ${["PTS", "REB", "AST", "FG3M"].map((s) => `<td class="${cls(x.ratio[s])}">${pctTxt(x.ratio[s])}</td>`).join("")}</tr>`).join("");
    return `<div class="pp-comps"><h3 class="sub-h">Similar players vs ${esc(p.opp)} (${c.games} games, this season + last)</h3>${head}
      <div class="table-wrap"><table class="data"><thead><tr><th class="text">Player</th><th title="Style similarity (100 = identical profile)">Sim</th><th class="text">Games vs ${esc(p.opp)}</th>
      <th>Pts vs exp</th><th>Reb vs exp</th><th>Ast vs exp</th><th>3PM vs exp</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
  }

  function ordinal(n) { const s = ["th", "st", "nd", "rd"], v = n % 100; return n + (s[(v - 20) % 10] || s[v] || s[0]); }

  function dvpTable() {
    if (!D.dvp) return;
    const pos = $("#dvp-pos").value || "C";
    const stats = D.dvp_stats;
    const tab = D.dvp[pos] || {};
    const sortKey = dvpTable.sort || "PTS";
    const teams = Object.keys(tab).sort((a, b) => (tab[b][sortKey] ?? 0) - (tab[a][sortKey] ?? 0));
    const playing = new Set(D.games.filter((g) => g.date === state.date).flatMap((g) => [g.home, g.away]));
    const posName = { G: "guards", F: "forwards", C: "centers" }[pos];
    const cell = (t, s) => {
      const v = tab[t][s], d = Math.round((v - 1) * 100);
      const tip = `${t} allows ${d > 0 ? d + "% more" : d < 0 ? -d + "% less" : "the league-average"} ${s === "TS" ? "true shooting" : D.labels[s].toLowerCase()} per minute to ${posName}`;
      return `<td class="hm" style="${heatBg((v - 1) / 0.15)}" data-tip="${esc(tip)}">${d > 0 ? "+" : ""}${d}%</td>`;
    };
    $("#dvp-table").innerHTML = `<thead><tr><th class="text">Team</th>${stats.map((s) => `<th data-s="${s}" class="${s === sortKey ? "sorted" : ""}">${s === "TS" ? "TS%" : esc(D.labels[s])}${s === sortKey ? " ▼" : ""}</th>`).join("")}</tr></thead>
      <tbody>${teams.map((t) => `<tr class="${playing.has(t) ? "today" : ""}"><td class="text"><b>${t}</b>${playing.has(t) ? ' <span class="dot-today" data-tip="Plays on the selected date"></span>' : ""}</td>${stats.map((s) => cell(t, s)).join("")}</tr>`).join("")}</tbody>`;
    $("#dvp-legend").innerHTML = heatLegend("Tough (allows less)", "Soft (allows more)");
    $("#dvp-table").querySelectorAll("th[data-s]").forEach((h) => h.addEventListener("click", () => { dvpTable.sort = h.dataset.s; dvpTable(); }));
  }

  function render() {
    renderTop();
    const st = state.stat, label = D.labels[st];
    let rs = rows();
    const key = { player: (r) => r.p.player, proj: (r) => r.proj, line: (r) => r.L.line, diff: (r) => r.diff,
                  over: (r) => r.pr.over, edge: (r) => (r.best ? r.best[1] : -9), hits: (r) => (r.n ? r.hits / r.n : -1),
                  min: (r) => r.p.proj_min, sig: (r) => (r.sig ? r.sig.aligned * 10 + r.sig.composite : -1), mtch: (r) => (r.p.matchup ? r.p.matchup.effect[state.stat] : 0) }[state.sort];
    rs.sort((a, b) => { const x = key(a), y = key(b); const c = typeof x === "string" ? x.localeCompare(y) : x - y; return state.asc ? c : -c; });
    const nLines = D.players.filter((p) => p.date === state.date && p.lines[st]).length;
    $("#pp-note").innerHTML = `${rs.length} players · ${nLines} posted ${esc(label.toLowerCase())} lines (DraftKings) for this date.
      Projection = projected minutes × per-minute rate (usage, pace, opponent vs. position and who's on the floor, rest, teammates out).
      Type your own line in the Line box to get the odds. Questionable players are projected as if they play. <i>For analysis only, not betting advice.</i>`;
    const th = (k, t, tip, sec) => `<th data-k="${k}" class="${state.sort === k ? "sorted" : ""} ${sec ? "sec" : ""}" ${tip ? `data-tip="${esc(tip)}"` : ""}>${t}${state.sort === k ? (state.asc ? " ▲" : " ▼") : ""}</th>`;
    const ths = (t, tip) => `<th class="sec" ${tip ? `data-tip="${esc(tip)}"` : ""}>${t}</th>`;
    const tbl = $("#pp-table");
    tbl.classList.toggle("show-sec", state.more);
    const ncol = state.more ? 15 : 8;
    tbl.innerHTML = `<thead><tr>
        ${th("player", "Player")}<th data-tip="Opponent; % tag = what it allows to this position vs league average">Matchup</th>${th("min", "Min", "Projected minutes")}
        ${th("proj", "Proj", "Projected " + label.toLowerCase())}${th("line", "Line", "DraftKings line (blue), your line (orange) or the season average (dashed). Type to change it")}
        ${th("edge", "Edge", "Model probability minus the de-vigged book probability, on the better side. Highlighted at 5+ points")}
        ${th("sig", "Signals", "How many independent lenses agree with the edge: matchup, play type, similar players, form. ALIGNED = clears the bar; BEST = this player's strongest market. Hover a badge for the breakdown")}
        ${th("over", "Over %", "Model chance of going over the line")}
        ${ths("Odds O/U", "DraftKings over / under price")}${ths("Under %", "Model chance of going under")}
        ${th("mtch", "Mtch ±", "How much the opponent changes the projection vs an average opponent: its defense vs this position plus who is available tonight. 'abs' = opponent absences matter here", true)}
        ${th("hits", "L10 hits", "Games over this line in the last 10", true)}${ths("L10 avg")}${ths("Season", "Season-to-date average")}${ths("Last 10", "Last 10 games vs the line (green = over)")}
      </tr></thead><tbody>${rs.length ? rs.map((r) => rowHtml(r, st)).join("") : `<tr><td class="empty" colspan="${ncol}">No players match these filters.</td></tr>`}</tbody>`;
    $("#pp-table").querySelectorAll("th[data-k]").forEach((h) => h.addEventListener("click", () => {
      state.asc = state.sort === h.dataset.k ? !state.asc : h.dataset.k === "player";
      state.sort = h.dataset.k; render();
    }));
    $("#pp-table").querySelectorAll("input.pp-line").forEach((inp) => inp.addEventListener("change", () => {
      const v = parseFloat(inp.value);
      const k = inp.dataset.key;
      if (Number.isFinite(v) && v >= 0) userLines[k] = v; else delete userLines[k];
      render();
    }));
    $("#pp-table").querySelectorAll("tr[data-pid]").forEach((tr) => tr.addEventListener("click", (e) => {
      if (e.target.closest("input, [data-profile]")) return;
      const id = tr.dataset.pid; state.open = state.open === id ? null : id; render();
    }));
  }

  function sigCell(r) {
    const s = r.sig;
    if (!s) return `<span class="muted">–</span>`;
    if (s.aligned) { const b = bestProp(r.p); return alignBadge(s, b && b.st === s.st); }
    return `<span class="dots-plain" data-tip="${esc(`${s.agree} of ${s.n} supporting signals agree (composite ${Math.round(s.composite * 100)}; ${Math.round(ALIGN_MIN * 100)} needed)`)}">${s.agree}/${s.n}</span>`;
  }

  function rowHtml(r, st) {
    const p = r.p, id = `${p.player_id}|${p.game_id}`;
    const status = p.status ? ` <span class="status s-${esc(p.status.toLowerCase())}" ${injTip({ reason: p.reason, p_out: p.p_out, source: "official" })}>${esc(p.status[0])}</span>` : "";
    const flag = r.best && r.best[1] >= EDGE_FLAG;
    const lineCls = r.L.src === "book" ? "book" : r.L.src === "user" ? "user" : "avg";
    const lineTip = r.L.src === "book" ? `DraftKings line${r.book.open != null && r.book.open !== r.book.line ? ` (opened ${r.book.open})` : ""}`
      : r.L.src === "user" ? "Your line" : "No book line: default is the season average rounded to .5";
    const main = `<tr data-pid="${id}" class="${state.open === id ? "open" : ""}">
      <td class="text"><div class="who" style="--tc:${teamColor(p.team)}">${headshot(p.player_id, p.player, 34)}<div>
        <button type="button" class="linkish pname" data-profile="${p.player_id}" data-gid="${p.game_id}" data-tip="${esc(`Open profile · tonight ${fmt(p.proj_min)} min, ${fmt(p.proj.PTS, 1)} pts / ${fmt(p.proj.REB, 1)} reb / ${fmt(p.proj.AST, 1)} ast`)}">${esc(p.player)}</button>${status}
        <div class="muted small">${p.team} · ${p.pos} · ${p.usg}% usg</div></div></div></td>
      <td class="text">${p.home ? "vs" : "@"} ${p.opp} ${oppTag(p, st)}</td>
      <td>${fmt(p.proj_min)}</td>
      <td class="proj-cell">${fmt(r.proj, 1)}</td>
      <td><input class="pp-line ${lineCls}" data-key="${id}|${st}" type="number" step="0.5" min="0" value="${r.L.line}" title="${esc(lineTip)}"></td>
      <td class="edge-cell ${flag ? "hot" : ""}">${r.best ? edgeBar(r.best, flag) : "–"}</td>
      <td class="sig-cell">${sigCell(r)}</td>
      <td class="${flag && r.best[0] === "Over" ? "over-hi" : ""}">${pct(r.pr.over)}</td>
      <td class="sec">${r.book && r.L.src === "book" ? `${odds(r.book.over)} / ${odds(r.book.under)}` : "–"}</td>
      <td class="sec ${flag && r.best[0] === "Under" ? "over-hi" : ""}">${pct(r.pr.under)}</td>
      <td class="sec">${effectCell(p, st)}</td>
      <td class="sec">${r.n ? `${r.hits}/${r.n}` : "–"}</td>
      <td class="sec">${fmt(r.l10)}</td><td class="sec">${fmt(r.season)}</td>
      <td class="sec">${bars(r.vals, r.L.line)}</td></tr>`;
    if (state.open !== id) return main;
    const statCells = STAT_ORDER.map((s) => `<span>${esc(D.labels[s])}</span><span>${fmt(p.proj[s], 1)}${p.lines[s] ? ` <span class="muted">(line ${p.lines[s].line}, over ${pct(p.lines[s].p_over)})</span>` : ""}</span>`).join("");
    const games = p.recent.slice().reverse().map((g) => `<tr><td class="text">${g.date}</td><td class="text">${g.home ? "vs" : "@"} ${g.opp}</td><td>${g.min}</td>
      ${["PTS", "REB", "AST", "FG3M", "STL", "BLK", "TOV"].map((s) => `<td>${g[s]}</td>`).join("")}<td class="${val(g, st) > r.L.line ? "pos" : "neg"}">${val(g, st)}</td></tr>`).join("");
    return main + `<tr class="pp-detail"><td colspan="${state.more ? 15 : 8}"><div class="pp-detail-grid">
      <div><h3 class="sub-h">All projections (${fmt(p.proj_min)} min)</h3><div class="kv">${statCells}</div>
        <p class="muted small">Teammates out (production value): ${fmt(p.teammates_out_value)} · last-5 minutes ${fmt(p.min_l5)} · usage ${p.usg}%</p>
        ${minSpark(p)}
        ${distChart(p, st, r.L.line, r.l10, r.season)}
        <div class="kv" style="margin-top:8px"><span>Line · odds</span><span>${r.L.line}${r.book && r.L.src === "book" ? ` · ${odds(r.book.over)} / ${odds(r.book.under)}` : ""}</span>
          <span>Under %</span><span>${pct(r.pr.under)}</span><span>Matchup effect</span><span>${effectCell(p, st)}</span>
          <span>Last 10 over line</span><span>${r.n ? `${r.hits}/${r.n}` : "–"} · avg ${fmt(r.l10)}</span><span>Season avg</span><span>${fmt(r.season)}</span></div></div>
      ${matchupPanel(p, st)}
      ${contextHtml(p)}
      <div><h3 class="sub-h">Recent games</h3><div class="table-wrap"><table class="data"><thead><tr><th>Date</th><th>Opp</th><th>Min</th><th>Pts</th><th>Reb</th><th>Ast</th><th>3PM</th><th>Stl</th><th>Blk</th><th>Tov</th><th>${esc(D.labels[st])}</th></tr></thead><tbody>${games || `<tr><td class="text muted" colspan="11">No games this season yet.</td></tr>`}</tbody></table></div></div>
    </div>${playtypeHtml(p)}${compsHtml(p, st)}</td></tr>`;
  }

  function accuracy() {
    if (!ACC) return;
    const rows = ACC.stats.map((s) => `<tr><td class="text">${esc(s.label)}</td><td>${fmt(s.mae_model, 2)}</td><td>${fmt(s.mae_season_avg, 2)}</td><td>${fmt(s.mae_last10, 2)}</td>
      <td>${s.calibration.map((c) => `${Math.round(c.p * 100)}→${Math.round(c.actual * 100)}`).slice(2, 7).join(" · ")}</td></tr>`).join("");
    $("#pp-acc").innerHTML = `<p class="note">Walk-forward test on ${ACC.games.toLocaleString()} player-games (${ACC.seasons.join(", ")}): each season predicted by models trained only on earlier seasons.
      Error = average miss for rotation players (20+ min). Minutes: model ${fmt(ACC.minutes.mae_model, 2)} vs last-10 average ${fmt(ACC.minutes.mae_last10, 2)}.
      Calibration compares predicted over % with how often it actually went over (against a line at the player's average). Historical prop lines aren't available, so this can't yet be scored against real books.</p>
      <div class="table-wrap"><table class="data"><thead><tr><th>Stat</th><th>Model error</th><th>Season avg error</th><th>Last-10 error</th><th>Calibration (predicted → actual %)</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  function fillControls() {
    const dates = [...new Set(D.players.map((p) => p.date))].sort();
    if (!state.date || !dates.includes(state.date)) state.date = dates[0];
    $("#pp-date").innerHTML = dates.map((d) => `<option ${d === state.date ? "selected" : ""} value="${d}">${new Date(d + "T12:00:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}</option>`).join("");
    const games = D.games.filter((g) => g.date === state.date);
    if (state.game !== "all" && !games.some((g) => g.game_id === state.game)) state.game = "all";
    $("#pp-game").innerHTML = `<option value="all">All games</option>` + games.map((g) => `<option value="${g.game_id}" ${g.game_id === state.game ? "selected" : ""}>${g.away} @ ${g.home}</option>`).join("");
    // every market as a visible button, with how many posted lines it has on this date
    const onDate = D.players.filter((p) => p.date === state.date);
    $("#pp-stats").innerHTML = STAT_ORDER.map((s) => {
      const n = onDate.filter((p) => p.lines && p.lines[s]).length;
      return `<button type="button" role="tab" data-stat="${s}" class="stat-btn ${s === state.stat ? "active" : ""}" aria-selected="${s === state.stat}">
        ${esc(SHORT[s] || s)}${n ? `<span class="n">${n}</span>` : ""}</button>`;
    }).join("");
  }

  async function loadProps() {
    sigCache.clear();
    try {
      [D, ACC] = await Promise.all([api("/api/props"), api("/api/props/backtest").catch(() => null)]);
    } catch (e) { $("#pp-note").textContent = "Couldn't load props: " + e.message; return; }
    fillControls(); render(); accuracy(); dvpTable(); ptTable(); ptScreen(); loadRecord();
  }

  $("#pp-date").addEventListener("change", (e) => { state.date = e.target.value; state.game = "all"; fillControls(); render(); ptScreen(); });
  $("#ptd-mode").addEventListener("change", ptTable);
  $("#pp-game").addEventListener("change", (e) => { state.game = e.target.value; render(); });
  $("#pp-stats").addEventListener("click", (e) => {
    const b = e.target.closest("[data-stat]");
    if (!b) return;
    state.stat = b.dataset.stat;
    $("#pp-stats").querySelectorAll(".stat-btn").forEach((x) => {
      x.classList.toggle("active", x === b); x.setAttribute("aria-selected", x === b);
    });
    render();
  });
  $("#pp-search").addEventListener("input", (e) => { state.q = e.target.value.trim().toLowerCase(); render(); });
  $("#dvp-pos").addEventListener("change", dvpTable);
  $("#pp-lined").addEventListener("change", (e) => { state.lined = e.target.checked; render(); });
  $("#pp-soft").addEventListener("change", (e) => { state.soft = e.target.checked; render(); });
  $("#pp-aligned").addEventListener("change", (e) => { state.aligned = e.target.checked; render(); });
  $("#pp-minf").addEventListener("change", (e) => { state.minf = +e.target.value; render(); });
  $("#pp-edgef").addEventListener("change", (e) => { state.edgef = +e.target.value; render(); });
  window.loadProps = loadProps;
  loadProps();
})();
