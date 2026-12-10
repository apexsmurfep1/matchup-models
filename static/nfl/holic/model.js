// The team PPR model from the Grok "NFL TEAM ANALYSIS" conversation, extended.
// Original: team score = sum of overall PPR ECR for its best QB, best RB, two best WRs, best TE and its DST (lower is better).
// Extensions: depth slots (RB2, WR3), four scoring methods (overall ECR sum, volume-weighted ECR, positional-rank sum,
// actual PPR points per game), uncertainty flags, and a sensitivity range across methods.
// Ties go to the team with the best single counted player.
(function (root) {
  const TEAM_NAMES = {
    ARI:"Arizona Cardinals", ATL:"Atlanta Falcons", BAL:"Baltimore Ravens", BUF:"Buffalo Bills",
    CAR:"Carolina Panthers", CHI:"Chicago Bears", CIN:"Cincinnati Bengals", CLE:"Cleveland Browns",
    DAL:"Dallas Cowboys", DEN:"Denver Broncos", DET:"Detroit Lions", GB:"Green Bay Packers",
    HOU:"Houston Texans", IND:"Indianapolis Colts", JAC:"Jacksonville Jaguars", KC:"Kansas City Chiefs",
    LAC:"Los Angeles Chargers", LAR:"Los Angeles Rams", LV:"Las Vegas Raiders", MIA:"Miami Dolphins",
    MIN:"Minnesota Vikings", NE:"New England Patriots", NO:"New Orleans Saints", NYG:"New York Giants",
    NYJ:"New York Jets", PHI:"Philadelphia Eagles", PIT:"Pittsburgh Steelers", SEA:"Seattle Seahawks",
    SF:"San Francisco 49ers", TB:"Tampa Bay Buccaneers", TEN:"Tennessee Titans", WAS:"Washington Commanders"
  };
  const DIVISION = {
    BUF:"AFC East", MIA:"AFC East", NE:"AFC East", NYJ:"AFC East", BAL:"AFC North", CIN:"AFC North", CLE:"AFC North", PIT:"AFC North",
    HOU:"AFC South", IND:"AFC South", JAC:"AFC South", TEN:"AFC South", DEN:"AFC West", KC:"AFC West", LAC:"AFC West", LV:"AFC West",
    DAL:"NFC East", NYG:"NFC East", PHI:"NFC East", WAS:"NFC East", CHI:"NFC North", DET:"NFC North", GB:"NFC North", MIN:"NFC North",
    ATL:"NFC South", CAR:"NFC South", NO:"NFC South", TB:"NFC South", ARI:"NFC West", LAR:"NFC West", SEA:"NFC West", SF:"NFC West"
  };
  const ALIAS = { JAX: "JAC", LA: "LAR", WSH: "WAS" };
  const SLOTS = ["QB", "RB", "WR1", "WR2", "TE", "DST"];                       // the original lineup
  const ALL_SLOTS = ["QB", "RB", "RB2", "WR1", "WR2", "WR3", "TE", "DST"];    // with depth
  const OFFENSE = ["QB", "RB", "WR1", "WR2", "TE"];
  const SLOT_POS = { QB: ["QB", 0], RB: ["RB", 0], RB2: ["RB", 1], WR1: ["WR", 0], WR2: ["WR", 1], WR3: ["WR", 2], TE: ["TE", 0], DST: ["DST", 0] };
  // volume weights: RBs and WRs carry the most week-to-week volume; QBs are deep in 1-QB leagues; DST is the least predictable
  const DEFAULT_WEIGHTS = { QB: 0.8, RB: 1.2, RB2: 0.7, WR1: 1.1, WR2: 1.1, WR3: 0.7, TE: 0.9, DST: 0.5 };
  const METHODS = {
    ecr: { label: "Overall ECR sum (original)", higherBetter: false, unit: "ECR" },
    weighted: { label: "Volume-weighted ECR", higherBetter: false, unit: "wECR" },
    pos: { label: "Positional rank sum", higherBetter: false, unit: "pos rank" },
    points: { label: "Actual PPR points per game", higherBetter: true, unit: "pts/g" }
  };
  const norm = s => String(s).toLowerCase().replace(/[.'’\-]/g, "").replace(/\b(jr|sr|ii|iii|iv|v)\b/g, "").replace(/\s+/g, " ").trim();

  // players: [[ecr, pos, team, name, posRank?], ...]; extras: optional extras.json "players" map
  function buildTeams(players, extras) {
    const byTeam = {}, worst = {}, worstPos = {};
    const X = (extras && extras.players) || null;
    for (const [ecr, pos, rawTeam, name, posRank] of players) {
      const team = ALIAS[rawTeam] || rawTeam;
      worst[pos] = Math.max(worst[pos] || 0, ecr);
      worstPos[pos] = Math.max(worstPos[pos] || 0, posRank || 0);
      if (!TEAM_NAMES[team]) continue;
      (byTeam[team] = byTeam[team] || []).push({ ecr, pos, name, posRank: posRank || null });
    }
    // fill missing positional ranks from order of ECR
    for (const pos of Object.keys(worst)) {
      const list = players.filter(p => p[1] === pos).map(p => p[0]).sort((a, b) => a - b);
      for (const t of Object.values(byTeam)) for (const p of t) if (p.pos === pos && !p.posRank) p.posRank = list.indexOf(p.ecr) + 1;
      if (!worstPos[pos]) worstPos[pos] = list.length;
    }
    return Object.keys(TEAM_NAMES).map(abbr => {
      const roster = (byTeam[abbr] || []).sort((a, b) => a.ecr - b.ecr);
      const p = {};
      for (const slot of ALL_SLOTS) {
        const [pos, idx] = SLOT_POS[slot];
        const hit = roster.filter(x => x.pos === pos)[idx];
        const x = hit && X ? (X[norm(hit.name) + "|" + abbr] || null) : null;
        p[slot] = hit
          ? { name: pos === "DST" ? "D/ST" : hit.name, ecr: hit.ecr, posRank: hit.posRank, nr: false,
              ppg: x ? x.ppg : null, games: x ? x.games : null, age: x ? x.age : null, moved: x ? x.moved : null, injury: x ? x.injury : null }
          : { name: pos === "DST" ? "D/ST" : "No ranked " + pos, ecr: (worst[pos] || players.length) + 1, posRank: (worstPos[pos] || 0) + 1, nr: true, ppg: null };
      }
      return { abbr: abbr === "JAC" ? "JAX" : abbr, key: abbr, name: TEAM_NAMES[abbr], division: DIVISION[abbr], p, roster };
    });
  }

  function score(t, slots, method, weights) {
    method = method || "ecr";
    if (method === "points") { let s = 0; for (const k of slots) if (k !== "DST") s += t.p[k].ppg || 0; return Math.round(s * 10) / 10; }
    if (method === "pos") { let s = 0; for (const k of slots) s += t.p[k].posRank || 0; return s; }
    if (method === "weighted") {
      const w = weights || DEFAULT_WEIGHTS; let s = 0, ws = 0;
      for (const k of slots) { const wk = w[k] ?? 1; s += wk * t.p[k].ecr; ws += wk; }
      return ws ? Math.round(s / ws * slots.length) : 0;
    }
    let s = 0; for (const k of slots) s += t.p[k].ecr; return s;
  }
  function best(t, slots) { let m = Infinity; for (const k of slots) m = Math.min(m, t.p[k].ecr); return m; }
  function rank(teams, slots, method, weights) {
    const hb = METHODS[method || "ecr"].higherBetter;
    const list = teams.map(t => ({ t, total: score(t, slots, method, weights), best: best(t, slots) }));
    list.sort((a, b) => (hb ? b.total - a.total : a.total - b.total) || a.best - b.best || a.t.name.localeCompare(b.t.name));
    list.forEach((x, i) => { x.rank = i + 1; });
    return list;
  }
  // rank under every method, original and depth lineups -> best/worst rank shows how assumption-dependent a team is
  function sensitivity(teams, weights) {
    const variants = [];
    for (const m of Object.keys(METHODS)) for (const [lab, sl] of [["lineup", SLOTS], ["depth", ALL_SLOTS]]) {
      if (m === "points" && lab === "lineup") { variants.push({ method: m, lineup: lab, ranks: Object.fromEntries(rank(teams, OFFENSE, m).map(x => [x.t.abbr, x.rank])) }); continue; }
      variants.push({ method: m, lineup: lab, ranks: Object.fromEntries(rank(teams, sl, m, weights).map(x => [x.t.abbr, x.rank])) });
    }
    const out = {};
    for (const t of teams) { const r = variants.map(v => v.ranks[t.abbr]); out[t.abbr] = { min: Math.min(...r), max: Math.max(...r), spread: Math.max(...r) - Math.min(...r) }; }
    return { variants, byTeam: out };
  }
  function flags(t) {
    const f = [], P = t.p;
    if (!P.RB2.nr && !P.RB.nr && (P.RB2.ecr - P.RB.ecr <= 30 || (P.RB.ppg && P.RB2.ppg && P.RB2.ppg >= 0.75 * P.RB.ppg)))
      f.push({ key: "committee", label: "RB committee", detail: `${P.RB.name} (${P.RB.ecr}) and ${P.RB2.name} (${P.RB2.ecr}) are close` });
    for (const k of ALL_SLOTS) {
      const x = P[k]; if (x.nr || k === "DST") continue;
      if (x.injury && /Out|Doubtful|Questionable|Did Not/i.test(x.injury)) f.push({ key: "injury", label: "Injury", detail: `${x.name} (${k}): ${x.injury}` });
      if (x.moved) f.push({ key: "moved", label: "Changed teams", detail: `${x.name}: ${x.moved}` });
      const pos = SLOT_POS[k][0], old = x.age != null && ((pos === "RB" && x.age >= 29) || ((pos === "WR" || pos === "TE") && x.age >= 31) || (pos === "QB" && x.age >= 37));
      if (old) f.push({ key: "aging", label: "Aging", detail: `${x.name} is ${x.age}` });
    }
    for (const k of SLOTS) if (t.p[k].nr) f.push({ key: "nr", label: "Unranked slot", detail: `No ranked ${SLOT_POS[k][0]}` });
    return f;
  }
  function spearman(a, b) {   // a, b: {abbr: rank}
    const k = Object.keys(a).filter(x => b[x] != null), n = k.length; if (n < 3) return null;
    const d2 = k.reduce((s, x) => s + (a[x] - b[x]) ** 2, 0);
    return 1 - 6 * d2 / (n * (n * n - 1));
  }

  const api = { SLOTS, ALL_SLOTS, OFFENSE, SLOT_POS, DEFAULT_WEIGHTS, METHODS, DIVISION, buildTeams, score, rank, sensitivity, flags, spearman };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.PPRModel = api;
})(this);
