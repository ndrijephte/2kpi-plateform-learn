/* Mode nuit : choix « auto » (suit le système), « clair » ou « sombre », mémorisé dans le navigateur.
   L'attribut data-theme est posé avant l'affichage par le script en ligne de base.html (pas de flash). */
(function () {
  "use strict";
  var racine = document.documentElement, media = window.matchMedia("(prefers-color-scheme: dark)");
  function choix() { try { return localStorage.getItem("theme") || "auto"; } catch (e) { return "auto"; } }
  function effectif(c) { return c === "auto" ? (media.matches ? "dark" : "light") : (c === "sombre" ? "dark" : "light"); }
  function appliquer(c, anime) {
    if (anime) {
      racine.classList.add("theme-anime");
      setTimeout(function () { racine.classList.remove("theme-anime"); }, 450);
    }
    racine.setAttribute("data-theme", effectif(c));
    document.querySelectorAll("[data-theme-choix]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.themeChoix === c));
    });
    document.querySelectorAll("[data-theme-bascule]").forEach(function (b) {
      var nuit = racine.getAttribute("data-theme") === "dark";
      b.setAttribute("aria-pressed", String(nuit));
      b.title = nuit ? "Passer en mode jour" : "Passer en mode nuit";
    });
  }
  function memoriser(c) { try { localStorage.setItem("theme", c); } catch (e) { /* navigation privée */ } appliquer(c, true); }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-theme-bascule]");
    if (b) memoriser(racine.getAttribute("data-theme") === "dark" ? "clair" : "sombre");
    var c = e.target.closest("[data-theme-choix]");
    if (c) memoriser(c.dataset.themeChoix);
  });
  media.addEventListener && media.addEventListener("change", function () { if (choix() === "auto") appliquer("auto", true); });
  appliquer(choix(), false);
})();
