/* RSIM - Assistant FFB : questions -> reglages Pit House (Moza) + reglages du jeu.
   Charge APRES le script principal de ffb.html (utilise post, load, toast, esc, META, PROFILES).
   Le resultat est enregistre comme un profil FFB normal (meme format que ffb.py). */
"use strict";
(function () {
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const r5 = v => Math.round(v / 5) * 5;

  // ------------------------------------------------------------------ donnees
  const GAMES = ["Le Mans Ultimate", "ACC", "AC Rally", "Assetto Corsa", "AC EVO", "Automobilista 2", "RaceRoom"];
  const CARS = {
    gt3:   { label: "GT3 / GT4",            match: ["gt3", "gt4"] },
    proto: { label: "Proto / Hypercar",     match: ["hypercar", "lmh", "lmdh", "lmp2", "lmp"] },
    rally: { label: "Rallye",               match: [] },
    form:  { label: "Monoplace",            match: ["formula", "formule", "f1", "f2", "f3", "f4"] },
    road:  { label: "Route / tourisme",     match: [] },
    drift: { label: "Drift",                match: ["drift"] },
  };
  const BASE_BY_CAR = {
    gt3:   { roadSens: 5, damper: 10, friction: 5, inertia: 120 },
    proto: { roadSens: 5, damper: 12, friction: 5, inertia: 120 },
    rally: { roadSens: 7, damper: 8,  friction: 3, inertia: 110 },
    form:  { roadSens: 5, damper: 12, friction: 4, inertia: 110 },
    road:  { roadSens: 5, damper: 12, friction: 5, inertia: 130 },
    drift: { roadSens: 5, damper: 5,  friction: 2, inertia: 105 },
  };
  const ANGLE = { "Le Mans Ultimate": 1080, "ACC": 900, "AC Rally": 540, "Assetto Corsa": 900, "AC EVO": 900, "Automobilista 2": 900, "RaceRoom": 900 };
  const STRENGTH = { light: 50, mid: 60, hard: 75, xhard: 90 };
  const LV = [["Beaucoup moins", -2], ["Moins", -1], ["Comme maintenant", 0], ["Plus", 1], ["Beaucoup plus", 2]];

  const Q = [
    { k: "game", t: "Quel jeu ?", type: "one", opts: () => GAMES.map(g => [g, g]) },
    { k: "car", t: "Quel type de voiture ?", type: "one", opts: () => Object.entries(CARS).map(([k, c]) => [c.label, k]) },
    { k: "from", t: "On part d'où ?", hint: "Ce choix ne concerne que les valeurs Pit House. Les réglages du jeu sont toujours recalculés.", type: "one",
      opts: s => { const ex = existing(s.game); return [["Réglages de départ RSIM", ""], ...ex.map(p => ["Mon profil « " + p.name + " »", p.id])]; } },
    { k: "strength", t: "Force générale du volant ?", hint: "C'est la limite de couple dans Pit House (la base fait 12 Nm).", type: "one",
      opts: s => [["Léger (≈50 %)", "light"], ["Moyen (≈60 %)", "mid"], ["Dur (≈75 %)", "hard"], ["Très dur (≈90 %)", "xhard"], ...(s.from ? [["Garder ma force actuelle", "keep"]] : [])] },
    { k: "road", t: "Vibrations de la route (grain du bitume, texture) ?", type: "lvl" },
    { k: "bumps", t: "Bosses, compressions, raccords ?", type: "lvl" },
    { k: "kerbs", t: "Vibreurs ?", type: "lvl" },
    { k: "front", t: "Perte d'adhérence à l'avant (sous-virage) ?", hint: "Quand l'avant glisse, le volant doit s'alléger. « Plus » = tu le sens plus nettement.", type: "lvl" },
    { k: "rear", t: "Perte d'adhérence à l'arrière (survirage) ?", hint: "Quand l'arrière part, le volant doit contre-braquer tout seul. « Plus » = plus vite et plus fort.", type: "lvl" },
    { k: "abs", t: "Freinage : blocage des roues et ABS ?", type: "lvl" },
    { k: "tc", t: "Patinage à l'accélération (TC) ?", type: "lvl" },
    { k: "weight", t: "Poids du volant dans les courbes rapides (appui) ?", type: "lvl" },
    { k: "calm", t: "Caractère du volant ?", type: "one",
      opts: () => [["Beaucoup plus vif", -2], ["Plus vif", -1], ["Comme maintenant", 0], ["Plus calme / posé", 1], ["Beaucoup plus calme", 2]] },
    { k: "precision", t: "Sensation au centre (précision en ligne droite) ?", hint: "« Plus » = volant plus « tenu » autour du point milieu.", type: "lvl" },
    { k: "probs", t: "Des problèmes en ce moment ?", hint: "Coche tout ce qui s'applique (ou rien).", type: "multi",
      opts: () => [["Le volant oscille en ligne droite / mains lâchées", "oscill"], ["Il plafonne (devient plat) dans les gros appuis", "clip"],
        ["Il donne des à-coups secs ou un effet crénelé", "notchy"], ["Il est mort au centre", "dead"], ["Il est trop granuleux, ça grésille", "grainy"],
        ["Il fatigue les bras", "tiring"]] },
  ];

  function existing(game) {
    return (typeof PROFILES !== "undefined" ? PROFILES : []).filter(p => p.game === game && ((p.wheel || {}).brand || "Moza") === "Moza" && p.base);
  }

  // ------------------------------------------------------------------ calcul
  function compute(s, fromProfile) {
    const L = k => +s[k] || 0, P = new Set(s.probs || []), why = [];
    const fp = fromProfile && fromProfile.base ? fromProfile : null;
    const b = Object.assign({ angle: s.car === "drift" ? 1080 : ANGLE[s.game] || 900, gameFfb: 100, maxTorque: 60, roadSens: 5, damper: 10,
      friction: 5, inertia: 120, speedDamp: 0, spring: 0, maxSpeed: 100 }, fp ? fp.base : BASE_BY_CAR[s.car] || {});
    const eq = fp && Array.isArray(fp.eq) && fp.eq.length === 6 ? fp.eq.slice() : [100, 100, 100, 100, 100, 100];

    // --- Pit House
    if (s.strength && s.strength !== "keep") b.maxTorque = typeof s.strength === "number" ? s.strength : STRENGTH[s.strength];
    b.maxTorque += +s.torqueAdj || 0;
    if (P.has("tiring")) { b.maxTorque -= 10; why.push("Couple max −10 % : le volant fatigue les bras."); }
    b.maxTorque = clamp(Math.round(b.maxTorque), 50, 100);
    b.gameFfb = 100;

    if (L("road")) { b.roadSens += Math.round(L("road") * 1.5); why.push(`Sensibilité route ${L("road") > 0 ? "augmentée" : "baissée"} pour ${L("road") > 0 ? "plus" : "moins"} de grain de bitume.`); }
    if (P.has("grainy")) { b.roadSens -= 2; why.push("Sensibilité route −2 : retour trop granuleux."); }
    b.roadSens = clamp(b.roadSens, 0, 10);

    b.damper += L("calm") * 3 - L("front") * 2 - L("rear") * 2 - L("bumps");
    if (L("calm") > 0) why.push("Amortissement augmenté : volant plus posé.");
    if (L("calm") < 0 || L("front") > 0 || L("rear") > 0) why.push("Amortissement baissé : il masque l'allègement et le contre-braquage.");
    if (P.has("oscill")) { b.damper += 5; why.push("Amortissement +5 % contre les oscillations."); }
    b.damper = clamp(Math.round(b.damper), P.has("oscill") ? 8 : 0, 60);

    b.speedDamp = clamp(Math.max(0, L("calm")) * 8 + (P.has("oscill") ? 15 : 0) + (fp ? b.speedDamp || 0 : 0), 0, 60);
    if (P.has("oscill")) why.push("Amortissement selon vitesse +15 % : stabilise le volant à haute vitesse sans l'alourdir à basse vitesse.");

    b.friction += L("precision") * 2 - Math.max(0, L("front"));
    if (L("precision") > 0) why.push("Friction augmentée : volant plus tenu au centre.");
    if (P.has("dead")) { b.friction += 3; why.push("Friction +3 % : le volant n'est plus mort au centre."); }
    b.friction = clamp(Math.round(b.friction), 0, 30);

    b.inertia += L("weight") * 10 - L("rear") * 8 + Math.max(0, L("calm")) * 5;
    if (L("rear") > 0) why.push("Inertie baissée : le volant contre-braque plus vite quand l'arrière part.");
    if (L("weight") > 0) why.push("Inertie augmentée : volant plus lourd en appui.");
    b.inertia = clamp(r5(b.inertia), 100, 300);

    b.maxSpeed = P.has("notchy") ? 80 : (fp ? b.maxSpeed || 100 : 100);
    if (P.has("notchy")) why.push("Vitesse max du volant 80 % : les à-coups sont moins violents.");
    b.spring = 0;

    // --- Egaliseur (10 15 25 40 60 100 Hz)
    eq[0] += L("weight") * 15;
    eq[1] += L("bumps") * 15; eq[2] += L("bumps") * 15;
    eq[3] += L("front") * 10 + L("abs") * 8 + L("tc") * 5;
    eq[4] += L("road") * 12 + L("abs") * 8;
    eq[5] += L("road") * 15;
    if (P.has("grainy")) { eq[4] -= 10; eq[5] -= 25; }
    if (P.has("notchy")) eq[5] -= 15;
    for (let i = 0; i < 6; i++) eq[i] = clamp(r5(eq[i]), 0, 200);
    if (eq.some(v => v !== 100)) why.push("Égaliseur : 10 Hz = poids, 15–25 Hz = bosses, 40 Hz = adhérence/ABS, 60–100 Hz = grain et vibrations.");

    // --- Jeu
    const g = gameSettings(s, L, P);
    return { base: b, eq, game: g.rows, why: why.concat(g.why), gameNote: g.note };
  }

  function gameSettings(s, L, P) {
    const why = [], rows = [], add = (k, v) => rows.push([k, String(v)]);
    const pct = (v, a = 0, b = 100) => clamp(Math.round(v), a, b) + " %";
    const clip = P.has("clip"), notchy = P.has("notchy"), dead = P.has("dead");
    if (clip) why.push("Gain du jeu baissé : le signal plafonnait (clipping). Vérifie la jauge FFB en jeu : elle ne doit toucher le max que rarement.");
    if (dead) why.push("Petite force minimale dans le jeu : le centre n'est plus vide.");
    let note = "";
    switch (s.game) {
      case "Le Mans Ultimate":
        add("Force FFB", pct(55 - (clip ? 8 : 0)));
        add("Lissage FFB", notchy ? 2 : 0);
        add("Couple minimum", pct(dead ? 3 : 0));
        add("Effets bordures / vibreurs", pct(50 + L("kerbs") * 15));
        add("Rotation volant", "Auto (selon la voiture)");
        note = "LMU n'a pas d'effet ABS ou TC dédié : tu les sens par les détails FFB (égaliseur 40–60 Hz).";
        break;
      case "ACC":
        add("Gain", pct(65 - (clip ? 8 : 0)));
        add("Force min.", pct(dead ? 3 : 0));
        add("Amortissement dynamique", pct(100 - Math.max(0, L("front")) * 15 - Math.max(0, L("rear")) * 10));
        add("Effets de route", pct(5 + L("road") * 4 + L("bumps") * 3 + L("kerbs") * 2, 0, 30));
        add("Fréquence", "333 Hz");
        add("Linéarité direction", "1.0");
        add("Rotation", "Auto (jeu)");
        if (L("front") > 0 || L("rear") > 0) why.push("ACC : amortissement dynamique baissé, l'allègement du volant est plus lisible.");
        note = "ACC n'a pas d'effet ABS ou TC dédié : tu les sens par les détails FFB (égaliseur 40–60 Hz).";
        break;
      case "AC Rally":
        add("Force FFB", pct(70 - (clip ? 8 : 0)));
        add("Amortissement", pct(20 + L("calm") * 5 - Math.max(0, L("rear")) * 5 + (P.has("oscill") ? 5 : 0), 0, 60));
        add("Effets de route", pct(40 + L("road") * 8 + L("bumps") * 8, 0, 100));
        add("Force min.", pct(dead ? 3 : 0));
        note = "AC Rally évolue souvent : si un nom ne correspond pas exactement, prends le réglage le plus proche.";
        break;
      case "Assetto Corsa":
      case "AC EVO":
        add("Gain", pct((s.game === "AC EVO" ? 75 : 80) - (clip ? 8 : 0), 0, 150));
        add("Filtre", pct(notchy ? 5 : 0));
        add("Force min.", pct(dead ? 3 : 0));
        add("Effets vibreurs", pct(20 + L("kerbs") * 10));
        add("Effets de route", pct(10 + L("road") * 8 + L("bumps") * 6));
        add("Effets de glisse", pct(10 + Math.max(0, L("tc")) * 10 + Math.max(0, L("rear")) * 5 + Math.min(0, L("tc")) * 5));
        add("Effets ABS", pct(20 + L("abs") * 15));
        if (s.game === "Assetto Corsa") add("Effet de sous-virage amélioré", L("front") > 0 ? "Activé" : "Désactivé");
        if (L("abs")) why.push("Effets ABS du jeu ajustés : c'est le vibreur de blocage ou d'ABS dans le volant.");
        if (L("tc")) why.push("Effets de glisse ajustés : c'est ce qui fait sentir le patinage et le TC.");
        note = s.game === "AC EVO" ? "AC EVO est en accès anticipé : les noms des réglages peuvent changer selon la version." : "";
        break;
      case "Automobilista 2":
        add("Profil FFB", "Custom");
        add("Gain", 60 - (clip ? 6 : 0));
        add("Volume", 60 - (clip ? 5 : 0));
        add("Tone", clamp(50 + L("front") * 5 + L("rear") * 3, 0, 100));
        add("FX", clamp(40 + L("road") * 6 + L("bumps") * 6 + L("kerbs") * 4, 0, 100));
        add("Menu spring", 0);
        add("Deadzone removal", dead ? 3 : 0);
        why.push("AMS2 : Tone haut = plus d'infos d'adhérence des pneus, Tone bas = plus de poids de direction. FX = route et vibreurs.");
        note = "AMS2 n'a pas d'effet ABS dédié : tu le sens par les détails FFB (égaliseur 40–60 Hz).";
        break;
      case "RaceRoom":
        add("Multiplicateur FFB", pct(80 - (clip ? 10 : 0), 0, 200));
        add("Force min.", pct(dead ? 3 : 0));
        add("Lissage", notchy ? 2 : 0);
        add("Vibrations (vibreurs)", pct(50 + L("kerbs") * 15));
        note = "RaceRoom a aussi une force FFB par voiture (dans le menu en piste) : laisse-la à 100 % et règle ici.";
        break;
    }
    if ((L("abs") > 0 || L("tc") > 0) && !/Assetto|EVO/.test(s.game)) why.push("Pour l'ABS et le TC, rien ne remplace un vibreur sur la pédale de frein et d'accélérateur.");
    return { rows, why, note };
  }

  // ------------------------------------------------------------------ interface
  const css = document.createElement("style");
  css.textContent = `
  #fw { position:fixed; inset:0; z-index:40; background:rgba(0,0,0,.88); display:none; overflow:auto; padding:18px 12px 40px; }
  #fw .box { max-width:640px; margin:0 auto; background:#101010; border:1px solid #2a2a2a; padding:16px; }
  #fw .bar { height:5px; background:#222; margin:6px 0 14px; } #fw .bar i { display:block; height:100%; background:#e10600; transition:width .2s; }
  #fw h2 { margin:0 0 6px; font-size:18px; } #fw .opts { display:grid; gap:8px; margin-top:12px; }
  #fw .opts button { text-align:left; padding:14px 16px; font-size:15px; } #fw .opts button.on { background:#e10600; border-color:#e10600; color:#fff; }
  #fw .nav { display:flex; gap:8px; justify-content:space-between; margin-top:16px; }
  #fw table { width:100%; border-collapse:collapse; margin:6px 0 12px; } #fw td { padding:6px 4px; border-bottom:1px solid #222; }
  #fw td:last-child { text-align:right; font-weight:700; white-space:nowrap; }
  #fw ul { padding-left:18px; margin:6px 0; color:#bdbdbd; } #fw .eqv { display:flex; gap:6px; flex-wrap:wrap; }
  #fw .eqv span { background:#1b1b1b; padding:4px 8px; font-size:12px; } #fw .eqv b { color:#fff; }`;
  document.head.appendChild(css);
  const box = document.createElement("div"); box.id = "fw"; document.body.appendChild(box);

  let S = {}, step = 0, R = null;
  const Esc = s => (typeof esc === "function" ? esc(s) : String(s ?? ""));
  const LABELS = { angle: "Angle de rotation", gameFfb: "Intensité FFB du jeu", maxTorque: "Couple max (limite)", roadSens: "Sensibilité route",
    damper: "Amortissement naturel", friction: "Friction naturelle", inertia: "Inertie naturelle", speedDamp: "Amortissement selon vitesse",
    spring: "Ressort", maxSpeed: "Vitesse max du volant" };
  const UNIT = { angle: "°", roadSens: "", inertia: " %" };

  function startWizard() {
    const W = (typeof META !== "undefined" && META.wheel) || {};
    S = { probs: [] }; step = 0; R = null;
    if (W.brand && W.brand !== "Moza") { if (typeof toast === "function") toast("Assistant prévu pour Moza Pit House (volant détecté : " + W.brand + ")"); }
    box.style.display = "block"; render();
  }
  const close = () => { box.style.display = "none"; };

  function render() {
    if (step >= Q.length) return renderResult();
    const q = Q[step], val = S[q.k];
    const opts = q.type === "lvl" ? LV : q.opts(S);
    box.innerHTML = `<div class="box">
      <div style="display:flex;justify-content:space-between;align-items:center"><b>🧭 ASSISTANT FFB</b><button id="fwX">✕</button></div>
      <div class="bar"><i style="width:${Math.round(step / Q.length * 100)}%"></i></div>
      <h2>${Esc(q.t)}</h2>${q.hint ? `<div class="hint">${Esc(q.hint)}</div>` : ""}
      <div class="opts">${opts.map(([l, v], i) => `<button data-i="${i}" class="${q.type === "multi" ? (S.probs.includes(v) ? "on" : "") : (val === v ? "on" : "")}">${Esc(l)}</button>`).join("")}</div>
      <div class="nav"><button id="fwB" ${step ? "" : "disabled"}>← Retour</button>
        ${q.type === "multi" ? `<button class="pri" id="fwN">Voir mes réglages →</button>` : q.type === "lvl" ? `<button id="fwN">Passer →</button>` : ""}</div></div>`;
    box.querySelector("#fwX").onclick = close;
    box.querySelector("#fwB").onclick = () => { step--; render(); };
    box.querySelectorAll("[data-i]").forEach(bt => bt.onclick = () => {
      const v = opts[+bt.dataset.i][1];
      if (q.type === "multi") { S.probs = S.probs.includes(v) ? S.probs.filter(x => x !== v) : S.probs.concat(v); render(); return; }
      S[q.k] = v;
      if (q.k === "game") { delete S.from; if (S.strength === "keep") delete S.strength; }
      if (q.k === "from" && !v && S.strength === "keep") delete S.strength;
      step++; render();
    });
    const n = box.querySelector("#fwN"); if (n) n.onclick = () => { if (q.type === "lvl" && S[q.k] == null) S[q.k] = 0; step++; render(); };
  }

  function renderResult() {
    const fp = S.from ? (PROFILES || []).find(p => p.id === S.from) : null;
    R = compute(S, fp);
    const b = R.base;
    box.innerHTML = `<div class="box">
      <div style="display:flex;justify-content:space-between;align-items:center"><b>🧭 TES RÉGLAGES · ${Esc(S.game)} · ${Esc(CARS[S.car].label)}</b><button id="fwX">✕</button></div>
      <div class="bar"><i style="width:100%"></i></div>
      <h2>MOZA Pit House</h2>
      <table>${Object.keys(LABELS).map(k => `<tr><td>${LABELS[k]}</td><td>${b[k]}${UNIT[k] ?? (k === "roadSens" ? "" : " %")}</td></tr>`).join("")}</table>
      <div class="lab">Égaliseur FFB</div>
      <div class="eqv">${["10 Hz", "15 Hz", "25 Hz", "40 Hz", "60 Hz", "100 Hz"].map((h, i) => `<span>${h} <b>${R.eq[i]} %</b></span>`).join("")}</div>
      <h2 style="margin-top:16px">Dans ${Esc(S.game)}</h2>
      <table>${R.game.map(([k, v]) => `<tr><td>${Esc(k)}</td><td>${Esc(v)}</td></tr>`).join("")}</table>
      ${R.gameNote ? `<div class="hint">ℹ ${Esc(R.gameNote)}</div>` : ""}
      ${R.why.length ? `<h2 style="margin-top:14px">Pourquoi</h2><ul>${R.why.map(w => `<li>${Esc(w)}</li>`).join("")}</ul>` : ""}
      <div class="hint">Teste 3 tours sur une piste que tu connais. Ensuite, relance l'assistant en partant de ce profil pour affiner.</div>
      <div class="nav"><button id="fwB">← Modifier</button><button class="pri" id="fwS">Enregistrer le profil</button></div></div>`;
    box.querySelector("#fwX").onclick = close;
    box.querySelector("#fwB").onclick = () => { step = Q.length - 1; render(); };
    box.querySelector("#fwS").onclick = save;
  }

  async function save() {
    const W = (typeof META !== "undefined" && META.wheel) || {};
    const fp = S.from ? (PROFILES || []).find(p => p.id === S.from) : null;
    const lv = k => ({ "-2": "−−", "-1": "−", "0": "=", "1": "+", "2": "++" })[String(S[k] || 0)];
    const p = {
      name: S.game + " · " + CARS[S.car].label + " (assistant)", game: S.game,
      wheel: { brand: "Moza", model: W.brand === "Moza" ? W.model || "R12" : "R12" },
      match: CARS[S.car].match.slice(), base: R.base, eq: R.eq, game_settings: R.game,
      pedals: fp && fp.pedals ? fp.pedals : null, auto: false, wizard: Object.assign({}, S),
      wizard_start: fp && fp.base ? { base: Object.assign({}, fp.base), eq: (fp.eq || []).slice() } : null,
      notes: "Créé par l'assistant FFB. Route " + lv("road") + " · Bosses " + lv("bumps") + " · Vibreurs " + lv("kerbs") + " · Sous-virage " + lv("front") +
        " · Survirage " + lv("rear") + " · ABS " + lv("abs") + " · TC " + lv("tc") + " · Poids " + lv("weight") + "\n" + R.why.join("\n") + (R.gameNote ? "\n" + R.gameNote : ""),
    };
    const old = (PROFILES || []).find(x => x.name === p.name && !x.auto);
    if (old) p.id = old.id;
    const r = await post("api/ffb", p);
    close(); if (typeof toast === "function") toast("Profil enregistré : " + p.name);
    p.id = r.id;
    if (typeof window.onFFBWizardSaved === "function") window.onFFBWizardSaved(p);
    else if (typeof load === "function") load(r.id);
  }

  // bouton dans l'en-tete
  const hdr = document.querySelector("header");
  if (hdr && document.getElementById("bNew")) { const bt = document.createElement("button"); bt.className = "pri"; bt.textContent = "🧭 Assistant FFB"; bt.onclick = startWizard;
    const nw = document.getElementById("bNew"); hdr.insertBefore(bt, nw || null); }
  if (/[?&]wizard\b/.test(location.search)) setTimeout(startWizard, 600);

  window.RSIMFFBWizard = { start: startWizard, compute, CARS, LABELS, GAMES };
  if (typeof module !== "undefined") module.exports = { compute, Q, GAMES };
})();
