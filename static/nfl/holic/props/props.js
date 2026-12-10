// Matchup Center: separate model, separate data (props/data/*). Shares nothing with the rankings or Core Match v4.
(function () {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pct = v => v == null ? "—" : (v * 100).toFixed(1) + "%";
  const pct0 = v => v == null ? "—" : Math.round(v * 100) + "%";
  const odds = n => n == null ? "—" : n > 0 ? "+" + n : String(n);
  const fmtV = (v, f) => v == null ? "—" : f === "pct" ? pct(v) : f === "pp" ? (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + " pp" : f === "num" ? v.toFixed(3) : f === "num1" ? v.toFixed(1) : v.toFixed(2);
  const zSpan = (z, better) => {
    if (z == null) return "";
    const dir = better === "high" ? 1 : better === "low" ? -1 : 0;
    const cls = !dir || Math.abs(z) < 0.5 ? "small" : (z * dir > 0 ? "pos" : "neg");
    return `<span class="${cls} mono" style="font-size:11px">${z > 0 ? "+" : ""}${z}σ</span>`;
  };
  const chip = c => c ? `<span class="conf ${esc(c.toLowerCase())}">${esc(c)}</span>` : "";
  const mult = f => `<span class="mult ${f >= 1.05 ? "up" : f <= 0.95 ? "down" : "flat"}">×${Number(f).toFixed(2)}</span>`;
  const st = (k, v, s) => `<div class="card stat"><span>${k}</span><b>${v}</b>${s ? `<small>${s}</small>` : ""}</div>`;

  let started = false, IDX = null, selWeek = null, selGame = null, sortKey = "edge", teamFilter = "all";
  const WEEKS = {};
  const NM = () => window.NFLMedia || { logo: a => esc(a), headshot: () => "", teamColor: () => null };
  const logo = (a, s) => NM().logo(a, s), headshot = (id, t, s) => NM().headshot(id, t, s), tcolor = a => NM().teamColor(a);
  async function getJSON(p) { const r = await fetch(p, { cache: "no-store" }); if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }

  window.MatchupCenter = {
    start() { if (!started) { started = true; init(); } },
    refresh() { if (started && selWeek != null && WEEKS[selWeek]) showWeek(selWeek, true); }
  };

  async function init() {
    try { IDX = await getJSON("props/data/index.json"); }
    catch (e) { $("pg-report").innerHTML = `<p class="small">The matchup data could not be loaded. Reload the page to try again.</p>`; return; }
    selWeek = IDX.currentWeek;
    const fr = IDX.freshness || {}, d = s => s ? new Date(s).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
    $("pg-generated").textContent = `Data freshness: rebuilt ${d(IDX.generatedAt)}; play-by-play through Week ${fr.playByPlayThroughWeek ?? "—"}; injury report downloaded ${d(fr.files && fr.files.injuries)}; schedule and lines ${d(fr.files && fr.files.games)}.`;
    $("pg-eyebrow").textContent = `Matchup Center · ${IDX.season} · current week ${IDX.currentWeek} · separate model`;
    const g = IDX.weeks.filter(w => w.projections), n = g.reduce((a, w) => a + w.projections, 0);
    const wa = k => n ? g.reduce((a, w) => a + (w[k] || 0) * w.projections, 0) / n : null;
    const pl = g.reduce((a, w) => a + w.played, 0), sh = pl ? g.reduce((a, w) => a + (w.scenarioHits || 0) * w.played, 0) / pl : null;
    $("pg-summary").innerHTML = st("Games analysed", IDX.weeks.reduce((a, w) => a + w.games, 0), `weeks 1–${IDX.weeks[IDX.weeks.length - 1].week}`) +
      st("Projections graded", n) + st("Actual beat projection", pct0(wa("overShare")), "50% = unbiased") +
      st("Inside 50% range", pct0(wa("inRange")), "ideal is 50%") + st("Most likely scenario", pct0(sh), "happened");
    renderWeeks(); await showWeek(selWeek); renderGrok();
  }

  function renderWeeks() {
    $("pg-weeks").innerHTML = IDX.weeks.map(w => `<button type="button" data-w="${w.week}" aria-pressed="${w.week === selWeek}" title="Week ${w.week}${w.week === IDX.currentWeek ? " (current)" : ""}">${w.week}</button>`).join("");
  }
  $("pg-weeks").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; selWeek = Number(b.dataset.w); selGame = null; teamFilter = "all"; renderWeeks(); showWeek(selWeek); });

  async function showWeek(w, keep) {
    if (!keep) $("pg-report").innerHTML = `<p class="small">Loading Week ${w}…</p>`;
    if (!WEEKS[w]) {
      try { WEEKS[w] = await getJSON(`props/data/week-${String(w).padStart(2, "0")}.json`); }
      catch (e) { $("pg-report").innerHTML = `<p class="small">Week ${w} could not be loaded. Reload the page to try again.</p>`; return; }
    }
    const W = WEEKS[w];
    if (!selGame || !W.games.find(g => g.id === selGame)) selGame = (W.games.find(g => !g.final) || W.games[0]).id;
    $("pg-list").innerHTML = W.games.map(g => {
      const G = g.game, fav = G.spread == null || G.spread === 0 ? "PK" : G.spread > 0 ? `${G.home} −${G.spread}` : `${G.away} −${-G.spread}`;
      const res = g.final ? `Final ${G.awayScore}–${G.homeScore}` : `${G.weekday ? G.weekday.slice(0, 3) : ""} ${G.time || ""}`;
      const c = tcolor(G.home);
      return `<button class="gcard" type="button" data-g="${esc(g.id)}" aria-pressed="${g.id === selGame}"${c ? ` style="--c1:${c}"` : ""}><span class="lg-row">${logo(G.away)}<b>${esc(G.away)}</b><span class="small">@</span>${logo(G.home)}<b>${esc(G.home)}</b></span><span>${esc(fav)} · ${G.total ?? "—"}</span><span>${esc(res)}</span></button>`;
    }).join("");
    renderReport();
  }
  $("pg-list").addEventListener("click", e => {
    const b = e.target.closest(".gcard"); if (!b) return; selGame = b.dataset.g; teamFilter = "all";
    document.querySelectorAll("#pg-list .gcard").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.g === selGame)));
    renderReport(); $("pg-report").scrollIntoView({ block: "start" });
  });

  function renderReport() {
    const W = WEEKS[selWeek], g = W.games.find(x => x.id === selGame), G = g.game;
    const fav = G.spread == null ? "no line" : G.spread === 0 ? "pick'em" : G.spread > 0 ? `${G.home} −${G.spread}` : `${G.away} −${-G.spread}`;
    const facts = [
      ...(g.final ? [["Final", `${G.away} ${G.awayScore} – ${G.home} ${G.homeScore}`]] : []),
      ["Line", fav], ["Total", G.total ?? "—"], ["Implied", G.implied ? `${G.away} ${G.implied[G.away]} · ${G.home} ${G.implied[G.home]}` : "—"],
      ["Rest", `${G.awayRest ?? "—"}d / ${G.homeRest ?? "—"}d`], ["Surface", `${G.roof || "—"} · ${G.surface || "—"}`],
      ["QBs", `${G.awayQb || "—"} · ${G.homeQb || "—"}`], ["Kickoff", `${(G.weekday || "").slice(0, 3)} ${G.gameday} ${G.time || ""}`]
    ];
    const summary = [g.script[1], g.script[0], g.scenarios && g.scenarios.length ? `Most likely flow: ${g.scenarios.slice().sort((a, b) => b.prob - a.prob)[0].title} (${pct0(g.scenarios.slice().sort((a, b) => b.prob - a.prob)[0].prob)}).` : ""].filter(Boolean).slice(0, 3);
    $("pg-report").innerHTML = `
      <div class="card mhead">
        <div class="section-title"><div class="mlogos">${logo(G.away, "lg")}<h2>${esc(G.away)}</h2><span class="at">@</span>${logo(G.home, "lg")}<h2>${esc(G.home)}</h2></div><span class="status ${g.final ? "P" : "pending"}">${g.final ? "Final · graded" : "Preview"}</span></div>
        <div class="facts">${facts.map(([k, v]) => `<span class="chip">${esc(k)} <b>${esc(v)}</b></span>`).join("")}</div>
        <p style="margin:0">${summary.map(esc).join(" ")}</p>
        <p class="small" style="margin:0">${esc(g.sampleNote)} · Week ${W.week}${G.stadium ? " · " + esc(G.stadium) : ""}${G.referee ? " · referee " + esc(G.referee) : ""}</p>
      </div>
      ${bottomLine(g)}
      <div class="grid-2">${g.units.map(unitCard).join("")}</div>
      ${scenarios(g)}
      <div class="stack">
        <div class="pbar">
          <div><h2>Player projections</h2><p class="small" style="margin:4px 0 0">One card per player · matchup multiplier highlighted · fair odds at three alternative lines</p></div>
          <div class="row">
            <div class="seg" role="group" aria-label="Team" id="pg-team">
              <button type="button" data-t="all" aria-pressed="${teamFilter === "all"}">Both</button>
              <button type="button" data-t="${esc(G.away)}" aria-pressed="${teamFilter === G.away}">${esc(G.away)}</button>
              <button type="button" data-t="${esc(G.home)}" aria-pressed="${teamFilter === G.home}">${esc(G.home)}</button>
            </div>
            <div class="ctl"><label for="pg-sort">Sort</label><select id="pg-sort">
              <option value="edge"${sortKey === "edge" ? " selected" : ""}>Biggest matchup edge</option>
              <option value="conf"${sortKey === "conf" ? " selected" : ""}>Most confident</option>
              <option value="usage"${sortKey === "usage" ? " selected" : ""}>Most involved</option>
              <option value="name"${sortKey === "name" ? " selected" : ""}>Name</option>
              ${g.final ? `<option value="beat"${sortKey === "beat" ? " selected" : ""}>Beat projection most</option>` : ""}
            </select></div>
          </div>
        </div>
        <div class="pcards" id="pg-proj">${playerCards(g)}</div>
        <p class="small" style="margin:0">Fair odds are the projection's own chances with no bookmaker margin. A sportsbook price better than fair is positive expected value <i>by this projection</i>; there are no posted lines in the data.</p>
      </div>
      <div class="card pad"><h3 style="margin-bottom:6px">What would change this view</h3><ul class="small" style="margin:0;padding-left:18px;display:grid;gap:4px">${g.changeView.map(s => `<li>${esc(s)}</li>`).join("")}</ul></div>
      <details class="fold"><summary>Key numbers side by side <small>offense vs the defense it faces</small></summary><div class="fold-body">${sideBySide(g)}</div></details>
      <details class="fold"><summary>Key injuries and availability <small>${(g.injuries[G.away] || []).length + (g.injuries[G.home] || []).length} listed</small></summary><div class="fold-body">${injuries(g)}</div></details>
      <details class="fold"><summary>Coaching tendencies and special teams</summary><div class="fold-body">${tendencies(g)}</div></details>
      ${g.similar && g.similar.length ? `<details class="fold"><summary>How similar games have gone <small>since 2010</small></summary><div class="fold-body">${similar(g)}</div></details>` : ""}
      <details class="fold"><summary>Full efficiency numbers by unit</summary><div class="fold-body"><div class="grid-2">${g.units.map(u => `<div><h3>${esc(u.offense)} offense / ${esc(u.defense)} defense</h3>${metricTable(u.offense_metrics)}${metricTable(u.defense_metrics)}</div>`).join("")}</div></div></details>`;
    $("pg-sort").addEventListener("change", e => { sortKey = e.target.value; $("pg-proj").innerHTML = playerCards(g); });
    $("pg-team").addEventListener("click", e => {
      const b = e.target.closest("button"); if (!b) return; teamFilter = b.dataset.t;
      $("pg-team").querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.t === teamFilter)));
      $("pg-proj").innerHTML = playerCards(g);
    });
  }

  function bottomLine(g) {
    const struct = g.consensus.flatMap(c => (c.structural || []).slice(0, 3).map(t => ({ team: c.team, t })));
    const leans = g.leans || [];
    return `<div class="card pad stack" style="border-color:color-mix(in srgb, var(--accent) 40%, var(--line))">
      <div class="section-title"><h3>Bottom line</h3><span class="small">actionable items, separated from the descriptive data below</span></div>
      <div class="grid-2">
        <div><div class="small" style="font-weight:700;letter-spacing:.06em;text-transform:uppercase;margin-bottom:6px">Structural edges · high confidence</div>
          ${struct.length ? `<ul style="margin:0;padding-left:18px;display:grid;gap:4px">${struct.map(s => `<li>${esc(s.t)}</li>`).join("")}</ul>` : `<p class="small" style="margin:0">Nothing clears the high-confidence bar in this game.</p>`}</div>
        <div><div class="small" style="font-weight:700;letter-spacing:.06em;text-transform:uppercase;margin-bottom:6px">Player leans · vs their own average</div>
          ${leans.length ? `<ul style="margin:0;padding-left:0;list-style:none;display:grid;gap:5px">${leans.map(l => `<li class="row" style="gap:6px"><span class="pill ${l.dir === "Over" ? "take" : "fade"}">${esc(l.dir)}</span><b>${esc(l.player)}</b><span class="small">${esc(l.stat.toLowerCase())} ${l.projection} vs ${l.seasonAvg}</span>${mult(l.factor)}${chip(l.conf)}${l.actual != null ? `<span class="status ${l.hit ? "W" : "L"}">${l.actual}</span>` : ""}</li>`).join("")}</ul>` : `<p class="small" style="margin:0">No matchup moves a projection 10% from the player's average.</p>`}</div>
      </div>
    </div>`;
  }

  function unitCard(u) {
    const list = (arr, cls) => arr.length ? `<ul>${arr.map(s => `<li><span>${esc(s.text)}</span>${chip(s.conf)}</li>`).join("")}</ul>` : `<p class="small" style="margin:0">None 0.8σ or more from the league.</p>`;
    const lane = (x, kind) => `<span class="lane" title="${esc(x.label)}: ${pct(x.share)} of ${kind}, ${x.defN} plays">${esc(x.label)} <span class="e ${x.defEdge > 0 ? "pos" : "neg"}">${x.defEdge > 0 ? "+" : ""}${(x.defEdge * 100).toFixed(1)}</span>${chip(x.conf)}</span>`;
    return `<div class="card sw">
      <div class="section-title"><h3 class="row" style="gap:6px">${logo(u.offense)}${esc(u.offense)} offense vs ${logo(u.defense)}${esc(u.defense)} defense</h3><span class="small mono">implied ${u.implied ?? "—"} · ${u.callSheet.passes}P / ${u.callSheet.runs}R</span></div>
      <h4 class="s">Strengths</h4>${list(u.strengths)}
      <h4 class="w">Weaknesses</h4>${list(u.weaknesses)}
      <h4 style="color:var(--faint)">Passing lanes <span style="text-transform:none;letter-spacing:0;font-weight:500">(pp success the defense allows vs league)</span></h4>
      <div class="lanes">${u.passCollisions.map(x => lane(x, "targets")).join("") || `<span class="small">Not enough plays yet.</span>`}</div>
      <h4 style="color:var(--faint)">Running lanes</h4>
      <div class="lanes">${u.runCollisions.map(x => lane(x, "carries")).join("") || `<span class="small">Not enough plays yet.</span>`}</div>
      ${u.defenseBends.length ? `<h4 style="color:var(--faint)">${esc(u.defense)} pass defense bends</h4><div class="lanes">${u.defenseBends.map(x => lane(x, "targets")).join("")}</div>` : ""}
    </div>`;
  }

  function scenarios(g) {
    if (!g.scenarios || !g.scenarios.length) return "";
    const top = g.scenarios.slice().sort((a, b) => b.prob - a.prob)[0];
    return `<div class="stack"><div class="section-title"><h3>Three ways this game can go</h3><span class="small">odds from the spread · play-calling from each team's real tendencies</span></div>
      <div class="scen">${g.scenarios.map(s => `<div class="card scard${s.happened ? " hit" : ""}">
        <div class="top"><b>${esc(s.title)}</b><span class="prob">${pct0(s.prob)}</span></div>
        <div class="bar"><i style="width:${Math.round(s.prob * 100)}%"></i></div>
        <span class="small mono">${s.sheets.map(x => `${esc(x.team)} ${x.passes}P/${x.runs}R`).join(" · ")}</span>
        <p class="small" style="margin:0;color:var(--ink)">${esc(s.story)}</p>
        ${s.happened ? `<span class="status W">What happened${s === top ? "" : " · not the favorite script"}</span>` : ""}
      </div>`).join("")}</div></div>`;
  }

  // one card per player, with every projected stat grouped inside it
  function playerCards(g) {
    const confN = { High: 3, Medium: 2, Low: 1 };
    let list = g.players.filter(p => teamFilter === "all" || p.team === teamFilter);
    const edge = p => Math.max(...p.proj.map(x => Math.abs(x.factor - 1)));
    const by = {
      edge: (a, b) => edge(b) - edge(a), name: (a, b) => a.name.localeCompare(b.name),
      conf: (a, b) => Math.max(...b.proj.map(x => confN[x.conf] || 0)) - Math.max(...a.proj.map(x => confN[x.conf] || 0)) || edge(b) - edge(a),
      usage: (a, b) => (b.pos === "QB" ? 2 : Math.max(b.targetShare || 0, b.rushShare || 0)) - (a.pos === "QB" ? 2 : Math.max(a.targetShare || 0, a.rushShare || 0)),
      beat: (a, b) => {
        const s = p => { const v = p.proj.filter(x => x.actual != null && x.value > 0); return v.length ? v.reduce((t, x) => t + (x.actual - x.value) / x.value, 0) / v.length : -1e9; };
        return s(b) - s(a);
      }
    };
    list = list.slice().sort(by[sortKey] || by.edge);
    if (!list.length) return `<p class="small">No players for this team.</p>`;
    return list.map(p => {
      const usage = [p.pos === "QB" ? "starting QB" : "", p.targetShare ? `${pct0(p.targetShare)} of targets` : "", p.rushShare && p.rushShare >= 0.05 ? `${pct0(p.rushShare)} of carries` : "", p.topZone && p.pos !== "QB" ? `most often ${p.topZone}` : ""].filter(Boolean).join(" · ");
      const c = tcolor(p.team);
      const stats = p.proj.map(x => {
        const res = x.actual == null ? (g.final ? `<span class="small">DNP</span>` : `<span class="status pending">—</span>`) :
          `<span class="mono">${x.actual}</span> <span class="status ${x.actual > x.value ? "W" : x.actual < x.value ? "L" : "P"}">${x.actual > x.value ? "over" : x.actual < x.value ? "under" : "on"}</span>`;
        return `<tr class="statrow"><td class="statname">${esc(x.label)}</td><td class="num"><b class="mono">${x.value}</b> <span class="small mono">${x.lo}–${x.hi}</span></td>
            <td class="num mono small">${x.seasonAvg} / ${x.last3}</td><td class="num">${mult(x.factor)}</td><td>${chip(x.conf)}</td><td class="num">${res}</td></tr>
          <tr class="altrow"><td colspan="6"><div class="alts">${x.alt.map(a => `<span>${a.line}: <b>${pct0(a.over)}</b> over · ${odds(a.fairOver)} / ${odds(a.fairUnder)}</span>`).join("")}</div></td></tr>`;
      }).join("");
      return `<div class="card pcard"${c ? ` style="--c1:${c}"` : ""}>
        <div class="pcard-top">${headshot(p.id, p.team)}
          <div class="who2"><span class="nm" title="${esc(p.name)}">${esc(p.name)}</span>
            <span class="meta">${logo(p.team)}<b>${esc(p.team)}</b> · ${esc(p.pos)}${p.tdFair != null ? ` · TD fair <b class="mono">${odds(p.tdFair)}</b>` : ""}${p.scoredTd != null ? ` · ${p.scoredTd ? `<span class="pos">scored</span>` : "no TD"}` : ""}</span>
            ${usage ? `<span class="small">${esc(usage)}</span>` : ""}</div></div>
        <div class="tablewrap"><table><thead><tr><th>Stat</th><th class="num">Proj · 50% range</th><th class="num">Szn / L3</th><th class="num">Matchup</th><th>Conf.</th><th class="num">Actual</th></tr></thead><tbody>${stats}</tbody></table></div>
      </div>`;
    }).join("");
  }

  function sideBySide(g) {
    const A = g.game.away, H = g.game.home, c = (x, f, b) => `<span class="mono">${fmtV(x.v, f)}</span> ${zSpan(x.z, b)}`;
    return `<div class="tablewrap"><table class="zebra" style="min-width:680px"><thead><tr><th>Measure</th><th class="num">${esc(A)} offense</th><th class="num">${esc(H)} defense allows</th><th class="num">${esc(H)} offense</th><th class="num">${esc(A)} defense allows</th></tr></thead><tbody>` +
      g.sideBySide.map(r => `<tr><td>${esc(r.label)}</td><td class="num">${c(r.aOff, r.fmt, r.offBetter)}</td><td class="num">${c(r.hDef, r.fmt, r.offBetter)}</td><td class="num">${c(r.hOff, r.fmt, r.offBetter)}</td><td class="num">${c(r.aDef, r.fmt, r.offBetter)}</td></tr>`).join("") +
      `</tbody></table></div><p class="small" style="margin:0">σ = distance from the league average. Green helps the offense, red hurts it.</p>`;
  }
  function injuries(g) {
    const t = (team, list) => `<div><h3>${esc(team)}</h3>${list.length ? `<div class="tablewrap"><table class="zebra"><thead><tr><th>Player</th><th>Status</th><th>Injury</th><th>Impact</th></tr></thead><tbody>${list.map(r => `<tr><td>${esc(r.name)} <span class="small">${esc(r.pos)}</span></td><td class="small">${esc(r.status || (r.practice || "").replace(" in Practice", "").replace("Participation", "practice"))}</td><td class="small">${esc(r.injury || "—")}</td><td>${chip(r.tier)}${r.usage ? ` <span class="small">${pct0(r.usage)} usage</span>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<p class="small">Nothing on the report.</p>`}</div>`;
    return `<p class="small" style="margin:0">Official weekly report. Impact = share of the offense the player carries (the starting QB is highest) or a position weight, times how likely he is to miss.</p><div class="grid-2">${t(g.game.away, g.injuries[g.game.away] || [])}${t(g.game.home, g.injuries[g.game.home] || [])}</div>`;
  }
  function tendencies(g) {
    const [a, h] = g.tendencies, sp = g.specialTeams;
    return `<div class="tablewrap"><table class="zebra" style="min-width:560px"><thead><tr><th>Tendency</th><th class="num">${esc(a.team)}${a.coach ? ` · ${esc(a.coach)}` : ""}</th><th class="num">${esc(h.team)}${h.coach ? ` · ${esc(h.coach)}` : ""}</th></tr></thead><tbody>` +
      a.items.map((x, i) => `<tr><td>${esc(x.label)}</td><td class="num"><span class="mono">${fmtV(x.value, x.fmt)}</span> ${zSpan(x.z, null)}</td><td class="num"><span class="mono">${fmtV(h.items[i].value, x.fmt)}</span> ${zSpan(h.items[i].z, null)}</td></tr>`).join("") +
      `<tr><td>Field goals made</td><td class="num mono">${pct0(sp[0].fgPct)} <span class="small">${sp[0].fgAtt} att · 50+ ${esc(sp[0].fg50)} · long ${sp[0].fgLong ?? "—"}</span></td><td class="num mono">${pct0(sp[1].fgPct)} <span class="small">${sp[1].fgAtt} att · 50+ ${esc(sp[1].fg50)} · long ${sp[1].fgLong ?? "—"}</span></td></tr></tbody></table></div>
      <ul class="small" style="margin:0;padding-left:18px">${[a, h].map(t => `<li><b>${esc(t.team)}:</b> ${t.notes.length ? t.notes.map(esc).join("; ") : "no tendency more than 1σ from the league"}.</li>`).join("")}</ul>
      <p class="small" style="margin:0">Neutral = score within 7 in the first three quarters. Field goals blend this season with last.</p>`;
  }
  function similar(g) {
    return `<div class="tablewrap"><table class="zebra" style="min-width:620px"><thead><tr><th>Group</th><th class="num">Games</th><th class="num">Fav covered</th><th class="num">Dog won</th><th class="num">Over hit</th><th class="num">Avg vs spread</th></tr></thead><tbody>
      ${g.similar.map(s => `<tr><td>${esc(s.label)}</td><td class="num">${s.n}</td><td class="num">${pct0(s.favCover)}</td><td class="num">${pct0(s.dogWin)}</td><td class="num">${pct0(s.over)}</td><td class="num">${s.avgVsSpread > 0 ? "+" : ""}${s.avgVsSpread}</td></tr>`).join("")}
      </tbody></table></div><p class="small" style="margin:0">Regular-season games since 2010, before this one, at closing lines. Avg vs spread: points the favorite beat (+) or missed (−) the line by. Near 50% means the market priced these spots well.</p>`;
  }
  function metricTable(arr) {
    return `<div class="tablewrap"><table class="zebra"><tbody>${arr.map(x => `<tr><td>${esc(x.label)}</td><td class="num mono">${fmtV(x.value, x.fmt)}</td><td class="num">${zSpan(x.z, x.better)}</td></tr>`).join("")}</tbody></table></div>`;
  }

  async function renderGrok() {
    let d; try { d = await getJSON("props/data/grok-tb-dal.json"); } catch (e) { return; }
    $("pg-grok-props").innerHTML = `<thead><tr><th>Player</th><th>Prop</th><th>Role</th><th class="num">Actual</th><th>Result</th></tr></thead><tbody>` +
      d.rows.map(r => `<tr><td class="tname">${esc(r.player)}<small>${esc(r.team)}</small></td><td>${esc(r.lineText)}${r.note ? `<br><span class="small">${esc(r.note)}</span>` : ""}</td>
        <td class="small">${r.group === "stack" ? "Stack" : r.group === "fade" ? "Fade" : ""}</td><td class="num mono">${r.actual ?? "—"}${r.stat === "td" && r.actual != null ? " TD" : ""}</td>
        <td>${r.result ? `<span class="status ${r.result}">${r.result === "W" ? "Hit" : "Miss"}</span>` : `<span class="small">no line</span>`}</td></tr>`).join("") + `</tbody>`;
    const g = d.rows.filter(r => r.result), w = g.filter(r => r.result === "W").length;
    const s = d.rows.filter(r => r.group === "stack"), f = d.rows.filter(r => r.group === "fade");
    $("pg-grok-sum").textContent = `${w} of ${g.length} props hit. Stack: ${s.filter(r => r.result === "W").length} of ${s.length} legs, so the parlay lost (Lamb had 9 yards). Fades: ${f.filter(r => r.result === "W").length} of ${f.length}.`;
  }

  // the page may already be on #matchups when this script loads
  const h = location.hash.slice(1);
  if (h === "matchups" || h.startsWith("matchups-") || h === "props" || h.startsWith("props-")) window.MatchupCenter.start();
})();
