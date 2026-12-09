/* Listes : affichage tableau ou cartes (mémorisé par liste) et filtres instantanés.
   <div data-liste="cle"> … barre (partials/barre_liste.html) … <table class="tbl"> avec <tr data-item>
   - recherche : texte de la ligne ;
   - <select data-filtre="nom"> : rempli avec les valeurs distinctes des attributs data-f-nom des lignes ;
   - en cartes, chaque cellule affiche son intitulé (data-label, repris de l'en-tête si absent). */
(function () {
  "use strict";
  function norm(t) { return (t || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }

  document.querySelectorAll("[data-liste]").forEach(function (bloc) {
    // Choix mémorisé séparément sur petit écran : les cartes y sont l'affichage par défaut
    var petit = window.matchMedia("(max-width: 700px)").matches;
    var cle = "liste-vue:" + bloc.dataset.liste + (petit ? ":mobile" : "");
    var lignes = Array.prototype.slice.call(bloc.querySelectorAll("tr[data-item]"));
    var vide = bloc.querySelector("[data-liste-vide]");
    var compteur = bloc.querySelector("[data-liste-compte]");
    var recherche = bloc.querySelector("[data-liste-recherche]");
    var filtres = Array.prototype.slice.call(bloc.querySelectorAll("select[data-filtre]"));

    // Intitulés des cellules pour l'affichage en cartes
    bloc.querySelectorAll("table.tbl").forEach(function (t) {
      var titres = Array.prototype.map.call(t.querySelectorAll("thead th"), function (th) { return th.textContent.trim(); });
      t.querySelectorAll("tbody tr").forEach(function (tr) {
        Array.prototype.forEach.call(tr.children, function (td, i) {
          if (!td.hasAttribute("data-label") && titres[i]) td.setAttribute("data-label", titres[i]);
        });
      });
    });

    // Options des filtres : valeurs présentes dans la liste
    filtres.forEach(function (sel) {
      var nom = "f" + sel.dataset.filtre.charAt(0).toUpperCase() + sel.dataset.filtre.slice(1), vus = {};
      lignes.forEach(function (tr) {
        (tr.dataset[nom] || "").split("|").forEach(function (v) { if (v) vus[v] = true; });
      });
      Object.keys(vus).sort(function (a, b) { return a.localeCompare(b, "fr", {numeric: true}); }).forEach(function (v) {
        var o = document.createElement("option");
        o.value = o.textContent = v;
        sel.appendChild(o);
      });
      sel.dataset.nom = nom;
      if (Object.keys(vus).length < 2) sel.closest(".barre-filtre").hidden = true;
    });

    function appliquer() {
      var q = norm(recherche && recherche.value), n = 0;
      lignes.forEach(function (tr) {
        var ok = !q || norm(tr.textContent).indexOf(q) >= 0;
        filtres.forEach(function (sel) {
          if (ok && sel.value) ok = ("|" + (tr.dataset[sel.dataset.nom] || "") + "|").indexOf("|" + sel.value + "|") >= 0;
        });
        tr.hidden = !ok;
        if (ok) n++;
      });
      // Groupes (tbody) vidés par les filtres : masqués
      bloc.querySelectorAll("tbody[data-groupe]").forEach(function (g) {
        g.hidden = !g.querySelector("tr[data-item]:not([hidden])");
      });
      if (vide) vide.hidden = n > 0 || !lignes.length;
      if (compteur) compteur.textContent = n;
    }

    function vue(v) {
      bloc.dataset.vue = v;
      bloc.querySelectorAll("[data-vue-btn]").forEach(function (b) {
        b.setAttribute("aria-pressed", String(b.dataset.vueBtn === v));
      });
      try { localStorage.setItem(cle, v); } catch (e) { /* navigation privée */ }
    }

    bloc.addEventListener("click", function (e) {
      var b = e.target.closest("[data-vue-btn]");
      if (b) vue(b.dataset.vueBtn);
      var r = e.target.closest("[data-liste-reset]");
      if (r) {
        if (recherche) recherche.value = "";
        filtres.forEach(function (s) { s.value = ""; });
        appliquer();
      }
    });
    if (recherche) recherche.addEventListener("input", appliquer);
    filtres.forEach(function (s) { s.addEventListener("change", appliquer); });

    var memo = null;
    try { memo = localStorage.getItem(cle); } catch (e) { /* navigation privée */ }
    vue(memo || (petit ? "cartes" : bloc.dataset.vueDefaut || "tableau"));
    appliquer();
  });

  // Tableaux hors listes qui passent en cartes sur mobile : intitulés des cellules
  document.querySelectorAll("table.tbl-mobile-cartes").forEach(function (t) {
    var titres = Array.prototype.map.call(t.querySelectorAll("thead th"), function (th) { return th.textContent.trim(); });
    t.querySelectorAll("tbody tr").forEach(function (tr) {
      Array.prototype.forEach.call(tr.children, function (td, i) {
        if (!td.hasAttribute("data-label") && titres[i]) td.setAttribute("data-label", titres[i]);
      });
    });
  });
})();
