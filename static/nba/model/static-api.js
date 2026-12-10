// Static hosting shim: the original FastAPI app (web/app.py) served /api/*; here each
// endpoint maps to the JSON file the nba-model pipeline writes to output/. Read-only.
(function () {
  const MAP = {"/api/meta": "data/meta.json", "/api/predictions": "data/predictions.json", "/api/teams": "data/teams.json",
    "/api/backtest": "data/backtest.json", "/api/props": "data/props.json", "/api/props/backtest": "data/props_backtest.json",
    "/api/props/record": "data/props_record.json", "/api/market": "data/market.json", "/api/injuries": "data/injuries.json"};
  const real = window.fetch.bind(window);
  window.fetch = async function (path, opts) {
    const p = typeof path === "string" ? path.split("?")[0] : "";
    if (!p.startsWith("/api/")) return real(path, opts);
    const method = ((opts && opts.method) || "GET").toUpperCase();
    if (method !== "GET" || !MAP[p]) return new Response(JSON.stringify({detail: "This shared view is read-only."}), {status: 403, headers: {"Content-Type": "application/json"}});
    const r = await real(MAP[p], {cache: "no-store"});
    if (p !== "/api/meta" || !r.ok) return r;
    const m = await r.json();
    return new Response(JSON.stringify({...m, read_only: true, public_url: null, refresh: {running: false, last_error: null, ...(m.refresh || {}), running: false}, auto: {enabled: false}}), {headers: {"Content-Type": "application/json"}});
  };
})();
