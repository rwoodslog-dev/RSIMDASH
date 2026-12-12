/* RSIM - pages en etapes : chaque carte de <main> se replie, une seule ouverte a la fois (touche son titre).
   <main data-open="N"> : carte ouverte au depart (0 = la premiere). Carte data-next : choisir un bouton ouvre la suivante. */
(function () {
  const css = document.createElement("style");
  css.textContent = `main > .card > h2 { cursor:pointer; position:relative; padding-right:34px; margin-bottom:0; min-height:28px; }
    main > .card:not(.fold) > h2 { margin-bottom:10px; }
    main > .card > h2::after { content:""; position:absolute; right:8px; top:50%; width:9px; height:9px; border-right:2.5px solid #9AA1AB; border-bottom:2.5px solid #9AA1AB;
      transform:translateY(-70%) rotate(45deg); transition:transform .15s; }
    main > .card.fold > h2::after { transform:translateY(-40%) rotate(-45deg); }
    main > .card.fold > :not(h2) { display:none !important; }
    main > .card.fold { padding-top:14px !important; padding-bottom:14px !important; }
    main > .card:not(.fold) { border-color:#3A3F48 !important; }`;
  document.head.appendChild(css);
  const cards = () => [...document.querySelectorAll("main > .card")].filter(c => c.querySelector(":scope > h2"));
  let done = false;
  function setup() {
    const L = cards(); if (!L.length) return;
    const m = document.querySelector("main"), o = +(m && m.dataset.open || 0);
    const all = [...document.querySelectorAll("main > .card")];
    all.forEach((c, i) => { if (!c.dataset.st) { c.dataset.st = "1"; c.classList.toggle("fold", i !== o); } });
    done = true;
  }
  function open(c) {
    document.querySelectorAll("main > .card").forEach(x => x.classList.add("fold"));
    c.classList.remove("fold");
    setTimeout(() => c.scrollIntoView({ block: "start", behavior: "smooth" }), 30);
  }
  document.addEventListener("click", e => {
    const h = e.target.closest("main > .card > h2");
    if (h) { const c = h.parentElement; if (c.classList.contains("fold")) open(c); else c.classList.add("fold"); return; }
    const b = e.target.closest("main > .card[data-next] button, main > .card[data-next] .chip, main > .card[data-next] .mode");
    if (b) { const c = b.closest("main > .card"), all = [...document.querySelectorAll("main > .card")], nx = all[all.indexOf(c) + 1];
      if (nx) setTimeout(() => open(nx), 350); }
  }, true);
  const mo = new MutationObserver(() => setup());          // cartes remplies apres coup : repliees aussi
  addEventListener("DOMContentLoaded", () => { setup(); mo.observe(document.querySelector("main") || document.body, { childList: true, subtree: false }); });
  setTimeout(setup, 800);
})();
