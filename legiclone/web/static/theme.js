'use strict';
/* Thème clair ou sombre choisi par l'utilisateur (localStorage "lc.theme"), appliqué avant l'affichage pour éviter
   un éclair de l'autre thème. Sans choix enregistré : thème du système. Le bouton est géré par app.js. */
(() => {
  try {
    const t = localStorage.getItem('lc.theme');
    if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t;
  } catch { /* navigation privée */ }
})();
