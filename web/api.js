/* RSIM-TOOLS - version allegee de api.js (RSIM Dash) : l'appli ne tourne que sur le PC, servie par son serveur local.
   - stockage de secours si localStorage est indisponible
   - dans l'appli (onglets), le bouton « Menu » de chaque page est cache : on navigue par les onglets
   A charger en PREMIER dans chaque page. */
"use strict";
["localStorage", "sessionStorage"].forEach(n => { try { window[n].getItem("_"); } catch (e) {
  const m = {}; try { Object.defineProperty(window, n, { configurable: true, value: { getItem: k => k in m ? m[k] : null,
    setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; }, clear: () => { for (const k in m) delete m[k]; }, key: i => Object.keys(m)[i] || null,
    get length() { return Object.keys(m).length; } } }); } catch (e2) {} } });
window.RSIMAPI = {
  base: "", servedByAgent: true, offline: false, url: p => p,
  note(m, ms = 3500) {
    const b = document.createElement("div");
    b.style.cssText = "position:fixed;left:50%;bottom:14px;transform:translateX(-50%);z-index:9999;font:700 13px 'Segoe UI',sans-serif;padding:8px 14px;border-radius:10px;background:#111;color:#fff;border:1px solid #333";
    b.textContent = m; document.body.appendChild(b); setTimeout(() => b.remove(), ms);
  },
};
if (window.top !== window && !/[?&]ov\b/.test(location.search)) {
  const css = document.createElement("style");
  css.textContent = 'header > a[href^="index.html"] { display:none !important; }';
  document.head.appendChild(css);
}
