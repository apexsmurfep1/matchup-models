// site theme: turn the old faded team-colour gradient on the matchup header into a team-colour underline per side
{
  const unmix = (s) => { const m = s.match(/\d+(\.\d+)?/g); if (!m) return null;
    const w = 0.34, f = (c) => Math.max(0, Math.min(255, Math.round(255 - (255 - +c) / w)));
    return `rgb(${f(m[0])},${f(m[1])},${f(m[2])})`; };
  const hex2rgb = (h) => { const n = parseInt(h.slice(1), 16); return `rgb(${n >> 16},${(n >> 8) & 255},${n & 255})`; };
  const paint = () => {
    document.querySelectorAll(".hdr").forEach((h) => {
      const el = [h, ...h.querySelectorAll("[style]")].find((x) => /gradient/.test(x.getAttribute("style") || ""));
      if (!el) return;
      const st = el.getAttribute("style");
      const cs = st.match(/rgba?\([^)]*\)|#[0-9a-f]{6}/gi) || [];
      const real = cs.filter((c) => !/^(#fff(fff)?|rgba?\(255,\s*255,\s*255)/i.test(c));
      if (real.length < 2) return;
      const conv = (c) => (c[0] === "#" ? unmix(hex2rgb(c)) : unmix(c));
      const teams = h.querySelectorAll(".team");
      if (teams.length >= 2) { teams[0].style.setProperty("--team", conv(real[0])); teams[teams.length - 1].style.setProperty("--team", conv(real[real.length - 1])); }
      el.style.background = "var(--card)";
    });
  };
  const run = () => { try { paint(); } catch (e) { /* theme is cosmetic */ } };
  const mo = new MutationObserver(run);
  const start = () => { run(); mo.observe(document.body, { childList: true, subtree: true }); };
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
}
